from pathlib import Path
p=Path('work/keys.py')
s=p.read_text('utf8').replace("if m.message==786 and m.wParam==ident and not down:","if m.message==786 and m.wParam==ident and not down and binding and u.GetAsyncKeyState(binding['key'])&32768 and k.GetTickCount()-m.time<250:").replace("k.GetTickCount()-m.time<250","(k.GetTickCount()-m.time)&0xffffffff < 250")
s=s.replace("if down and not event:","if down and not event:")
p.write_text(s,'utf8')
p=Path('work/speech.py')
s=p.read_text('utf8').replace("if cmd=='poll':return keys.poll()", """if cmd=='poll':
        time.sleep(.025)
        return keys.poll()""").replace("if cmd=='external':","""if cmd=='external':""").replace("if cmd=='outside':","""if cmd=='outside':
        keys.close()""").replace("if cmd=='finish':\n        stop()", "if cmd=='finish':\n        keys.close();stop()")
s=s.replace("if cmd=='start':\n", "if cmd=='start':\n")
s=s.replace("import keys\n", """import keys
if os.getenv('NOVA_TEST'):
    keys.config=Path(os.environ['NOVA_TEST']).with_suffix('.settings')
""")
p.write_text(s,'utf8')
p=Path('work/handy/nova/ui/app.js')
s=p.read_text('utf8').replace("setTimeout(poll,40)","if(['ready','recording'].includes(state))poll();else setTimeout(poll,150)").replace("if(['ready','recording','held'].includes(state))","if(['ready','recording'].includes(state))")
s=s.replace("if(state==='recording')discard()","if(state==='working'&&token==='outside')return\n if(state==='recording')discard()")
s=s.replace("const result=await call(cmd)","if(cmd==='outside')cancelBtn.disabled=true\n  const result=await call(cmd)")
s=s.replace("const before=(await call('seq')).seq","""const before=(await call('seq')).seq
 const prefs={mods:7,key:118,phrase:'Hey Nova test'}
 const r=await call('save:'+JSON.stringify(prefs))
 reflect(r)
 const read=await call('settings')
 checks.prefs=!r.conflict&&read.settings.key===118&&read.settings.mods===7&&read.settings.phrase===prefs.phrase&&$('phrase').value===prefs.phrase
 """)
s=s.replace("reflect(await call('settings'));poll();await recover()", "reflect(await call('settings'));poll();await recover()")
s=s.replace("if(state==='ready'){show('loading'", "if(state==='ready'){show('loading'")
s=s.replace("await call('load');ready();draft.focus()","await call('load');ready();draft.focus();if(await call('demo'))await run('clip:2',target())")
p.write_text(s,'utf8')
p=Path('work/handy/nova/src/main.rs')
s=p.read_text('utf8').replace('if cmd=="mode"', '''if cmd=="demo"{return Ok(if std::env::args().any(|x|x=="--demo"){"true"}else{"false"}.into())}
    if cmd=="mode"''')
p.write_text(s,'utf8')
p=Path('work/open/nova/main.cjs')
s=p.read_text('utf8').replace("if(cmd==='mode')","if(cmd==='demo')return JSON.stringify(process.argv.includes('--demo'))\n  if(cmd==='mode')").replace("sandbox:true","sandbox:true,backgroundThrottling:false")
p.write_text(s,'utf8')

