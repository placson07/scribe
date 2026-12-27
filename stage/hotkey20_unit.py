"""Test shortcut edges without focusing another app or generating keystrokes."""
import ctypes as c
import sys
sys.path.insert(0,'work')
import keys20 as k

class FakeUser:
    def __init__(self):self.keys=set();self.messages=[]
    def GetAsyncKeyState(self,vk):return 0x8000 if vk in self.keys else 0
    def PeekMessageW(self,ptr,*args):
        if not self.messages:return 0
        msg=c.cast(ptr,c.POINTER(k.w.MSG)).contents
        msg.message,msg.wParam,msg.time=self.messages.pop(0)
        return 1
    def TranslateMessage(self,*args):return 0
    def DispatchMessageW(self,*args):return 0

real_u,real_k=k.u,k.k
fake=FakeUser()
class FakeKernel:
    def GetTickCount(self):return 1000
k.u=fake;k.k=FakeKernel()
binding={'mods':4,'key':90,'phrase':''}
def reset():
    fake.keys.clear();fake.messages.clear();k.binding=binding;k.down=False;k.paused=False;k.tracking=False;k.previous_chord=False
    k._hook_state.update(binding=binding,enabled=True,armed=False,down=False,pending=None)
def shift(on):
    if on:fake.keys.add(16)
    else:fake.keys.discard(16)
def z(on):
    if on:fake.keys.add(90)
    else:fake.keys.discard(90)
    return k._keyboard_event(90,on,4 if 16 in fake.keys else 0)
def hotkey():fake.messages.append((786,k.ident,1000))

try:
    reset();shift(True);assert not z(True);hotkey();assert k.poll(local=True)['event']=='press'
    assert z(True);shift(False);assert k.poll(local=True)['event']=='release';assert z(True)
    assert not z(False);assert not z(True);assert k.poll(local=True)['event']=='';z(False)
    reset();assert not z(True);shift(True);hotkey();assert k.poll(local=True)['event']==''
    assert not z(True);assert k.poll(local=True)['event']=='';shift(False);assert not z(True);z(False)
    reset();shift(True);assert not z(True);z(False);shift(False);hotkey();assert k.poll(toggle=True,local=True)['event']=='press'
    k.close();hotkey();assert k.poll(toggle=True,local=True)['event']==''
    reset();shift(True);z(True);k._hook_state['pending']-=1;hotkey();assert k.poll(local=True)['event']=='';z(False)
    reset();k._hook_state['enabled']=False;shift(True);z(True);hotkey();assert k.poll(local=True)['event']=='';z(False)
    print('PASS shortcut press edges, key orders, repeats, both release orders, toggle, stale messages, pause')
finally:k.u=real_u;k.k=real_k
