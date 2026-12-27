"""Benchmark approved existing candidates, keeping production activation pinned to Turbo."""
from pathlib import Path
import json,time
from engine14 import Child,EngineError,hardware,GIB
root=Path(__file__).parent
out=[]
def report():
    (root/'benchmark14-results.json').write_text(json.dumps(out,indent=2),encoding='utf8')
p=Child()
try:
    devices=p.call({'op':'probe'})['devices']
finally:p.close()
gpu=max((d for d in devices if d['type']=='gpu' and d['kind']=='vulkan' and d['free']>=2*GIB),key=lambda d:d['free'],default=None)
for model,backend in [('turbo','gpu'),('turbo','cpu'),('small','cpu'),('buzz','gpu')]:
    h=hardware()
    if backend=='gpu' and not gpu:
        out.append(dict(model=model,backend=backend,error='no GPU'));report();continue
    if h['available_mib']<1400:
        out.append(dict(model=model,backend=backend,error='insufficient free system memory',hardware=h));report();continue
    p=Child()
    try:
        threads=4 if h['plugged'] is False else 6
        if model=='small':threads=min(threads,4)
        a=p.call(dict(op='load',model=model,backend=backend,id=gpu['id'] if backend=='gpu' else None,threads=threads),90)
        r=p.call(dict(op='benchmark',passes=2,language='tl' if model=='buzz' else None),360)
        row=dict(model=model,backend=backend,hardware=h,load_ms=a['load_ms'],**r)
        out.append(row)
        print(model,backend,'median',r['median_ms'],'p95',r['p95_ms'],'edits',r['edits'],flush=True)
    except EngineError as exc:
        out.append(dict(model=model,backend=backend,error=exc.code,hardware=h))
        print(model,backend,exc.code,flush=True)
    finally:
        p.close();report();time.sleep(2)

