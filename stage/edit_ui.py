from pathlib import Path
p=Path('work/cross_app_stage/ui/library.js');s=p.read_text(encoding='utf-8')
a=s.index("$('resolved').onclick=async()=>{");b=s.index('\nasync function libraryChecks',a)
s=s[:a]+'''$('resolved').onclick=async()=>{
 if(state!=='held'||!pendingId)return
 const id=pendingId
 try{
  const delivery=await db('delivery-status',id)
  if(delivery.state==='reserved'||delivery.state==='sending'){
   show('held','Delivery still in progress · Please wait');return
  }
  if(delivery.state==='uncertain'||delivery.state==='confirmed'){
   if(!window.confirm('Check the original editor first. Confirm only if this exact text was inserted there. The delivery may still be uncertain. Mark it complete?'))return
   show('busy','Marking complete…')
   await db('delivery-confirm',id,{request:delivery.request,revision:delivery.revision,acknowledged:true})
  }else{
   show('busy','Marking complete…');await db('ack',id)
  }
  pendingId=null;ready('Marked complete');draft.focus();await refresh()
 }catch{await recover()}
}
''' + s[b:]
p.write_text(s,encoding='utf-8')
