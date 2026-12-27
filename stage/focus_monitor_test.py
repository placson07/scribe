import threading,time
from focus_monitor import FocusMonitor
class SlowKeys:
 def __init__(self):
  self.dest=object();self.entered=threading.Event();self.resume=threading.Event()
 def capture(self):
  self.entered.set();assert self.resume.wait(3);return object()
k=SlowKeys();monitor=FocusMonitor(k,.001).start();assert k.entered.wait(3)
monitor.close();new=object();k.dest=new;k.resume.set();monitor.thread.join(3)
assert not monitor.thread.is_alive() and k.dest is new
class ChangedKeys:
 def __init__(self):self.dest=object()
 def capture(self):return object()
k=ChangedKeys();m=FocusMonitor(k,.001).start();m.thread.join(3);assert k.dest is None
print('PASS monitor fences late callbacks and detects a changed target')
