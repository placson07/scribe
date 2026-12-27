import os,sys,json,io,wave,zipfile,time,tempfile
from pathlib import Path
base=Path(os.environ['NOVA_REPLAY'])
os.environ['LOCALAPPDATA']=str(base)
os.environ.pop('NOVA_TEST',None)
import speech12 as s,keys
keys.default={'mods':2,'key':118,'phrase':'Local test'}
log=base/'events'
def event(msg):
 with log.open('a') as f:f.write(msg+'\n')
prev=None
for line in sys.stdin:
 cmd=line.strip()
 try:
  if cmd in ('start','external'):
   i=int((base/'clip').read_text().strip())
   s.current=s.store.new()
   with zipfile.ZipFile(Path.home()/'Documents'/'Nova voice set.zip') as z:
    with wave.open(io.BytesIO(z.read(str(i)+'.wav'))) as w:s.store.path(s.current).write_bytes(w.readframes(w.getnframes()))
   event('started');r={'recording':True}
  else:
   if cmd=='finish' and (base/'kill').exists():
    (base/'kill').unlink();event('kill');os._exit(1)
   if cmd=='draft-poll' and keys.binding and (base/'drop').exists():
    time.sleep(.025)
    m=keys.w.MSG()
    if keys.u.PeekMessageW(keys.c.byref(m),None,786,786,1):event('dropped')
    r=keys.poll(True)
   else:r=s.command(cmd)
   if cmd.endswith('poll'):
    now=(cmd,keys.chord(),keys.down, bool(keys.u.GetAsyncKeyState(90)&32768),bool(keys.u.GetAsyncKeyState(16)&32768),r['event'])
    if now!=prev:event(str(now));prev=now
   if cmd.startswith("db:"):
    op=json.loads(cmd[3:])["op"]
    if op in ('ack','delete'):event('discard')
    if op=='retry':event('finish')
   if cmd in ('finish','discard','load','settings','save') or cmd.startswith('save:'):event(cmd.split(':')[0]+(' conflict' if r.get('conflict') else ''))
 except Exception as e:
  r={'error':type(e).__name__};event(str(r))
 print(json.dumps(r),flush=True)


