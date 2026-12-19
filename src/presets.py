"""Versioned, portable presets and engine adapters."""
from copy import deepcopy
from pathlib import Path
import json
import re

DEFAULT = {
    'schema_version': 1, 'name': 'Дмитрий · спокойный', 'provider': 'edge_tts',
    'preview_text': 'Я хочу еще этих мягких французских булок.',
    'parameters': {'voice': 'ru-RU-DmitryNeural', 'rate': '-23%', 'volume': '+0%', 'pitch': '+0Hz'},
    'postprocess': {'normalize_loudness': False, 'shorten_long_pauses': True},
    'export': {'format': 'mp3', 'bitrate_kbps': 96}, 'variants': [],
}


def read_json(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def write_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + '.tmp')
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
    temporary.replace(path)


def integer_string(value, unit, low, high, label):
    if not isinstance(value, str) or not re.fullmatch(r'[+-]\d+' + re.escape(unit), value):
        raise ValueError(f'{label}: требуется значение со знаком, например +0{unit}.')
    number = int(value[:-len(unit)])
    if not low <= number <= high:
        raise ValueError(f'{label}: допустимо от {low} до {high}{unit}.')
    return value


def normalize(raw, *, nested=False):
    if not isinstance(raw, dict):
        raise ValueError('Пресет должен быть JSON-объектом.')
    if raw.get('schema_version', 1) != 1:
        raise ValueError('Эта версия формата пресета пока не поддерживается.')
    preset = deepcopy(DEFAULT)
    provider = raw.get('provider', 'edge_tts')
    provider = {'Microsoft Edge TTS': 'edge_tts', 'Piper': 'piper'}.get(provider, provider)
    if not isinstance(provider, str) or not re.fullmatch(r'[a-zA-Z0-9_.-]+', provider):
        raise ValueError('Некорректное имя движка.')
    preset.update({key: deepcopy(value) for key, value in raw.items()
                   if key not in ('variants', 'parameters', 'provider')})
    preset['schema_version'] = 1
    preset['provider'] = provider
    params = raw.get('parameters')
    if params is None:
        params = {key: raw[key] for key in ('voice', 'rate', 'volume', 'pitch', 'model_path',
                  'length_scale', 'noise_scale', 'noise_w_scale') if key in raw}
        if not params.get('rate') and raw.get('variants'):
            params['rate'] = raw['variants'][0].get('rate', '-23%')
        preset['preview_text'] = raw.get('text', preset['preview_text'])
    if not isinstance(params, dict):
        raise ValueError('parameters должен быть JSON-объектом.')
    if provider == 'piper':
        defaults = {'model_path': '', 'length_scale': 1.3, 'noise_scale': .85,
                    'noise_w_scale': .85, 'volume': '+0%'}
    elif provider == 'edge_tts':
        defaults = deepcopy(DEFAULT['parameters'])
    else:
        # External JSON-adapted engines receive strings through placeholders
        # {voice}, {rate}, {volume}, {pitch}; their formats are engine-specific.
        defaults = {'voice': '', 'rate': '+0%', 'volume': '+0%', 'pitch': '+0Hz'}
    defaults.update(params)
    preset['parameters'] = defaults
    integer_string(defaults.get('volume', '+0%'), '%', -90, 100, 'Громкость')
    if provider == 'edge_tts':
        integer_string(defaults.get('rate', '-23%'), '%', -80, 200, 'Скорость')
        integer_string(defaults.get('pitch', '+0Hz'), 'Hz', -100, 100, 'Высота')
        if not isinstance(defaults.get('voice'), str) or not defaults['voice'].strip():
            raise ValueError('Укажите голос.')
    elif provider == 'piper':
        for key, low, high in [('length_scale', .25, 4), ('noise_scale', 0, 2), ('noise_w_scale', 0, 2)]:
            value = defaults.get(key)
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
                raise ValueError(f'{key}: допустимо от {low} до {high}.')
        if not isinstance(defaults.get('model_path', ''), str):
            raise ValueError('Путь модели должен быть строкой.')
    else:
        for key in ('voice', 'rate', 'pitch'):
            if not isinstance(defaults.get(key), str):
                raise ValueError(f'Параметр {key} должен быть строкой.')
    post = {**DEFAULT['postprocess'], **raw.get('postprocess', {})}
    if any(not isinstance(v, bool) for v in post.values()):
        raise ValueError('Параметры обработки должны быть true или false.')
    preset['postprocess'] = post
    export = {**DEFAULT['export'], **raw.get('export', {})}
    if export['format'] not in ('mp3', 'wav') or export['bitrate_kbps'] not in (64, 96, 128, 192):
        raise ValueError('Поддерживаются MP3/WAV и битрейты 64, 96, 128, 192 кбит/с.')
    preset['export'] = export
    if not isinstance(preset.get('name'), str) or not preset['name'].strip():
        raise ValueError('Укажите название пресета.')
    variants = raw.get('variants', [])
    if not isinstance(variants, list) or len(variants) > 50:
        raise ValueError('variants должен быть массивом не более 50 вариантов.')
    preset['variants'] = []
    if not nested:
        for index, variant in enumerate(variants, 1):
            if not isinstance(variant, dict):
                raise ValueError('Каждый вариант должен быть JSON-объектом.')
            child = deepcopy(preset)
            child['variants'] = []
            child_provider = variant.get('provider', provider)
            child['provider'] = child_provider
            overrides = variant.get('parameters', {k: variant[k] for k in ('voice', 'rate', 'volume', 'pitch') if k in variant})
            child['parameters'] = {**(defaults if child_provider == provider else {}), **overrides}
            child['name'] = variant.get('name', Path(variant.get('file', f'Вариант {index}')).stem)
            child['file'] = variant.get('file', '')
            child['postprocess'] = variant.get('postprocess', post)
            child['export'] = variant.get('export', export)
            preset['variants'].append(normalize(child, nested=True))
    return preset


def engine_manifest(raw):
    if not isinstance(raw, dict) or raw.get('schema_version') != 1:
        raise ValueError('Модуль движка: требуется schema_version=1.')
    if not re.fullmatch(r'custom\.[a-z0-9_-]+', raw.get('id', '')):
        raise ValueError('ID модуля должен иметь вид custom.my_engine.')
    path = Path(raw.get('executable', ''))
    if not path.is_file() or path.suffix.lower() != '.exe':
        raise ValueError('Укажите существующий исполняемый файл .exe.')
    args = raw.get('arguments')
    if not isinstance(args, list) or not args or not all(isinstance(v, str) for v in args):
        raise ValueError('arguments должен быть непустым массивом строк.')
    fields = set(re.findall(r'\{([^{}]+)\}', ' '.join(args)))
    if not {'input', 'output'} <= fields or fields - {'input', 'output', 'model', 'voice', 'rate', 'volume', 'pitch'}:
        raise ValueError('Нужны {input} и {output}. Также разрешены {model}, {voice}, {rate}, {volume}, {pitch}.')
    if not isinstance(raw.get('name'), str) or not raw['name'].strip():
        raise ValueError('Укажите название движка.')
    return deepcopy(raw)
