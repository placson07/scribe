from pathlib import Path
import os, tempfile, ctypes, types
import keys13 as keys, controls14 as controls

# The actual Windows hotkey registration is exercised separately from deterministic state-machine tests.
with tempfile.TemporaryDirectory() as directory:
    keys.config=Path(directory)/'new'/'preferences.json'
    keys.default={'mods':2,'key':117,'phrase':''}
    actual=keys.configure()
    assert not actual.get('conflict')
    result=keys.configure({'mods':2,'key':117,'phrase':'test phrase'})
    assert keys.config.exists() and result['settings']['phrase']=='test phrase'
    assert keys.pause(True)['paused']
    assert not keys.pause(False)['paused']
    assert keys.pause(True)['paused']
print('PASS native hotkey register, fresh profile save, pause/unregister, resume/register')

class Windows:
    def __init__(self):self.held=set();self.messages=[]
    def GetAsyncKeyState(self,k):return 32768 if k in self.held else 0
    def PeekMessageW(self,msg,*args):
        if not self.messages:return 0
        dst=ctypes.cast(msg,ctypes.POINTER(keys.w.MSG)).contents
        dst.message=786;dst.wParam=keys.ident;dst.time=self.messages.pop(0);return 1
    def TranslateMessage(self,*args):pass
    def DispatchMessageW(self,*args):pass
w=Windows()
keys.u=w;keys.k=types.SimpleNamespace(GetTickCount=lambda:1000)
keys.capture=lambda:('fixture',)
keys.binding=dict(mods=4,key=90,phrase='')
keys.paused=False
def take(held,notify=False,local=True,toggle=False):
    w.held=set(held)
    if notify:w.messages.append(990)
    return keys.poll(local,False,toggle)['event']
assert take([16,90],True)=='press'
assert take([16,90])==''
assert take([16])=='release'
assert take([])==''
assert take([16,90])=='press' # lost notification
assert take([90])=='release'
assert take([])==''
assert take([],True,toggle=True)=='press' # tap already released
assert take([],toggle=True)=='release'
keys.tracking=True;keys.paused=True
assert take([27])=='cancel'
keys.paused=False;keys.tracking=False
print('PASS release orders, lost notifications, fast toggle tap, no hold auto-repeat, paused Escape')

class FakeRegistry:
    HKEY_CURRENT_USER=1;KEY_SET_VALUE=2;REG_SZ=1
    def __init__(self):self.data={}
    def OpenKey(self,*a):return self
    def CreateKeyEx(self,*a):return self
    def __enter__(self):return self
    def __exit__(self,*a):pass
    def QueryValueEx(self,node,key):
        if key not in self.data:raise FileNotFoundError()
        return self.data[key],1
    def SetValueEx(self,node,key,reserved,kind,value):self.data[key]=value
    def DeleteValue(self,node,key):del self.data[key]
controls.winreg=FakeRegistry()
os.environ.pop('NOVA_TEST',None);os.environ.pop('NOVA_REPLAY',None);os.environ['NOVA_EXE']=r'C:\Lab Folder\Nova.exe'
with tempfile.TemporaryDirectory() as directory:
    controls.init(Path(directory))
    assert not controls.autostart()
    controls.save(dict(**controls.defaults,startup=True))
    assert controls.autostart()
    assert controls.winreg.data[controls.name]=='"C:\\Lab Folder\\Nova.exe" --tray'
    controls.save(dict(**controls.defaults,startup=False))
    assert not controls.autostart()
    controls.winreg.data[controls.name]=r'"C:\Lab Folder\Nova-1.3.exe" --tray'
    assert controls.autostart()
    controls.save(dict(**controls.defaults,startup=True))
    assert controls.winreg.data[controls.name]==r'"C:\Lab Folder\Nova.exe" --tray'
    controls.winreg.data[controls.name]='foreign command'
    try:controls.save(dict(**controls.defaults,startup=True));raise AssertionError()
    except ValueError:pass
    assert controls.winreg.data[controls.name]=='foreign command'
print('PASS simulated startup registration, opt-out and foreign-entry protection')


