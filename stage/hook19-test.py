from pathlib import Path
import os,sys,tempfile,time
sys.path.insert(0,'work')
os.environ['NOVA_HOOK_TEST']='1';os.environ['NOVA_TEST']='test'
import keys19 as keys
u=keys.u
with tempfile.TemporaryDirectory() as folder:
 keys.config=Path(folder)/'shortcut.json'
 assert not keys.configure({'mods':2,'key':118,'phrase':''}).get('conflict')
 try:
  for i in range(3):
   u.keybd_event(17,0,0,0);u.keybd_event(118,0,0,0);time.sleep(.09)
   assert keys.poll()['event']=='press'
   u.keybd_event(118,0,0,0);time.sleep(.03)
   assert keys._hook_state['armed']
   try:keys.configure({'mods':2,'key':118,'phrase':''});raise AssertionError()
   except RuntimeError:pass
   u.keybd_event(17,0,2,0);time.sleep(.04)
   assert keys.poll()['event']=='release'
   u.keybd_event(118,0,2,0);time.sleep(.05)
   assert not keys._hook_state['armed']
  keys.pause(True)
  u.keybd_event(17,0,0,0);u.keybd_event(118,0,0,0);time.sleep(.05)
  assert not keys._hook_state['armed']
  print('PASS real Windows hook repeats, physical-release lifecycle, held rebind guard and pause')
 finally:
  u.keybd_event(118,0,2,0);u.keybd_event(17,0,2,0)
  keys.uninstall_hook()
