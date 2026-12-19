"""Background synthesis, local models and processing. No UI dependencies."""
from pathlib import Path
import asyncio
import contextlib
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import traceback
import urllib.request
import wave

import edge_backend as edge
from presets import normalize, engine_manifest, write_json


class Cancelled(Exception):
    pass


class QueueWriter:
    def __init__(self, events):
        self.events, self.pending = events, ''

    def write(self, text):
        self.pending += text
        while '\n' in self.pending:
            line, self.pending = self.pending.split('\n', 1)
            if line.strip():
                self.events.put(('log', line))
        return len(text)

    def flush(self):
        pass


class Context:
    def __init__(self, root, events, cancel):
        self.root, self.events, self.cancel = Path(root), events, cancel
        self.ffmpeg = edge.find_ffmpeg(None)

    def check(self):
        if self.cancel.is_set():
            raise Cancelled()

    def ff(self, args):
        self.command([self.ffmpeg, '-hide_banner', '-loglevel', 'error', '-nostdin', '-y', *map(str, args)])

    def command(self, argv, timeout=900):
        self.check()
        flags = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
        with tempfile.TemporaryFile() as output:
            process = subprocess.Popen(argv, stdout=output, stderr=output, creationflags=flags)
            started = time.monotonic()
            try:
                while process.poll() is None:
                    self.check()
                    if time.monotonic() - started > timeout:
                        raise RuntimeError('Превышено время ожидания движка.')
                    time.sleep(.12)
            except BaseException:
                process.terminate()
                try:
                    process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
                raise
            if process.returncode:
                output.seek(max(0, output.tell() - 3000))
                raise RuntimeError(output.read().decode('utf-8', 'replace')[-2000:])


def safe_name(name):
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '-', name).strip(' .')[:90]
    if not name or name.upper().split('.')[0] in {'CON', 'PRN', 'AUX', 'NUL', *(f'COM{i}' for i in range(10)), *(f'LPT{i}' for i in range(10))}:
        name = 'Аудиозапись'
    return name


def unique_path(folder, name, suffix):
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / (safe_name(name) + suffix)
    number = 2
    while path.exists():
        path = folder / f'{safe_name(name)} ({number}){suffix}'
        number += 1
    return path


async def edge_audio(text, params, ctx, progress):
    chunks = edge.split_chunks(text)
    settings = {k: params[k] for k in ('voice', 'rate', 'volume', 'pitch')}
    cache = ctx.root / 'data/cache/edge'
    cache.mkdir(parents=True, exist_ok=True)
    semaphore = asyncio.Semaphore(2)
    finished = 0

    async def one(chunk):
        nonlocal finished
        ctx.check()
        path = await edge.synthesize(chunk, settings, cache, semaphore, ctx.ff)
        ctx.check()
        finished += 1
        progress(finished / len(chunks), f'Озвучено фрагментов: {finished} из {len(chunks)}')
        return path

    return await asyncio.gather(*(one(chunk) for chunk in chunks))


def piper_audio(text, params, ctx, progress):
    from piper import PiperVoice, SynthesisConfig
    model = Path(params['model_path'])
    if not model.is_absolute():
        model = ctx.root / model
    if not model.is_file() or not Path(str(model) + '.json').is_file():
        raise ValueError('Выберите модель Piper (.onnx и .onnx.json) или загрузите Руслана в менеджере движков.')
    ctx.events.put(('status', 'Загрузка локальной модели…'))
    voice = PiperVoice.load(str(model))
    config = SynthesisConfig(
        length_scale=params['length_scale'], noise_scale=params['noise_scale'],
        noise_w_scale=params['noise_w_scale'], normalize_audio=False,
        volume=max(.1, 1 + int(params['volume'][:-1]) / 100),
    )
    chunks = edge.split_chunks(text)
    cache = ctx.root / 'data/cache/piper'
    cache.mkdir(parents=True, exist_ok=True)
    results = []
    model_stat = model.stat()
    for index, chunk in enumerate(chunks, 1):
        ctx.check()
        key = hashlib.sha256(json.dumps([str(model), model_stat.st_size, model_stat.st_mtime_ns,
            params, chunk], sort_keys=True).encode()).hexdigest()
        path = cache / (key + '.wav')
        if not path.is_file():
            temporary = cache / (key + '.part.wav')
            try:
                with wave.open(str(temporary), 'wb') as wav:
                    configured = False
                    for audio in voice.synthesize(chunk, syn_config=config):
                        ctx.check()
                        if not configured:
                            wav.setnchannels(audio.sample_channels)
                            wav.setsampwidth(audio.sample_width)
                            wav.setframerate(audio.sample_rate)
                            configured = True
                        wav.writeframes(audio.audio_int16_bytes)
                    if not configured:
                        raise RuntimeError('Локальная модель не вернула аудио для фрагмента.')
                temporary.replace(path)
            finally:
                temporary.unlink(missing_ok=True)
        results.append(path)
        progress(index / len(chunks), f'Озвучено фрагментов: {index} из {len(chunks)}')
    return results


def custom_audio(text, preset, ctx, progress):
    """Run an external .exe described by engines/<provider>.json.

    Returns (paths, work_directory). The caller removes work_directory after the
    fragment has been assembled, so temporary txt/wav files do not pile up.
    """
    provider = preset['provider']
    manifest_path = ctx.root / 'engines' / (provider + '.json')
    if not manifest_path.is_file():
        raise ValueError('Модуль движка не найден: ' + manifest_path.name + '. Подключите его в «Движки и модели».')
    manifest = engine_manifest(json.loads(manifest_path.read_text(encoding='utf-8')))
    temporary = ctx.root / 'data/cache/custom'
    temporary.mkdir(parents=True, exist_ok=True)
    key = hashlib.sha256((text + str(time.time_ns())).encode()).hexdigest()[:24]
    work = temporary / ('run-' + key)
    work.mkdir(parents=True, exist_ok=True)
    source, output = work / 'input.txt', work / 'output.wav'
    try:
        source.write_text(text, encoding='utf-8')
        params = preset['parameters']
        values = {'input': str(source), 'output': str(output), 'model': manifest.get('model_path', ''),
                  **{k: str(params.get(k, '')) for k in ('voice', 'rate', 'volume', 'pitch')}}
        ctx.command([manifest['executable'], *[arg.format_map(values) for arg in manifest['arguments']]])
        if not output.is_file() or not output.stat().st_size:
            raise RuntimeError('Движок завершился, но не создал выходной WAV.')
        progress(1, 'Внешний движок завершил генерацию')
        return [output], work
    except BaseException:
        shutil.rmtree(work, ignore_errors=True)
        raise


def assemble(paths, preset, destination, ctx):
    ctx.check()
    post, export = preset['postprocess'], preset['export']
    destination.parent.mkdir(parents=True, exist_ok=True)

    # ffconcat uses escaped absolute paths; no shell is involved.
    def quoted(path):
        return str(path.resolve()).replace('\\', '/').replace("'", "'\\''")

    listing = ctx.root / 'data/cache' / f'concat-{time.time_ns()}.txt'
    listing.write_text(''.join("file '" + quoted(path) + "'\n" for path in paths), encoding='utf-8')
    temporary = destination.with_name(destination.stem + '.building' + destination.suffix)
    filters = []
    if post['shorten_long_pauses']:
        filters.append('silenceremove=start_periods=1:start_duration=0:start_threshold=-48dB:start_silence=0.06:stop_periods=-1:stop_duration=0.6:stop_threshold=-48dB:stop_silence=0.14')
    if post['normalize_loudness']:
        filters.append('loudnorm=I=-18:TP=-2:LRA=7')
    args = ['-f', 'concat', '-safe', '0', '-i', str(listing)]
    if filters:
        args += ['-af', ','.join(filters)]
    args += ['-ar', '24000', '-ac', '1']
    if export['format'] == 'mp3':
        args += ['-c:a', 'libmp3lame', '-b:a', str(export['bitrate_kbps']) + 'k']
    else:
        args += ['-c:a', 'pcm_s16le']
    args += ['-metadata', 'artist=Voice Studio', str(temporary)]
    try:
        ctx.ff(args)
        ctx.ff(['-i', str(temporary), '-f', 'null', '-'])
        ctx.check()
        if destination.exists():
            raise RuntimeError('Выходной файл уже существует; он оставлен без изменений.')
        temporary.replace(destination)
    finally:
        temporary.unlink(missing_ok=True)
        listing.unlink(missing_ok=True)
    return destination


async def synthesis_job(job, ctx):
    raw_output = str(job.get('output_dir') or '').strip()
    if not raw_output:
        raise ValueError('Не указана папка для сохранения аудио.')
    output_dir = Path(raw_output).expanduser()
    if not output_dir.is_absolute():
        output_dir = ctx.root / output_dir
    tasks = job['tasks']
    weights = [max(1, len(t['text'])) for t in tasks]
    total, completed, results = sum(weights), 0, []
    for index, task in enumerate(tasks, 1):
        ctx.check()
        preset = normalize(task['preset'])
        text = task['text']
        if not edge.normalized(text):
            raise ValueError(f'Пустой текст в задании {index}.')
        def progress(fraction, message):
            percent = int(90 * (completed + weights[index - 1] * fraction) / total)
            ctx.events.put(('progress', percent, f'{index}/{len(tasks)} · {message}'))
        progress(0, preset['name'])
        cleanup = None
        if preset['provider'] == 'edge_tts':
            paths = await edge_audio(text, preset['parameters'], ctx, progress)
        elif preset['provider'] == 'piper':
            paths = await asyncio.to_thread(piper_audio, text, preset['parameters'], ctx, progress)
        else:
            paths, cleanup = await asyncio.to_thread(custom_audio, text, preset, ctx, progress)
        try:
            ctx.check()
            name = task.get('name', preset['name'])
            dest = unique_path(output_dir, name, '.' + preset['export']['format'])
            ctx.events.put(('status', 'Сборка и проверка аудио…'))
            await asyncio.to_thread(assemble, paths, preset, dest, ctx)
            write_json(dest.with_suffix('.settings.json'), {'schema_version': 1, 'preset': preset,
                       'text_sha256': hashlib.sha256(text.encode()).hexdigest(), 'characters': len(text),
                       'boundary_coverage': 'checked' if preset['provider'] == 'edge_tts' else 'not_available'})
        finally:
            if cleanup is not None:
                await asyncio.to_thread(shutil.rmtree, cleanup, ignore_errors=True)
        completed += weights[index - 1]
        results.append(str(dest))
        ctx.events.put(('result', str(dest)))
    if job.get('combine') and len(results) > 1:
        preset = normalize(job['tasks'][0]['preset'])
        # Retain inter-scene pauses; each scene has already been processed.
        preset['postprocess'] = {'normalize_loudness': False, 'shorten_long_pauses': False}
        dest = unique_path(output_dir, job.get('name', 'Составная запись'), '.' + preset['export']['format'])
        await asyncio.to_thread(assemble, [Path(p) for p in results], preset, dest, ctx)
        write_json(dest.with_suffix('.settings.json'), {'schema_version': 1, 'mode': 'scenes', 'parts': results})
        results.append(str(dest))
        ctx.events.put(('result', str(dest)))
    ctx.events.put(('progress', 100, 'Готово · аудио проверено'))
    return results


def download_model(ctx):
    folder = ctx.root / 'models'
    folder.mkdir(parents=True, exist_ok=True)
    stem = 'ru_RU-ruslan-medium.onnx'
    base = 'https://huggingface.co/rhasspy/piper-voices/resolve/main/ru/ru_RU/ruslan/medium/'
    for name in (stem + '.json', stem):
        ctx.check()
        path = folder / name
        # Validate an already downloaded file; a partial/corrupt file is re-fetched.
        if path.is_file():
            valid = False
            try:
                if name.endswith('.json'):
                    valid = isinstance(json.loads(path.read_text(encoding='utf-8')), dict)
                else:
                    valid = path.stat().st_size > 1_000_000
            except (OSError, ValueError):
                valid = False
            if valid:
                continue
            path.unlink(missing_ok=True)
        temporary = path.with_name(name + '.part')
        last_error = None
        for attempt in range(3):
            ctx.check()
            temporary.unlink(missing_ok=True)
            try:
                request = urllib.request.Request(base + name, headers={'User-Agent': 'VoiceStudio/1.0'})
                with urllib.request.urlopen(request, timeout=30) as response, temporary.open('wb') as f:
                    total = int(response.headers.get('Content-Length', '0') or 0)
                    size = 0
                    while chunk := response.read(256 * 1024):
                        ctx.check()
                        f.write(chunk)
                        size += len(chunk)
                        if total and size > total:
                            raise RuntimeError('Сервер вернул больше данных, чем ожидалось.')
                        percent = int(size / total * 100) if total else 0
                        tail = f' из {total / 1048576:.1f} МБ' if total else ''
                        ctx.events.put(('progress', percent,
                                        f'Загрузка Руслана · {size / 1048576:.1f} МБ{tail}'))
                if total and size != total:
                    raise RuntimeError('Файл загружен не полностью.')
                if name.endswith('.json'):
                    if not isinstance(json.loads(temporary.read_text(encoding='utf-8')), dict):
                        raise RuntimeError('Некорректный JSON модели.')
                elif size <= 1_000_000:
                    raise RuntimeError('Файл модели слишком мал и выглядит повреждённым.')
                temporary.replace(path)
                last_error = None
                break
            except Cancelled:
                raise
            except Exception as exc:
                last_error = exc
                temporary.unlink(missing_ok=True)
                ctx.events.put(('log', f'Повтор загрузки {name} {attempt + 1}/3: {exc}'))
                if attempt < 2:
                    time.sleep(2 + attempt * 2)
        if last_error is not None:
            raise RuntimeError(f'Не удалось загрузить {name}: {last_error}') from last_error
    return str(folder / stem)


def worker_entry(job, root, events, cancel):
    try:
        ctx = Context(root, events, cancel)
        if job['kind'] == 'download':
            events.put(('model', download_model(ctx)))
        elif job['kind'] == 'voices':
            import edge_tts
            events.put(('voices', asyncio.run(edge_tts.list_voices())))
        else:
            async def runner():
                task = asyncio.create_task(synthesis_job(job, ctx))

                async def watcher():
                    while not task.done():
                        if cancel.is_set():
                            task.cancel()
                            return
                        await asyncio.sleep(.15)

                watch = asyncio.create_task(watcher())
                try:
                    return await task
                finally:
                    watch.cancel()
                    await asyncio.gather(watch, return_exceptions=True)

            with contextlib.redirect_stdout(QueueWriter(events)):
                asyncio.run(runner())
        events.put(('done',))
    except (Cancelled, asyncio.CancelledError):
        events.put(('cancelled',))
    except BaseException as exc:
        events.put(('log', traceback.format_exc()))
        events.put(('error', str(exc) or type(exc).__name__))
