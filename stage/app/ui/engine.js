'use strict'
let engineInfo=null
function percent(edits,words){return (100*edits/words).toFixed(2)+'%'}
function renderEngine(info){
 engineInfo=info
 $('engineMode').value=info.mode
 const h=info.hardware||{}
 const active=info.active
 $('engineName').textContent=active?active.backend.toUpperCase()+' · '+active.name:'Engine not ready'
 $('engineReason').textContent=info.reason||''
 $('hardwareLine').textContent=(h.cpu||'?')+' physical cores · '+Math.round((h.ram_mib||0)/1024)+' GB RAM · '+(h.available_mib||0)+' MB free · CPU '+(h.cpu_percent??'?')+'%'
 $('powerLine').textContent=h.plugged===null?'Power source not reported':h.plugged?'Connected to power':'Battery '+h.battery+'%'
 $('threadLine').textContent=active?active.threads+' inference threads · '+info.model:info.model
 $('gpuLine').textContent=(info.devices||[]).filter(d=>d.type==='gpu'||d.type==='igpu').map(d=>d.name+' · '+Math.round(d.free/1048576)+' MB available').join(' | ')||'GPU inventory not yet available'
 const calibration=info.calibration
 const table=$('calibrationRows');table.replaceChildren()
 if(calibration?.results?.length){
  $('calibrationSummary').textContent='Saved local calibration · '+new Date(calibration.utc*1000).toLocaleString()
  for(const row of calibration.results){
   const tr=document.createElement('tr')
   const sum=row.edits?Object.values(row.edits).reduce((a,v)=>a+v.reduce((x,y)=>x+y,0),0):0
   const words=row.words?Object.values(row.words).reduce((a,v)=>a+v,0)*row.passes:1
   const content=[row.mode.toUpperCase(),row.error?'Unavailable: '+row.error.replaceAll('_',' '):row.median_ms+' ms',row.error?'—':row.p95_ms+' ms',row.error?'—':percent(sum,words),row.error?'—':['en','tl','mix'].map(g=>percent(row.edits[g].reduce((a,b)=>a+b,0),row.words[g]*row.passes)).join(' / ')]
   for(const value of content){const td=document.createElement('td');td.textContent=value;tr.append(td)}
   table.append(tr)
  }
  $('calibrationTable').hidden=false
 }else{
  $('calibrationSummary').textContent='No completed calibration saved yet. Run the local voice-set comparison when convenient.'
  $('calibrationTable').hidden=true
 }
 if(info.operation_error)$('engineFeedback').textContent='Could not complete: '+info.operation_error.replaceAll('_',' ')+'. Your previous preference is retained.'
}
async function refreshEngine(){
 try{renderEngine(await call('engine-status'))}
 catch{$('engineFeedback').textContent='Speech hardware status temporarily unavailable.'}
}
async function engineAction(action){
 if(!['ready','held','error'].includes(state)||$('panel').open)return
 const before=state,selectedId=pendingId
 show('loading',action==='calibrate'?'Calibrating local voice samples…':'Checking speech engine…')
 $('engineFeedback').textContent=action==='calibrate'?'This may take a few minutes. Microphone is off.':'Verifying the current model and backend…'
 try{
  const result=await call('engine:'+action)
  renderEngine(result)
  if(!result.operation_error)$('engineFeedback').textContent=action==='calibrate'?'Calibration queued. See background progress in Dashboard.':'Speech preference checked and saved.'
 }catch{$('engineFeedback').textContent='The operation stopped. Your recordings and previous preference are retained.'}
 if(before==='held'&&selectedId){
  try{
   const item=await db('select',selectedId)
   if(item.id)await hold(item.held,item.id);else ready()
  }catch{await recover()}
 }else if(before==='held')await recover()
 else{ready(engineInfo?.active?'Ready · Microphone standing by':'Speech engine unavailable · Recording can be saved for retry');draft.focus()}
}
$('saveEngine').onclick=()=>engineAction($('engineMode').value)
$('recheckEngine').onclick=()=>engineAction('recheck')
$('calibrateEngine').onclick=()=>engineAction('calibrate')
function engineBusy(next){
 const idle=['ready','held','error'].includes(next)
 for(const id of ['saveEngine','recheckEngine','calibrateEngine','engineMode'])$(id).disabled=!idle
}

