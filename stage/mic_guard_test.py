import os,sys,uuid,shutil
if not __debug__:raise RuntimeError('This test requires assertions to remain enabled')
from pathlib import Path
stage=Path(__file__).resolve().parent;name='mic-guard-'+uuid.uuid4().hex
os.environ['NOVA_STAGE_PROFILE']=name;sys.path.insert(0,str(stage))
import speech21 as worker
class Stream:
 def __init__(self):self.closed=False
 def close(self):self.closed=True
try:
 s=Stream();worker.stream=s
 def invalid(_):raise OSError('synthetic invalid path')
 worker.recovery.validate_profile_paths=invalid
 try:worker.command('poll');raise AssertionError('invalid path accepted')
 except OSError:pass
 assert s.closed and worker.stream is None
 assert worker.interrupt_reason=='Local storage unavailable · Audio may be incomplete'
 print('PASS invalid storage immediately stops active synthetic stream')
finally:
 worker.scheduler.close();worker.engine.close();worker.stack.close();worker.store.db.close();worker.owner_fence.close();worker.instance_gate.close()
 root=(stage/'profiles'/name).resolve();assert root.parent==(stage/'profiles').resolve() and root.name==name
 shutil.rmtree(root)
