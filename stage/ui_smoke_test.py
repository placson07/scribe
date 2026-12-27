import os,sys,time,subprocess
from pathlib import Path
import psutil
stage=Path(__file__).resolve().parent;profiles=stage/'profiles';profiles.mkdir(exist_ok=True)
before={p.name for p in profiles.iterdir() if p.is_dir()}
exe=stage/'app'/'target'/'debug'/'nova-lab.exe'
env=os.environ.copy()
for key in ('NOVA_TEST','NOVA_TEST_SCENARIO','NOVA_TEST_TRAY','NOVA_REPLAY'):env.pop(key,None)
p=subprocess.Popen([str(exe),"--stage-smoke"],env=env)
try:
 new=[]
 for i in range(100):
  time.sleep(.1)
  if p.poll() is not None:raise RuntimeError('staged app exited early')
  new=[x for x in profiles.iterdir() if x.is_dir() and x.name not in before]
  if len(new)==1 and (new[0]/'nova.sqlite3').exists():break
 assert len(new)==1 and (new[0]/'nova.sqlite3').exists()
 assert (new[0]/'webview').is_dir()
 print('PASS isolated staged app startup, fresh storage and WebView profile')
finally:
 try:
  parent=psutil.Process(p.pid);children=parent.children(recursive=True)
  for child in children:
   try:child.terminate()
   except psutil.Error:pass
  parent.terminate();psutil.wait_procs(children+[parent],timeout=5)
 except psutil.Error:pass

