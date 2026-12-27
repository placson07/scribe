import ctypes as c,ctypes.wintypes as w,subprocess,json
k=c.WinDLL('kernel32',use_last_error=True);a=c.WinDLL('advapi32',use_last_error=True)
k.OpenProcess.argtypes=[w.DWORD,w.BOOL,w.DWORD];k.OpenProcess.restype=w.HANDLE;k.CloseHandle.argtypes=[w.HANDLE]
a.OpenProcessToken.argtypes=[w.HANDLE,w.DWORD,c.POINTER(w.HANDLE)]
a.GetTokenInformation.argtypes=[w.HANDLE,w.DWORD,c.c_void_p,w.DWORD,c.POINTER(w.DWORD)]
q="Get-CimInstance Win32_Process | Where-Object { $_.Name -in @('notepad.exe','explorer.exe') } | Select-Object Name,ProcessId,ParentProcessId | ConvertTo-Json -Compress"
r=subprocess.run(['powershell','-NoProfile','-Command',q],capture_output=True,text=True,creationflags=subprocess.CREATE_NO_WINDOW);items=json.loads(r.stdout or '[]');items=items if isinstance(items,list) else [items]
for i in items:
 h=k.OpenProcess(0x1000,False,i['ProcessId']);t=w.HANDLE();v=w.DWORD();n=w.DWORD();ok=bool(h and a.OpenProcessToken(h,8,c.byref(t)) and a.GetTokenInformation(t,20,c.byref(v),4,c.byref(n)))
 print({'name':i['Name'],'pid':i['ProcessId'],'parent':i['ParentProcessId'],'elevated':bool(v.value) if ok else None})
 if t:k.CloseHandle(t)
 if h:k.CloseHandle(h)
