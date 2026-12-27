import json,tempfile
from pathlib import Path
from engine14 import EngineError,GIB
import calibration18 as c
hw={'machine_key':'test','cpu':8,'ram_mib':16000,'available_mib':4096,'plugged':True,'battery':100}
devices=[dict(type='gpu',kind='vulkan',id='testgpu',name='GPU',free=6*GIB,total=8*GIB)]
c.hardware=lambda:dict(hw)
class Fake:
    backend=None
    def call(self,req,timeout=90):
        if req['op']=='probe':return {'devices':devices}
        if req['op']=='load':
            self.backend=req['backend']
            if self.backend=='cpu' and fail_cpu:raise EngineError('low_memory')
            return dict(backend=self.backend,model='turbo',name='test',id='testgpu' if self.backend=='gpu' else 'None',threads=req['threads'],load_ms=1)
        if req['op']=='decode':
            return {'text':'synthetic benchmark output'}
    def close(self):pass
c.Child=Fake
with tempfile.TemporaryDirectory() as folder:
    root=Path(folder);prior=root/'calibration14.json';prior.write_text('{"prior":"valid"}')
    fail_cpu=True
    try:c.run(root);raise AssertionError('Expected deferral')
    except EngineError as exc:assert exc.code=='low_memory'
    assert json.loads(prior.read_text())=={'prior':'valid'}
    checkpoint=json.loads((root/'calibration18-checkpoint.json').read_text())
    assert len(checkpoint['modes']['gpu']['runs'])==20 and not checkpoint['completed']
    fail_cpu=False;c.run(root)
    final=json.loads(prior.read_text());state=json.loads((root/'calibration18-checkpoint.json').read_text())
    assert state['completed'] and len(final['results'])==2
    assert all(row['passes']==2 and len(row['edits']['mix'])==2 for row in final['results'])
    assert 'synthetic benchmark output' not in prior.read_text() and 'synthetic benchmark output' not in (root/'calibration18-checkpoint.json').read_text()
    print('PASS complete aggregate calibration, transient low-memory rollback, resume completed backend, no transcript persisted')

