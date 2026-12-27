from pathlib import Path
import tempfile, json, array, os
from engine18 import Engine,EngineError,select,GIB
hw=dict(cpu=8,logical=16,ram_mib=16384,available_mib=4096,plugged=True,battery=100)
gpu=dict(id='d',type='gpu',kind='vulkan',name='Test discrete GPU',total=8*GIB,free=6*GIB)
igpu=dict(id='i',type='igpu',kind='vulkan',name='Integrated',total=8*GIB,free=6*GIB)
class Runtime:
    def __init__(self):
        self.devices=[gpu,igpu];self.events=[];self.fail={};self.backend=None
    def child(self):
        parent=self
        class Fake:
            def call(self,req,timeout=45):
                op=req['op'];backend=req.get('backend',getattr(self,'backend',None))
                parent.events.append((op,backend,req.get('model')))
                code=parent.fail.pop((op,backend),None)
                if code:raise EngineError(code)
                if op=='probe':return {'devices':parent.devices}
                if op=='load':
                    self.backend=backend;self.threads=req['threads']
                    return dict(model=req['model'],backend=backend,id='d' if backend=='gpu' else 'None',name='GPU' if backend=='gpu' else 'CPU',threads=req['threads'],load_ms=1)
                if op=='decode':
                    return dict(text='sample',seconds=1,inference=1,engine=dict(model='turbo',backend=backend,id='d' if backend=='gpu' else 'None',name='device',threads=self.threads))
                if op=='benchmark':
                    return dict(engine=dict(id='d',threads=6,backend=backend),median_ms=1,p95_ms=1,edits={'en':[0,0],'tl':[1,1],'mix':[0,0]},words={'en':42,'tl':31,'mix':40},passes=2)
            def close(self):parent.events.append(('close',getattr(self,'backend',None),None))
        return Fake()
def fails(fn,code):
    try:fn();raise AssertionError('expected '+code)
    except EngineError as exc:assert exc.code==code,(exc.code,code)
raw=array.array('h',[500]*16000).tobytes()
assert select('auto',hw,[gpu,igpu])['backend']=='gpu'
assert select('auto',hw,[igpu])['backend']=='cpu'
assert select('auto',{**hw,'plugged':False,'battery':10},[gpu])['backend']=='cpu'
assert select('battery',hw,[gpu])['threads']==4
assert select('auto',{**hw,'cpu_percent':90},[gpu])['threads']==4
fails(lambda:select('gpu',hw,[igpu]),'gpu_unavailable')
fails(lambda:select('auto',{**hw,'available_mib':600},[gpu]),'low_memory')
print('PASS dedicated/integrated/absent GPU, low RAM, low battery, thread limits')
with tempfile.TemporaryDirectory() as d:
    rt=Runtime();e=Engine(d,rt.child,lambda:hw.copy())
    e.prepare();assert e.active['backend']=='gpu'
    before=len(rt.events);e.decode(raw,prepared=True);assert [v[0] for v in rt.events[before:]]==['decode']
    assert 'error' not in e.status()
    bad_events=len(rt.events)
    for malformed in (b'',bytes(6400),raw+b'x'):
        try:e.decode(malformed);raise AssertionError('bad audio')
        except ValueError:pass
    assert len(rt.events)==bad_events
    rt.fail[('decode','gpu')]='child_crash'
    result=e.decode(raw);assert result['engine']['backend']=='cpu' and e.blocked
    assert [event[1] for event in rt.events if event[0]=='decode'][-2:]==['gpu','cpu']
    e.decode(raw);assert e.active['backend']=='cpu'
    e.recheck();assert e.active['backend']=='gpu'
    rt.fail[('decode','gpu')]='no_text'
    fails(lambda:e.decode(raw),'no_text');assert not e.blocked
    rt.fail[('decode','gpu')]='runtime_failure';rt.fail[('load','cpu')]='runtime_failure'
    fails(lambda:e.decode(raw),'runtime_failure');assert e.active is None
    e.recheck()
    e.apply('cpu');assert e.mode=='cpu' and e.active['backend']=='cpu'
    count=len(rt.events)
    e.decode(raw);assert not any(x[1]=='gpu' for x in rt.events[count:])
    rt.devices=[]
    fails(lambda:e.apply('gpu'),'gpu_unavailable')
    assert json.loads((Path(d)/'engine14.json').read_text())['mode']=='cpu'
    e.prepare();assert e.active['backend']=='cpu'
    fails(lambda:e.apply('gpu'),'gpu_unavailable')
    rt.devices=[gpu]
    rt.fail[('load','gpu')]='integrity'
    fails(lambda:e.apply('gpu'),'integrity')
    assert e.mode=='cpu'
    assert all(x[2] in (None,'turbo') for x in rt.events)
    e.apply('auto');rt.fail[('probe','gpu')]='child_crash'
    e.prepare();assert e.active['backend']=='cpu'
    e.recheck()
    e.close()
    rt.fail[('load','gpu')]='runtime_failure'
    e.prepare();assert e.active['backend']=='cpu' and e.blocked
    e.recheck();assert e.active['backend']=='gpu'
    rt.fail[('decode','gpu')]='timeout'
    e.decode(raw);assert e.active['backend']=='cpu'
    e.recheck()
    e.calibrate()
    assert e.status()['calibration']['runtime']=='transcribe.cpp 0.6.0'
    e.close()
print('PASS auto fallback, circuit breaker, strict CPU/GPU, failed change rollback, integrity, probe failure, retry, calibration')


