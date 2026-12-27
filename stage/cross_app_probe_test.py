"""Exercise only synthetic owned text fields; never enter text in other apps."""
import ctypes,queue,subprocess,threading,time
from pathlib import Path
root=Path(__file__).resolve().parent
u=ctypes.windll.user32;u.GetForegroundWindow.restype=ctypes.c_void_p
previous=u.GetForegroundWindow()
flags=getattr(subprocess,'CREATE_NO_WINDOW',0)
def launch(name,env=None):
    p=subprocess.Popen([str(root/name)],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True,creationflags=flags,env=env)
    q=queue.Queue()
    threading.Thread(target=lambda:[q.put(line.strip()) for line in p.stdout],daemon=True).start()
    return p,q
def read(q):return q.get(timeout=8)
def call(p,q,cmd):p.stdin.write(cmd+'\n');p.stdin.flush();return read(q)
def settled_capture(p,q):
    # UI Automation can deliver the preceding focus event after a new capture.
    # Only retry before any delivery, and only when the probe fails closed.
    deadline=time.monotonic()+2
    while True:
        result=call(p,q,'capture')
        if result!='changed' or time.monotonic()>=deadline:return result
        time.sleep(.1)
import os
fixture,fq=launch('cross_app_fixture.exe');probe,pq=launch('cross_app_probe.exe',dict(os.environ,NOVA_PROBE_TEST='1',NOVA_FIXTURE_PID=str(fixture.pid)));owned=None
try:
    assert read(fq)=='ready';owned=u.GetForegroundWindow()
    first=call(probe,pq,'capture')
    results={'editable':first,'properties':call(probe,pq,'inspect')}
    if first=='ready':
        results['stable']=call(probe,pq,'check')
        call(fixture,fq,'move');results['caret_move']=call(probe,pq,'check')
        call(fixture,fq,'first');assert settled_capture(probe,pq)=='ready';call(fixture,fq,'second');results['other_field']=call(probe,pq,'check')
        call(fixture,fq,'first');results['sticky_focus_change']=call(probe,pq,'check')
        assert settled_capture(probe,pq)=='ready'
        call(fixture,fq,'second');call(fixture,fq,'first');time.sleep(.2)
        results['transient_focus']=call(probe,pq,'check')
        assert settled_capture(probe,pq)=='ready';call(fixture,fq,'mutate');results['text_change']=call(probe,pq,'check')
        call(fixture,fq,'first');call(fixture,fq,'select');results['selection']=call(probe,pq,'capture')
        call(fixture,fq,'password');results['password']=call(probe,pq,'capture')
        call(fixture,fq,'readonly');results['readonly']=call(probe,pq,'capture')
    assert first=='ready' and results['stable']=='same' and results['caret_move']=='changed' and results['other_field']=='changed' and results['sticky_focus_change']=='changed' and results['transient_focus']=='changed' and results['text_change']=='changed' and results['selection']=='unsupported' and results['password']=='unsupported' and results['readonly']=='unsupported'
    print(results)
finally:
    try:call(fixture,fq,'quit')
    except Exception:fixture.kill()
    probe.terminate()
    fixture.wait(timeout=5);probe.wait(timeout=5)
    if previous and u.GetForegroundWindow()==owned:u.SetForegroundWindow(ctypes.c_void_p(previous))

