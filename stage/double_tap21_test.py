"""Regression: double-tapping Ctrl starts dictation and does not type a letter."""
import os, sys, tempfile, time, tkinter as tk
from pathlib import Path
sys.path.insert(0, 'work')
with tempfile.TemporaryDirectory(prefix='nova-double-') as td:
    os.environ['NOVA_TEST'] = str(Path(td) / 'report.json')
    os.environ['NOVA_HOOK_TEST'] = '1'
    import keys21 as k
    k.config = Path(td) / 'keys.json'
    k.talk_mode = 'double'
    root = tk.Tk()
    root.title('Nova double-tap test')
    root.geometry('300x80+120+120')
    entry = tk.Entry(root)
    entry.pack()
    root.update()
    entry.focus_force()
    root.update()
    if k.configure({'mods': 4, 'key': 90, 'phrase': '', 'double': 17}).get('conflict'):
        root.destroy()
        raise RuntimeError('Could not install the shortcut hook')
    owned = set()

    def pump():
        time.sleep(.05)
        root.update()

    def kd(v):
        k.u.keybd_event(v, 0, 0, 0)
        owned.add(v)
        pump()

    def ku(v):
        if v in owned:
            k.u.keybd_event(v, 0, 2, 0)
            owned.discard(v)
        pump()

    def tap(v):
        kd(v)
        ku(v)

    try:
        entry.delete(0, 'end')
        tap(162)
        assert k.poll(local=True)['event'] not in ('double', 'stop')
        tap(162)
        assert k.poll(local=True)['event'] == 'double', 'Left Ctrl twice did not start dictation'
        assert 'c' not in entry.get().lower()
        k.tracking = True
        tap(162)
        assert k.poll(local=True)['event'] == 'stop', 'One Ctrl press did not stop dictation'
        k.tracking = False
        k._consume_double()
        tap(162)
        kd(67)
        ku(67)
        ku(162)
        assert k.poll(local=True)['event'] not in ('double', 'stop'), 'Ctrl plus another key must not count as a tap'
        print('PASS double Ctrl starts dictation, one Ctrl stops it, and Ctrl+C does not')
    finally:
        for v in tuple(owned):
            ku(v)
        k.u.UnregisterHotKey(None, k.ident)
        k._registered = False
        k.uninstall_hook()
        root.destroy()
