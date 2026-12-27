"""Exercise the actual Windows hook in an isolated test-only Shift+Y editor."""
import os,sys,tempfile,time,tkinter as tk
from pathlib import Path
sys.path.insert(0,'work')
with tempfile.TemporaryDirectory(prefix='nova-hook-') as td:
    os.environ['NOVA_TEST']=str(Path(td)/'report.json');os.environ['NOVA_HOOK_TEST']='1'
    import keys21 as k
    k.config=Path(td)/'keys.json'
    root=tk.Tk();root.title('Nova shortcut test');root.geometry('300x80+100+100')
    entry=tk.Entry(root);entry.pack();root.update();entry.focus_force();root.update()
    if root.focus_get()!=entry:
        root.destroy();raise RuntimeError('Could not focus isolated test field')
    if k.configure({'mods':4,'key':89,'phrase':''}).get('conflict'):
        root.destroy();raise RuntimeError('Isolated test shortcut unavailable')
    k.u.GetAncestor.argtypes=[k.H,k.w.UINT];k.u.GetAncestor.restype=k.H
    top=k.u.GetAncestor(root.winfo_id(),2)
    if any(k.u.GetAsyncKeyState(v)&32768 for v in (16,17,18,89,91,92)):
        raise RuntimeError('A test key or modifier is already held')
    owned=set()
    def pump():time.sleep(.06);root.update()
    def kd(v):
        if k.u.GetForegroundWindow()!=top or root.focus_get()!=entry:
            raise RuntimeError('Isolated test field lost focus')
        k.u.keybd_event(v,0,0,0);owned.add(v)
    def ku(v):
        if v in owned:k.u.keybd_event(v,0,2,0);owned.discard(v)
    try:
        kd(16);kd(89);pump();assert k.poll(local=True)['event']=='press'
        k.tracking=True
        kd(89);kd(89);pump();assert entry.get()==''
        ku(16);pump();assert k.poll(local=True)['event']=='release'
        kd(89);kd(89);pump();assert entry.get()==''
        ku(89);pump();k.tracking=False;k.flush()
        kd(89);ku(89);pump();assert entry.get().lower()=='y'
        print('PASS Windows hook: owned editor, modifier-first hold, repeats after modifier release, fresh ordinary typing')
    finally:
        for v in tuple(owned):ku(v)
        k.u.UnregisterHotKey(None,k.ident);k.uninstall_hook();root.destroy()
