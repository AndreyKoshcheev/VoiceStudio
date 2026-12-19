from pathlib import Path
import multiprocessing as mp
import queue
import sys
import threading
import time
import wave

sys.path.insert(0,str(Path(__file__).resolve().parent.parent/'src'))
from core import worker_entry
from presets import normalize,write_json


def run():
    root=Path(__file__).resolve().parent.parent
    report={'checks':[]}
    stub=root/'tests/adapter_stub.py'
    stub.write_text("import sys,wave\nwith wave.open(sys.argv[2],'wb') as w:\n w.setnchannels(1);w.setsampwidth(2);w.setframerate(24000);w.writeframes(b'\\0\\0'*24000)\n",encoding='utf-8')
    manifest=root/'engines/custom.verification.json'
    write_json(manifest,{'schema_version':1,'id':'custom.verification','name':'Adapter test',
        'executable':sys.executable,'arguments':[str(stub),'{input}','{output}']})
    try:
        events=queue.Queue();cancel=threading.Event()
        preset=normalize({'name':'Адаптер','provider':'custom.verification',
            'export':{'format':'wav'},'postprocess':{'normalize_loudness':False,'shorten_long_pauses':False}})
        worker_entry({'kind':'synthesis','output_dir':str(root/'tests/adapter-audio'),
            'tasks':[{'text':'Проверка адаптера.','preset':preset,'name':'Adapter'}]},root,events,cancel)
        received=[]
        while not events.empty():received.append(events.get())
        assert any(e[0]=='done' for e in received),received
        path=Path(next(e[1] for e in received if e[0]=='result'))
        with wave.open(str(path)) as wav:assert wav.getframerate()==24000 and wav.getnchannels()==1
        report['checks']+=['custom_executable_adapter','wav_export']
    finally:
        manifest.unlink(missing_ok=True)
    context=mp.get_context('spawn');events,cancel=context.Queue(),context.Event()
    piper=normalize({'provider':'piper','parameters':{'model_path':'models/ru_RU-ruslan-medium.onnx'}})
    process=context.Process(target=worker_entry,args=({'kind':'synthesis','output_dir':str(root/'tests/cancelled-audio'),
        'tasks':[{'text':'Проверка отмены длинной записи. '*5000,'preset':piper}]},str(root),events,cancel))
    process.start();time.sleep(.5);cancel.set();deadline=time.monotonic()+20;cancelled=False
    while time.monotonic()<deadline:
        try:event=events.get(timeout=.25)
        except queue.Empty:
            if not process.is_alive():break
            continue
        if event[0]=='cancelled':cancelled=True;break
    process.join(5)
    if process.is_alive():process.terminate();process.join()
    assert cancelled,'Cancellation did not finish'
    assert not list((root/'tests/cancelled-audio').glob('*.mp3'))
    report['checks'].append('cancel_stops_worker_without_partial_output')
    report['status']='PASS'
    write_json(root/'tests/extra-report.json',report)
    print(report)


if __name__=='__main__':
    mp.freeze_support()
    run()
