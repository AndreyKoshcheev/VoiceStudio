"""Integration checks usable inside the packaged executable."""
from pathlib import Path
from copy import deepcopy
import hashlib
import json
import multiprocessing as mp
import queue
import sys
import time

from core import worker_entry
from presets import DEFAULT, normalize, write_json, integer_string, engine_manifest


def run(root, packaged=False):
    root = Path(root)
    report = {'frozen':bool(getattr(sys,'frozen',False)), 'checks':[], 'files':[]}
    def check(name, condition):
        if not condition:
            raise AssertionError(name)
        report['checks'].append(name)
    try:
        if packaged:
            from PySide6 import QtCore, QtWidgets, QtMultimedia
            check('bundled_qt_imports', bool(QtCore.qVersion()))
        legacy = {'provider':'Microsoft Edge TTS','voice':'ru-RU-DmitryNeural','volume':'+0%','pitch':'+0Hz',
                  'variants':[{'file':'normal.mp3','rate':'+0%'},{'file':'calm.mp3','rate':'-23%'}]}
        normalized = normalize(legacy)
        check('legacy_import', [v['parameters']['rate'] for v in normalized['variants']]==['+0%','-23%'])
        check('preset_round_trip', normalize(json.loads(json.dumps(normalized)))==normalized)
        check('default_dmitry', DEFAULT['parameters']['voice']=='ru-RU-DmitryNeural')
        check('normalization_is_optional', DEFAULT['postprocess']['normalize_loudness'] is False)
        try:
            normalize({'parameters':{'rate':'-101%'}})
        except ValueError:
            check('invalid_rate_rejected',True)
        else:
            check('invalid_rate_rejected',False)
        try:
            normalize({'provider':'piper','parameters':{'noise_scale':3}})
        except ValueError:
            check('invalid_piper_parameter_rejected',True)
        else:
            check('invalid_piper_parameter_rejected',False)
        from core import safe_name
        check('reserved_filename_handled',safe_name('CON')=='Аудиозапись')
        check('path_escape_removed','/' not in safe_name('../../escape'))
        import edge_backend
        text='Откройте конфигуратор. Сохраните изменения. '*300
        parts=edge_backend.split_chunks(text)
        check('long_text_preserved',edge_backend.normalized(' '.join(parts))==edge_backend.normalized(text))
        check('fragment_byte_limit',all(len(p.encode())<=1400 for p in parts))
        check('local_model_available',(root/'models/ru_RU-ruslan-medium.onnx').is_file())
        phrase=('Проверка готового приложения.' if packaged else 'Проверка голосовой студии.')+' Откройте конфигуратор и сохраните изменения.'
        piper=normalize({'name':'Руслан','provider':'piper','parameters':{'model_path':'models/ru_RU-ruslan-medium.onnx'}})
        edge=deepcopy(DEFAULT)
        job={'kind':'synthesis','combine':True,'name':'Проверка сочетания голосов',
             'output_dir':str(root/'tests'/('packaged-audio' if packaged else 'source-audio')),
             'tasks':[{'text':phrase,'preset':edge,'name':'Дмитрий'},
                      {'text':'Это локальный голос Руслана. Интернет для него не требуется.','preset':piper,'name':'Руслан'}]}
        context=mp.get_context('spawn')
        events,cancel=context.Queue(),context.Event()
        process=context.Process(target=worker_entry,args=(job,str(root),events,cancel))
        process.start()
        deadline=time.monotonic()+300
        terminal=None
        while time.monotonic()<deadline:
            try:
                event=events.get(timeout=.3)
            except queue.Empty:
                if not process.is_alive():
                    break
                continue
            if event[0]=='result':
                report['files'].append(event[1])
            elif event[0]=='error':
                raise RuntimeError(event[1])
            elif event[0]=='log':
                report.setdefault('log',[]).append(event[1])
            elif event[0]=='done':
                terminal='done'
                break
        if terminal!='done':
            cancel.set()
            process.join(5)
            if process.is_alive():
                process.terminate()
            raise RuntimeError('Проверка генерации не завершилась.')
        process.join(10)
        check('background_worker_completed',process.exitcode==0)
        check('both_engines_and_combined_audio',len(report['files'])==3)
        check('all_audio_nonempty',all(Path(p).stat().st_size>1000 for p in report['files']))
        check('generation_metadata_saved',all(Path(p).with_suffix('.settings.json').is_file() for p in report['files']))
        report['status']='PASS'
    except BaseException as exc:
        report['status']='FAIL'
        report['error']=str(exc)
    write_json(root/'tests'/('packaged-report.json' if packaged else 'source-report.json'),report)
    return 0 if report['status']=='PASS' else 1


if __name__=='__main__':
    mp.freeze_support()
    raise SystemExit(run(Path(__file__).resolve().parent.parent))
