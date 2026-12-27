import ctypes as c,ctypes.wintypes as w,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
import keys21 as keys
u=keys.u; top=u.GetForegroundWindow();pid=w.DWORD();g=keys.GUI();g.size=c.sizeof(g)
thread=u.GetWindowThreadProcessId(top,c.byref(pid));ok=bool(thread and u.GetGUIThreadInfo(thread,c.byref(g)))
if not ok: print({'foreground_thread':bool(thread),'gui_info':False});sys.exit()
other=w.DWORD();u.GetWindowThreadProcessId(g.focus,c.byref(other));name=c.create_unicode_buffer(80)
if g.focus:u.GetClassNameW(g.focus,name,80)
print({'gui_info':True,'same_active':g.active==top,'focused_handle':bool(g.focus),'same_pid':pid.value==other.value,'verified_process':keys.verified(pid.value),'focused_class':name.value,'edit_style':hex(u.GetWindowLongW(g.focus,-16)&(0x20|0x800|0x8000000)) if g.focus else None})
