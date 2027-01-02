'use strict'
const $=id=>document.getElementById(id),draft=$('draft'),talk=$('talk'),sample=$('sample'),cancelBtn=$('cancel')
const call=async cmd=>{
 const x=JSON.parse(await(window.nova?window.nova(cmd):window.__TAURI__.core.invoke('call',{cmd})))
 if(x.error)throw Error(x.error)
 return x
}
let testFocus=false,localActive=true
let state='init',epoch=0,token=null,clip=0,abort=false,heldKey=false,diagnosticCurrent=false
let recordBox=null,micFallback=false
function pickBox(){
 const idea=$('ideaText'),view=$('view-ideas')
 if(idea&&view&&!view.hidden)return idea
 return draft
}
function scribeBox(){return recordBox||pickBox()}
function mirrorIdeaStatus(){
 const el=$('ideaStatus'),view=$('view-ideas')
 if(!el||!view||view.hidden)return
 el.textContent=$('status').textContent
}
const now=()=>performance.now()
function engineBusy(){}
async function refreshEngine(){}
function show(next,msg){
 state=next;updateDesktop(next,msg||$('status').textContent||'Ready');engineBusy(next);cleanupBusy(next);$('library').disabled=!['ready','held','error'].includes(next);if(msg)$('status').textContent=msg
 talk.disabled=!['ready','recording'].includes(next);talk.classList.toggle('live',next==='recording')
 talk.textContent=next==='recording'?'Stop recording':'Record'
 sample.disabled=next!=='ready'
 cancelBtn.disabled=!['starting','recording','working'].includes(next)
 for(const key of ['retry','resolved','later','discard'])$(key).disabled=next!=='held'
 const ideaTalk=$('ideaTalk')
 if(ideaTalk){
  ideaTalk.disabled=!['ready','recording'].includes(next)
  ideaTalk.classList.toggle('live',next==='recording')
  ideaTalk.textContent=next==='recording'?'Stop':'Record'
 }
 if(typeof syncIdeaSave==='function')syncIdeaSave()
 mirrorIdeaStatus()
}
function ready(msg){
 if(msg===undefined)msg=micFallback?'Ready · Saved mic not found. Using Windows default':'Ready · Microphone standing by'
 recordBox=null
 $('recovery').hidden=true;$('held').textContent='';show('ready',msg)
}
async function hold(text,id=null){
 liveBase=null
 const failed=id||pendingId
 pendingId=null
 if(text){
  const box=recordBox||draft
  suppressLearn=true
  box.value=text
  suppressLearn=false
  if(box===draft)draftAtInsert=text
 }
 try{if(failed)await db('delete',failed)}catch{}
 badge(0)
 ready()
}
async function recover(){
 try{const x=await call('status');if(x.held||x.audio)await hold(x.held,x.id);else ready('Ready · Microphone standing by')}
 catch{ready()}
 finally{await diagnosticStatus()}
}
function target(){
 const box=scribeBox()
 if(document.activeElement!==box||(!testFocus&&(!localActive||!document.hasFocus()))||box.readOnly||box.disabled)return null
 return {epoch,value:box.value,a:box.selectionStart,b:box.selectionEnd}
}
function deliver(dest,text){
 const box=scribeBox()
 const cur=target()
 if(!dest||typeof dest==='string'||!cur||JSON.stringify(cur)!==JSON.stringify(dest)||!text)return false
 box.setRangeText(text,dest.a,dest.b,'end')
 return box.value===dest.value.slice(0,dest.a)+text+dest.value.slice(dest.b)
}
draft.addEventListener('blur',()=>epoch++)
draft.addEventListener('input',()=>epoch++)
window.addEventListener('blur',()=>{localActive=false;epoch++;if(token!=='outside'&&token!=='review'&&['starting','recording'].includes(state))finish()})
async function discard(){
 const id=pendingId
 clearLive()
 try{if(id)await db('delete',id);else await call('discard')}catch{}
 pendingId=null;badge(0);ready();if(document.hasFocus())pickBox().focus()
}
async function run(cmd,dest){
 const retryId=pendingId
 const t=now();abort=false;badge(0);show('working','Transcribing…')
 try{
  if(['outside','retry'].includes(cmd)||diagnosticCurrent)cancelBtn.disabled=true
  const result=cmd==='retry'?await db('retry',retryId):await call(cmd)
  if(abort){if(result.id){pendingId=result.id;await discard();}else ready();return}
  if(result.delivered){liveBase=null;await refreshEngine();pendingId=null;await refresh();ready();badge(0);return}
  if(liveBase&&dest&&typeof dest!=='string'&&!liveLocked){
   const spoken=result.text||''
   const box=scribeBox()
   suppressLearn=true
   box.value=liveBase.value.slice(0,liveBase.a)+spoken+liveBase.value.slice(liveBase.b)
   suppressLearn=false
   if(box===draft)draftAtInsert=box.value
   try{box.setSelectionRange(liveBase.a+spoken.length,liveBase.a+spoken.length)}catch{}
   liveBase=null
   const ms=Math.round(now()-t)
   $('meter').textContent=ms+' ms'
   await refreshEngine()
   if(result.id){await db('ack',result.id);pendingId=null;await refresh()}
   ready();badge(0)
   return
  }
  if(!testFocus)localActive=await native('window-active')
  if(!deliver(dest,result.text)){await refreshEngine();await hold(result.text,result.id);return}
  const ms=Math.round(now()-t)
  $('meter').textContent=ms+' ms'
  await refreshEngine();
  if(result.id){await db('ack',result.id);pendingId=null;await refresh()}
  ready();badge(0)
  if(scribeBox()===draft)draftAtInsert=draft.value
 }catch{clearLive();await refreshEngine();await recover();badge(14)}
 finally{diagnosticCurrent=false;await diagnosticStatus()}
}
async function diagnosticStatus(){return null}
let stopRequested=false,beginLock=false,liveBase=null,liveLocked=false,draftAtInsert='',learnTimer=0,suppressLearn=false
async function learnCorrection(){
 const original=draftAtInsert, edited=draft.value
 if(!original||original===edited||state!=='ready')return
 try{
  const data=await call('dictionary-learn:'+JSON.stringify({original,edited}))
  if(data.added&&data.added.length){
   draftAtInsert=edited
   if(typeof renderDictionary==='function')renderDictionary(data.terms)
   const note=$('dictionaryNote')
   if(note)note.textContent='Added '+data.added.join(', ')+' from your correction.'
  }
 }catch{}
}
draft.addEventListener('input',()=>{
 if(suppressLearn)return
 if(state==='recording')liveLocked=true
 if(state!=='ready'||!draftAtInsert)return
 clearTimeout(learnTimer)
 learnTimer=setTimeout(learnCorrection,800)
})
const ideaTextEl=$('ideaText')
if(ideaTextEl){
 ideaTextEl.addEventListener('blur',()=>epoch++)
 ideaTextEl.addEventListener('input',()=>{
  epoch++
  if(suppressLearn){if(typeof syncIdeaSave==='function')syncIdeaSave();return}
  if(state==='recording')liveLocked=true
  if(typeof syncIdeaSave==='function')syncIdeaSave()
 })
}
function showLive(text){
 if(!text)return
 if(liveLocked||!liveBase||typeof token==='string'){$('status').textContent='Listening';mirrorIdeaStatus();return}
 const box=scribeBox()
 const next=liveBase.value.slice(0,liveBase.a)+text+liveBase.value.slice(liveBase.b)
 if(box.value!==next){
  suppressLearn=true
  box.value=next
  suppressLearn=false
  const caret=liveBase.a+text.length
  try{box.setSelectionRange(caret,caret)}catch{}
 }
 $('status').textContent='Listening'
 mirrorIdeaStatus()
}
function clearLive(){
 if(!liveBase)return
 const box=scribeBox()
 suppressLearn=true
 box.value=liveBase.value
 suppressLearn=false
 try{box.setSelectionRange(liveBase.a,liveBase.b)}catch{}
 liveBase=null
}
async function begin(kind='draft',toggle=true){
 const outside=kind==='outside'
 void call('ui-log:begin kind='+kind+' state='+state+' lock='+beginLock+' focus='+document.hasFocus()).catch(()=>{})
 if(state!=='ready'||beginLock)return
 beginLock=true
 try{
 if(kind==='draft'&&!testFocus&&!localActive)localActive=document.hasFocus()||await native('window-active')
 if(state!=='ready')return
 pendingId=null;toggleTake=toggle
 if(kind==='draft'){
  const box=pickBox()
  if(document.activeElement!==box)box.focus()
  if(!localActive)localActive=document.hasFocus()
  token=target()
  if(!token){localActive=true;token={epoch,value:box.value,a:box.selectionStart,b:box.selectionEnd}}
  recordBox=box
 }else{token=kind;recordBox=null}
 if(!token)return
 liveLocked=false
 liveBase=typeof token==='object'?{value:token.value,a:token.a,b:token.b}:null
 abort=stopRequested=false
 show('starting','Listening…');badge(2)
 try{const started=await call(outside?'external':'start');diagnosticCurrent=!!started.diagnostic;micFallback=!!started.micFallback;void diagnosticStatus()
 show('recording','Listening…')
 if(abort)await discard();else if(stopRequested)finish()
 }catch(e){void call('ui-log:begin-err '+String(e).slice(0,80)).catch(()=>{});clearLive();badge(7);try{await call('reset')}catch{}await diagnosticStatus();await recover();if(state==='ready')ready('Could not start. Check the microphone and permissions.')}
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
talk.onclick=()=>{void call('ui-log:talk-click state='+state+' focus='+document.hasFocus()).catch(()=>{});if(state==='recording')finish();else{draft.focus();begin()}}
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
 if($('shiftHint'))$('shiftHint').hidden=mod!==4||$('key').value!=='90'
}
function onShortcutEdit(){
 filterKeys()
 const talking=$('talkMode')&&$('talkMode').value==='double'
 if(talking&&$('doubleKey')&&$('doubleKey').selectedOptions[0])$('combo').textContent=$('doubleKey').selectedOptions[0].text
 if($('feedback').textContent==='Saved.')$('feedback').textContent=''
 if(typeof syncSaveButtons==='function')syncSaveButtons()
}
$('mods').onchange=$('key').onchange=onShortcutEdit
if($('doubleKey'))$('doubleKey').onchange=onShortcutEdit
let activeKey=null,blockRepeat=false,tailUntil=0
draft.addEventListener('keydown',e=>{
 if(paused||!activeKey||e.keyCode!==activeKey.key)return
 if(controls.mode==='double'||controls.mode==='toggle')return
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
function reflect(r,announce){
 blockRepeat=false;tailUntil=0
 if(!r.conflict)activeKey=r.settings
 if(r.hook_error){activeKey=null;show('error','Windows keyboard protection unavailable. Restart Scribe or use another app.');return}
 const p=r.settings;$('mods').value=p.mods;$('key').value=p.key;$('phrase').value=p.phrase
 if($('doubleKey'))$('doubleKey').value=String(p.double||17)
 const doubleLabel=$('doubleKey')&&$('doubleKey').selectedOptions[0]?$('doubleKey').selectedOptions[0].text:'Ctrl'
 if($('doubleName'))$('doubleName').textContent=doubleLabel
 filterKeys()
 if(controls.mode==='double'||controls.mode==='toggle'){
  $('verb').textContent='Double tap'
  $('combo').textContent=doubleLabel
  $('hint').textContent='Press once to finish.'
 }else{$('combo').textContent=(p.mods?$('mods').selectedOptions[0].text+' + ':'')+keyNames[p.key]}
 if(r.conflict)$('feedback').textContent='Shortcut unavailable. Choose another combination.'
 else if(announce)$('feedback').textContent='Saved.'
 if(typeof rememberShortcut==='function')rememberShortcut()
 if(r.conflict){$('settings').open=true;if(!activeKey)$('status').textContent='Shortcut unavailable. Choose and save another.'}
}
$('save').onclick=async()=>{
 if(!['ready','held'].includes(state)){$('feedback').textContent='Finish recording first.';return}
 if(typeof shortcutDirty==='function'&&!shortcutDirty())return
 const keys={mods:+$('mods').value,key:+$('key').value,phrase:$('phrase').value,double:+($('doubleKey')?.value||17)}
 let saved
 try{saved=await call('save:'+JSON.stringify(keys))}
 catch{$('feedback').textContent='Unable to save. Check the shortcut and try again.';return}
 if(saved.conflict){reflect(saved,true);return}
 const mode=($('talkMode')||$('mode')).value
 try{reflectControls(await call('controls:'+JSON.stringify(Object.assign({},savedMicPayload(),{mode}))))}
 catch{$('feedback').textContent='The shortcut was saved. The talk mode was not.';reflect(saved);return}
 reflect(saved,true)
 if(!saved.conflict){updateDesktop(state,'Ready');draft.focus()}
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
 
 draft.focus();const dest=target()
 const other=document.createElement('input');document.body.append(other);other.focus()
 checks.changed=!!dest&&!deliver(dest,'wrong')&&!other.value
 checks.unapproved=!target();other.remove()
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


