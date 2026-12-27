'use strict'
let cleanupInfo=null
const cleanupLabels={
 whitespace_only:'Whitespace only (Literal wins)',
 basic_format:'Basic formatting (capped by Fast)',
 balanced_natural:'Balanced · Natural',
 balanced_polished:'Balanced · Polished',
 quality_natural:'Quality · Natural',
 quality_polished:'Quality · Polished',
}
function renderCleanup(info){
 cleanupInfo=info
 $('cleanupMode').value=info.mode
 $('cleanupStyle').value=info.style
 const effLabel=cleanupLabels[info.effective_profile]||info.effective_profile
 $('cleanupEffective').textContent='Effective profile: '+effLabel+(info.capped?' · Capped by precedence':'')+' · '+info.version
 const tag=$('cleanupTag')
 if(tag)tag.textContent=info.mode[0].toUpperCase()+info.mode.slice(1)+' · '+info.style[0].toUpperCase()+info.style.slice(1)
 const warn=$('cleanupWarning')
 const alertBar=$('cleanupAlert')
 if(info.warning){
  const msg='Saved cleanup settings could not be read ('+info.warning.replaceAll('_',' ')+'). Literal (whitespace-only) mode is active until you save.'
  warn.hidden=false;warn.textContent=msg
  if(alertBar){alertBar.hidden=false;alertBar.textContent=msg}
 }else{
  warn.hidden=true;warn.textContent=''
  if(alertBar){alertBar.hidden=true;alertBar.textContent=''}
 }
}
async function refreshCleanup(){
 try{renderCleanup(await call('cleanup-settings'))}
 catch{$('cleanupFeedback').textContent='Cleanup settings temporarily unavailable.'}
}
async function saveCleanup(){
 if(!['ready','held','error'].includes(state)||$('panel').open)return
 $('cleanupFeedback').textContent='Saving cleanup settings…'
 try{
  const result=await call('cleanup-save:'+JSON.stringify({mode:$('cleanupMode').value,style:$('cleanupStyle').value}))
  renderCleanup(result)
  $('cleanupFeedback').textContent='Saved on this laptop. Existing versions and manual edits are unchanged.'
 }catch{
  $('cleanupFeedback').textContent='Could not save cleanup settings. Previous preference retained.'
 }
}
async function previewCleanup(){
 if(!['ready','held','error'].includes(state)||$('panel').open)return
 const sampleText='um, Thursday, actually Friday at 2:30 PM'
 try{
  const result=await call('cleanup-preview:'+JSON.stringify({text:sampleText,mode:$('cleanupMode').value,style:$('cleanupStyle').value}))
  const rules=Object.entries(result.cleanup?.rules||{}).map(([k,v])=>k+':'+v).join(', ')
  $('cleanupFeedback').textContent='Sample: "'+result.text+'" ('+(result.cleanup?.effective_profile||'')+(rules?' · '+rules:'')+' · '+Number(result.cleanupMs||0).toFixed(2)+' ms)'
 }catch{
  $('cleanupFeedback').textContent='Preview unavailable.'
 }
}
$('saveCleanup').onclick=saveCleanup
$('previewCleanup').onclick=previewCleanup
function cleanupBusy(next){
 const idle=['ready','held','error'].includes(next)
 for(const id of ['cleanupMode','cleanupStyle','saveCleanup','previewCleanup'])$(id).disabled=!idle
}
