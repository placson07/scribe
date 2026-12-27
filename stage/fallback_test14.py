"""Real child termination during an isolated saved-audio operation."""
import tempfile,os,sys,io,wave,zipfile,contextlib,time,json
from pathlib import Path
import psutil
with tempfile.TemporaryDirectory(prefix='nova14-fallback-') as td:
    os.environ['LOCALAPPDATA']=td
    import speech14 as speech
    from engine14 import EngineError
    try:
        with zipfile.ZipFile(Path.home()/'Documents'/'Nova voice set.zip') as z:
            with wave.open(io.BytesIO(z.read('2.wav'))) as w:raw=w.readframes(w.getnframes())
        a=speech.engine.prepare()
        assert a['model']=='turbo'
        # The record and raw take exist before the inference child is terminated.
        uid=speech.store.new()
        speech.store.path(uid).write_bytes(raw)
        speech.store.queue(uid)
        before=speech.engine.status()['hardware']['available_mib']
        initial=a['backend']
        speech.engine.child.p.kill();speech.engine.child.p.wait()
        t=time.perf_counter()
        try:
            r=speech.store.process(uid,speech.decode)
            result=dict(initial=initial,effective=r['engine']['backend'],held=speech.store.status(uid)['state']=='held',
                        elapsed_ms=round((time.perf_counter()-t)*1000),ram_before_mib=before)
            if initial=='gpu':assert r['engine']['backend']=='cpu'
            assert not speech.store.path(uid).exists()
            speech.store.ack(uid)
        except EngineError as e:
            result=dict(initial=initial,error=e.code,pending=speech.store.status(uid)['state'],
                        audio_intact=speech.store.path(uid).read_bytes()==raw,ram_before_mib=before)
            assert result['audio_intact'] and result['pending']=='failed'
            speech.engine.recheck()
            r=speech.store.process(uid,speech.decode)
            assert r['engine']['model']=='turbo'
            speech.store.ack(uid)
            result['retry']='passed'
        assert not speech.store.listing()['rows']
        print(json.dumps(result))
        (Path(__file__).with_name('fallback14-results.json')).write_text(json.dumps(result))
    finally:
        speech.engine.close();speech.store.db.close()

