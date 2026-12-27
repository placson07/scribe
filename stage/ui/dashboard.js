'use strict'
let maintenance=null,modelRows=[]
const maintenanceCall=fields=>call('maintenance:'+JSON.stringify(fields))
const duration=ms=>Math.round(ms/60000*10)/10+' min'
function renderMaintenance(info){
 const old=maintenance?.job?.state
 maintenance=info
 $('idlePolicy').value=info.policy
 const job=info.job
 const label=job?[job.kind==='verify'?'Model verification':'Local calibration',job.state,job.reason].join(' · '):info.reason
 $('maintenanceLine').textContent=label;$('jobLine').textContent=label
 $('jobProgress').textContent=job?.kind==='calibration'&&info.completed_clips!==null?info.completed_clips+'/40 measured clips (eligible backends)':''
 $('cancelJob').disabled=!job||!['queued','paused','running'].includes(job.state)
 $('calibrateEngine').disabled=!['ready','held'].includes(state)||!!job&&['queued','paused','running'].includes(job.state)
 if(old&&old!=='done'&&job?.state==='done'&&['ready','held'].includes(state)){refreshEngine();if($('dashboardPanel').open)dashboardRefresh()}
}
function showStats(id,value,description){$(id).textContent=String(value);$(id+'Help').textContent=description}
function renderDashboard(data){
 const session=data.session,retained=data.retained
 showStats('sessionCount',session.dictations,'Acknowledged this session')
 showStats('sessionWords',session.words,'Words acknowledged this session')
 showStats('sessionAudio',duration(session.audio_ms),'Known recorded time')
 const saved=Math.max(0,session.words/40-session.audio_ms/60000)
 showStats('savedTime',session.unknown_duration?'—':saved.toFixed(1)+' min','Estimate at 40 typed words/min, excluding processing time')
 $('retainedLine').textContent=data.days===0?'Completed history is off. Session totals reset when Nova restarts.':
 retained.dictations+' retained dictations · '+retained.words+' words · '+duration(retained.audio_ms)+' known audio'
 const trend=$('trend');trend.replaceChildren()
 const max=Math.max(1,...data.trend.map(x=>x.dictations))
 for(const row of data.trend){
  const col=document.createElement('div')
  const bar=document.createElement('div');bar.className='trendBar';bar.style.height=(row.dictations/max*48)+'px'
  bar.title=row.day+': '+row.dictations+' dictations, '+row.words+' words'
  const label=document.createElement('small');label.textContent=row.day.slice(5)
  col.append(bar,label);trend.append(col)
 }
 $('queueLine').textContent=['recording','queued','running','failed','held'].map(k=>k+' '+(data.queue[k]||0)).join(' · ')
 renderMaintenance(data.scheduler);renderModels(data.models)
}
function renderModels(rows){
 modelRows=rows
 const list=$('modelRows');list.replaceChildren()
 for(const row of rows){
  const card=document.createElement('article');card.className='modelCard'
  const heading=document.createElement('strong');heading.textContent=row.name
  const meta=document.createElement('small');meta.textContent=[row.active?'Active approved model':row.approved,row.status,row.size?Math.round(row.size/1048576)+' MiB':'File missing'].join(' · ')
  const source=document.createElement('small');source.textContent=[row.source,row.license,row.runtime].join(' · ')
  const digest=document.createElement('code');digest.textContent=row.digest
  const metrics=document.createElement('small');metrics.textContent=row.metrics.map(r=>r.backend.toUpperCase()+': '+r.median_ms+' ms median · '+r.wer+'% WER').join(' | ')
  const controls=document.createElement('div');controls.className='modelActions'
  const verify=document.createElement('button');verify.textContent='Verify local file';verify.onclick=()=>maintenanceAction({action:'verify',model:row.id})
  controls.append(verify)
  if(!row.active){
   const approval=document.createElement('button')
   approval.textContent=row.review_approved?'Revoke review approval':'Approve for future activation review'
   approval.disabled=!row.review_approved&&row.status!=='verified'
   approval.onclick=()=>{
    if(!row.review_approved&&!confirm('Record approval for this exact verified digest for a future activation review? Turbo remains active. A download or activation requires a separate decision.'))return
    maintenanceAction({action:'review',model:row.id,digest:row.digest,approve:!row.review_approved})
   }
   controls.append(approval)
  }
  card.append(heading,meta,source,digest,metrics,controls);list.append(card)
 }
}
async function dashboardRefresh(){
 if(!['ready','held','error'].includes(state))return
 try{renderDashboard(await call('dashboard'));$('dashboardFeedback').textContent='Local data refreshed.'}
 catch{$('dashboardFeedback').textContent='Dashboard unavailable. Try again after recording.'}
}
async function maintenanceAction(fields){
 if(!['ready','held','error'].includes(state))return
 try{const data=await maintenanceCall(fields);renderMaintenance(data.scheduler);renderModels(data.models);$('dashboardFeedback').textContent='Saved locally.'}
 catch{$('dashboardFeedback').textContent='Unable to apply. Finish pending maintenance or verify the file first.'}
}
$('dashboardPanel').ontoggle=()=>{if($('dashboardPanel').open)dashboardRefresh()}
$('refreshDashboard').onclick=dashboardRefresh
$('idlePolicy').onchange=()=>maintenanceAction({action:'policy',policy:$('idlePolicy').value})
$('cancelJob').onclick=()=>maintenanceAction({action:'cancel'})
$('calibrateEngine').onclick=()=>maintenanceAction({action:'calibrate'})
let dashboardTimer=null
function maintenancePoll(){
 if(dashboardTimer)return
 dashboardTimer=setTimeout(async()=>{
  dashboardTimer=null
  if(['ready','held','error'].includes(state)){
   try{renderMaintenance(await call('maintenance-status'))}catch{}
   if($('dashboardPanel').open&&$('autoDashboard').checked)await dashboardRefresh()
  }
  maintenancePoll()
 },2000)
}

