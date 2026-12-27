from pathlib import Path
import os,sys,subprocess,time,tempfile,json,zipfile,wave,io,statistics
root=Path(__file__).parent.resolve()
with tempfile.TemporaryDirectory() as tmp:
    os.environ['LOCALAPPDATA']=tmp
    p=subprocess.Popen([str(root/'pad.exe')]);os.environ['NOVA_PAD_PID']=str(p.pid)
    import keys
    u=keys.u
    def start():
        return subprocess.Popen([sys.executable,'-B',str(root/'speech.py')],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True)
    def call(cmd):
        worker.stdin.write(cmd+'\n');worker.stdin.flush()
        r=json.loads(worker.stdout.readline())
        assert 'error' not in r,r.get('error')
        return r
    def stop():
        worker.stdin.close();worker.wait(timeout=4)
    worker=start()
    try:
        cfg=dict(mods=2,key=119,phrase='Wake test')
        assert call('save:'+json.dumps(cfg))['settings']==cfg
        stop();worker=start()
        bind=call('settings')
        assert not bind.get('conflict') and bind['settings']==cfg
        print('Shortcut and wake phrase restored by a fresh worker')
        call('load')
        seq=u.GetClipboardSequenceNumber()
        times=[]
        with zipfile.ZipFile(Path.home()/'Documents'/'Nova voice set.zip') as z:
            for i in range(10):
                with wave.open(io.BytesIO(z.read(str(i)+'.wav'))) as wav:
                    data=wav.readframes(wav.getnframes())
                dest=keys.capture()
                assert dest and dest[1]==p.pid
                assert not any(u.GetAsyncKeyState(x)&32768 for x in (17,119))
                try:
                    for key in (17,119):u.keybd_event(key,0,0,0)
                    event=call('poll')
                    assert event['event']=='press' and event['external']
                    (keys.config.parent/'pending'/'take.pcm').write_bytes(data)
                finally:
                    t=time.perf_counter()
                    for key in (119,17):u.keybd_event(key,0,2,0)
                assert call('poll')['event']=='release'
                result=call('outside')
                ok=bool(result.get('delivered') and keys.capture()[3]==dest[3]+result['text'])
                ms=round((time.perf_counter()-t)*1000)
                assert ok,(i,result.get("delivered"),len(dest[3]),len(result["text"]),len(keys.capture()[3]) if keys.capture() else None)
                times.append(ms)
        assert seq==u.GetClipboardSequenceNumber()
        print('Synthetic key release through native readback, ms',times,'median',statistics.median(times))
        (root/'release.json').write_text(json.dumps(times))
    finally:
        stop();p.terminate();p.wait()

