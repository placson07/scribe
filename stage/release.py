from pathlib import Path
p=Path('work/handy/nova/src/main.rs')
s=p.read_text('utf8').replace('fn main(){',r'''#[link(name="kernel32")]
extern "system" {
    fn CreateMutexW(attrs:*const u8,own:i32,name:*const u16)->*mut u8;
    fn GetLastError()->u32;
}
fn main(){
    let mutex:Vec<u16>="Local\\NovaLabPhase11\0".encode_utf16().collect();
    unsafe{
        let handle=CreateMutexW(std::ptr::null(),0,mutex.as_ptr());
        if handle.is_null() || GetLastError()==183 {return}
    }
    if std::env::var_os("NOVA_TEST").is_none(){
        let home=std::path::Path::new(env!("CARGO_MANIFEST_DIR")).parent().unwrap().parent().unwrap();
        std::env::set_var("NOVA_WORKER",home.join("speech.py"));
        std::env::set_var("NOVA_PY",home.parent().unwrap().parent().unwrap().join("wja/work/bench/Scripts/python.exe"));
        std::env::set_var("WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS",r#"--disable-background-networking --disable-component-update --disable-sync --host-resolver-rules="MAP * ~NOTFOUND""#);
    }''')
p.write_text(s,'utf8')
p=Path('work/handy/nova/ui/app.js')
s=p.read_text('utf8').replace("if(await call('demo'))await run('clip:2',target())","if(await call('demo')){await run('clip:2',target());$('settings').open=true;await call('receipt:'+state)}")
s=s.replace("poll();await recover()", "await recover();poll()")
s=s.replace("if(['ready','recording'].includes(state))poll();","if(['ready','recording'].includes(state))poll();")
p.write_text(s,'utf8')
p=Path('work/speech.py')
s=p.read_text('utf8').replace("if cmd=='settings':return keys.configure()", """if cmd in ('receipt:ready','receipt:held'):
        (root/'work'/'demo-status.log').write_text(cmd)
        return {}
    if cmd=='settings':return keys.configure()""")
p.write_text(s,'utf8')
p=Path('work/handy/nova/tauri.conf.json')
s=p.read_text('utf8').replace('"height":600','"height":725')
p.write_text(s,'utf8')

