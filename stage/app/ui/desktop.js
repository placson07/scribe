'use strict'
const native=message=>call('native:'+message)
let controls={mode:'hold',position:0,size:100,review:false},paused=false,toggleTake=false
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
 $('verb').textContent=controls.mode==='hold'?'Hold':'Press'
 $('hint').textContent=controls.mode==='hold'?'Release to finish.':'Press again to finish.'
 $('deviceInfo').textContent=missing?'Selected input missing. Reconnect it or choose Automatic.':''
 $('deviceName').textContent=controls.device||'Windows default'
 $('modeLabel').textContent=controls.mode==='hold'?'Push to talk':'Toggle'
 $('deliveryLabel').textContent=controls.review?'Other apps · Review only':'Other apps · Universal dictation (no extensions)'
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
 return {device:$('device').value,mode:$('mode').value,position:+$('position').value,size:+$('size').value,
  sounds:$('sounds').checked,review:$('reviewOnly').checked,startup:$('startup').checked}
}
$('saveControls').onclick=async()=>{
 if(!['ready','held'].includes(state))return
 try{
  reflectControls(await call('controls:'+JSON.stringify(form())))
  if(!$('deviceInfo').textContent)$('deviceInfo').textContent='Saved on this laptop.'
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
 }catch{$('deviceInfo').textContent='Input refresh failed. Check Windows audio settings.'}
}
$('previewOverlay').onclick=()=>{if(state==='ready')badge(13,form())}
$('hide').onclick=()=>{localActive=false;return native('hide')}
$('pause').onclick=()=>trayAction('pause')
$('quit').onclick=()=>trayAction('quit')
$('leave').onclick=()=>native('exit')
$('stay').onclick=()=>$('exitPanel').close()
function updateDesktop(next,msg){
 const idle=['ready','held'].includes(next)
 for(const key of ['pause','previewOverlay','saveControls','refreshDevices'])$(key).disabled=!idle
 $('save').disabled=!idle||paused
 $('pause').textContent=paused?'Resume shortcut':'Pause shortcut'
 native('tray:'+(paused?'Shortcut paused':next==='ready'?'Ready · '+$('combo').textContent:msg.slice(0,50)))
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
  if(state==='ready'&&!$('panel').open&&!$('exitPanel').open){await begin('review',true);return}
  badge(5);return
 }
 if(id==='preferences'){$('controls').open=true;$('controls').scrollIntoView();return}
 if(id==='history'&&!$('panel').open){await $('library').onclick();return}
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
   if(state==='ready'&&!testFocus)localActive=await native('window-active')
   const r=await call(state==='ready'&&target()?'draft-poll':'poll')
   if(r.event==='unbound'&&paused)await call('pause')
   else if(r.event==='unbound'&&activeKey){
    const restored=await call('settings');reflect(restored)
    if(restored.conflict)activeKey=null
   }
   if(r.event==='lost'){
    await recover();$('status').textContent=(r.reason||'Microphone interrupted')+' · Review partial audio before retrying.'
    badge(8)
   }else if(state==='recording'){
    const button=await native('level:'+(r.level||0))
    if(button===2||r.event==='cancel')cancel()
    else if(button===1||r.event==='press'||(r.event==='release'&&!toggleTake)){
     finish()
    }
   }else if(r.event==='press'){
    if(state==='ready'&&!$('panel').open&&!$('exitPanel').open&&(r.external||target()||controls.review)){
     await begin(r.external?'outside':target()?'draft':'review',controls.mode==='toggle')
    }else if(!['starting','recording'].includes(state)){
     await call('reset')
     badge(state==='held'?5:9)
    }
   }else if(!testFocus && ['ready','held'].includes(state) && typeof pollCaptureStatus==='function'){
    await pollCaptureStatus()
   }
  }
 }catch{
  await recover();badge(14)
 }
}
let pollEnabled=true
async function poll(){
 if(!pollEnabled)return
 await pollOnce()
 if(!pollEnabled)return
 if(['ready','recording','held'].includes(state))poll();else setTimeout(poll,90)
}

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
  await $('diagnosticSave').onclick();verify('diagnosticArmed',(await call('diagnostic-status')).armed)
  await $('diagnosticSave').onclick();verify('diagnosticDisarmed',!(await call('diagnostic-status')).armed)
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
  verify('engineModelPinned',engineInfo.model==='Whisper Turbo Q8_0'&&engineInfo.mode==='auto')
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
   if(i===0)await $('diagnosticSave').onclick()
   await event('press')
   await stable('recording'); await badgeQueue
   if(i===0)verify('diagnosticActive',(await call('diagnostic-status')).active&&$('diagnosticInfo').textContent.includes('Saving this recording'))
   verify('listening'+i,(await native('inspect')).stage===2)
   await event('release',{trailing:i%2===1})
   await stable('ready');await badgeQueue
   if(i===0){const saved=await diagnosticStatus();verify('diagnosticSaved',saved.result?.saved&&$('diagnosticInfo').textContent.includes('Saved unencrypted'));await call('diagnostic-delete:'+saved.result.id)}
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
  await event('press');await stable('recording');$('other').focus()
  await event('release');await stable('held')
  verify('focusChange',draft.value===''&&$('other').value==='')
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


