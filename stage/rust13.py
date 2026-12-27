from pathlib import Path
src=Path('work/handy/nova/src/main.rs')
s=Path('work/prev12/src/main.rs').read_text()
s=s.replace('async fn call(cmd:String)','async fn call(app:tauri::AppHandle,cmd:String)').replace('    if cmd=="demo"', '''    if let Some(s)=cmd.strip_prefix("native:"){return native(&app,s)}
    if cmd=="demo"''')
s=s.replace('fn GetLastError()->u32;', '''fn GetLastError()->u32;
    fn CreateEventW(attrs:*const u8,manual:i32,state:i32,name:*const u16)->*mut u8;
    fn WaitForSingleObject(h:*mut u8,ms:u32)->u32;
    fn SetEvent(h:*mut u8)->i32;''')
s=s.replace('if handle.is_null() || GetLastError()==183 {return}',r'''if handle.is_null() || GetLastError()==183 {
          let name:Vec<u16>=(if std::env::var_os("NOVA_TEST").is_some(){"Local\\NovaRevealTest13\0"}else{"Local\\NovaReveal13\0"}).encode_utf16().collect();
          let h=CreateEventW(std::ptr::null(),0,0,name.as_ptr());if !h.is_null(){SetEvent(h);}return
        }''')
s=s.replace('home.join("speech12.py")','home.join("speech13.py")').replace('    tauri::Builder::default().invoke_handler', '''    std::env::set_var("NOVA_EXE",std::env::current_exe().unwrap());
    tauri::Builder::default().setup(desktop)
    .on_window_event(|w,e|{
        if let tauri::WindowEvent::CloseRequested{api,..}=e{
          if std::env::var_os("NOVA_TEST").is_none() || std::env::var_os("NOVA_TEST_TRAY").is_some(){
            api.prevent_close();let _=w.hide();
          }
        }
    }).invoke_handler''')
s=s.replace('--disable-background-networking','--disable-background-timer-throttling --disable-renderer-backgrounding --disable-backgrounding-occluded-windows --disable-background-networking')
src.write_text(s+Path('work/desktop13.rs').read_text('utf8'),'utf8')
