from hotkey_state20 import ShortcutState

now=[100.0]
s=ShortcutState(clock=lambda:now[0], capacity=3)
b={'mods':4,'key':90}
def reset():s.configure(b)
def z(down,mods=4,injected=False):return s.event(90,down,mods,injected)
def shift(down):return s.event(16,down,4 if down else 0)

reset();assert z(True) is False;assert s.poll()=='press';assert z(True) is True
shift(False);assert s.poll(recording=True)=='release';assert z(True,0) is True
assert z(False,0) is False;assert z(True,0) is False;z(False,0)
reset();z(True,0);shift(True);assert not z(True,4);assert s.poll()=='';z(False)
reset();z(True);z(False);assert s.poll(toggle=True)=='press';z(True);z(False)
assert s.poll(recording=True,toggle=True)=='press'
reset();z(True);shift(False);shift(True);assert s.poll()=='';assert z(True,4);z(False)
reset();z(True);z(False);z(True,0);shift(True);assert s.poll()=='';z(False)
reset();z(True);now[0]+=.3;assert s.poll()=='';z(False)
reset();assert not z(True,injected=True);assert s.poll()==''
reset();z(True);s.disable();assert z(True) is True;z(False);assert not z(True,0);z(False,0)
reset();z(True);z(False);z(True);z(False);assert s.poll(toggle=True)=='lost'
reset();z(True);assert s.poll()=='press';s.finish();z(False);assert s.poll(recording=True)==''
print('PASS prototype edge ordering, repeat suppression, stale holds, rapid toggle, cancellation and overflow')
