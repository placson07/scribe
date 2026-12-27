from pathlib import Path
s=Path("work/speech.py")
v=s.read_text('utf8').replace('def command(cmd):','import keys\ndef command(cmd):').replace("    if cmd=='status':","""    if cmd=='settings':return keys.configure()
    if cmd.startswith('save:'):return keys.configure(json.loads(cmd[5:]))
    if cmd=='poll':return keys.poll()
    if cmd=='reset':keys.close();return {}
    if cmd=='external':
        if not keys.dest or keys.capture()!=keys.dest:raise RuntimeError()
        keys.indicator()
        return command('start')
    if cmd=='outside':
        import threading
        done=threading.Event()
        def monitor():
            while not done.wait(.025):
                if keys.capture()!=keys.dest:keys.dest=None;break
        threading.Thread(target=monitor,daemon=True).start()
        try:
            result=command('finish')
            if keys.insert(keys.dest,result['text']):
                command('discard')
                result['delivered']=True
            return result
        finally:done.set();keys.dest=None
    if cmd=='status':""").replace("if cmd=='discard':\n        stop()","if cmd=='discard':\n        keys.close();stop()")
s.write_text(v,'utf8')
p=Path('work/handy/nova/ui/index.html')
s=p.read_text('utf8').replace('Hold Ctrl + Alt + Space in the draft','Hold <b id="combo">your shortcut</b> in the draft').replace('</style>',"""details{margin:12px 0;background:white;border:1px solid #dae3df;border-radius:10px;padding:10px 14px}summary{cursor:pointer;font-weight:600}select,#phrase{font:14px 'Segoe UI';padding:6px;width:auto;border:1px solid #c9d6d4;border-radius:6px}#phrase{max-width:195px}#prefs{margin:10px 0;display:flex;gap:7px;align-items:center;flex-wrap:wrap}#feedback{color:#096d63}
</style>""").replace('<footer>',"""<details id="settings"><summary>Shortcut &amp; wake phrase</summary>
<div id="prefs"><label>Hold <select id="mods"><option value="3">Ctrl + Alt</option><option value="6">Ctrl + Shift</option><option value="5">Alt + Shift</option><option value="7">Ctrl + Alt + Shift</option></select></label>
<select id="key" aria-label="Shortcut key"></select><label>Wake phrase <input id="phrase" autocomplete="off" maxlength="60" placeholder="e.g. Hey Nova"></label><button id="save">Save</button></div>
<small>Choose an unused combination. Active while Nova is open. Wake listening is off. The phrase is saved locally for Phase 2.</small><br><small id="feedback" role="status"></small></details><footer>""").replace('Automatic insertion is limited to this draft.','Draft and supported plain Notepad fields only.')
p.write_text(s,'utf8')
p=Path('work/handy/nova/ui/app.js')
s=p.read_text('utf8').replace('if(!deliver(dest,result.text))','''if(result.delivered){ready('Inserted in the original editor');return}
  if(!deliver(dest,result.text))''').replace("async function begin(){","async function begin(outside=false){").replace("token=target();if(!token)return","token=outside?'outside':target();if(!token)return").replace("await call('start')","await call(outside?'external':'start')").replace("}catch{await recover();if(state","}catch{await call('reset');await recover();if(state").replace("run('finish',token)","run(token==='outside'?'outside':'finish',token==='outside'?null:token)").replace("if(['starting','recording'].includes(state))finish()","if(token!=='outside'&&['starting','recording'].includes(state))finish()")
s=s[:s.index("window.onkeydown")]+"""window.onkeydown=e=>{if(e.key==='Escape')cancel()}
const keyNames={32:'Space'}
for(let i=48;i<=90;i++)if(i<=57||i>=65)keyNames[i]=String.fromCharCode(i)
for(let i=112;i<=123;i++)keyNames[i]='F'+(i-111)
for(const [k,v] of Object.entries(keyNames))$('key').add(new Option(v,k))
function reflect(r){
 const p=r.settings;$('mods').value=p.mods;$('key').value=p.key;$('phrase').value=p.phrase
 $('combo').textContent=$('mods').selectedOptions[0].text+' + '+keyNames[p.key]
 $('feedback').textContent=r.conflict?'Shortcut unavailable. Choose another combination.':'Saved on this laptop. Wake listening stays off.'
 if(r.conflict)$('settings').open=true
}
$('save').onclick=async()=>{
 if(!['ready','held'].includes(state)){$('feedback').textContent='Finish recording first.';return}
 try{reflect(await call('save:'+JSON.stringify({mods:+$('mods').value,key:+$('key').value,phrase:$('phrase').value})))}
 catch{$('feedback').textContent='Unable to save. Check the phrase and try again.'}
}
async function poll(){
 try{
 if(['ready','recording','held'].includes(state)){
 const r=await call('poll')
 if(r.event==='press'){
 if(state==='ready'&&(r.external||target()))await begin(r.external)
 else await call('reset')
 }
 if(r.event==='release')finish()
 if(r.event==='cancel')cancel()
 }
 }catch{await recover()}
 setTimeout(poll,40)
}
"""+s[s.index("async function test()"):]
s=s.replace("return test();await recover()","return test();reflect(await call('settings'));poll();await recover()")
p.write_text(s,'utf8')

