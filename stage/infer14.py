"""Disposable, local native inference process. No input capture or external I/O."""
import os, sys, time, json, base64, array, hashlib, threading
from pathlib import Path
from contextlib import ExitStack
import psutil

root=Path(r'C:\Users\Administrator\Documents\Codex\2026-12-19\wja')
base=root/'outputs'/'Nova'
model_specs={
    'turbo':(base/'models'/'whisper-large-v3-turbo-Q8_0.gguf','257aa7ec9121c22c167d5e2c49e3e76b4ba0e6e27ebc13074eba0a80f8190220'),
    'buzz':(base/'models'/'buzz-filipino-Q8_0.gguf','e2d516618fa28e892dc3001658b5c933321786b65575e6238bd45ed596a1c8c9'),
    'small':(root/'work'/'whisper-small-gguf'/'whisper-small-F16.gguf','bef65e1ac9d012269453243243aac0d0f67792693ba6c99b584a124e0ee326fc'),
}
os.environ['TRANSCRIBE_LIBRARY']=str(base/'native'/'transcribe.dll')
dll=os.add_dll_directory(str(base/'native'))
import transcribe_cpp as tc
stack=ExitStack()
session=None
active=None

def device_row(d):
    return dict(id=str(d.device_id),type=d.device_type,kind=d.kind,name=d.description,
                total=int(d.memory_total),free=int(d.memory_free))

def devices():
    return list(tc.backends())

def load(req):
    global active,session,stack
    model=req.get('model','turbo')
    path,digest=model_specs[model]
    with path.open('rb') as f:
        if hashlib.file_digest(f,'sha256').hexdigest()!=digest:return dict(error='integrity')
    requested=req['backend']
    threads=req['threads']
    if requested not in ('cpu','gpu') or not isinstance(threads,int) or not 1<=threads<=8:return dict(error='invalid')
    stack.close();stack=ExitStack();session=None;active=None
    options={'backend':'cpu'}
    t=time.perf_counter()
    if requested=='gpu':
        candidates=[d for d in devices() if d.device_type=='gpu' and d.kind=='vulkan' and str(d.device_id)==req.get('id')]
        if not candidates:return dict(error='unavailable')
        options={'device':candidates[0]}
    m=stack.enter_context(tc.Model(str(path),**options))
    actual=device_row(m.device)
    if actual['type']!=requested or (requested=='gpu' and actual['id']!=req.get('id')):
        stack.close();return dict(error='backend_mismatch')
    session=stack.enter_context(m.session(n_threads=threads))
    active=dict(model=model,backend=requested,name=actual['name'],id=actual['id'],threads=threads,load_ms=round((time.perf_counter()-t)*1000))
    return active

def decode(raw, language=None):
    if session is None:return dict(error='unavailable')
    if len(raw)<6400 or len(raw)%2:return dict(error='invalid_audio')
    data=array.array('h',raw)
    if max(map(abs,data))<120:return dict(error='no_signal')
    t=time.perf_counter()
    out=session.run(array.array('f',(x/32768 for x in data)),language=language).text
    elapsed=round((time.perf_counter()-t)*1000)
    if not out.strip():return dict(error='no_text')
    return dict(text=out,inference=elapsed,seconds=round(len(raw)/32000,2),engine=active)

def run(req):
    op=req['op']
    if op=='probe':return dict(devices=[device_row(d) for d in devices()])
    if op=='load':return load(req)
    if op=='decode':
        if not active or active['model']!='turbo':return dict(error='invalid')
        return decode(base64.b64decode(req['pcm'],validate=True),req.get('language'))
    if op=='benchmark':
        # Same pinned model and native runtime used for interactive dictation.
        from calibration14 import measure
        return measure(decode,req.get('passes',2),req.get('language'))
    return dict(error='invalid')

if __name__=='__main__':
    try:
        parent=psutil.Process(os.getppid())
        def watch_parent():
            while True:
                time.sleep(1)
                if not parent.is_running():os._exit(1)
        threading.Thread(target=watch_parent,daemon=True).start()
    except psutil.Error:os._exit(1)
    try:
        for line in sys.stdin:
            try:r=run(json.loads(line))
            except (MemoryError,RuntimeError,OSError):r=dict(error='runtime_failure')
            except Exception:r=dict(error='invalid')
            print(json.dumps(r,ensure_ascii=True),flush=True)
    finally:stack.close()

