'use strict'
let captureFilter='all',captureSelectedId=null,captureLastTs=0,capturePollAt=0,captureBusy=false,prevWakeState='off'
const captureCall=(op,fields={})=>call('capture:'+JSON.stringify({op,...fields}))
const CAPTURE_STATE_LABELS={off:'Off',listening:'Listening',checking:'Checking…',capturing:'Capturing note…',suspended:'Paused (dictation)',error:'Mic error'}

function renderCaptureStatus(st){
 const badge=$('wakeState'),toggle=$('wakeEnabled'),sil=$('wakeSilence'),info=$('wakeInfo'),cancel=$('wakeCancel')
 if(!badge||!st||typeof st!=='object')return
 const s=st.state||'off'
 const canBadge=typeof badge==='function'&&(typeof testFocus==='undefined'||!testFocus)
 if(canBadge&&s==='capturing'&&prevWakeState!=='capturing')badge(2)
 else if(canBadge&&prevWakeState==='capturing'&&s!=='capturing'){
  if((st.last_capture_ts||0)>captureLastTs)badge(12)
  else badge(0)
 }
 prevWakeState=s
 badge.textContent=CAPTURE_STATE_LABELS[s]||s
 badge.dataset.state=s
 if(toggle&&!captureBusy)toggle.checked=Boolean(st.enabled)
 if(sil&&!captureBusy&&typeof st.silence_sec==='number')sil.value=String(Math.round(st.silence_sec))
 if(cancel)cancel.hidden=!(s==='capturing'||s==='checking')
 const lvl=typeof st.level==='number'?st.level:0
 if(info){
  if(s==='capturing')info.textContent=`Recording "${st.phrase||'Hey Nova'}" note · mic ${lvl}% · ${(st.elapsed_s||0).toFixed(1)}s · silence ${(st.silence_s||0).toFixed(1)}s / ${st.silence_sec||3}s (Esc cancels)`
  else if(s==='listening')info.textContent=`Listening locally for "${st.phrase||'Hey Nova'}" · mic ${lvl}% · stops after ${st.silence_sec||3}s silence.`
  else if(s==='error')info.textContent='Wake mic error: '+(st.last_error||'check microphone')
  else info.textContent=`Off by default. Microphone stays closed until enabled. Auto-stops after ${st.silence_sec||3}s of silence.`
 }
 const cnt=st.counts?.open||0,rev=st.counts?.needs_review||0
 const summary=$('captureCount')
 if(summary)summary.textContent=cnt?`${cnt} open${rev?' · '+rev+' review':''}`:'0 open'
}

function renderCaptureRows(rows){
 const box=$('captureRows')
 if(!box)return
 box.replaceChildren()
 const list=Array.isArray(rows)?rows:[]
 if(!list.length){
  const empty=document.createElement('small')
  empty.textContent='No captured notes yet. Enable "Hey Nova" or add a quick note above.'
  box.append(empty)
  return
 }
 for(const row of list){
  const card=document.createElement('div')
  card.className='captureCard'+(row.id===captureSelectedId?' selected':'')
  const head=document.createElement('div')
  head.className='captureHead'
  const title=document.createElement('strong')
  title.textContent=row.title||'Untitled capture'
  const pills=document.createElement('div')
  pills.className='capturePills'
  const intent=document.createElement('span')
  intent.className='pill pill-'+row.intent
  intent.textContent=row.intent
  pills.append(intent)
  if(row.needs_review){
   const flag=document.createElement('span')
   flag.className='pill pill-review'
   flag.textContent='Needs review'
   pills.append(flag)
  }
  head.append(title,pills)

  const meta=document.createElement('small')
  const parts=[new Date(1000*(row.created||0)).toLocaleString(),row.source==='wake_word'?'Hey Nova':'Quick note']
  if(row.deadlines?.length)parts.push('Due: '+row.deadlines.join(', '))
  if(row.tags?.length)parts.push('#'+row.tags.join(' #'))
  meta.textContent=parts.join(' · ')

  const acts=document.createElement('div')
  acts.className='captureActions'
  const openBtn=document.createElement('button')
  openBtn.textContent='Open'
  openBtn.onclick=()=>openCaptureDetail(row.id)
  const doneBtn=document.createElement('button')
  doneBtn.textContent=row.status==='done'?'Reopen':'Done'
  doneBtn.onclick=async()=>{
   try{await captureCall('update',{id:row.id,status:row.status==='done'?'open':'done'});await refreshCaptures()}catch{}
  }
  const delBtn=document.createElement('button')
  delBtn.textContent='Delete'
  delBtn.className='dangerText'
  delBtn.onclick=async()=>{
   try{await captureCall('delete',{id:row.id});if(captureSelectedId===row.id)closeCaptureDetail();await refreshCaptures()}catch{}
  }
  acts.append(openBtn,doneBtn,delBtn)
  card.append(head,meta,acts)
  box.append(card)
 }
}

async function openCaptureDetail(id){
 try{
  const item=await captureCall('read',{id})
  if(!item||item.error)return
  captureSelectedId=id
  const detail=$('captureDetail')
  if(!detail)return
  detail.hidden=false
  $('captureEditTitle').value=item.title||''
  $('captureEditIntent').value=item.intent||'note'
  const versions=Array.isArray(item.versions)?item.versions:[]
  const latest=versions[0],orig=versions.find(v=>v.source==='Original')
  $('captureEditBody').value=latest?.body||item.preview||''
  $('captureOriginal').textContent=orig?`Original ASR (v${orig.revision}): ${orig.body}`:''
 }catch{}
}

function closeCaptureDetail(){
 captureSelectedId=null
 const detail=$('captureDetail')
 if(detail)detail.hidden=true
}

async function refreshCaptures(){
 try{
  const st=await captureCall('status')
  renderCaptureStatus(st)
  captureLastTs=st?.last_capture_ts||0
  const intent=captureFilter==='all'?null:captureFilter
  const data=await captureCall('list',{status:captureFilter==='done'?'done':'open',intent:intent==='done'?null:intent})
  renderCaptureRows(data?.rows)
 }catch{}
}

async function pollCaptureStatus(){
 const nowMs=performance.now()
 const fast=prevWakeState==='capturing'||prevWakeState==='checking'||Boolean($('wakeEnabled')?.checked)
 if(nowMs-capturePollAt<(fast?600:2000))return
 capturePollAt=nowMs
 try{
  const st=await captureCall('status')
  renderCaptureStatus(st)
  if((st?.last_capture_ts||0)>captureLastTs){
   captureLastTs=st.last_capture_ts
   const intent=captureFilter==='all'?null:captureFilter
   const data=await captureCall('list',{status:captureFilter==='done'?'done':'open',intent:intent==='done'?null:intent})
   renderCaptureRows(data?.rows)
  }
 }catch{}
}

function initCaptureUI(){
 const toggle=$('wakeEnabled'),sil=$('wakeSilence'),cancel=$('wakeCancel'),addBtn=$('captureAdd'),saveBtn=$('captureSaveEdit'),closeBtn=$('captureCloseDetail')
 if(toggle)toggle.onchange=async()=>{
  captureBusy=true
  try{
   const st=await captureCall('wake',{enabled:toggle.checked,silence_sec:Number(sil?.value||3)})
   renderCaptureStatus(st)
  }catch{
   toggle.checked=!toggle.checked
   if($('wakeInfo'))$('wakeInfo').textContent='Could not change wake listening setting.'
  }finally{captureBusy=false}
 }
 if(sil)sil.onchange=async()=>{
  if(!toggle?.checked)return
  captureBusy=true
  try{renderCaptureStatus(await captureCall('wake',{enabled:true,silence_sec:Number(sil.value||3)}))}
  catch{}finally{captureBusy=false}
 }
 if(cancel)cancel.onclick=()=>captureCall('cancel').catch(()=>{})
 if(addBtn)addBtn.onclick=async()=>{
  const inp=$('captureQuickInput')
  const txt=(inp?.value||'').trim()
  if(!txt)return
  try{
   await captureCall('save-text',{text:txt,source:'manual'})
   inp.value=''
   await refreshCaptures()
  }catch{}
 }
 if(saveBtn)saveBtn.onclick=async()=>{
  if(!captureSelectedId)return
  try{
   await captureCall('update',{
    id:captureSelectedId,
    title:$('captureEditTitle').value,
    intent:$('captureEditIntent').value,
    text:$('captureEditBody').value,
   })
   closeCaptureDetail()
   await refreshCaptures()
  }catch{}
 }
 if(closeBtn)closeBtn.onclick=closeCaptureDetail
 document.querySelectorAll('#captureFilters button[data-intent]').forEach(btn=>{
  btn.onclick=()=>{
   captureFilter=btn.dataset.intent||'all'
   document.querySelectorAll('#captureFilters button[data-intent]').forEach(b=>b.classList.toggle('active',b===btn))
   void refreshCaptures()
  }
 })
}
initCaptureUI()
