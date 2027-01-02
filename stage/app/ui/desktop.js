'use strict'
const native=message=>call('native:'+message)
let controls={mode:'hold',position:0,size:100,review:false,theme:'system'},paused=false,toggleTake=false
let currentTheme='system'
function applyTheme(mode){
 currentTheme=['system','light','dark'].includes(mode)?mode:'system'
 document.documentElement.dataset.theme=currentTheme
 document.querySelectorAll('#themeToggle button').forEach(b=>b.classList.toggle('active',b.dataset.theme===currentTheme))
 void native('theme:'+currentTheme).catch(()=>{})
}
let badgeQueue=Promise.resolve()
const badge=(code,opts=controls)=>{
 const command='badge:'+code+','+opts.position+','+opts.size
 return badgeQueue=badgeQueue.catch(()=>{}).then(()=>native(command))
}
function reflectControls(data){
 controls=data.settings
 const device=$('device')
 device.replaceChildren(new Option('Automatic · Windows default',''))
 for(const name of data.devices)device.add(new Option(name,name))
 const missing=controls.device&&!data.devices.includes(controls.device)
 if(missing)device.add(new Option('Unavailable · '+controls.device,controls.device))
 for(const key of ['mode','position','size','device'])$(key).value=controls[key]
 $('sounds').checked=controls.sounds
 $('reviewOnly').checked=controls.review
 $('startup').checked=data.startup
 const talking=controls.mode==='double'||controls.mode==='toggle'
 $('mode').value=talking?'double':'hold'
 if($('talkMode'))$('talkMode').value=talking?'double':'hold'
 if($('holdKeys'))$('holdKeys').hidden=talking
 if($('doubleKeys'))$('doubleKeys').hidden=!talking
 $('verb').textContent=talking?'Double tap':'Hold'
 $('hint').textContent=talking?'Tap once to finish':'Release to finish'
 if(talking)$('combo').textContent=($('doubleKey')&&$('doubleKey').selectedOptions[0]?$('doubleKey').selectedOptions[0].text:($('doubleName')?$('doubleName').textContent:'Ctrl'))
 $('deviceInfo').textContent=missing?'Selected input missing. Reconnect it or choose Automatic.':''
 $('deviceName').textContent=controls.device||'Windows default'
 $('modeLabel').textContent=controls.mode==='hold'?'Push to talk':'Toggle'
 if($('deliveryLabel'))$('deliveryLabel').textContent=controls.review?'100% offline · Review only':'100% offline · Types into any app'
 applyTheme(controls.theme||'system')
 rememberControls()
}
let savedControlsForm=null,savedSpeech=null,savedShortcut=null,speechBusy=false
function controlsChoice(){
 return JSON.stringify(savedMicPayload(savedMicMode))
}
function shortcutChoice(){
 return [($('talkMode')||$('mode')).value,$('mods').value,$('key').value,$('doubleKey')?$('doubleKey').value:'17',$('phrase')?$('phrase').value:''].join('|')
}
function savedMicPayload(mode,theme){
 const chosen=mode!=null?mode:(savedMicMode||'hold')
 const chosenTheme=theme!=null?theme:(currentTheme||'system')
 return {device:$('device').value,mode:chosen,position:+$('position').value,size:+$('size').value,
  sounds:$('sounds').checked,review:false,startup:$('startup').checked,theme:chosenTheme}
}
let savedMicMode='hold'
function rememberControls(){
 savedMicMode=controls.mode==='double'||controls.mode==='toggle'?'double':'hold'
 savedControlsForm=JSON.stringify(savedMicPayload(savedMicMode))
}
function rememberShortcut(){savedShortcut=shortcutChoice();syncSaveButtons()}
function controlsDirty(){return savedControlsForm!==null&&controlsChoice()!==savedControlsForm}
function shortcutDirty(){return savedShortcut!==null&&shortcutChoice()!==savedShortcut}
function speechDirty(){return !!($('speechModel')&&savedSpeech!==null&&$('speechModel').value!==savedSpeech)}
function syncSaveButtons(){
 const idle=['ready','held'].includes(typeof state==='undefined'?'':state)
 $('save').disabled=!idle||paused||!shortcutDirty()
 if($('saveSpeech'))$('saveSpeech').disabled=!idle||speechBusy||!speechDirty()
 if($('speechModel'))$('speechModel').disabled=!idle||speechBusy
 if($('saveControls'))$('saveControls').disabled=!idle||!controlsDirty()
}
if($('talkMode'))$('talkMode').onchange=()=>{
 const talking=$('talkMode').value==='double'
 if($('mode'))$('mode').value=talking?'double':'hold'
 if($('holdKeys'))$('holdKeys').hidden=talking
 if($('doubleKeys'))$('doubleKeys').hidden=!talking
 if($('feedback')&&$('feedback').textContent==='Saved')$('feedback').textContent=''
 syncSaveButtons()
}
async function desktopInit(){
 reflectControls(await call('controls'))
 document.querySelectorAll('[data-tip]').forEach(el=>{
   el.title=el.dataset.tip
   const display=()=>{$(el.closest('#dashboardPanel')?'dashboardHelp':el.closest('#hardwarePanel')?'engineHelp':el.closest('#cleanupPanel')?'cleanupHelp':'help').textContent=el.dataset.tip}
   el.addEventListener('mouseenter',display);el.addEventListener('focus',display)
 })
}
function form(){
 return savedMicPayload()
}
for(const id of ['device','position','size','sounds','startup']){
 const el=$(id)
 if(!el)continue
 el.addEventListener('change',()=>{
  if($('deviceInfo')&&$('deviceInfo').textContent.startsWith('Saved'))$('deviceInfo').textContent=''
  syncSaveButtons()
 })
}
$('saveControls').onclick=async()=>{
 if(!['ready','held'].includes(state))return
 try{
  reflectControls(await call('controls:'+JSON.stringify(savedMicPayload())))
  $('deviceInfo').textContent=$('deviceInfo').textContent?('Saved · '+$('deviceInfo').textContent):'Saved'
  syncSaveButtons()
  if(state==='ready')draft.focus()
 }catch{$('deviceInfo').textContent='Could not save. Check your input and startup permissions.'}
}
$('refreshDevices').onclick=async()=>{
 if(!['ready','held'].includes(state))return
 try{
  const avail=await call('refresh-devices')
  const unsaved=form()
  reflectControls(avail)
  for(const key of ['mode','position','size','device']){if(Array.from($(key).options).some(o=>o.value===String(unsaved[key])))$(key).value=unsaved[key]}
  $('sounds').checked=unsaved.sounds; $('reviewOnly').checked=unsaved.review; $('startup').checked=unsaved.startup
  $('deviceInfo').textContent='Input list refreshed. Save to apply any changes.'
  syncSaveButtons()
 }catch{$('deviceInfo').textContent='Input refresh failed. Check Windows audio settings.'}
}
$('previewOverlay').onclick=()=>{if(state==='ready')badge(13,form())}
async function loadSpeech(){
  try{const x=await call('speech-model');if($('speechModel')){
    if(x.available&&x.available.large===false){const extra=$('speechModel').querySelector('option[value="large"]');if(extra)extra.remove()}
    $('speechModel').value=x.model;savedSpeech=x.model};if($('engineName')&&x.label)$('engineName').textContent=x.label;syncSaveButtons()}catch{}
}
if($('speechModel'))$('speechModel').onchange=()=>{
 if($('speechNote')&&$('speechNote').textContent==='Saved')$('speechNote').textContent=''
 syncSaveButtons()
}
if($('saveSpeech'))$('saveSpeech').onclick=async()=>{
  if(!['ready','held'].includes(state)||speechBusy||!speechDirty())return
  const chosen=$('speechModel').value
  let offer=null
  if(chosen==='taglish'||chosen==='large'){
    try{offer=await call('taglish-offer:'+chosen)}
    catch{$('speechNote').textContent='Could not check the Taglish model.';return}
    if(!offer.present&&!offer.download){
      $('speechModel').value=savedSpeech
      $('speechNote').textContent=offer.message
      syncSaveButtons();return
    }
    if(!confirm(offer.message)){
      $('speechModel').value=savedSpeech
      syncSaveButtons();return
    }
  }
  if(offer&&offer.download){
    speechBusy=true;syncSaveButtons()
    let failure=false
    try{
      let st=await call('speech-download:'+chosen)
      while(st.state!=='done'){
        if(st.state==='error')throw Error(st.error||'download')
        const got=st.received||0,total=st.total||0
        $('speechNote').textContent=st.state==='verifying'?'Checking '+offer.name+'…':'Downloading '+offer.name+'… '+Math.round(got/1048576)+' of '+Math.round(total/1048576)+' MB'
        await new Promise(resolve=>setTimeout(resolve,700))
        st=await call('speech-download-status')
      }
      $('speechNote').textContent='Downloaded. Loading '+offer.name+'…'
    }catch{
      failure=true
      $('speechNote').textContent='Download failed. Check the internet connection and click Save again.'
    }
    speechBusy=false;syncSaveButtons()
    if(failure){$('speechModel').value=savedSpeech;syncSaveButtons();return}
  }
  try{$('speechNote').textContent='Loading '+($('speechModel').selectedOptions[0]?.text||chosen)+'…';const x=await call('speech-model:'+chosen);savedSpeech=$('speechModel').value;$('speechNote').textContent='Saved';if($('engineName'))$('engineName').textContent=x.label;syncSaveButtons()}
  catch{$('speechNote').textContent='Could not save the speech model.';syncSaveButtons()}
}
if($('hide'))$('hide').onclick=()=>{localActive=false;return native('hide')}
let updateReady=null
let currentModule='dictate'
function showModule(name){
 if(['recording','starting','working'].includes(state)&&name!==currentModule)return
 currentModule=name
 for(const id of ['dictate','ideas','insights','settings']){const view=$('view-'+id);if(view)view.hidden=id!==name}
 document.querySelectorAll('#moduleNav button').forEach(btn=>btn.classList.toggle('active',btn.dataset.view===name))
 if(name==='ideas'&&typeof refreshIdeas==='function')void refreshIdeas()
}
if($('moduleNav'))$('moduleNav').addEventListener('click',event=>{
 const btn=event.target.closest('button')
 if(btn&&btn.dataset.view)showModule(btn.dataset.view)
})
if($('themeToggle'))$('themeToggle').addEventListener('click',async event=>{
 const btn=event.target.closest('button[data-theme]')
 if(!btn||!['ready','held'].includes(state))return
 const next=btn.dataset.theme
 if(next===currentTheme)return
 applyTheme(next)
 try{reflectControls(await call('controls:'+JSON.stringify(savedMicPayload(savedMicMode,next))))}catch{}
})
if($('checkUpdate'))$('checkUpdate').onclick=async()=>{
 if(updateReady){await call('native:open:'+updateReady);return}
 if($('updateNote'))$('updateNote').textContent='Checking the latest version…'
 try{
  const info=await call('update-check')
  if($('updateNote'))$('updateNote').textContent=info.message
  if(info.update&&info.url){updateReady=info.url;$('checkUpdate').textContent='Install update'}
 }catch{if($('updateNote'))$('updateNote').textContent='Could not check for an update.'}
}
$('leave').onclick=()=>native('exit')
$('stay').onclick=()=>$('exitPanel').close()
function updateDesktop(next,msg){
 const idle=['ready','held'].includes(next)
 for(const key of ['previewOverlay','refreshDevices']){if($(key))$(key).disabled=!idle}
 if($('speechModel'))$('speechModel').disabled=!idle||speechBusy
 syncSaveButtons()
 native('tray:'+(paused?'Shortcut paused':next==='recording'?'Listening':next==='ready'?'Ready · '+$('combo').textContent:'Scribe'))
}
window.trayAction=async id=>{
 if(id==='quit'){
  if(['recording','starting','working','busy'].includes(state)){
   $('status').textContent='Finish or cancel your active take before quitting.';return
  }
  if($('panel').open){closePanel();if($('panel').open)return}
  if(draft.value.length){if(!$('exitPanel').open)$('exitPanel').showModal();return}
  return native('exit')
 }
 if(id==='cancel'){cancel();return}
 if(id==='record'){
  if(state==='recording'){finish();return}
  if(state==='ready'&&!$('panel').open&&!$('exitPanel').open){
   await begin('draft', controls.mode==='double'||controls.mode==='toggle')
  }
  return
 }
 if(id==='preferences'){showModule('settings');$('controls').open=true;$('controls').scrollIntoView();return}
 if(id==='history')return
 if(id==='pause'&&['ready','held'].includes(state)){
  const result=await call(paused?'resume':'pause')
  paused=result.paused
  if(result.conflict){$('status').textContent='Shortcut in use. Resume after freeing it or change the shortcut.';paused=false;activeKey=null;await call('clear-pause')}
  if(!result.conflict)badge(paused?10:11)
  updateDesktop(state,$('status').textContent)
 }
}
async function pollOnce(){
 try{
  if(['ready','recording','held'].includes(state)){
   if(state==='ready'&&!testFocus)localActive=document.hasFocus()?await native('window-active'):false
   const r=await call(state==='ready'&&target()?'draft-poll':'poll')
   if(r.event==='unbound'&&paused)await call('pause')
   else if(r.event==='unbound'&&activeKey){
    const restored=await call('settings');reflect(restored)
    if(restored.conflict)activeKey=null
   }
   if(r.event==='lost'){
    await recover();$('status').textContent=(r.reason||'Microphone interrupted')+' · The take was stopped.'
    badge(8)
   }else if(r.event==='stop'&&state==='recording'){
    finish()
   }else if(r.event==='double'&&state==='recording'){
    if(toggleTake)finish()
   }else if(state==='recording'){
    if(r.live)showLive(r.live)
    const button=await native('level:'+(r.level||0))
    if(button===2||r.event==='cancel')cancel()
    else if(button===1||r.event==='press'||(r.event==='release'&&!toggleTake)){
     finish()
    }
   }else if(r.event==='double'){
    if(state==='ready'&&!$('panel').open&&!$('exitPanel').open){
     if(r.external)await begin('outside',true)
     else{
      if(currentModule!=='dictate'&&currentModule!=='ideas')showModule('dictate')
      localActive=true;pickBox().focus();await begin('draft',true)
     }
    }
   }else if(r.event==='press'){
    if(document.hasFocus())localActive=true
    const ownWindow=document.hasFocus()&&(localActive||testFocus)
    if(state==='ready'&&!$('panel').open&&!$('exitPanel').open&&(r.external||target()||controls.review||ownWindow)){
     if(ownWindow&&!r.external&&!controls.review){
      if(currentModule!=='dictate'&&currentModule!=='ideas')showModule('dictate')
      if(document.activeElement!==pickBox())pickBox().focus()
     }
     await begin(r.external?'outside':(target()||(ownWindow&&!controls.review))?'draft':'review',controls.mode==='toggle')
    }else if(!['starting','recording'].includes(state)){
     await call('reset')
     badge(state==='held'?5:9)
    }
   }
  }
 }catch(e){
  void call('ui-log:poll-err '+String(e).slice(0,80)).catch(()=>{})
  await recover();badge(14)
 }
}
let pollEnabled=true
async function poll(){
 if(!pollEnabled)return
 await pollOnce()
 if(!pollEnabled)return
 setTimeout(poll,state==='recording'?25:['ready','held'].includes(state)?15:90)
}

// Local DOM shortcut fallback when Scribe's own WebView2 window is foreground
// (Windows/WebView2 does not forward foreground keys to the host process's WH_KEYBOARD_LL).
const localDbl={down:false,dirty:false,lastUp:0}
let localHoldDown=false
window.addEventListener('keydown',e=>{
 if(paused)return
 const isDouble=controls.mode==='double'||controls.mode==='toggle'
 if(isDouble){
  if(e.key==='Control'){
   if(!localDbl.down){
    localDbl.down=true
    localDbl.dirty=e.altKey||e.shiftKey||e.metaKey
   }
  }else if(localDbl.down&&!['Shift','Control','Alt','Meta'].includes(e.key)){
   localDbl.dirty=true
  }
  return
 }
 if(!activeKey)return
 const mods=+e.altKey+2*e.ctrlKey+4*e.shiftKey+8*e.metaKey
 if(!e.repeat&&e.keyCode===activeKey.key&&mods===activeKey.mods){
  e.preventDefault()
  if(state==='ready'&&!$('panel').open&&!$('exitPanel').open){
   localHoldDown=true
   if(currentModule!=='dictate'&&currentModule!=='ideas')showModule('dictate')
   localActive=true;pickBox().focus();void begin('draft',false)
  }
 }else if(localHoldDown&&e.repeat&&e.keyCode===activeKey.key){
  e.preventDefault()
 }
},true)
window.addEventListener('keyup',e=>{
 if(paused)return
 const isDouble=controls.mode==='double'||controls.mode==='toggle'
 if(isDouble){
  if(e.key==='Control'&&localDbl.down){
   const clean=!localDbl.dirty
   localDbl.down=false
   if(clean){
    if(state==='recording'||state==='starting'){
     localDbl.lastUp=0
     finish()
    }else if(state==='ready'&&!$('panel').open&&!$('exitPanel').open){
     const t=performance.now()
     if(localDbl.lastUp&&t-localDbl.lastUp<=500){
      localDbl.lastUp=0
      if(currentModule!=='dictate'&&currentModule!=='ideas')showModule('dictate')
      localActive=true;pickBox().focus();void begin('draft',true)
     }else{
      localDbl.lastUp=t
     }
    }
   }
  }
  return
 }
 if(localHoldDown&&activeKey){
  const modReleased=(activeKey.mods&1&&!e.altKey)||(activeKey.mods&2&&!e.ctrlKey)||(activeKey.mods&4&&!e.shiftKey)||(activeKey.mods&8&&!e.metaKey)
  if(e.keyCode===activeKey.key||modReleased){
   localHoldDown=false
   if(state==='recording'||state==='starting')finish()
  }
 }
},true)
window.addEventListener('blur',()=>{
 localDbl.down=false;localDbl.dirty=false;localDbl.lastUp=0;localHoldDown=false
})

async function desktopChecks(){
 const checks={},rows=[]
 const wait=ms=>new Promise(r=>setTimeout(r,ms))
 const verify=(key,value)=>{checks[key]=Boolean(value);if(!value)throw Error(key)}
 const scenario=raw=>call('scenario:'+JSON.stringify(raw))
 const event=async(event,opts={})=>{await scenario({event,...opts});await pollOnce()}
 const stable=async expected=>{
  for(let n=0;n<480;n++){if(state===expected)return;await wait(75)}
  throw Error('Timeout '+expected+' from '+state)
 }
 const apply=async fields=>reflectControls(await call('controls:'+JSON.stringify({...controls,startup:false,...fields})))
 try{
  testFocus=true
  await desktopInit();await refreshCleanup();reflect(await call('settings'));await refresh();await recover();await call('load');ready();draft.focus()
  verify('diagnosticOffInitially',!(await call('diagnostic-status')).armed)
  verify('tray', (await native('inspect')).tray)
  await dashboardRefresh()
  verify('dashboardInitial',$('sessionCount').textContent==='0'&&modelRows.length===3&&modelRows.filter(x=>x.active).length===1)
  await maintenanceAction({action:'policy',policy:'release'})
  verify('idlePolicySaved',maintenance.policy==='release')
  await maintenanceAction({action:'policy',policy:'auto'})
  await maintenanceAction({action:'calibrate'})
  verify('calibrationQueued',maintenance.job.state==='queued')
  await maintenanceAction({action:'cancel'})
  verify('calibrationCancelled',maintenance.job.state==='cancelled')
  if(await native('startup')){
    verify('hiddenAtStartup',!(await native('inspect')).windowVisible)
    await scenario({signal:'reveal'})
    for(let n=0;n<100&&!(await native('inspect')).windowVisible;n++)await wait(50)
    verify('secondLaunchReveals',(await native('inspect')).windowVisible)
  }
  await native('close-window');await wait(150)
  verify('closeToTray',!(await native('inspect')).windowVisible&&(await native('inspect')).tray)
  await native('show');await wait(100);draft.focus()
  await refreshEngine()
  verify('engineModelPinned',engineInfo.model==='TinyASR English'&&engineInfo.mode==='cpu')
  verify('engineHardware',engineInfo.hardware.cpu>0&&engineInfo.hardware.ram_mib>0)
  verify('cleanupDefaults',cleanupInfo?.mode==='balanced'&&cleanupInfo?.style==='natural'&&cleanupInfo?.effective_profile==='balanced_natural')
  $('cleanupMode').value='fast';$('cleanupStyle').value='polished';await saveCleanup()
  verify('cleanupFastCaps',cleanupInfo?.effective_profile==='basic_format'&&cleanupInfo?.capped===true)
  $('cleanupMode').value='quality';$('cleanupStyle').value='literal';await saveCleanup()
  verify('cleanupLiteralWins',cleanupInfo?.effective_profile==='whitespace_only'&&cleanupInfo?.capped===true)
  $('cleanupMode').value='balanced';$('cleanupStyle').value='natural';await saveCleanup()
  verify('cleanupRestored',cleanupInfo?.effective_profile==='balanced_natural'&&!cleanupInfo?.capped)
  $('cleanupMode').dispatchEvent(new Event('focus'))
  verify('cleanupTipFocus',$('cleanupHelp').textContent.includes('Fast caps cleanup'))
  await previewCleanup()
  verify('cleanupPreviewNoHistory',$('cleanupFeedback').textContent.includes('Sample:')&&(await db('list')).rows.length===0)
  if(engineInfo.active?.backend==='gpu'){
    await engineAction('gpu')
    verify('manualGpu',engineInfo.mode==='gpu'&&engineInfo.active.backend==='gpu')
    await engineAction('auto')
    verify('autoRestored',engineInfo.mode==='auto')
    verify('calibrationVisible',!!engineInfo.calibration&&$('calibrationRows').children.length>=2)
  }
  await scenario({lowMemory:true})
  await engineAction('cpu')
  verify('overrideFailureVisible',engineInfo.mode==='auto'&&engineInfo.operation_error==='low_memory'&&$('engineFeedback').textContent.includes('previous'))
  await scenario({lowMemory:false})
  await engineAction('recheck')
  verify('recheckRecovers',!!engineInfo.active)
  verify('defaultControls',controls.mode==='hold'&&!controls.sounds&&!controls.review&&!$('startup').checked)
  verify('uniqueIds',new Set(Array.from(document.querySelectorAll('[id]'),e=>e.id)).size===document.querySelectorAll('[id]').length)
  const oldBinding=activeKey;activeKey={mods:4,key:90};draft.focus()
  const key=(type,opts)=>draft.dispatchEvent(new KeyboardEvent(type,{keyCode:90,which:90,bubbles:true,cancelable:true,...opts}))
  const caught=()=>!key('keydown',{key:'Z',shiftKey:true})
  verify('shiftChordSuppressed',caught())
  state='recording'
  verify('heldRepeatSuppressed',!key('keydown',{key:'z',repeat:true}))
  await wait(250)
  verify('afterShiftReleasedSuppressed',!key('keydown',{key:'z',repeat:true}))
  key('keyup',{key:'z'})
  verify('normalZRestored',key('keydown',{key:'z'}))
  blockRepeat=true
  verify('latePollDoesNotBlockFreshZ',key('keydown',{key:'z'}))
  key('keyup',{key:'z'});state='ready';activeKey=oldBinding;blockRepeat=false

  const seq=(await call('seq')).seq
  for(let i=0;i<10;i++){
   const clipRes=await call('clip:'+i)
   const ref=(clipRes.text||'').trim()
   const rawRef=(clipRes.rawText||ref).trim()
   draft.value='';draft.focus()
   await scenario({clip:i})
   await event('press')
   await stable('recording'); await badgeQueue
   verify('listening'+i,(await native('inspect')).stage===2)
   await event('release',{trailing:i%2===1})
   await stable('ready');await badgeQueue
   rows.push({clip:i,matched:draft.value.trim()===ref,rawNonEmpty:Boolean(rawRef),rawSameAsCleaned:rawRef===ref,cleanupProfile:clipRes.cleanup?.effective_profile,cleanupMs:clipRes.cleanupMs})
   verify('replay'+i,rows.at(-1).matched)
  }
  verify('noHistory',(await db('list')).rows.length===0)
  await dashboardRefresh()
  verify('dashboardSessionCount',$('sessionCount').textContent==='10'&&$('retainedLine').textContent.includes('off'))
  // The ready notification must clear itself and leave the tray alive.
  await wait(1450);verify('completedOverlayHides',!(await native('inspect')).overlayVisible)
  await apply({mode:'toggle',position:1,size:120})
  draft.value='';draft.focus();await scenario({clip:2})
  await event('press');await stable('recording');await badgeQueue
  const big=await native('inspect')
  await event('release');verify('toggleKeepsRecording',state==='recording')
  await event('press');await stable('ready')
  verify('toggleInserts',draft.value.trim()===(await call('clip:2')).text.trim())
  await apply({size:85,position:2})
  await badge(13);const tiny=await native('inspect');verify('overlayResizes',tiny.overlayVisible&&tiny.overlayWidth<big.overlayWidth)
  await native('hide');testFocus=false;localActive=false
  verify('hiddenTray',!(await native('inspect')).windowVisible&&(await native('inspect')).tray)
  await apply({review:true,mode:'hold'})
  await scenario({clip:5,event:'press'});pollEnabled=true;poll()
  await stable('recording');await badgeQueue
  verify('visibleOverHidden',(await native('inspect')).overlayVisible&&!(await native('inspect')).windowVisible)
  await native('overlay-test:1');await stable('held');await badgeQueue;pollEnabled=false;await wait(180)
  verify('hiddenStop',(await native('inspect')).stage===12&&$('held').textContent.trim()===(await call('clip:5')).text.trim())
  await native('show');await wait(200);testFocus=true
  verify('reopen',(await native('inspect')).windowVisible)
  await discard();await stable('ready')
  await trayAction('pause');verify('paused',paused)
  await scenario({clip:3});await trayAction('record');await stable('recording');await badgeQueue
  await native('overlay-test:2');await pollOnce();await stable('ready')
  verify('pausedManualCancel',(await db('list')).rows.length===0)
  await trayAction('pause');verify('resumed',!paused)
  await apply({review:false,mode:'hold'})
  // Refresh with a pending form edit must preserve the actual saved behavior.
  $('reviewOnly').checked=true
  await $('refreshDevices').onclick()
  verify('refreshKeepsRouting',!controls.review&&$('deliveryLabel').textContent.includes('Universal dictation'))
  $('reviewOnly').checked=false
  draft.value='';draft.focus();await scenario({clip:1,missing:true})
  await event('press');await stable('ready');await badgeQueue
  verify('missingInput', (await native('inspect')).stage===7&&(await db('list')).rows.length===0)
  await scenario({missing:false,clip:4});await event('press');await stable('recording')
  await scenario({disconnect:true});await pollOnce();await stable('held');await badgeQueue
  verify('disconnect', (await native('inspect')).stage===8&&$('status').textContent.includes('interrupted'))
  const lost=await db('list')
  verify('partialSaved',lost.rows.length===1&&lost.rows[0].state==='failed')
  await scenario({disconnect:false})
  await $('retry').onclick();await stable('held')
  verify('partialRetry', $('held').textContent.trim()===(await call('clip:4')).text.trim())
  await discard();await stable('ready')
  draft.value='';draft.focus();await scenario({clip:6})
  const other=document.createElement('input');document.body.append(other)
  await event('press');await stable('recording');other.focus()
  await event('release');await stable('held')
  verify('focusChange',draft.value===''&&other.value==='')
  other.remove()
  const heldId=pendingId,heldText=$('held').textContent
  const changing=engineAction('recheck')
  verify('heldActionsLocked',['later','resolved','retry','discard','cleanupMode','cleanupStyle','saveCleanup'].every(id=>$(id).disabled))
  await changing
  verify('sameHeldAfterEngineChange',state==='held'&&pendingId===heldId&&$('held').textContent===heldText)
  await discard();await stable('ready')
  draft.focus();await scenario({clip:8});await event('press');await stable('recording')
  await scenario({kill:true});await event('release');await stable('held')
  verify('workerCrash',!!pendingId)
  await $('retry').onclick();await stable('held')
  verify('workerRetry',$('held').textContent.trim()===(await call('clip:8')).text.trim())
  await discard();await stable('ready')
  await pollOnce()
  draft.value='';draft.focus();await scenario({clip:9});await event('press');await stable('recording');await event('release');await stable('ready')
  verify('rearmed',draft.value.trim()===(await call('clip:9')).text.trim())
  verify('clipboard',seq===(await call('seq')).seq)
  await badge(0)
  await call('report:'+JSON.stringify({checks,rows}))
 }catch(e){
  try{await badge(0);await call('report:'+JSON.stringify({checks,rows,error:String(e),state}))}catch{}
 }
}


