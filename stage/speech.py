"""Local Nova worker. Input commands use stdin only. No network or clipboard."""
import sys,os,json,time,io,wave,zipfile,hashlib,array,ctypes,re
from pathlib import Path
from time import perf_counter as clock
from contextlib import ExitStack
root=Path(__file__).resolve().parents[1]
old=root.parent/'wja'
base=old/'outputs'/'Nova'
native=base/'native'
os.environ['TRANSCRIBE_LIBRARY']=str(native/'transcribe.dll')
dll=os.add_dll_directory(str(native))
model=base/'models'/'whisper-large-v3-turbo-Q8_0.gguf'
vault=Path(os.environ['LOCALAPPDATA'])/'NovaPhase11'/'pending'
vault.mkdir(parents=True,exist_ok=True)
pcm=vault/'take.pcm'
txt=vault/'draft.txt'
stack=ExitStack()
session=stream=out=None
def durable(path,data):
    temp=path.with_suffix('.part')
    with temp.open('wb') as f:
        f.write(data); f.flush(); os.fsync(f.fileno())
    os.replace(temp,path)
def words(s):
    return re.findall(r"\w+(?:'\w+)?",s.lower().replace('’',"'").replace('twenty five dollars','25').replace('a hundred','100').replace('one hundred','100'))
def score(a,b):
    d=list(range(len(b)+1))
    for i,x in enumerate(a):
        p=d; d=[i+1]
        for j,y in enumerate(b):d.append(min(p[j+1]+1,d[j]+1,p[j]+(x!=y)))
    return d[-1]
def load():
    global session
    if session is None:
        with model.open('rb') as f:
            if hashlib.file_digest(f,'sha256').hexdigest()!='257aa7ec9121c22c167d5e2c49e3e76b4ba0e6e27ebc13074eba0a80f8190220':raise ValueError('Model integrity')
        import transcribe_cpp as tc
        gpu=next(d for d in tc.backends() if d.kind=='vulkan' and '4060' in d.description)
        m=stack.enter_context(tc.Model(str(model),device=gpu))
        session=stack.enter_context(m.session(n_threads=6))
    return dict(device='RTX 4060 · Vulkan')
def decode(data):
    if len(data)<6400:raise ValueError('Too short')
    samples=array.array('h',data)
    if max(map(abs,samples))<120:raise ValueError('No signal')
    load()
    a=array.array('f',(x/32768 for x in samples))
    t=clock()
    text=session.run(a,language=None).text.strip()
    if not text: raise ValueError('No text')
    return dict(text=text,inference=round(1000*(clock()-t)),seconds=round(len(data)/32000,2))
def sample(i):
    if not 0<=i<10:raise ValueError()
    with zipfile.ZipFile(Path.home()/'Documents'/'Nova voice set.zip') as z:
        ref=json.loads(z.read('references.json'))[i][1]
        with wave.open(io.BytesIO(z.read(str(i)+'.wav'))) as w:
            assert (w.getnchannels(),w.getframerate(),w.getsampwidth())==(1,16000,2)
            result=decode(w.readframes(w.getnframes()))
    a=words(ref)
    result.update(edits=score(a,words(result['text'])) if a else None,words=len(a),clip=i)
    return result
def stop():
    global stream,out
    if stream:
        try:stream.close()
        finally:stream=None
    if out:
        out.flush();os.fsync(out.fileno());out.close();out=None
import keys
if os.getenv('NOVA_TEST'):
    keys.config=Path(os.environ['NOVA_TEST']).with_suffix('.settings')
def command(cmd):
    global stream,out
    if cmd in ('receipt:ready','receipt:held'):
        (root/'work'/'demo-status.log').write_text(cmd)
        return {}
    if cmd=='settings':return keys.configure()
    if cmd.startswith('save:'):return keys.configure(json.loads(cmd[5:]))
    if cmd in ('poll','draft-poll'):
        time.sleep(.025)
        return keys.poll(cmd=='draft-poll') if keys.binding else dict(event='unbound')
    if cmd=='reset':keys.close();return {}
    if cmd=='external':
        if not keys.dest or keys.capture()!=keys.dest:raise RuntimeError()
        keys.indicator()
        return command('start')
    if cmd=='outside':
        keys.close()
        import threading
        done=threading.Event()
        def monitor():
            while not done.wait(.025):
                if keys.capture()!=keys.dest:keys.dest=None;break
        threading.Thread(target=monitor,daemon=True).start()
        try:
            result=command('finish')
            if keys.insert(keys.dest,result['text']):
                command('discard')
                result['delivered']=True
            return result
        finally:done.set();keys.dest=None
    if cmd=='status':
        if txt.exists():return dict(held=txt.read_text(encoding='utf8'))
        return dict(audio=pcm.exists())
    if cmd=='load':return load()
    if cmd.startswith('clip:'):return sample(int(cmd[5:]))
    if cmd=='start':
        if pcm.exists() or txt.exists():raise RuntimeError()
        import sounddevice as sd
        out=pcm.open('xb',buffering=0)
        def callback(data,frames,when,status):
            out.write(bytes(data))
        try:
            stream=sd.RawInputStream(channels=1,samplerate=16000,dtype='int16',blocksize=800,callback=callback)
            stream.start()
        except Exception:
            stop();pcm.unlink(missing_ok=True);raise
        return dict(recording=True)
    if cmd=='finish':
        keys.close();stop()
        result=decode(pcm.read_bytes())
        durable(txt,result['text'].encode('utf8'))
        pcm.unlink(missing_ok=True)
        return result
    if cmd=='discard':
        keys.close();stop()
        for path in (pcm,txt,txt.with_suffix('.part')):path.unlink(missing_ok=True)
        return {}
    if cmd=='seq':return dict(seq=ctypes.windll.user32.GetClipboardSequenceNumber())
    raise ValueError()
if __name__=='__main__':
    try:
        for line in sys.stdin:
            t=clock()
            try:result=command(line.strip())
            except Exception as e:result=dict(error=type(e).__name__)
            result['workerMs']=round(1000*(clock()-t))
            print(json.dumps(result),flush=True)
    finally:stop();stack.close()
