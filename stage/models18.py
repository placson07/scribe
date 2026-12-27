"""Static local model catalog. Verification and review decisions cannot activate weights."""
import hashlib,json,sys,time
from pathlib import Path
from calibration18 import atomic,watch_parent
ROOT=Path(r'C:\Users\Administrator\Documents\Codex\2026-12-19\wja')
SPECS={
 'turbo':dict(name='Whisper Turbo Q8_0',path=ROOT/'outputs/Nova/models/whisper-large-v3-turbo-Q8_0.gguf',
             digest='257aa7ec9121c22c167d5e2c49e3e76b4ba0e6e27ebc13074eba0a80f8190220',
             source='handy-computer/whisper-large-v3-turbo-gguf; audited local catalog',license='MIT (Whisper; catalog review required for redistribution)',approved='Active approved weights'),
 'small':dict(name='Whisper Small F16',path=ROOT/'work/whisper-small-gguf/whisper-small-F16.gguf',
             digest='bef65e1ac9d012269453243243aac0d0f67792693ba6c99b584a124e0ee326fc',
             source='handy-computer/whisper-small-gguf; audited local catalog',license='Apache-2.0 (audited catalog; review before redistribution)',approved='Comparison only'),
 'buzz':dict(name='BuzzASR Filipino Q8_0',path=ROOT/'outputs/Nova/models/buzz-filipino-Q8_0.gguf',
             digest='e2d516618fa28e892dc3001658b5c933321786b65575e6238bd45ed596a1c8c9',
             source='Local GGUF conversion from saved Filipino model; see prior convert4.py',license='Review publisher and conversion licenses before activation/distribution',approved='Comparison only')
}
def read(path):
    try:
        data=json.loads(path.read_text('utf8'))
        return data if isinstance(data,dict) else {}
    except (OSError,ValueError):return {}
def identity(spec):
    try:
        st=spec['path'].stat()
        return [st.st_size,st.st_mtime_ns]
    except OSError:return None
def verify(profile,model):
    spec=SPECS[model];before=identity(spec)
    if before is None:raise FileNotFoundError()
    with spec['path'].open('rb') as f:actual=hashlib.file_digest(f,'sha256').hexdigest()
    after=identity(spec)
    if before!=after:raise RuntimeError('file_changed')
    p=Path(profile)/'model-verification18.json'
    values=read(p)
    values[model]=dict(identity=after,digest=actual,match=actual==spec['digest'],checked=time.time())
    atomic(p,values)
    return actual==spec['digest']
def review(profile,model,digest,approve):
    if model not in ('small','buzz') or type(approve)!=bool or digest!=SPECS[model]['digest']:raise ValueError()
    verification=read(Path(profile)/'model-verification18.json').get(model,{})
    if not isinstance(verification,dict):verification={}
    if approve and not (verification.get('match') and verification.get('digest')==digest and verification.get('identity')==identity(SPECS[model])):
        raise ValueError('Verify candidate first')
    path=Path(profile)/'model-review18.json';rows=read(path)
    if approve:rows[model]=dict(digest=digest,decision='approved for future activation review',utc=time.time())
    else:rows.pop(model,None)
    atomic(path,rows)
def catalog(profile):
    verified=read(Path(profile)/'model-verification18.json')
    decisions=read(Path(profile)/'model-review18.json')
    try:measurements=json.loads(Path(__file__).with_name('benchmark14-results.json').read_text('utf8'))
    except (OSError,ValueError):measurements=[]
    output=[]
    for model,spec in SPECS.items():
        stamp=identity(spec);entry=verified.get(model,{})
        if not isinstance(entry,dict):entry={}
        status='unverified'
        if stamp is None:status='missing'
        elif entry.get('identity')==stamp:
            status='verified' if entry.get('digest')==spec['digest'] and entry.get('match') else 'mismatch'
        metrics=[dict(backend=r['backend'],median_ms=r['median_ms'],p95_ms=r['p95_ms'],
                      wer=round(100*sum(sum(v) for v in r['edits'].values())/(113*r['passes']),2))
                 for r in measurements if r.get('model')==model and 'edits' in r]
        approved=decisions.get(model,{})
        if not isinstance(approved,dict):approved={}
        decision=status=='verified' and approved.get('digest')==spec['digest'] and approved.get('decision')=='approved for future activation review'
        output.append(dict(id=model,name=spec['name'],digest=spec['digest'],source=spec['source'],license=spec['license'],
                           status=status,size=stamp[0] if stamp else None,approved=spec['approved'],review_approved=decision,
                           metrics=metrics,active=model=='turbo',runtime='transcribe.cpp 0.6.0'))
    return output
if __name__=='__main__':
    watch_parent()
    try:sys.exit(0 if verify(Path(sys.argv[1]),sys.argv[2]) else 2)
    except Exception:sys.exit(1)


