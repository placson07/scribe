"""Drive the staged worker outside path with synthetic data and fake editor."""
import os,sys,uuid,shutil
if not __debug__:raise RuntimeError('This test requires assertions to remain enabled')
from pathlib import Path
stage=Path(__file__).resolve().parent
name='worker-test-'+uuid.uuid4().hex
os.environ['NOVA_STAGE_PROFILE']=name
sys.path.insert(0,str(stage))
import speech21 as worker
try:
 store=worker.store;uid=store.new();store.queue(uid);g=store.claim(uid);store.commit(uid,g,'synthetic text',100)
 destination=('test-window',);worker.keys.dest=destination
 writes=[]
 worker.keys.close=lambda:None
 worker.keys.capture=lambda:destination
 worker.keys.insert=lambda d,t,deadline:writes.append((d,t)) or True
 original=worker.command
 worker.command=lambda op: {'id':uid,'text':'synthetic text'} if op=='finish' else original(op)
 result=original('outside')
 assert result['delivery_state']=='uncertain' and writes==[(destination,'synthetic text')]
 assert store.status(uid)['state']=='held'
 row=store.db.execute('SELECT state FROM delivery_intents WHERE record_id=?',(uid,)).fetchone()
 assert row and row[0]=='uncertain'
 assert worker.keys.dest is None
 print('PASS staged worker outside route, ledger binding and no automatic acknowledgement')
finally:
 worker.scheduler.close();worker.engine.close();worker.stack.close();worker.store.db.close();worker.owner_fence.close();worker.instance_gate.close()
 path=(stage/'profiles'/name).resolve()
 assert path.parent==(stage/'profiles').resolve() and path.name==name
 shutil.rmtree(path)

