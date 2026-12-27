"""Exercise the real maintenance subprocess with a saved local voice clip."""
import tempfile,time,zipfile,wave,io,json
from pathlib import Path
from engine14 import Engine,hardware
from scheduler18 import Scheduler
from models18 import catalog

with tempfile.TemporaryDirectory(prefix='nova18-maint-') as directory:
    profile=Path(directory);e=Engine(profile)
    clock=[1000.]
    s=Scheduler(profile,e,lambda:clock[0])
    def tick_wait(predicate,timeout):
        start=time.monotonic()
        while not predicate():
            assert time.monotonic()-start<timeout,'maintenance timeout'
            time.sleep(.2);clock[0]+=.6;s.tick()
    try:
        assert hardware()['plugged'] is not False
        s.queue('verify','turbo');clock[0]+=8;s.tick()
        tick_wait(lambda:s.status()['job']['state'] in ('done','failed'),45)
        assert s.job['state']=='done' and catalog(profile)[0]['status']=='verified'
        s.queue('calibration');clock[0]+=8;s.tick()
        tick_wait(lambda:(s.progress() or 0)>=2,90)
        s.foreground();progress=s.progress()
        assert s.job['state']=='paused' and not s.proc
        with zipfile.ZipFile(Path.home()/'Documents'/'Nova voice set.zip') as z:
            with wave.open(io.BytesIO(z.read('2.wav'))) as w:raw=w.readframes(w.getnframes())
        assert e.decode(raw)['engine']['model']=='turbo'
        assert s.progress()==progress
        clock[0]+=8;s.tick()
        tick_wait(lambda:(s.progress() or 0)>progress,90)
        resumed=s.progress()
        s.cancel()
        assert s.job['state']=='cancelled' and s.progress()>=resumed
        print('PASS real local verify, real background checkpoint, preempt for foreground Turbo, resume and cancel',progress,resumed)
        (Path(__file__).with_name('maintenance18-results.json')).write_text(json.dumps({'verified':True,'checkpoint_before_foreground':progress,'checkpoint_after_resume':resumed,'cancelled':True}))
    finally:s.close();e.close()

