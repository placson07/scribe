'use strict'
const db=(op,id,fields={})=>call('db:'+JSON.stringify({op,id,...fields}))
let selected=null,selectedRow=null,revision=0,retained=0,records=[],versions=[],pendingId=null,readGen=0,editorSnapshot=null
const note=t=>$('dbNote').textContent=t
const when=stamp=>new Date(1000*stamp).toLocaleString()
const option=(label,value)=>new Option(label,value)
async function refresh(){
 const result=await db('list')
 records=result.rows;retained=result.days
 $('retention').value=String(retained)
 const count=records.filter(x=>x.state!=='done').length
 $('library').textContent='History & recovery'+(count?' · '+count+' pending':'')
 $('privacy').textContent=retained===0?'Completed history off':retained===-1?'History until deleted':retained+'-day history'
 if($('panel').open)render();else records=[]
}
function render(){
 const box=$('entries');box.replaceChildren()
 const q=$('search').value.toLowerCase()
 for(const row of records){
  if(q&&!String(row.preview||'').toLowerCase().includes(q))continue
  const b=document.createElement('button')
  const top=document.createElement('strong'),sub=document.createElement('small')
  top.textContent=row.preview||'Unfinished audio'
  sub.textContent=when(row.created)+' · '+({held:'Review text',queued:'Queued',failed:'Retry needed',done:'Saved',recording:'Interrupted',running:'Processing'}[row.state])
  b.append(top,sub);b.onclick=()=>inspect(row)
  b.classList.toggle('selected',row.id===selected)
  box.append(b)
 }
 if(!box.children.length)box.textContent=q?'No matching previews.':'No items yet.'
}
function blank(){
 readGen++;editorSnapshot=null;selected=null;selectedRow=null;versions=[];$('editor').value='';$('editor').disabled=true;$('undoEdit').disabled=true;$('saveEdit').disabled=true;$('saveEdit').dataset.dirty='no';$('version').disabled=true;$('detail').hidden=true;$('empty').hidden=false
 $('version').replaceChildren();$('confirmRow').hidden=true
}
function formatStamp(row,v){
 if(!row)return ''
 let text=when(row.created)+' · '+row.attempts+' processing attempts'+(row.model?' · '+row.model:'')+(row.error?' · '+row.error:'')
 if(v){
  text+=' · Viewing '+v.source+' v'+v.revision
  if(v.source==='Cleaned'){
   if(v.cleanup_version){
    let ruleSummary=''
    try{
     const parsed=JSON.parse(v.rules_json||'{}')
     ruleSummary=Object.entries(parsed).map(([k,n])=>k+':'+n).join(', ')
    }catch{}
    text+=' · '+v.cleanup_version+' ('+(v.effective_profile||((v.mode||'')+'/'+(v.style||'')))+')'
    if(v.fallback_reason)text+=' · fallback:'+v.fallback_reason
    if(ruleSummary)text+=' · '+ruleSummary
    if(typeof v.cleanup_ms==='number')text+=' · '+v.cleanup_ms.toFixed(2)+' ms'
   }else{
    text+=' · Legacy / unavailable cleanup provenance'
   }
  }
 }
 return text
}
async function inspect(row){
 if($('saveEdit').dataset.dirty==='yes'){note('Save or undo your changes before switching.');return}
 const myGen=++readGen
 editorSnapshot=null
 selected=row.id;selectedRow=row;revision=row.rev;versions=[];render()
 $('detail').hidden=false;$('empty').hidden=true;$('confirmRow').hidden=true
 $('editor').value='';$('editor').disabled=true;$('saveEdit').disabled=true;$('undoEdit').disabled=true;$('version').disabled=true;$('saveEdit').dataset.dirty='no'
 $('version').replaceChildren()
 $('stamp').textContent=formatStamp(row,null)
 $('review').hidden=row.state==='done'
 $('review').textContent=row.state==='held'?'Review held text':'Recover recording'
 $('textTools').hidden=!row.rev
 if(!row.rev)return
 let result
 try{result=await db('read',row.id)}
 catch{
  if(myGen!==readGen||selected!==row.id)return
  note('Could not load versions for this item. Editing is disabled.')
  return
 }
 if(myGen!==readGen||selected!==row.id)return
 versions=result.versions
 editorSnapshot={id:row.id,revision:row.rev,gen:myGen}
 $('version').replaceChildren(...versions.map(v=>option(v.source+' · v'+v.revision,v.revision)))
 displayVersion()
}
function displayVersion(){
 if(!editorSnapshot||editorSnapshot.gen!==readGen||editorSnapshot.id!==selected)return
 const v=versions.find(v=>v.revision===+$('version').value)
 $('editor').value=v?.body||''
 $('editor').disabled=false;$('undoEdit').disabled=false
 $('stamp').textContent=formatStamp(selectedRow,v)
 $('saveEdit').dataset.dirty='no';$('saveEdit').disabled=true
 $('version').disabled=false
}
$('version').onchange=displayVersion
$('undoEdit').onclick=displayVersion
$('editor').oninput=()=>{
 if(!editorSnapshot||editorSnapshot.gen!==readGen||editorSnapshot.id!==selected)return
 $('saveEdit').dataset.dirty='yes';$('saveEdit').disabled=!$('editor').value.trim();$('version').disabled=true
}
$('saveEdit').onclick=async()=>{
 const snap=editorSnapshot
 if(!snap||snap.gen!==readGen||snap.id!==selected||snap.revision!==revision){
  note('Save blocked. The selected item changed before loading completed.')
  return
 }
 try{
  const saved=await db('edit',snap.id,{rev:snap.revision,text:$('editor').value})
  $('saveEdit').dataset.dirty='no'
  if(pendingId===snap.id)$('held').textContent=$('editor').value
  await refresh()
  const updated=records.find(r=>r.id===snap.id)
  if(updated)await inspect(updated)
  if(saved.added&&saved.added.length){
   if(typeof renderDictionary==='function')renderDictionary(saved.terms)
   note('Saved. Added to dictionary: '+saved.added.join(', '))
  }else note('Saved a new version. Earlier versions are unchanged.')
 }catch{note('Save blocked. The item may have changed. Your edit is still in the box.')}
}
function confirmAction(msg,fn){
 if($('saveEdit').dataset.dirty==='yes'){note('Save or undo your edit first.');return}
 $('confirmText').textContent=msg;$('confirmRow').hidden=false
 $('confirmNow').onclick=async()=>{
  $('confirmRow').hidden=true
  try{await fn();blank();await refresh();note('Updated on this laptop.')}
  catch{note('Update failed. Reopen the library to check the current state.')}
 }
}
async function deleteForUser(id,stillSelected=()=>true){
 const delivery=await db('delivery-status',id)
 if(!stillSelected())throw Error('Selection changed')
 if(delivery.state==='reserved'||delivery.state==='sending')throw Error('Delivery is still in progress')
 if(delivery.state==='uncertain'){
  if(!window.confirm('This text may have reached the original editor, or may still appear there. Delete the local pending text, its edited versions, and any saved diagnostic recording?'))return false
  if(!stillSelected())throw Error('Selection changed')
  await db('delivery-discard',id,{request:delivery.request,revision:delivery.revision,current_revision:delivery.current_revision,acknowledged:true})
 }else await db('delete',id)
 return true
}
$('applyDays').onclick=()=>{
 const days=+$('retention').value
 confirmAction(days===0?'Turn off history and delete all completed versions? Pending items stay.':'Apply this period now? Expired completed versions will be deleted. Pending items stay.',()=>db('days',null,{days}))
}
$('deleteRecord').onclick=()=>{
 const id=selected,gen=readGen,rev=revision
 confirmAction('Delete this item, its versions, pending audio and any saved test recording permanently?',async()=>{
  if(!await deleteForUser(id,()=>selected===id&&readGen===gen&&revision===rev&&$('panel').open&&$('saveEdit').dataset.dirty!=='yes'))throw Error('Cancelled')
  await diagnosticStatus()
  if(pendingId===id){pendingId=null;ready()}
 })
}
$('back').onclick=()=>{$('confirmRow').hidden=true;$('retention').value=String(retained)}
$('search').oninput=render
$('library').onclick=async()=>{
 if(!['ready','held','error'].includes(state))return
 $('panel').showModal();note('');blank()
 try{await refresh()}catch{note('Cannot read local storage. Nothing was deleted.')}
}
function closePanel(){
 if($('saveEdit').dataset.dirty==='yes'){note('Save or undo your edit before closing.');return}
 blank();$('entries').replaceChildren();$('search').value='';records=[];$('panel').close()
 if(state==='ready')draft.focus()
}
$('panel').oncancel=e=>{e.preventDefault();closePanel()}
$('closePanel').onclick=closePanel
$('review').onclick=async()=>{
 if($('saveEdit').dataset.dirty==='yes')return
 const item=await db('select',selected)
 if(!item.id){note('This item is no longer available.');return}
 closePanel()
}
$('later').onclick=async()=>{if(state!=='held')return;show('busy','Saving for later…');try{await call('defer');pendingId=null;ready('Saved for later · Open History & recovery');draft.focus();await refresh()}catch{await recover()}}
$('resolved').onclick=async()=>{
 if(state!=='held'||!pendingId)return
 const id=pendingId
 try{
  const delivery=await db('delivery-status',id)
  if(state!=='held'||pendingId!==id)return
  if(delivery.state==='reserved'||delivery.state==='sending'){
   show('held','Delivery still in progress · Please wait');return
  }
  if(delivery.state==='uncertain'||delivery.state==='confirmed'){
   if(delivery.current_revision!==delivery.revision){show('held','The text changed after the uncertain insertion. Check the original editor; the pending item cannot be marked complete as this version.');return}
   if(!window.confirm('Check the original editor first. Confirm only if this exact text was inserted there. The delivery may still be uncertain. Mark it complete?'))return
   if(state!=='held'||pendingId!==id)return
   show('busy','Marking complete…')
   await db('delivery-confirm',id,{request:delivery.request,revision:delivery.revision,acknowledged:true})
  }else{
   show('busy','Marking complete…');await db('ack',id)
  }
  pendingId=null;ready('Marked complete');draft.focus();await refresh()
 }catch{await recover()}
}

async function libraryChecks(checks){ready();
 await $('library').onclick()
 checks.defaultOff=retained===0
 $('retention').value='7';$('applyDays').click()
 await $('confirmNow').onclick()
 checks.optIn=retained===7
 const seeded=records.find(r=>r.state==='held')
 if(seeded){
  await inspect(seeded)
  checks.sources=versions.length===2&&versions[1].source==='Original'
  checks.cleanedStamp=$('stamp').textContent.includes('Viewing Cleaned v2')&&$('stamp').textContent.includes('rules-1.5.0')
  $('editor').value='Revised locally';$('editor').oninput()
  await $('saveEdit').onclick()
  checks.edit=versions.length===3&&versions[0].body==='Revised locally'
  checks.manualStamp=$('stamp').textContent.includes('Viewing Manual v3')&&!$('stamp').textContent.includes('rules-1.5.0')
  $('version').value='1';displayVersion()
  checks.original=$('editor').value===versions[2].body
  checks.originalStamp=$('stamp').textContent.includes('Viewing Original v1')&&!$('stamp').textContent.includes('rules-1.5.0')
  // Audit F02: clearing/disabling editorSnapshot blocks cross-record saves while loading.
  const savedSnap=editorSnapshot
  editorSnapshot=null;$('editor').value='STALE TEXT';$('editor').disabled=true
  await $('saveEdit').onclick()
  checks.crossRecordGuard=$('dbNote').textContent.includes('changed before loading')
  editorSnapshot=savedSnap;displayVersion()
  $('editor').value='temporary';$('editor').oninput();$('undoEdit').click()
  checks.undo=$('editor').value===versions[2].body
  await db('ack',seeded.id);await refresh()
  checks.retained=records.find(r=>r.id===seeded.id)?.state==='done'
  await inspect(records.find(r=>r.id===seeded.id))
  $('deleteRecord').click();await $('confirmNow').onclick()
  checks.removed=!records.find(r=>r.id===seeded.id)
 }
 $('retention').value='0';$('applyDays').click();await $('confirmNow').onclick()
 checks.disabled=retained===0
 closePanel();draft.focus()
}
async function boot(){
 const mode=await call('mode')
 if(mode==='desktop')return desktopChecks()
 if(mode)return test()
 try{
  await desktopInit();await refreshEngine();await refreshCleanup();if(typeof refreshDictionary==='function')await refreshDictionary();if(typeof loadSpeech==='function')await loadSpeech();const shortcut=await call('settings');reflect(shortcut);if(shortcut.hook_error)throw Error('shortcut protection');await refresh();await recover()
  if(state==='ready'){
   show('loading','Verifying speech engine…')
   const loaded=await call('load');await refreshEngine();ready(loaded.operation_error?'Speech engine unavailable · Review speech settings':'Ready · Microphone standing by');if(!await native('startup'))draft.focus()
  }
  poll()
 }catch{badge(14);show('error','Startup failed. Check local storage and the speech engine.')}
}
boot()


