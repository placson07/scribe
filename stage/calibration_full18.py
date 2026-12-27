import tempfile,time,json,sys
from pathlib import Path
from scheduler18 import Scheduler
from engine18 import Engine,hardware
with tempfile.TemporaryDirectory(prefix='nova18-full-') as directory:
    root=Path(directory);engine=Engine(root);clock=[1000.]
    s=Scheduler(root,engine,lambda:clock[0])
    start=time.monotonic();last=-1
    try:
        s.queue('calibration');clock[0]+=8
        while True:
            s.tick();status=s.status();job=status['job']
            n=status['completed_clips'] or 0
            if n!=last:
                print('Calibration measured',n,'clips',flush=True);last=n
            if job['state'] in ('done','failed','cancelled'):break
            if time.monotonic()-start>480:raise TimeoutError('calibration deadline')
            time.sleep(.5);clock[0]+=.6
        if job['state']!='done' and (root/'calibration18-error.json').exists():print((root/'calibration18-error.json').read_text())
        assert job['state']=='done',job['reason']
        result=json.loads((root/'calibration14.json').read_text('utf8'))
        assert result['checkpointed'] and result['results']
        measured=[r for r in result['results'] if 'median_ms' in r]
        assert len(measured)>=1
        summary={'measured_clips':last,'elapsed_s':round(time.monotonic()-start,1),
                 'modes':[dict(mode=r['mode'],median_ms=r.get('median_ms'),p95_ms=r.get('p95_ms'),error=r.get('error')) for r in result['results']]}
        print(json.dumps(summary))
        Path(__file__).with_name('calibration-full18-results.json').write_text(json.dumps(summary))
    finally:s.close();engine.close()

