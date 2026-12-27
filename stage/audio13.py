from pathlib import Path
p=Path('work/keys.py')
s=p.read_text('utf8')
s=s.replace('def poll(local=False):','''paused=False
tracking=False
def pause(on):
    global paused,binding
    if paused==on:return dict(paused=paused)
    if on:
        if binding and not u.UnregisterHotKey(None,ident):raise OSError()
        binding=None;paused=True;close()
    else:
        result=configure()
        if result.get('conflict'):return dict(conflict=True,paused=True)
        paused=False
    return dict(paused=paused)
def poll(local=False,review=False):''')
s=s.replace('    m=w.MSG();event=',"""    if paused:return dict(event='')
    m=w.MSG();event=""")
s=s.replace("dest=capture();external=dest is not None;down=True;event='press'","""if not tracking:
                dest=None if review or local else capture()
                external=dest is not None
            down=True;event='press'""")
s=s.replace("dest=None;external=False;down=True;event='press'","""if not tracking:dest=None;external=False
        down=True;event='press'""")
s=s.replace("    if down and not event:\n        if external and capture()!=dest:dest=None", """    if tracking and external and dest and capture()!=dest:dest=None
    if tracking and u.GetAsyncKeyState(27)&32768:event='cancel';close()
    if down and not event:""")
s=s.replace("or not verified(pid.value):return","or not verified(pid.value):return")
Path('work/keys13.py').write_text(s,'utf8')
p=Path('work/speech12.py')
s=p.read_text('utf8').replace("import keys\n","""import keys13 as keys,controls13 as controls
controls.init(profile)
lastFrame=0
peak=0
""").replace('global stream,out,current,lastSweep,write_error','''global stream,out,current,lastSweep,write_error,lastFrame,peak
    if cmd=='controls' or cmd=='refresh-devices' or cmd.startswith('controls:'):
        if stream:raise Conflict()
        if cmd.startswith('controls:'):controls.save(json.loads(cmd[9:]))
        return controls.get(cmd=='refresh-devices')
    if cmd in ('pause','resume'):
        if stream:raise Conflict()
        return keys.pause(cmd=='pause')
    if keys.paused and cmd.startswith('save:'):raise Conflict()''')
s=s.replace("        return keys.poll(cmd=='draft-poll') if keys.binding else dict(event='unbound')","""        if stream:
            try:lost=not stream.active or time.monotonic()-lastFrame>2.5
            except Exception:lost=True
            if lost or write_error:
                keys.tracking=False;keys.close()
                try:stop()
                except Exception:pass
                store.queue(current)
                gen=store.claim(current)
                store.fail(current,gen,'Mic interrupted · Audio may be incomplete')
                return dict(event='lost')
        r=keys.poll(cmd=='draft-poll',controls.options['review']) if keys.binding or keys.paused else dict(event='unbound')
        r['level']=peak if stream else 0
        return r""")
s=s.replace("        keys.indicator()\n","")
s=s.replace("        current=store.new()","        chosen=controls.selected()\n        current=store.new()")
s=s.replace("        write_error=False\n        def callback","        write_error=False;lastFrame=time.monotonic();peak=0\n        def callback")
s=s.replace("            global write_error\n            try:","""            global write_error,lastFrame,peak
            try:
                lastFrame=time.monotonic()
                peak=min(100,max((abs(x) for x in memoryview(data).cast('B').cast('h')[::10]),default=0)//118)""")
s=s.replace("stream=sd.RawInputStream(channels=1,","stream=sd.RawInputStream(device=chosen,channels=1,")
s=s.replace("            stream.start()","            stream.start();keys.tracking=True;controls.sound(True)")
s=s.replace("        keys.close();stop()","        keys.tracking=False;keys.close();stop();controls.sound(False)")
s=s.replace("if cmd=='reset':keys.close();return {}","if cmd=='reset':keys.tracking=False;keys.close();return {}")
s=s.replace("if cmd=='settings':return keys.configure()","if cmd=='settings':return keys.configure()")
s=s.replace("        if not current:raise Conflict()","        if not current:raise Conflict()")
s=s.replace("        if not keys.dest or keys.capture()!=keys.dest:raise RuntimeError()","        if not keys.dest or keys.capture()!=keys.dest:raise RuntimeError()")
Path('work/speech13.py').write_text(s,'utf8')

