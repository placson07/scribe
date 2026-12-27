from pathlib import Path
import tempfile,os,sys,time,threading,types,io,zipfile,wave,json
with tempfile.TemporaryDirectory(prefix="nova-watch-") as directory:
    os.environ['LOCALAPPDATA']=directory
    import speech14 as speech
    import keys13 as keys
    with zipfile.ZipFile(Path.home()/'Documents'/'Nova voice set.zip') as archive:
        with wave.open(io.BytesIO(archive.read('0.wav'))) as audio:
            raw=audio.readframes(audio.getnframes())
    class Device:
        def __init__(self,callback,**kwargs):
            self.callback=callback
            self.active=False
            self.done=threading.Event()
        def start(self):
            self.active=True
            for n in range(0,len(raw),1600):
                block=raw[n:n+1600]
                self.callback(block,len(block)//2,None,types.SimpleNamespace(input_overflow=False))
            self.thread=threading.Thread(target=self.feed,daemon=True)
            self.thread.start()
        def feed(self):
            while not self.done.wait(.05):
                self.callback(bytes(1600),800,None,types.SimpleNamespace(input_overflow=False))
        def close(self):
            self.done.set()
            self.active=False
            self.thread.join(timeout=1)
    sys.modules['sounddevice']=types.SimpleNamespace(RawInputStream=Device,_initialize=lambda:None,_terminate=lambda:None)
    uid=speech.command('start')['id']
    start=time.monotonic()
    # Simulate a dead renderer while input continues.
    while speech.stream and time.monotonic()-start<8:time.sleep(.1)
    assert speech.stream is None
    elapsed=time.monotonic()-start
    status=speech.command('status')
    assert status['state']=='failed' and 'Control connection interrupted' in status['reason']
    assert speech.store.path(uid).exists()
    result=speech.command('db:'+json.dumps({'op':'retry','id':uid}))
    assert result['text'].strip()==speech.sample(0)['text'].strip()
    speech.command('db:'+json.dumps({'op':'delete','id':uid}))
    # Recovery status during a live stream explicitly closes it.
    uid=speech.command('start')['id']
    status=speech.command('status')
    assert speech.stream is None and status['state']=='failed'
    speech.command('discard')
    speech.store.db.close();speech.engine.close();speech.stack.close()
    print('PASS dead-renderer capture stopped after %.2fs, recoverable recording, status closes active capture' % elapsed)
