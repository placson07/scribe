from pathlib import Path
p=Path('work/speech12.py')
s=p.read_text('utf8').replace("elif action=='retry':return store.process(uid,decode)","""elif action=='retry':
            if store.status(uid).get('state') not in ('queued','failed'):raise Conflict()
            current=uid
            return store.process(uid,decode)""").replace("if cmd=='reset':","if cmd=='defer':current=None;return {}\n    if cmd=='reset':")
s=s.replace("if cmd=='status':return store.status(current) if current else store.pending()","""if cmd=='status':
        if current and store.status(current).get('state')=='recording' and not stream:store.queue(current)
        return store.status(current) if current else store.pending()""")
s=s.replace("if cmd=='finish':\n        keys.close();stop()","if cmd=='finish':\n        keys.close();stop()")
s=s.replace("if stream:\n        try:stream.close()\n        finally:stream=None\n    if out:\n        out.flush();os.fsync(out.fileno());out.close();out=None","""try:
        if stream:stream.close()
    finally:
        stream=None
        if out:
            saved=out;out=None
            with saved:saved.flush();os.fsync(saved.fileno())""")
p.write_text(s,'utf8')
p=Path('work/handy/nova/ui/library.js')
s=p.read_text('utf8').replace("$('later').onclick=()=>{pendingId=null;","$('later').onclick=async()=>{await call('defer');pendingId=null;")
s=s.replace("const result=await db('list')","const result=await db('list')").replace(" render()\n}"," if($('panel').open)render();else records=[]\n}")
s=s.replace("if(await call('mode'))return test()","if(await call('mode'))return test()")
s=s.replace("async function boot(){","""async function libraryChecks(checks){
 await $('library').onclick()
 checks.defaultOff=retained===0
 $('retention').value='7';$('applyDays').click()
 await $('confirmNow').onclick()
 checks.optIn=retained===7
 const seeded=records.find(r=>r.state==='held')
 if(seeded){
  await inspect(seeded)
  checks.sources=versions.length===2&&versions[1].source==='Original'
  $('editor').value='Revised locally';$('editor').oninput()
  await $('saveEdit').onclick()
  checks.edit=versions.length===3&&versions[0].body==='Revised locally'
  $('version').value='1';displayVersion()
  checks.original=$('editor').value===versions[2].body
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
async function boot(){""")
p.write_text(s,'utf8')
p=Path('work/handy/nova/ui/app.js')
s=p.read_text('utf8').replace(" const before=(await call('seq')).seq"," await libraryChecks(checks)\n const before=(await call('seq')).seq")
s=s.replace('if(abort){await discard();return}',"if(abort){if(result.id)await discard();else ready('Preview cancelled');return}")
p.write_text(s,'utf8')

