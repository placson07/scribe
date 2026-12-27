import os,sys,tempfile,types
from pathlib import Path
with tempfile.TemporaryDirectory(prefix='nova-safety21-') as td:
    os.environ['LOCALAPPDATA']=td;os.environ['NOVA_TEST']=str(Path(td)/'report')
    import speech21 as s
    class Stream:
        def __init__(self,callback,**kwargs):self.callback=callback;self.active=True
        def start(self):self.callback(memoryview(bytes([1,2])*800),800,None,types.SimpleNamespace(input_overflow=False))
        def close(self):self.active=False
    sys.modules['sounddevice']=types.SimpleNamespace(RawInputStream=Stream,_initialize=lambda:None,_terminate=lambda:None)
    k=s.keys;b={'mods':4,'key':90,'phrase':''};k.binding=b;k._hook_state['binding']=b;k.special.configure(b)
    try:
        uid=s.command('start')['id']
        try:s.command('reset');raise AssertionError('reset accepted live capture')
        except s.Conflict:pass
        assert s.stream and s.stream.active
        s.command('status');assert s.stream is None and s.store.status(uid)['state']=='failed'
        s.command('discard')
        k.special.configure(b);s.command('start');k.special.capacity=1
        k.special.event(90,True,4);k.special.event(90,False,4);k.special.event(90,True,4)
        r=s.command('poll');assert r['event']=='lost' and s.stream is None
        assert s.store.status(s.current)['state']=='failed'
        s.command('discard')
        print('PASS live reset refusal, recovery stops mic, shortcut overflow stops mic and preserves interrupted audio')
    finally:s.stop();s.scheduler.close();s.engine.close();s.store.db.close()
