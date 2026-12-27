"""Prove the staged worker reopens a disposable profile on each launch."""
import os,sys,time,subprocess,sqlite3,shutil,uuid
if not __debug__:raise RuntimeError('This test requires assertions to remain enabled')
from pathlib import Path
import psutil
stage=Path(__file__).resolve().parent;name='stage_test_'+uuid.uuid4().hex;root=stage/'profiles'/name
root.mkdir(exist_ok=False);marker=root/'owner.marker';marker.write_text(name)
from nova_delivery import DeliveryStore
expected=set()
def pending(owner):
 s=owner.store;uid=s.new();s.queue(uid);g=s.claim(uid);s.commit(uid,g,'synthetic text',10)
 rev=s.db.execute('SELECT rev FROM records WHERE id=?',(uid,)).fetchone()[0];expected.add(uid);return uid,rev
with DeliveryStore(root) as owner:
 uid,rev=pending(owner);l=owner.ledger
 assert l.claim('relaunch','relaunchticket',uid,rev);assert l.begin('relaunch')=='synthetic text';assert l.finish('relaunch','uncertain')
exe=stage/'app'/'target'/'debug'/'nova-lab.exe'
env=os.environ.copy()
for key in ('NOVA_TEST','NOVA_TEST_SCENARIO','NOVA_TEST_TRAY','NOVA_REPLAY'):env.pop(key,None)
try:
 for run in range(2):
  with DeliveryStore(root) as owner:
   other,other_rev=pending(owner);request='reserved'+str(run)
   assert owner.ledger.claim(request,'ticket'+str(run),other,other_rev)
  p=subprocess.Popen([str(exe),'--stage-relaunch-test='+name],env=env)
  try:
   end=time.monotonic()+10;recovered=False
   while time.monotonic()<end:
    if p.poll() is not None:raise RuntimeError('staged app exited')
    db=sqlite3.connect(root/'nova.sqlite3',timeout=1)
    try:
     recovered=db.execute('SELECT state FROM delivery_intents WHERE request_id=?',(request,)).fetchone()[0]=='blocked'
     assert db.execute("SELECT state FROM delivery_intents WHERE request_id='relaunch'").fetchone()[0]=='uncertain'
     assert db.execute('SELECT state FROM jobs WHERE id=?',(uid,)).fetchone()[0]=='held'
    finally:db.close()
    if recovered:break
    time.sleep(.1)
   assert recovered,'worker did not reopen the expected profile'
  finally:
   try:
    parent=psutil.Process(p.pid);children=parent.children(recursive=True)
    for child in children:
     try:child.terminate()
     except psutil.Error:pass
    parent.terminate();_,alive=psutil.wait_procs(children+[parent],timeout=5)
    for process in alive:
     try:process.kill()
     except psutil.Error:pass
    psutil.wait_procs(alive,timeout=5)
   except psutil.Error:pass
finally:
 resolved=root.resolve();parent=(stage/'profiles').resolve()
 assert resolved.parent==parent and resolved.name==name and not root.is_symlink() and marker.read_text()==name
 with sqlite3.connect(root/'nova.sqlite3') as db:
  assert {r[0] for r in db.execute('SELECT id FROM records')}==expected
 db.close()
 for directory,dirs,files in os.walk(resolved,followlinks=False):
  for entry in dirs+files:
   path=Path(directory)/entry
   assert not path.is_symlink() and not (hasattr(path,'is_junction') and path.is_junction())
 for attempt in range(20):
  try:shutil.rmtree(resolved);break
  except PermissionError:
   if attempt==19:raise
   time.sleep(.5)
print('PASS staged worker reopens one disposable profile and recovers reservations twice')
