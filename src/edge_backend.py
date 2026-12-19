"""Microsoft Edge TTS backend: chunking, cache, retries and the Edge protocol.

The online speech service used here is unofficial: it may be unavailable or
change its protocol. Local synthesis is available through Piper.
"""
from pathlib import Path
import asyncio
import hashlib
import html
import json
import re
import shutil

from xml.sax.saxutils import escape, unescape
import websockets
from edge_tts.constants import WSS_URL, WSS_HEADERS, SEC_MS_GEC_VERSION
from edge_tts.drm import DRM
from edge_tts.communicate import (
    date_to_string, connect_id, ssml_headers_plus_data, mkssml, get_headers_and_data,
)
from edge_tts.data_classes import TTSConfig


def normalized(text):
    return ''.join(re.findall(r'\w+', html.unescape(text).lower()))


def split_chunks(text, limit=1400):
    parts, words, size = [], [], 0
    for word in text.split():
        length = len(word.encode('utf-8'))
        if length > limit:
            raise ValueError('Слишком длинное слово без пробелов. Разделите его в TXT.')
        if words and size + 1 + length > limit:
            parts.append(' '.join(words))
            words, size = [], 0
        size += length + bool(words)
        words.append(word)
    if words:
        parts.append(' '.join(words))
    if not normalized(text):
        raise ValueError('В файле нет текста для озвучки.')
    if normalized(' '.join(parts)) != normalized(text):
        raise ValueError('Ошибка разделения текста.')
    return parts


def find_ffmpeg(explicit):
    if explicit:
        path = Path(explicit).expanduser().resolve()
        if not path.is_file():
            raise ValueError('FFmpeg не найден: ' + str(path))
        return str(path)
    found = shutil.which('ffmpeg')
    if found:
        return found
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except ImportError as exc:
        raise ValueError('Установите зависимости: python -m pip install -r requirements.txt') from exc


async def synthesize(text, settings, cache, semaphore, ff_runner, depth=0):
    """Synthesize one chunk with retries and an on-disk cache.

    ff_runner(args) runs FFmpeg with the common quiet flags; it is supplied by
    core.Context so that cancellation and logging are shared with the worker.
    """
    identity = json.dumps({'version': 1, 'settings': settings, 'text': text},
                          ensure_ascii=False, sort_keys=True)
    key = hashlib.sha256(identity.encode('utf-8')).hexdigest()
    audio_path, meta_path = cache / (key + '.mp3'), cache / (key + '.json')
    if audio_path.is_file() and meta_path.is_file():
        try:
            meta = json.loads(meta_path.read_text(encoding='utf-8'))
            if (meta.get('complete') and meta.get('identity') == identity
                    and meta.get('audio_sha256') == hashlib.sha256(audio_path.read_bytes()).hexdigest()):
                return audio_path
        except (ValueError, OSError):
            pass

    # Expand dotted and camel-case identifiers without dropping their characters.
    spoken = re.sub(r'(?<=[а-яё0-9])(?=[А-ЯЁ])', ' ', text)
    spoken = re.sub(r'(?<=[А-Яа-яЁё])\.(?=[А-Яа-яЁё])', '. ', spoken).rstrip(' ,;:')
    if not spoken.endswith(('.', '!', '?')):
        spoken += '.'
    last_error = None
    async with semaphore:
        for attempt in range(3):
            data, boundaries = bytearray(), []
            try:
                request_settings = dict(settings)
                local_tempo = attempt == 1 and settings['rate'] != '+0%'
                if local_tempo:
                    request_settings['rate'] = '+0%'

                async def request():
                    async for message in edge_stream(
                        spoken, **request_settings,
                        boundary='SentenceBoundary' if attempt == 0 else 'WordBoundary',
                    ):
                        if message['type'] == 'audio':
                            data.extend(message['data'])
                        else:
                            boundaries.append(message.get('text', ''))

                await asyncio.wait_for(request(), timeout=120)
                if not data or normalized(' '.join(boundaries)) != normalized(text):
                    raise RuntimeError('Сервис вернул неполную озвучку; повторяю фрагмент.')
                audio_path.write_bytes(data)
                if local_tempo:
                    factor = 1 + int(settings['rate'].rstrip('%')) / 100
                    if factor <= 0:
                        raise ValueError('Темп должен быть больше -100%.')
                    adjusted = cache / (key + '.adjusted.mp3')
                    await asyncio.to_thread(ff_runner, [
                        '-i', str(audio_path), '-af', f'atempo={factor}',
                        '-ar', '24000', '-ac', '1', '-c:a', 'libmp3lame',
                        '-b:a', '48k', str(adjusted),
                    ])
                    adjusted.replace(audio_path)
                meta_path.write_text(json.dumps({
                    'complete': True, 'identity': identity,
                    'audio_sha256': hashlib.sha256(audio_path.read_bytes()).hexdigest(),
                }, ensure_ascii=False, indent=2), encoding='utf-8')
                return audio_path
            except Exception as exc:
                if type(exc).__name__ == 'Cancelled':
                    raise
                last_error = exc
                print(f'Повтор {attempt + 1}/3: {type(exc).__name__}: {str(exc)[:160]}', flush=True)
                if attempt < 2:
                    await asyncio.sleep(2 + attempt * 2)

    # Recover outside the semaphore to avoid deadlocks.
    if type(last_error).__name__ in {
        'InvalidStatus', 'ConnectionClosedError', 'ConnectionClosedOK',
        'TimeoutError', 'OSError', 'ConnectionRefusedError', 'gaierror',
    }:
        raise RuntimeError('Сервис недоступен. Повторите запуск позже; кэш сохранён.') from last_error
    spaces = [m.start() for m in re.finditer(' ', text)
              if normalized(text[:m.start()]) and normalized(text[m.start() + 1:])]
    if not spaces or depth >= 12:
        raise RuntimeError('Не удалось озвучить фрагмент. Запустите команду повторно; кэш сохранён.') from last_error
    at = min(spaces, key=lambda pos: abs(pos - len(text) // 2))
    children = []
    for piece in (text[:at], text[at + 1:]):
        children.append(await synthesize(piece, settings, cache, semaphore, ff_runner, depth + 1))
    # Cache paths are hashes: no escaping or absolute paths in concat files.
    listing = cache / (key + '.concat.txt')
    listing.write_text(''.join(f"file '{p.name}'\n" for p in children), encoding='utf-8')
    await asyncio.to_thread(ff_runner, [
        '-f', 'concat', '-safe', '1', '-i', str(listing), '-c:a', 'copy', str(audio_path),
    ])
    meta_path.write_text(json.dumps({
        'complete': True, 'identity': identity,
        'audio_sha256': hashlib.sha256(audio_path.read_bytes()).hexdigest(),
    }, ensure_ascii=False, indent=2), encoding='utf-8')
    return audio_path


async def edge_stream(text, voice, rate, volume, pitch, boundary, compression=None,
                      debug=False, ping_interval=1, language='en-US'):
    """Same Edge voice protocol with the websockets transport; require a complete turn."""
    headers = {k: v for k, v in DRM.headers_with_muid(WSS_HEADERS).items()
               if k not in ['Sec-WebSocket-Version', 'Origin']}
    url = (f'{WSS_URL}&ConnectionId={connect_id()}&Sec-MS-GEC={DRM.generate_sec_ms_gec()}'
           f'&Sec-MS-GEC-Version={SEC_MS_GEC_VERSION}')
    audio_bytes = 0
    ended = False
    async with websockets.connect(
        url, additional_headers=headers, origin=WSS_HEADERS['Origin'], compression=compression,
        ping_interval=ping_interval, ping_timeout=20, max_size=None, user_agent_header=None,
    ) as ws:
        if debug:
            print('OPEN', ws.remote_address, flush=True)
        config = {'context': {'synthesis': {'audio': {'metadataoptions': {
            'sentenceBoundaryEnabled': str(boundary == 'SentenceBoundary').lower(),
            'wordBoundaryEnabled': str(boundary == 'WordBoundary').lower(),
        }, 'outputFormat': 'audio-24khz-48kbitrate-mono-mp3'}}}}
        await ws.send(
            f'X-Timestamp:{date_to_string()}\r\nContent-Type:application/json; charset=utf-8\r\n'
            f'Path:speech.config\r\n\r\n' + json.dumps(config) + '\r\n')
        ssml = mkssml(TTSConfig(voice, rate, volume, pitch, boundary), escape(text)).replace(
            "xml:lang='en-US'", "xml:lang='" + language + "'")
        await ws.send(ssml_headers_plus_data(connect_id(), date_to_string(), ssml))
        async for message in ws:
            if isinstance(message, bytes):
                if len(message) < 2:
                    raise RuntimeError('Invalid binary frame')
                length = int.from_bytes(message[:2], 'big')
                params, data = get_headers_and_data(message, length)
                if params.get(b'Path') != b'audio':
                    raise RuntimeError('Unexpected binary path')
                if params.get(b'Content-Type') == b'audio/mpeg':
                    audio_bytes += len(data)
                    yield {'type': 'audio', 'data': data}
                elif data:
                    raise RuntimeError('Unexpected binary content type')
            else:
                if debug:
                    print('FRAME', message[:2500], flush=True)
                raw = message.encode()
                params, data = get_headers_and_data(raw, raw.find(b'\r\n\r\n'))
                path = params.get(b'Path')
                if path == b'turn.end':
                    ended = True
                    break
                if path == b'audio.metadata':
                    for item in json.loads(data)['Metadata']:
                        if item['Type'] in ['SentenceBoundary', 'WordBoundary']:
                            d = item['Data']
                            yield {'type': item['Type'], 'offset': d['Offset'], 'duration': d['Duration'],
                                   'text': unescape(d['text']['Text'])}
                        elif item['Type'] != 'SessionEnd':
                            raise RuntimeError('Unknown metadata type ' + item['Type'])
                elif path not in [b'response', b'turn.start']:
                    raise RuntimeError('Unexpected text path')
    if not ended or not audio_bytes:
        raise RuntimeError('Incomplete service turn')
