from pathlib import Path
p=Path('work/speech.py')
s=p.read_text('utf8')
s=s[:s.index('vault=')]+'''from storage12 import Store,Conflict
profile=Path(os.environ['LOCALAPPDATA'])/'NovaPhase12'
if os.getenv('NOVA_TEST'):
    profile=Path(os.environ['NOVA_TEST']).parent/'isolated-test'/'NovaPhase12'
store=Store(profile)
current=None
lastSweep=time.monotonic()
write_error=False
stack=ExitStack()
session=stream=out=None
''' +s[s.index('def words'):]
s=s.replace('text=session.run(a,language=None).text.strip()', 'text=session.run(a,language=None).text').replace('if not text:', 'if not text.strip():')
s=s.replace('global stream,out\n    if cmd','''global stream,out,current,lastSweep,write_error
    if time.monotonic()-lastSweep>60 and not stream:
        store.sweep();lastSweep=time.monotonic()
    if cmd.startswith('db:'):
        req=json.loads(cmd[3:])
        action=req['op'];uid=req.get('id')
        if stream:raise Conflict()
        if action=='list':return store.listing()
        if action=='read':return dict(versions=store.read(uid))
        if action=='edit':store.edit(uid,req['rev'],req['text'])
        elif action=='delete':store.delete(uid)
        elif action=='days':store.retention(req['days'])
        elif action=='ack':store.ack(uid)
        elif action=='retry':return store.process(uid,decode)
        elif action=='select':return store.status(uid)
        else:raise ValueError()
        if uid and uid==current and action in ('ack','delete'):current=None
        return {}
    if cmd''')
s=s.replace("command('discard')","store.ack(result['id']);current=None")
s=s[:s.index("    if cmd=='status':")]+"""    if cmd=='status':return store.status(current) if current else store.pending()
"""+s[s.index("    if cmd=='load':"):]
s=s[:s.index("        if pcm.exists()")]+"""        if stream or out:raise Conflict()
        import sounddevice as sd
        current=store.new()
        write_error=False
        def callback(data,frames,when,status):
            global write_error
            try:
                if out.write(bytes(data))!=len(data) or status.input_overflow:write_error=True
            except Exception:write_error=True
        try:
            out=store.path(current).open('xb',buffering=0)
            stream=sd.RawInputStream(channels=1,samplerate=16000,dtype='int16',blocksize=800,callback=callback)
            stream.start()
        except Exception:
            stop();store.delete(current);current=None;raise
        return dict(recording=True,id=current)
    if cmd=='finish':
        keys.close();stop()
        if not current:raise Conflict()
        store.queue(current)
        if write_error:
            gen=store.claim(current);store.fail(current,gen,'Incomplete recording')
            raise IOError()
        return store.process(current,decode)
    if cmd=='discard':
        keys.close();stop()
        if current:store.delete(current);current=None
        return {}
"""+s[s.index("    if cmd=='seq':"):]
Path('work/speech12.py').write_text(s,'utf8')
p=Path('work/replay_worker.py')
s=p.read_text('utf8').replace('import speech as s','import speech12 as s').replace('assert not s.pcm.exists() and not s.txt.exists()', 's.current=s.store.new()').replace('s.pcm.write_bytes','s.store.path(s.current).write_bytes').replace("   if cmd in ('finish','discard'", """   if cmd.startswith("db:"):
    op=json.loads(cmd[3:])["op"]
    if op in ('ack','delete'):event('discard')
    if op=='retry':event('finish')
   if cmd in ('finish','discard'""")
Path('work/replay12.py').write_text(s,'utf8')
p=Path('work/check.ps1')
Path('work/check12.ps1').write_text(p.read_text('utf8').replace('replay_worker.py','replay12.py'),'utf8')
p=Path('work/handy/nova/src/main.rs')
p.write_text(p.read_text().replace('home.join("speech.py")','home.join("speech12.py")'),'utf8')
p=Path('work/handy/nova/Cargo.toml')
p.write_text(p.read_text().replace('version="0.1.1"','version="0.1.2"'))

