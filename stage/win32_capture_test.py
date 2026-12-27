"""Controlled Win32 simulations; no real editor or user text is accessed."""
import ctypes as c,ctypes.wintypes as w,time
import keys21 as keys
class FakeUser:
 def __init__(self):self.top=100;self.value='A😀B';self.caret=3;self.change_focus=False;self.sent=[];self.expire=None
 def GetForegroundWindow(self):return self.top
 def GetWindowThreadProcessId(self,h,p):
  if p:c.cast(p,c.POINTER(w.DWORD))[0]=42
  return 7
 def GetGUIThreadInfo(self,thread,p):
  g=c.cast(p,c.POINTER(keys.GUI)).contents;g.active=self.top;g.focus=200;return True
 def GetClassNameW(self,h,b,n):b.value='Edit';return len(b.value)
 def GetWindowLongW(self,h,n):return 0
 def send(self,h,msg,x=0,y=None):
  if msg==14:return len(self.value.encode('utf-16-le'))//2
  if msg==13:y.value=self.value;return len(self.value)
  if msg==176:
   if self.change_focus:self.top=101
   if self.expire is not None:self.expire[0]=101
   return self.caret | self.caret<<16
  if msg==194:
   self.sent.append(y.value);at=keys._utf16_index(self.value,self.caret);self.value=self.value[:at]+y.value+self.value[at:];self.caret+=len(y.value.encode('utf-16-le'))//2;return 1
  raise AssertionError(msg)
old=(keys.u,keys.send,keys.verified,keys.time.time,keys.dest)
try:
 f=FakeUser();keys.u=f;keys.send=f.send;keys.verified=lambda pid:True
 d=keys.capture();assert d==(100,42,200,'A😀B',2)
 keys.dest=d;assert keys.insert(d,'😀',time.time()+3)
 assert f.sent==['😀'] and f.value=='A😀😀B'
 f=FakeUser();f.change_focus=True;keys.u=f;keys.send=f.send;assert keys.capture() is None
 f=FakeUser();keys.u=f;keys.send=f.send;d=keys.capture();keys.dest=d
 assert not keys.insert(d,'bad\x00text',time.time()+3) and not f.sent
 now=[99];keys.time.time=lambda:now[0];f.expire=now
 assert not keys.insert(d,'synthetic',100) and not f.sent
 print('PASS mocked Win32 UTF-16, focus-change, NUL, deadline and targeted insertion checks')
finally:keys.u,keys.send,keys.verified,keys.time.time,keys.dest=old
