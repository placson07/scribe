'use strict'
const $=id=>document.getElementById(id),draft=$('draft'),talk=$('talk'),sample=$('sample'),cancelBtn=$('cancel')
const call=async cmd=>{
 const x=JSON.parse(await(window.nova?window.nova(cmd):window.__TAURI__.core.invoke('call',{cmd})))
 if(x.error)throw Error(x.error)
 return x
}
let testFocus=false,localActive=true
let state='init',epoch=0,token=null,clip=0,abort=false,heldKey=false,diagnosticCurrent=false
const now=()=>performance.now()
function show(next,msg){
 state=next;updateDesktop(next,msg);engineBusy(next);cleanupBusy(next);$('library').disabled=!['ready','held','error'].includes(next);$('status').textContent=msg
 $('diagnosticSave').disabled=next!=='ready'
 talk.disabled=!['ready','recording'].includes(next);talk.classList.toggle('live',next==='recording')
 talk.textContent=next==='recording'?'Stop recording':'Record'
 sample.disabled=next!=='ready'
 cancelBtn.disabled=!['starting','recording','working'].includes(next)
 for(const key of ['retry','resolved','later','discard'])$(key).disabled=next!=='held'
}
function ready(msg='Ready · Microphone off'){
 $('recovery').hidden=true;$('held').textContent='';show('ready',msg)
}
function hold(text,id=null,reason=''){
 pendingId=id
 $('later').hidden=!id
 $('resolved').hidden=!text||!id
 show('held','Delivery paused · No automatic retry')
 $('recovery').hidden=false;$('held').textContent=text||(reason?reason+' · ':'')+'Unfinished recording. Retry or discard it.'
 $('retry').hidden=!!text
}
async function recover(){
 try{const x=await call('status');if(x.held||x.audio)hold(x.held,x.id,x.reason);else ready('Ready · No pending audio')}
 catch{show('error','Worker unavailable. Reopen Nova to recover.')}
 finally{await diagnosticStatus()}
}
function target(){
 if(document.activeElement!==draft||(!testFocus&&(!localActive||!document.hasFocus()))||draft.readOnly||draft.disabled)return null
 return {epoch,value:draft.value,a:draft.selectionStart,b:draft.selectionEnd}
}
function deliver(dest,text){
 const cur=target()
 if(!dest||typeof dest==='string'||!cur||JSON.stringify(cur)!==JSON.stringify(dest)||!text)return false
 draft.setRangeText(text,dest.a,dest.b,'end')
 return draft.value===dest.value.slice(0,dest.a)+text+dest.value.slice(dest.b)
}
draft.addEventListener('blur',()=>epoch++)
draft.addEventListener('input',()=>epoch++)
window.addEventListener('blur',()=>{localActive=false;epoch++;if(token!=='outside'&&token!=='review'&&['starting','recording'].includes(state))finish()})
async function discard(){
 const id=pendingId
 show('busy','Discarding…')
 try{if(id){if(!await deleteForUser(id,()=>pendingId===id&&state==='busy')){await recover();return}}else await call('discard');if(id&&pendingId!==id)return;pendingId=null;await refresh();await diagnosticStatus();ready('Discarded · Microphone off');badge(6);if(document.hasFocus())draft.focus()}catch{$('diagnosticInfo').textContent='Could not discard the saved test recording. Check its folder.';await recover()}
}
async function run(cmd,dest){
 const retryId=pendingId
 const t=now();abort=false;badge(3);show('working','Transcribing on this laptop…')
 try{
  if(['outside','retry'].includes(cmd)||diagnosticCurrent)cancelBtn.disabled=true
  const result=cmd==='retry'?await db('retry',retryId):await call(cmd)
  if(abort){if(result.id){pendingId=result.id;await discard();}else ready('Preview cancelled');return}
  if(result.delivered){await refreshEngine();pendingId=null;await refresh();ready('Inserted in the original editor');badge(4);return}
  if(!testFocus)localActive=await native('window-active')
  if(!deliver(dest,result.text)){await refreshEngine();hold(result.text,result.id);if(result.delivery_state==='uncertain')show('held','Insertion outcome uncertain · Check the original editor before resolving');else if(result.delivery_state==='blocked')show('held','Insertion blocked · Text kept for review');badge(token==='review'?12:5);await refresh();return}
  const ms=Math.round(now()-t)
  $('meter').textContent=ms+' ms'
  await refreshEngine();
  if(result.id){await db('ack',result.id);pendingId=null;await refresh()}
  ready('Inserted in your draft · '+(result.engine?.backend?.toUpperCase()||'local')+' · '+result.seconds+' s of speech');badge(4)
 }catch{await refreshEngine();await recover();badge(14)}
 finally{diagnosticCurrent=false;await diagnosticStatus()}
}
async function diagnosticStatus(){
 try{
  const x=await call('diagnostic-status')
  $('diagnosticSave').setAttribute('aria-pressed',String(x.armed))
  $('diagnosticSave').textContent=x.armed?'Cancel saving next recording':'Save next recording for testing'
  $('diagnosticInfo').textContent=x.active?'Saving this recording for testing. It stays unencrypted on this laptop until deleted. Cancel before finishing to discard it.':x.armed?'Armed for the next recording, including from the tray or another app. Finishing or leaving the draft saves it unencrypted on this laptop; cancel discards it.':x.result?.saved?'Saved unencrypted on this laptop: '+x.result.path:x.result?.error||'Off. Saved test recordings stay unencrypted on this laptop until you delete them.'
  if(x.cleanupPending)$('diagnosticInfo').textContent+=' Some discarded local audio could not yet be deleted. Nova will retry on this laptop.'
  return x
 }catch{$('diagnosticInfo').textContent='Could not check diagnostic recording status.'}
}
$('diagnosticSave').onclick=async()=>{
 try{await call($('diagnosticSave').getAttribute('aria-pressed')==='true'?'diagnostic-disarm':'diagnostic-arm');await diagnosticStatus();draft.focus()}
 catch{$('diagnosticInfo').textContent='Could not change diagnostic recording setting.'}
}
let stopRequested=false,beginLock=false
async function begin(kind='draft',toggle=true){
 const outside=kind==='outside'
 if(state!=='ready'||beginLock)return
 beginLock=true
 try{
 if(kind==='draft'&&!testFocus)localActive=await native('window-active')
 if(state!=='ready')return
 pendingId=null;toggleTake=toggle;token=kind==='draft'?target():kind;if(!token)return
 abort=stopRequested=false;show('starting','Opening microphone…')
 try{badge(1);const started=await call(outside?'external':'start');diagnosticCurrent=!!started.diagnostic;void diagnosticStatus();badge(2);show('recording','● Listening · Esc to discard')
 if(abort)await discard();else if(stopRequested)finish()
 }catch{badge(7);try{await call('reset')}catch{}await diagnosticStatus();await recover();if(state==='ready')ready('Could not start. Check the microphone and permissions.')}
 }finally{beginLock=false}
}
function finish(){
 heldKey=false
 if(state==='starting')stopRequested=true
 else if(state==='recording')run(token==='outside'?'outside':'finish',typeof token==='string'?null:token)
}
function cancel(){
 heldKey=false
 if(state==='working'&&cancelBtn.disabled)return
 if(state==='recording')discard()
 else if(['starting','working'].includes(state)){abort=true;show('busy','Discarding…')}
}
for(const b of [talk,sample,cancelBtn])b.onmousedown=e=>e.preventDefault()
talk.onclick=()=>{if(state==='recording')finish();else{draft.focus();begin()}}
sample.onclick=()=>{draft.focus();run('clip:'+(clip++%10),target())}
cancelBtn.onclick=cancel
$('discard').onclick=()=>{if(state==='held')return discard()}
$('retry').onclick=()=>{if(state!=='held'||!pendingId)return;token=null;return run('retry',null)}
window.onkeydown=e=>{if(e.key==='Escape'&&['starting','recording','working'].includes(state)){e.preventDefault();e.stopPropagation();cancel()}}
const keyNames={32:'Space'}
for(let i=48;i<=90;i++)if(i<=57||i>=65)keyNames[i]=String.fromCharCode(i)
for(let i=112;i<=122;i++)keyNames[i]='F'+(i-111)
for(const [k,v] of Object.entries(keyNames))$('key').add(new Option(v,k))
function filterKeys(){
 const mod=+$('mods').value
 for(const opt of $('key').options){
  const k=+opt.value
  opt.hidden=opt.disabled=k<112&&(mod===0||(mod===4&&k!==90))
 }
 if($('key').selectedOptions[0]?.disabled||!$('key').value)$('key').value=mod===4?'90':'119'
 $('shiftHint').hidden=mod!==4||$('key').value!=='90'
}
$('mods').onchange=$('key').onchange=filterKeys
$('resetKey').onclick=()=>{
 $('mods').value='1';filterKeys();$('key').value='90'
 $('feedback').textContent='Press Save to use Alt + Z.'
}
let activeKey=null,blockRepeat=false,tailUntil=0
draft.addEventListener('keydown',e=>{
 if(paused||!activeKey||e.keyCode!==activeKey.key)return
 const mods=+e.altKey+2*e.ctrlKey+4*e.shiftKey+8*e.metaKey
 if((!e.repeat&&mods===activeKey.mods)||(blockRepeat&&e.repeat)){
  e.preventDefault()
  blockRepeat=true
 }else if(!e.repeat)blockRepeat=false
})
window.addEventListener('keyup',e=>{
 if(e.keyCode===activeKey?.key){blockRepeat=false;tailUntil=0}

})
window.addEventListener('blur',()=>{blockRepeat=false;tailUntil=0})
function reflect(r){
 blockRepeat=false;tailUntil=0
 if(!r.conflict)activeKey=r.settings
 if(r.hook_error){activeKey=null;show('error','Windows keyboard protection unavailable. Restart Nova or use another app.');return}
 const p=r.settings;$('mods').value=p.mods;$('key').value=p.key;$('phrase').value=p.phrase
 filterKeys();$('combo').textContent=(p.mods?$('mods').selectedOptions[0].text+' + ':'')+keyNames[p.key]
 $('feedback').textContent=r.conflict?'Shortcut unavailable. Choose another combination.':'Saved on this laptop. Wake listening stays off.'
 if(r.conflict){$('settings').open=true;if(!activeKey)$('status').textContent='Shortcut unavailable. Choose and save another.'}
}
$('save').onclick=async()=>{
 if(!['ready','held'].includes(state)){$('feedback').textContent='Finish recording first.';return}
 try{const r=await call('save:'+JSON.stringify({mods:+$('mods').value,key:+$('key').value,phrase:$('phrase').value}));reflect(r);if(!r.conflict){updateDesktop(state,'Ready');draft.focus()}}
 catch{$('feedback').textContent='Unable to save. Check the phrase and try again.'}
}
async function test(){
 const rows=[],checks={}
 testFocus=true
 try{
 await libraryChecks(checks)
 const before=(await call('seq')).seq
 const prefs={mods:2,key:118,phrase:'Hey Nova test'}
 const r=await call('save:'+JSON.stringify(prefs))
 reflect(r)
 const read=await call('settings')
 checks.prefs=!r.conflict&&read.settings.key===118&&read.settings.mods===2&&read.settings.phrase===prefs.phrase&&$('phrase').value===prefs.phrase
 
 draft.focus();const dest=target();$('other').focus()
 checks.changed=!!dest&&!deliver(dest,'wrong')&&!$('other').value
 checks.unapproved=!target()
 draft.focus();checks.back=!deliver(dest,'wrong')
 const p=document.createElement('input');p.type='password';document.body.append(p);p.focus()
 checks.password=!target()&&!deliver(dest,'secret')&&!p.value;p.remove()
 draft.focus();const edit=target();draft.value='new'
 checks.edited=!!edit&&!deliver(edit,'wrong')&&draft.value==='new'
 const d=target();checks.once=deliver(d,' test')&&!deliver(d,' test')
 draft.value=''
 const load=await call('load')
 for(let i=0;i<31;i++){
   draft.value='';draft.focus()
   const pos=target(),t=now(),x=await call('clip:'+(i===0?0:(i-1)%10))
   const ok=deliver(pos,x.text)
   const ms=Math.round(now()-t)
   rows.push({ms,ok,reason:ok?'ok':(!pos?'no initial focus':!document.hasFocus()?'lost focus':'changed field'),clip:x.clip,words:x.words,edits:x.edits,inference:x.inference,cleanupMs:x.cleanupMs,cleanupProfile:x.cleanup?.effective_profile,seconds:x.seconds})
   $('status').textContent='Local replay '+(i+1)+' of 31'
 }
 checks.clipboard=before===(await call('seq')).seq
 draft.value=''
 await call('report:'+JSON.stringify({load,checks,rows}))
 }catch(e){await call('report:'+JSON.stringify({error:String(e).slice(0,80),checks,rows}))}
}


