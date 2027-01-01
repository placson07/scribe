"""Hold Shift+Z must start dictation without typing Z into the focused app."""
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
    k.u.GetAncestor.argtypes=[k.H,k.w.UINT];k.u.GetAncestor.restype=k.H
    top=k.u.GetAncestor(root.winfo_id(),2)
    owned=set()
    def pump():time.sleep(.06);root.update()
    def focus():
        root.lift();root.attributes('-topmost',True);entry.focus_force();root.update()
        root.attributes('-topmost',False);root.update()
    def kd(v):
        if k.u.GetForegroundWindow()!=top or root.focus_get()!=entry:
            focus()
        if k.u.GetForegroundWindow()!=top or root.focus_get()!=entry:
            raise RuntimeError('Isolated test field lost focus')
        k.u.keybd_event(v,0,0,0);owned.add(v)
    def ku(v):
        if v in owned:k.u.keybd_event(v,0,2,0);owned.discard(v)
    def hold(key,letter):
        """Regression: the hold chord must not insert its letter. A later plain press still types."""
        focus();entry.delete(0,'end')
        if any(k.u.GetAsyncKeyState(v)&32768 for v in (16,17,18,key,91,92)):
            raise RuntimeError('A test key or modifier is already held')
        if k.configure({'mods':4,'key':key,'phrase':''}).get('conflict') or not k._registered:
            raise RuntimeError('Shift+%s was not registered, so the letter would be typed'%letter.upper())
        try:
            kd(16);kd(key);pump()
            assert k.poll(local=True)['event']=='press'
            assert entry.get()=='', 'Shift+%s typed %r on the first press'%(letter.upper(),entry.get())
            k.tracking=True
            kd(key);kd(key);pump()
            assert entry.get()=='', 'Shift+%s typed %r on repeat'%(letter.upper(),entry.get())
            ku(16);pump();assert k.poll(local=True)['event']=='release'
            kd(key);kd(key);pump()
            assert entry.get()=='', 'Shift+%s typed %r after Shift was released'%(letter.upper(),entry.get())
            ku(key);pump();k.tracking=False;k.flush()
            kd(key);ku(key);pump();assert entry.get().lower()==letter
        finally:
            for v in tuple(owned):ku(v)
            k.u.UnregisterHotKey(None,k.ident);k._registered=False
    try:
        hold(89,'y')
        hold(90,'z')
        print('PASS Windows hook: Shift+Z and Shift+Y do not type during hold, and a later plain letter still types')
    finally:
        for v in tuple(owned):ku(v)
        k.u.UnregisterHotKey(None,k.ident);k.uninstall_hook();root.destroy()
