from hotkey_state21 import ShortcutState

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
s.capacity=64
reset();z(True);z(False);z(True);z(False);assert s.poll(toggle=True)==''
reset();z(True);assert s.poll(toggle=True)=='press';z(False);now[0]+=2;z(True);z(False);assert s.poll(recording=True,toggle=True)=='press'
reset();z(True);assert s.poll()=='press';s.event(160,False,4);assert s.poll(recording=True)=='';s.event(161,False,0);assert s.poll(recording=True)=='release';z(False,0)
reset();s.finish();z(True);assert s.poll()=='';assert z(True);z(False);s.ready();z(True);assert s.poll()=='press';z(False)
reset();z(True);assert s.poll()=='press';z(False);assert s.poll(recording=True)=='release'
reset();s.manual_start();s.event(27,True,0);assert s.poll(recording=True,toggle=True)=='cancel'
reset();z(True);z(False);now[0]+=.3;z(True);z(False);assert s.poll(toggle=True)=='press'
reset();z(True);s.event(27,True,4);assert s.poll()=='';z(False)
reset();z(True);assert s.poll()=='press';z(False);s.event(27,True,4);assert s.poll(recording=True)=='cancel'
reset();z(True);assert s.poll(toggle=True)=='press';z(False);z(True);s.event(27,True,4);assert s.poll(recording=True,toggle=True)=='cancel';z(False)
reset();z(True);assert s.poll()=='press';s.event(27,True,4);s.capacity=1;z(False);z(True);z(False);assert s.poll(recording=True)=='cancel';s.capacity=64
print('PASS shortcut order, repeats, dual Shift, toggle pairs, startup stop, lifecycle gate and overflow')
