"""Session-scoped hotkey. Only a validated plain editor may receive text."""
import ctypes as c,ctypes.wintypes as w,os,json,re,time,threading
from pathlib import Path
from hotkey_state21 import ShortcutState
special=ShortcutState()
u=c.windll.user32;k=c.windll.kernel32;a=c.windll.advapi32
H=w.HWND;P=c.c_void_p
u.GetForegroundWindow.restype=H
u.GetWindowLongW.argtypes=[H,c.c_int]
u.GetWindowThreadProcessId.argtypes=[H,c.POINTER(w.DWORD)]
u.GetClassNameW.argtypes=[H,w.LPWSTR,c.c_int]
u.CreateWindowExW.restype=H
u.CreateWindowExW.argtypes=[w.DWORD,w.LPCWSTR,w.LPCWSTR,w.DWORD,c.c_int,c.c_int,c.c_int,c.c_int,H,H,H,P]
u.SendMessageTimeoutW.argtypes=[H,w.UINT,c.c_size_t,P,w.UINT,w.UINT,c.POINTER(c.c_size_t)]
k.OpenProcess.restype=H
k.CloseHandle.argtypes=[H]
k.QueryFullProcessImageNameW.argtypes=[H,w.DWORD,w.LPWSTR,c.POINTER(w.DWORD)]
a.OpenProcessToken.argtypes=[H,w.DWORD,c.POINTER(H)]
a.GetTokenInformation.argtypes=[H,c.c_int,P,w.DWORD,c.POINTER(w.DWORD)]
class GUI(c.Structure):
    _fields_=[('size',w.DWORD),('flags',w.DWORD),('active',H),('focus',H),('capture',H),('menu',H),('move',H),('caret',H),('rect',w.RECT)]
def verified(pid):
    proc=k.OpenProcess(0x1000,False,pid)
    if not proc:return False
    token=H()
    try:
        path=c.create_unicode_buffer(1024);size=w.DWORD(1024)
        if not k.QueryFullProcessImageNameW(proc,0,path,c.byref(size)):return False
        p=Path(path.value).resolve()
        if os.getenv('NOVA_PAD_PID')==str(pid) and p==Path(__file__).with_name('pad.exe').resolve():return True
        if p.name.lower()!='notepad.exe':return False
        if p.parent!=Path(os.environ['WINDIR'])/'System32' and not (p.is_relative_to(Path(os.environ['ProgramFiles'])/'WindowsApps') and p.parent.parent.name.lower().startswith('microsoft.windowsnotepad_')):return False
        if not a.OpenProcessToken(proc,8,c.byref(token)):return False
        elevated=w.DWORD();n=w.DWORD()
        return bool(a.GetTokenInformation(token,20,c.byref(elevated),4,c.byref(n)) and not elevated.value)
    finally:
        if token.value:k.CloseHandle(token)
        k.CloseHandle(proc)
def send(hwnd,msg,x=0,y=None):
    result=c.c_size_t()
    if not u.SendMessageTimeoutW(hwnd,msg,x,y,2,150,c.byref(result)):raise OSError()
    return result.value
def _utf16_index(value, offset):
    """Convert a Windows UTF-16 caret offset to a Python character index."""
    encoded=value.encode('utf-16-le',errors='strict')
    if offset<0 or offset*2>len(encoded):raise ValueError('invalid caret')
    return len(encoded[:offset*2].decode('utf-16-le',errors='strict'))
def capture():
    try:
        top=u.GetForegroundWindow();pid=w.DWORD();g=GUI();g.size=c.sizeof(g)
        thread=u.GetWindowThreadProcessId(top,c.byref(pid))
        if not thread or not u.GetGUIThreadInfo(thread,c.byref(g)) or not g.focus or g.active!=top:return
        h=g.focus;other=w.DWORD();u.GetWindowThreadProcessId(h,c.byref(other))
        if pid.value!=other.value or not verified(pid.value):return
        name=c.create_unicode_buffer(80);u.GetClassNameW(h,name,80)
        if name.value.lower() not in ('edit','richeditd2dpt','richedit50w'):return
        if u.GetWindowLongW(h,-16)&(0x20|0x800|0x8000000):return
        length=send(h,14)
        if length>32768:return
        buf=c.create_unicode_buffer(length+1);send(h,13,length+1,buf)
        sel=send(h,176);x=sel&65535;y=sel>>16
        value=buf.value
        if x!=y or x>length or len(value.encode('utf-16-le'))//2!=length:return
        # Revalidate after the blocking Win32 reads: focus may have moved while
        # the editor was responding, even if the initial snapshot was valid.
        again=GUI();again.size=c.sizeof(again);pid2=w.DWORD();focus_pid=w.DWORD()
        top2=u.GetForegroundWindow();thread2=u.GetWindowThreadProcessId(top2,c.byref(pid2))
        if top2!=top or thread2!=thread or pid2.value!=pid.value or not u.GetGUIThreadInfo(thread2,c.byref(again)):return
        if again.active!=top or again.focus!=h:return
        u.GetWindowThreadProcessId(h,c.byref(focus_pid))
        if focus_pid.value!=pid.value or u.GetWindowLongW(h,-16)&(0x20|0x800|0x8000000):return
        return top,pid.value,h,value,_utf16_index(value,x)
    except (OSError,ValueError):return
def insert(target,text,deadline=None):
    if not target or not text or '\x00' in text or capture()!=target:return False
    _,_,h,old,x=target
    try:
        buffer=c.create_unicode_buffer(text)
        if dest is not target or (deadline is not None and time.time()>=deadline):return False
        send(h,194,1,buffer)
        now=capture()
        return bool(now and now[:3]==target[:3] and now[3]==old[:x]+text+old[x:])
    except OSError:return False
config=Path(os.environ['LOCALAPPDATA'])/'NovaPhase11'/'preferences.json'
default={'mods':4,'key':90,'phrase':'','double':17}
_registered=False
_dbl_lock=threading.Lock()
_dbl={'ctrl':False,'dirty':False,'last_up':0.0,'fire':False,'stop':False}
binding=None;ident=612;down=False;dest=None;popup=None;external=False;previous_chord=False
# WH_KEYBOARD_LL consumes only repeats belonging to a registered shortcut hold.
# The first keydown reaches RegisterHotKey, and physical keyup always passes.
_hook=None
_hook_callback=None
_hook_thread=None
_hook_ready=threading.Event()
_hook_state={'binding':None,'armed':False,'down':False,'error':None,'enabled':False}
class KeyboardEvent(c.Structure):
    _fields_=[('vkCode',w.DWORD),('scanCode',w.DWORD),('flags',w.DWORD),('time',w.DWORD),('extra',c.c_size_t)]
HOOKPROC=c.WINFUNCTYPE(c.c_ssize_t,c.c_int,w.WPARAM,w.LPARAM)
def _is_special(value):
    return bool(value and value['mods']==4 and (value['key']==90 or
        (value['key']==89 and os.environ.get('NOVA_HOOK_TEST') and os.environ.get('NOVA_TEST'))))
u.SetWindowsHookExW.argtypes=[c.c_int,HOOKPROC,H,w.DWORD]
u.SetWindowsHookExW.restype=H
u.CallNextHookEx.argtypes=[H,c.c_int,w.WPARAM,w.LPARAM]
u.CallNextHookEx.restype=c.c_ssize_t
u.UnhookWindowsHookEx.argtypes=[H]
u.PostThreadMessageW.argtypes=[w.DWORD,w.UINT,w.WPARAM,w.LPARAM]
k.GetCurrentThreadId.restype=w.DWORD
k.GetModuleHandleW.argtypes=[w.LPCWSTR]
k.GetModuleHandleW.restype=H

def _keyboard_event(vk,is_down,mods,injected=False):
    binding=_hook_state['binding']
    if talk_mode!='hold':return False
    if _is_special(binding):
        return special.event(vk,is_down,mods,injected)
    if injected or not binding or vk!=binding['key']:return False
    if not is_down:
        _hook_state['down']=False
        _hook_state['armed']=False
        return False
    was_down=_hook_state['down']
    _hook_state['down']=True
    if not was_down and _hook_state['enabled'] and mods==binding['mods']:
        _hook_state['armed']=True
        return False
    return was_down and _hook_state['armed']

def _hook_loop():
    global _hook,_hook_callback
    _hook_state['thread']=k.GetCurrentThreadId()
    @HOOKPROC
    def callback(code,message,param):
        if code>=0 and message in (0x100,0x101,0x104,0x105):
            event=c.cast(param,c.POINTER(KeyboardEvent)).contents
            mods=sum(bit for bit,vk in ((1,18),(2,17),(4,16),(8,91),(8,92)) if u.GetAsyncKeyState(vk)&32768)
            is_down=message in (0x100,0x104)
            if event.vkCode in (160,161):
                other=161 if event.vkCode==160 else 160
                if is_down or u.GetAsyncKeyState(other)&32768:mods|=4
                else:mods &= ~4
            elif event.vkCode==16:
                if is_down:mods|=4
                else:mods &= ~4
            if _keyboard_state_special() and event.vkCode in (162,163,17,164,165,18,91,92):
                bit=2 if event.vkCode in (162,163,17) else 1 if event.vkCode in (164,165,18) else 8
                if is_down:mods|=bit
                else:mods &= ~bit
            injected=bool(event.flags&0x10) and not bool(os.environ.get('NOVA_HOOK_TEST') and os.environ.get('NOVA_TEST'))
            _note_double(event.vkCode,is_down,mods,injected)
            if _keyboard_event(event.vkCode,is_down,mods,injected):
                return 1
        return u.CallNextHookEx(_hook,code,message,param)
    _hook_callback=callback
    _hook=u.SetWindowsHookExW(13,callback,k.GetModuleHandleW(None),0)
    if not _hook:_hook_state['error']='Keyboard shortcut protection unavailable'
    _hook_ready.set()
    if _hook:
        msg=w.MSG()
        while u.GetMessageW(c.byref(msg),None,0,0)>0:
            u.TranslateMessage(c.byref(msg));u.DispatchMessageW(c.byref(msg))
        u.UnhookWindowsHookEx(_hook);_hook=None

def install_hook():
    global _hook_thread
    if _hook_thread and _hook_thread.is_alive():return not bool(_hook_state['error'])
    _hook_ready.clear();_hook_state['error']=None
    _hook_thread=threading.Thread(target=_hook_loop,daemon=True)
    _hook_thread.start()
    if not _hook_ready.wait(3):return False
    return not bool(_hook_state['error'])

def uninstall_hook():
    if _hook_thread and _hook_thread.is_alive():
        u.PostThreadMessageW(_hook_state.get('thread',0),0x12,0,0)
        _hook_thread.join(timeout=2)

def _double_keys():
    wanted=17
    return (17,162,163),2

def _clear_double():
    with _dbl_lock:
        _dbl.update(ctrl=False,dirty=False,last_up=0.0,fire=False,stop=False)

def _note_double(vk,is_down,mods,injected=False):
    """Two taps close together start a take. One later tap of the same key ends it."""
    if injected or talk_mode!='double':return
    keys,bit=_double_keys()
    with _dbl_lock:
        if vk in keys:
            if is_down:
                if not _dbl['ctrl']:
                    _dbl['ctrl']=True
                    _dbl['dirty']=bool(mods&~bit) if bit else bool(mods)
            elif _dbl['ctrl']:
                clean=not _dbl['dirty']
                _dbl['ctrl']=False
                if clean:
                    now=time.monotonic()
                    if tracking:
                        _dbl['stop']=True
                        _dbl['last_up']=0.0
                    elif now-_dbl['last_up']<=0.5:
                        _dbl['fire']=True
                        _dbl['last_up']=0.0
                    else:
                        _dbl['last_up']=now
        elif is_down and vk not in (16,160,161,17,162,163,18,164,165,91,92):
            _dbl['dirty']=True

def _consume_double():
    with _dbl_lock:
        fired=_dbl['fire'];stop=_dbl['stop']
        _dbl['fire']=False;_dbl['stop']=False
        return fired,stop

def _double_event():
    fired,stop=_consume_double()
    if stop and tracking:return 'stop'
    if fired and not tracking:return 'double'
    return ''

def configure(value=None):
    global binding,ident,_registered
    first=value is None
    if first:value=json.loads(config.read_text('utf8')) if config.exists() else default
    mods=value['mods'];key=value['key'];phrase=value['phrase'].strip()
    double_key=17
    migrate=first and mods in (3,5,6,7)
    if migrate:mods,key=default['mods'],default['key']
    if mods not in (0,1,2,4) or (mods==0 and key not in range(112,123)) or (mods==4 and key!=90 and key not in range(112,123) and not _is_special(dict(mods=mods,key=key))) or key not in [32,*range(48,58),*range(65,91),*range(112,123)] or len(phrase)>60 or not phrase.isprintable() and phrase:raise ValueError()
    value=dict(mods=mods,key=key,phrase=phrase,double=double_key)
    change=not binding or (mods,key)!=(binding['mods'],binding['key'])
    if _hook_state['armed'] or special.held():raise RuntimeError('Release shortcut before changing it')
    use_hook=_is_special(value)
    new=1225-ident
    registered_now=False
    # The hook lets the first Shift+Z through and eats only the repeats. RegisterHotKey
    # is what stops that first letter reaching the focused app. Skipping it types Z.
    if change and talk_mode!='double' and not u.RegisterHotKey(None,new,mods|16384,key):
        return dict(conflict=True,settings=binding or value)
    if change and talk_mode!='double':registered_now=True
    try:
        if not first or migrate:
            config.parent.mkdir(parents=True,exist_ok=True)
            tmp=config.with_suffix('.tmp');tmp.write_text(json.dumps(value),'utf8');os.replace(tmp,config)
    except Exception:
        if registered_now:u.UnregisterHotKey(None,new)
        raise
    if change and _registered:
        u.UnregisterHotKey(None,ident)
        _registered=False
    if registered_now:
        ident=new
        _registered=True
    binding=value
    hold_on=talk_mode!='double'
    _hook_state.update(binding=value,enabled=hold_on and not use_hook,armed=False,down=bool(u.GetAsyncKeyState(value['key'])&32768))
    if use_hook and hold_on:special.configure(value,bool(u.GetAsyncKeyState(key)&32768))
    else:special.disable()
    if not install_hook():
        if _registered:u.UnregisterHotKey(None,ident);_registered=False
        binding=None;_hook_state.update(binding=None,enabled=False)
        return dict(conflict=True,settings=value,hook_error=True)
    return dict(settings=value)
def close():
    global popup,down
    if popup:u.DestroyWindow(H(popup));popup=None
    down=False
def indicator():
    global popup
    popup=u.CreateWindowExW(0x08000088,'STATIC','Nova   •   Listening     /     Esc cancels',0x80000000|1|0x200,(u.GetSystemMetrics(0)-340)//2,35,340,48,None,None,None,None)
    if not popup:raise OSError()
    u.ShowWindow(H(popup),4);u.UpdateWindow(H(popup))
def chord():
    if not binding or not u.GetAsyncKeyState(binding["key"])&32768:return False
    mods=sum(bit for bit,vk in ((1,18),(2,17),(4,16),(8,91),(8,92)) if u.GetAsyncKeyState(vk)&32768)
    return mods==binding["mods"]
paused=False
tracking=False
talk_mode='hold'
def pause(on):
    global paused,binding,_registered
    if paused==on:return dict(paused=paused)
    if on:
        if _registered and not u.UnregisterHotKey(None,ident):raise OSError()
        _registered=False
        binding=None;_hook_state['enabled']=False;special.disable();paused=True;close()
    else:
        result=configure()
        if result.get('conflict'):return dict(conflict=True,paused=True)
        paused=False
    return dict(paused=paused)
def _keyboard_state_special():
    return _is_special(binding)
def flush():
    if _keyboard_state_special():special.finish()
def manual_start():
    if _keyboard_state_special() and not down:special.manual_start()
def _sync_mode():
    global _registered
    if paused or not binding:return
    if talk_mode=='double':
        if _registered:
            u.UnregisterHotKey(None,ident)
            _registered=False
        special.disable()
        _hook_state['enabled']=False
        return
    _clear_double()
    if _is_special(binding):
        if not special.enabled:special.configure(binding,bool(u.GetAsyncKeyState(binding['key'])&32768))
        _hook_state['enabled']=False
        if not _registered and u.RegisterHotKey(None,ident,binding['mods']|16384,binding['key']):
            _registered=True
        return
    _hook_state['enabled']=True
    if not _registered and u.RegisterHotKey(None,ident,binding['mods']|16384,binding['key']):
        _registered=True

def poll(local=False,review=False,toggle=False):
    global down,dest,external,previous_chord
    if paused:return dict(event='cancel' if tracking and u.GetAsyncKeyState(27)&32768 else '')
    _sync_mode()
    use_double=talk_mode=='double'
    if not use_double:_consume_double()
    if _keyboard_state_special():
        m=w.MSG()
        while u.PeekMessageW(c.byref(m),None,0,0,1):
            if m.message!=786:u.TranslateMessage(c.byref(m));u.DispatchMessageW(c.byref(m))
        if not tracking and not down and not use_double:special.ready()
        event='' if use_double else special.poll(recording=tracking,toggle=toggle or (tracking and not down))
        if event=='press':
            if not tracking:
                dest=None if review or local else capture()
                external=dest is not None
            down=True
        elif event=='release':close()
        if tracking and external and dest and capture()!=dest:dest=None
        if tracking and u.GetAsyncKeyState(27)&32768:event='cancel';close()
        if down and not event and not chord():event='release';close()
        if use_double and not event:
            kind=_double_event()
            if kind=='double':
                if not tracking:
                    dest=None if review or local else capture()
                    external=dest is not None
                event='double'
            elif kind:
                event=kind
        return dict(event=event,external=external,trailing=bool(u.GetAsyncKeyState(binding['key'])&32768))
    m=w.MSG();event=''
    if use_double and not event:
        kind=_double_event()
        if kind=='double':
            if not tracking:
                dest=None if review or local else capture()
                external=dest is not None
            event='double'
        elif kind:
            event=kind
    held=bool(binding and u.GetAsyncKeyState(binding['key'])&32768)
    pressed=chord()
    fresh=pressed and not previous_chord
    previous_chord=pressed
    while u.PeekMessageW(c.byref(m),None,0,0,1):
        if not use_double and binding and m.message==786 and m.wParam==ident and not down and (chord() or toggle) and (k.GetTickCount()-m.time)&0xffffffff < 250:
            if not tracking:
                dest=None if review or local else capture()
                external=dest is not None
            down=True;event='press'
        else:u.TranslateMessage(c.byref(m));u.DispatchMessageW(c.byref(m))
    if not use_double and local and fresh and not down and pressed:
        if not tracking:dest=None;external=False
        down=True;event='press'
    if tracking and external and dest and capture()!=dest:dest=None
    if tracking and u.GetAsyncKeyState(27)&32768:event='cancel';close()
    if down and not event:
        if u.GetAsyncKeyState(27)&32768:event='cancel'
        elif not chord():event='release'
        if event:close()
    return dict(event=event,external=external,trailing=held)
