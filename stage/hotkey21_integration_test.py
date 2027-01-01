"""Exercise worker-facing keyboard polling without interacting with user windows.

The first Shift+Z keydown must stay unconsumed here so RegisterHotKey can eat it.
windows_hook21_test.py is the regression that fails if that letter reaches a text field.
"""
import sys
sys.path.insert(0,'work')
import keys21 as k

class User:
    def __init__(self):self.keys=set()
    def GetAsyncKeyState(self,v):return 0x8000 if v in self.keys else 0
    def PeekMessageW(self,*args):return 0
real=k.u;k.u=User()
binding={'mods':4,'key':90,'phrase':''}
def setup():
    k.binding=binding;k._hook_state['binding']=binding;k.down=False;k.tracking=False;k.paused=False
    k.u.keys.clear();k.special.configure(binding)
def shift(down):
    if down:k.u.keys.add(16)
    else:k.u.keys.discard(16)
    return k._keyboard_event(160,down,4 if down else 0)
def key(down):
    if down:k.u.keys.add(90)
    else:k.u.keys.discard(90)
    return k._keyboard_event(90,down,4 if 16 in k.u.keys else 0)
try:
    setup();shift(True);assert not key(True);assert k.poll(local=True)['event']=='press'
    k.tracking=True;assert key(True);shift(False);assert k.poll(local=True)['event']=='release'
    assert key(True);key(False);assert not key(True);key(False);k.tracking=False;k.flush()
    setup();key(True);shift(True);assert k.poll(local=True)['event']=='';assert not key(True)
    shift(False);key(False)
    setup();shift(True);key(True);assert k.poll(local=True)['event']=='press';k.tracking=True
    key(False);shift(False);assert k.poll(local=True)['event']=='release';k.tracking=False;k.flush()
    setup();shift(True);key(True);assert k.poll(local=True,toggle=True)['event']=='press'
    k.tracking=True;key(False);shift(False);shift(True);key(True)
    assert k.poll(local=True,toggle=True)['event']=='press';key(False);shift(False);k.tracking=False;k.flush()
    setup();shift(True);key(True);key(False);key(True);key(False)
    assert k.poll(local=True,toggle=True)['event']=='';shift(False)
    setup();k.tracking=True;shift(True);key(True)
    assert k.poll(local=True,toggle=False)['event']=='press';key(False);shift(False);k.tracking=False;k.flush()
    setup();shift(True);key(True);assert k.poll(local=True)['event']=='press';k.tracking=True
    k.special.capacity=1;key(False);shift(False);shift(True);key(True)
    assert k.poll(local=True)['event']=='lost';key(False);shift(False);k.special.capacity=64;k.tracking=False;k.flush()
    print('PASS polling press/release orders, startup release, toggle, manual recording, reverse order and overflow')
finally:k.u=real
