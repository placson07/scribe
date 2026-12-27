import ctypes as c,ctypes.wintypes as w,sys,os
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent));import keys21 as keys
u,k,a=keys.u,keys.k,keys.a;pid=w.DWORD();u.GetWindowThreadProcessId(u.GetForegroundWindow(),c.byref(pid));proc=k.OpenProcess(0x1000,False,pid)
if not proc:print('BLOCKED process handle');sys.exit()
token=w.HWND()
try:
 buf=c.create_unicode_buffer(1024);size=w.DWORD(1024);ok=k.QueryFullProcessImageNameW(proc,0,buf,c.byref(size));p=Path(buf.value).resolve()
 open_token=bool(a.OpenProcessToken(proc,8,c.byref(token)));elevated=w.DWORD();n=w.DWORD();read_token=bool(open_token and a.GetTokenInformation(token,20,c.byref(elevated),4,c.byref(n)))
 print({'path_available':bool(ok),'name_is_notepad':p.name.lower()=='notepad.exe','system32':p.parent==Path(os.environ['WINDIR'])/'System32','windowsapps':p.is_relative_to(Path(os.environ['ProgramFiles'])/'WindowsApps'),'package_name_match':p.parent.parent.name.lower().startswith('microsoft.windowsnotepad_'),'token_opened':open_token,'token_read':read_token,'elevated':bool(elevated.value) if read_token else None})
finally:
 if token.value:k.CloseHandle(token)
 k.CloseHandle(proc)
