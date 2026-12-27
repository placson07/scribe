"""Interruptible local calibration process. Checkpoints contain metrics only."""
import base64, hashlib, io, json, math, os, statistics, sys, threading, time, wave, zipfile
import psutil
from pathlib import Path
from engine14 import Child, EngineError, DIGEST, hardware, select
from calibration14 import tokens, distance

GROUPS=('en','tl','mix','en','tl','mix','en','tl','mix','free')
WORDS={'en':42,'tl':31,'mix':40}

def atomic(path,data):
    temp=path.with_suffix('.tmp')
    temp.write_text(json.dumps(data,ensure_ascii=True),'utf8')
    for attempt in range(10):
        try:temp.replace(path);return
        except PermissionError:
            if attempt==9:raise
            time.sleep(.03)

def run(profile):
    profile=Path(profile)
    checkpoint=profile/'calibration18-checkpoint.json'
    source=Path.home()/'Documents'/'Nova voice set.zip'
    if not source.is_file():raise EngineError('missing_samples')
    stat=source.stat()
    identity=[stat.st_size,stat.st_mtime_ns,DIGEST]
    hw=hardware()
    try:state=json.loads(checkpoint.read_text('utf8'))
    except (OSError,ValueError):state={}
    fingerprint=[hw['machine_key'],hw['cpu'],hw['ram_mib'],hw['plugged']]
    if state.get('source')!=identity or state.get('fingerprint')!=fingerprint:
        state=dict(source=identity,fingerprint=fingerprint,hardware=hw,modes={},completed=False)
        atomic(checkpoint,state)
    with zipfile.ZipFile(source) as z:
        refs=[tokens(x[1]) for x in json.loads(z.read('references.json'))[:10]]
        if {g:sum(len(refs[i]) for i,x in enumerate(GROUPS) if g==x) for g in WORDS}!=WORDS:raise EngineError('reference_mismatch')
        for mode in ('gpu','cpu'):
            row=state['modes'].setdefault(mode,{'runs':[]})
            if row.get('done'):continue
            child=Child()
            try:
                try:devs=child.call({'op':'probe'},30)['devices']
                except EngineError:
                    if mode=='gpu':raise
                    child.close();child=Child();devs=[]
                route=select(mode,hardware(),devs)
                config=[route['backend'],route['id'],route['threads']]
                if row.get('config')!=config:
                    row.clear();row.update(config=config,runs=[])
                active=child.call(dict(op='load',model='turbo',backend=mode,id=route['id'],threads=route['threads']),90)
                row['engine']=active;row['load_ms']=active['load_ms']
                def decode(i):
                    with wave.open(io.BytesIO(z.read(str(i)+'.wav'))) as w:
                        assert (w.getnchannels(),w.getframerate(),w.getsampwidth())==(1,16000,2)
                        data=w.readframes(w.getnframes())
                    t=time.perf_counter()
                    reply=child.call(dict(op='decode',pcm=base64.b64encode(data).decode('ascii')),120)
                    return reply,round((time.perf_counter()-t)*1000)
                _,first=decode(0)
                row.setdefault('first_ms',first)
                atomic(checkpoint,state)
                for n in range(len(row['runs']),20):
                    i=n%10
                    result,ms=decode(i)
                    edits=distance(refs[i],tokens(result['text'])) if GROUPS[i] in WORDS else None
                    row['runs'].append(dict(ms=ms,edits=edits))
                    atomic(checkpoint,state)
                row['done']=True
            except EngineError as exc:
                if exc.code=='low_memory' or (exc.code=='gpu_unavailable' and any(d['type']=='gpu' for d in devs)):
                    raise EngineError('low_memory')
                if exc.code in ('gpu_unavailable','unavailable'):
                    row['error']=exc.code;row['done']=True
                else:raise
            finally:child.close();atomic(checkpoint,state)
    results=[]
    for mode,row in state['modes'].items():
        if row.get('error'):results.append(dict(mode=mode,error=row['error']));continue
        runs=row['runs'];timing=sorted(x['ms'] for x in runs)
        edits={g:[sum(runs[p*10+i]['edits'] for i,name in enumerate(GROUPS) if name==g) for p in range(2)] for g in WORDS}
        results.append(dict(mode=mode,engine=row['engine'],load_ms=row['load_ms'],first_ms=row['first_ms'],
                            passes=2,clips=10,scored=9,words=WORDS,edits=edits,
                            median_ms=statistics.median(timing),p95_ms=timing[math.ceil(.95*len(timing))-1]))
    if not any('median_ms' in r for r in results):raise EngineError('unavailable')
    atomic(profile/'calibration14.json',dict(digest=DIGEST,runtime='transcribe.cpp 0.6.0',hardware=state['hardware'],
                                            results=results,utc=time.time(),checkpointed=True))
    state['completed']=True;atomic(checkpoint,state)

def watch_parent():
    parent=psutil.Process(os.getppid())
    def run_watch():
        while True:
            time.sleep(.5)
            if not parent.is_running():
                for child in psutil.Process().children(recursive=True):
                    try:child.kill()
                    except psutil.Error:pass
                os._exit(1)
    threading.Thread(target=run_watch,daemon=True).start()

if __name__=='__main__':
    watch_parent()
    try:run(sys.argv[1])
    except Exception as exc:
        atomic(Path(sys.argv[1])/'calibration18-error.json',{'code':getattr(exc,'code','calibration_failed'),'type':type(exc).__name__})
        sys.exit(3 if getattr(exc,'code','')=='low_memory' else 1)

