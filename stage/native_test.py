import os,subprocess,tempfile,time,zipfile,io,wave,json,sys
from pathlib import Path
from time import perf_counter
root=Path(__file__).parent.resolve()
with tempfile.TemporaryDirectory() as tmp:
    os.environ['LOCALAPPDATA']=tmp
    import speech,keys
    u=keys.u
    p=subprocess.Popen([str(root/'pad.exe')]);os.environ['NOVA_PAD_PID']=str(p.pid)
    try:
        time.sleep(.6)
        dest=keys.capture();assert dest,'Fixture not in focus'
        h=dest[0]
        cfg=dict(mods=2,key=119,phrase='Nova test')
        assert keys.configure(cfg)['settings']==cfg
        assert u.RegisterHotKey(None,719,2,120)
        assert keys.configure(dict(mods=2,key=120,phrase='bad')).get('conflict')
        assert keys.binding==cfg
        u.UnregisterHotKey(None,719)
        assert json.loads(keys.config.read_text())==cfg
        print('Saved phrase + shortcut and conflict guard passed')
        if keys.capture()!=dest:raise RuntimeError()
        assert not any(u.GetAsyncKeyState(x)&32768 for x in (17,119))
        try:
            for key in (17,119):u.keybd_event(key,0,0,0)
            time.sleep(.06)
            press=keys.poll()
            assert press['event']=='press' and press['external'],press
            keys.indicator()
        finally:
            for key in (119,17):u.keybd_event(key,0,2,0)
        assert keys.poll()['event']=='release'
        print('Windows hotkey down, nonactivating indicator and release passed')
        seq=u.GetClipboardSequenceNumber()
        for field in (1,2,0):
            keys.send(h,32769,field)
            if field==1:assert not keys.insert(dest,'wrong')
            if field==2:assert not keys.capture()
        assert keys.capture()==dest
        speech.load()
        with zipfile.ZipFile(Path.home()/'Documents'/'Nova voice set.zip') as z:
            with wave.open(io.BytesIO(z.read('2.wav'))) as w:
                data=w.readframes(w.getnframes())
        speech.pcm.write_bytes(data);keys.dest=dest
        start=perf_counter()
        r=speech.command('outside')
        assert r.get('delivered') and keys.capture()[3]==r['text']
        print('Separate verified Windows editor, saved Taglish clip to text (ms)',round(1000*(perf_counter()-start)))
        assert not keys.insert(dest,r['text'])
        assert not speech.pcm.exists() and not speech.txt.exists()
        assert seq==u.GetClipboardSequenceNumber()
        print('Changed field, password, duplicate guard, clipboard passed')
    finally:
        keys.close();p.terminate();p.wait();speech.stack.close()

