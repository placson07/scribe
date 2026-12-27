// Isolated browser profile and local synthetic fields only. No network or user profile.
const {chromium}=require('playwright')
const {spawn,execFileSync}=require('child_process')
const readline=require('readline')
const fs=require('fs'),os=require('os'),path=require('path'),{pathToFileURL}=require('url')
;(async()=>{
 const root=path.resolve(__dirname,'..'),dir=fs.mkdtempSync(path.join(os.tmpdir(),'nova-browser-test-'))
 let helper,lines
 const replies=[];let pending=null
 const probe=cmd=>new Promise((resolve,reject)=>{
  let timer=setTimeout(()=>{pending=null;reject(Error('probe timeout'))},8000)
  const done=x=>{clearTimeout(timer);resolve(x)}
  if(replies.length)done(replies.shift());else pending=done
  helper.stdin.write(cmd+'\n')
 })
 let context
 try{
  context=await chromium.launchPersistentContext(dir,{executablePath:'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe',headless:false,
   args:['--disable-background-networking','--disable-extensions','--no-proxy-server','--host-resolver-rules=MAP * ~NOTFOUND']})
  const page=context.pages()[0]||await context.newPage()
  await page.goto(pathToFileURL(path.join(root,'cross_app_browser_fixture.html')).href)
  await page.bringToFront()
  const script="$p=Get-CimInstance Win32_Process | Where-Object { $_.Name -eq 'chrome.exe' -and $_.CommandLine.Contains($env:NOVA_FIXTURE_DIR) -and $_.CommandLine -notmatch ' --type=' } | Select-Object -First 1 -ExpandProperty ProcessId; if(-not $p){exit 1}; $p"
  const fixturePid=execFileSync('powershell.exe',['-NoProfile','-Command',script],{encoding:'utf8',windowsHide:true,env:{...process.env,NOVA_FIXTURE_DIR:dir}}).trim()
  if(!/^\d+$/.test(fixturePid))throw Error('Missing fixture PID')
  helper=spawn(path.join(root,'cross_app_probe.exe'),[],{windowsHide:true,stdio:['pipe','pipe','ignore'],env:{...process.env,NOVA_PROBE_TEST:'1',NOVA_FIXTURE_PID:fixturePid}})
  lines=readline.createInterface({input:helper.stdout})
  lines.on('line',line=>pending?(pending(line),pending=null):replies.push(line))
  let results={}
  for(const name of ['input','textarea','editor','password']){
   await page.locator('#'+name).click();await page.bringToFront();await page.waitForTimeout(250)
   results[name]={capture:await probe('capture'),properties:await probe('inspect')}
  }
  await page.locator('#input').click();await page.bringToFront()
  await page.locator('#input').evaluate(e=>e.setSelectionRange(0,0))
  await page.waitForTimeout(250)
  results.changeCheck={capture:await probe('capture'),stable:await probe('check')}
  await page.locator('#input').evaluate(e=>e.setSelectionRange(2,2))
  results.changeCheck.caretMove=await probe('check')
  await page.locator('#input').evaluate(e=>e.setSelectionRange(0,0))
  await page.waitForTimeout(250)
  await probe('capture')
  await page.locator('#input').evaluate(e=>{e.value='synthetic changed';e.setSelectionRange(0,0)})
  results.changeCheck.textChangeImmediate=await probe('check')
  await page.waitForTimeout(300)
  results.changeCheck.textChangeAfterWait=await probe('check')
  console.log(JSON.stringify(results))
  if(['input','textarea','editor'].some(k=>results[k].capture!=='ready') || results.password.capture!=='unsupported' || results.changeCheck.stable!=='same' || results.changeCheck.caretMove!=='changed' || results.changeCheck.textChangeAfterWait!=='changed')throw Error('Compatibility check failed')
  await page.addScriptTag({path:path.join(root,'compat','field_adapter.js')})
  const clipboardBefore=await probe('clipboard-seq')
  const adapter=await page.evaluate(()=>{
   const api=window.__novaFixtureAdapter, a=document.querySelector('#input'), b=document.querySelector('#textarea'), secret=document.querySelector('#password')
   let submissions=0;document.addEventListener('submit',e=>{submissions++;e.preventDefault()})
   b.value='fixture';a.focus();a.value='fixture';a.setSelectionRange(3,3)
   let ticket=api.capture(),capture=ticket!=='unsupported'?'ready':ticket,insert=api.commit(ticket,'Ω🙂'),afterApplied=api.cancel(ticket),valueCorrect=a.value==='fixΩ🙂ture',siblingUnchanged=b.value==='fixture'
   a.focus();a.setSelectionRange(0,0);let old=api.capture();b.focus();a.focus();a.setSelectionRange(0,0)
   let transient=api.commit(old,'x')
   a.focus();a.setSelectionRange(0,2);let selected=api.capture()
   secret.focus();let protectedField=api.capture()
   a.focus();a.setSelectionRange(0,0);let multiTicket=api.capture();let multiline=api.commit(multiTicket,'\n')
   a.focus();a.setSelectionRange(0,0);let stale=api.capture();b.focus();b.setSelectionRange(0,0);let current=api.capture()
   let staleCommit=api.commit(stale,'x'),currentCommit=api.commit(current,'x'),duplicate=api.commit(current,'x')
   a.focus();a.setSelectionRange(0,0);let replaceTicket=api.capture()
   a.addEventListener('input',()=>a.replaceWith(a.cloneNode(true)),{once:true})
   let replaced=api.commit(replaceTicket,'x')
   return {capture,insert,afterApplied,valueCorrect,siblingUnchanged,transient,selected,protectedField,multiline,staleCommit,currentCommit,duplicate,replaced,submissions}
  })
  console.log(JSON.stringify({targetedAdapter:adapter}))
  if(await probe('clipboard-seq')!==clipboardBefore)throw Error('Clipboard changed')
  if(adapter.capture!=='ready'||adapter.insert!=='submitted-unverified'||adapter.afterApplied!=='possibly-applied'||!adapter.valueCorrect||!adapter.siblingUnchanged||adapter.transient!=='blocked'||adapter.selected!=='unsupported'||adapter.protectedField!=='unsupported'||adapter.multiline!=='blocked'||adapter.staleCommit!=='blocked'||adapter.currentCommit!=='submitted-unverified'||adapter.duplicate!=='blocked'||adapter.replaced!=='uncertain'||adapter.submissions!==0)throw Error('Targeted adapter fixture failed')
  await page.locator('#input').click();await page.bringToFront()
  await page.locator('#input').evaluate(e=>{e.value='fixture';e.setSelectionRange(0,0)})
  await page.waitForTimeout(250)
  const ticket=await page.evaluate(()=>window.__novaFixtureAdapter.capture())
  await page.waitForTimeout(150)
  await page.locator('#input').evaluate(e=>e.addEventListener('input',()=>setTimeout(()=>{e.value='fixture'},50),{once:true}))
  const delayedStatus=await page.evaluate(t=>window.__novaFixtureAdapter.commit(t,'x'),ticket)
  await page.waitForTimeout(150)
  const rolledBack=await page.locator('#input').inputValue()==='fixture'
  console.log(JSON.stringify({delayedAdapter:{delayedStatus,rolledBack}}))
  if(delayedStatus!=='submitted-unverified'||!rolledBack)throw Error('Delayed rollback fixture failed')
  const contextGuard=await page.evaluate(()=>{
   const e=document.querySelector('#input'),api=window.__novaFixtureAdapter
   e.focus();e.setSelectionRange(0,0);const ticket=api.capture();e.name='changed-recipient'
   return api.commit(ticket,'x')
  })
  console.log(JSON.stringify({contextGuard}))
  if(contextGuard!=='blocked')throw Error('Context change was not blocked')
  const safety=await page.evaluate(()=>{
   const api=window.__novaFixtureAdapter,form=document.querySelector('#form'),e=document.querySelector('#input')
   e.name='normal';e.value='fixture';e.removeAttribute('maxlength');e.focus();e.setSelectionRange(0,0)
   let ticket=api.capture();form.setAttribute('data-nova-fixture-context','other-conversation');form.setAttribute('data-nova-fixture-context','synthetic-conversation')
   let transientContext=api.commit(ticket,'x')
   e.focus();e.setSelectionRange(0,0);ticket=api.capture();let cancelled=api.cancel(ticket),afterCancel=api.commit(ticket,'x')
   e.dispatchEvent(new CompositionEvent('compositionstart',{bubbles:true}));let duringComposition=api.capture()
   e.dispatchEvent(new CompositionEvent('compositionend',{bubbles:true}))
   e.autocomplete='one-time-code';let otp=api.capture();e.autocomplete='off'
   e.maxLength=7;e.focus();e.setSelectionRange(0,0);ticket=api.capture();let maxLength=api.commit(ticket,'xy')
   const proxy=document.querySelector('#docs-proxy');proxy.focus();proxy.setSelectionRange(0,0);let hiddenProxy=api.capture()
   return {transientContext,cancelled,afterCancel,duringComposition,otp,maxLength,hiddenProxy}
  })
  console.log(JSON.stringify({safety}))
  if(safety.transientContext!=='blocked'||safety.cancelled!=='canceled'||safety.afterCancel!=='blocked'||safety.duringComposition!=='unsupported'||safety.otp!=='unsupported'||safety.maxLength!=='blocked'||safety.hiddenProxy!=='unsupported')throw Error('Safety fixture failed')
  const tokens=await page.evaluate(()=>{
   const api=window.__novaFixtureAdapter,e=document.querySelector('#input');e.removeAttribute('maxlength');e.focus();e.setSelectionRange(0,0)
   const expired=api.capture(),expiredResult=api.commit(expired,'x',Date.now()-1),expiredReceipt=api.cancel(expired)
   const ids=[];for(let i=0;i<65;i++){const t=api.capture();ids.push(t);api.cancel(t)}
   return {expiredResult,expiredReceipt,evicted:api.cancel(ids[0]),recent:api.cancel(ids.at(-1)),unknown:api.cancel('unknown')}
  })
  console.log(JSON.stringify({tokens}))
  if(tokens.expiredResult!=='blocked'||tokens.expiredReceipt!=='canceled'||tokens.evicted!=='unknown'||tokens.recent!=='canceled'||tokens.unknown!=='unknown')throw Error('Receiver token fixture failed')
  await page.addScriptTag({path:path.join(root,'compat','editable_adapter.js')})
  const editable=await page.evaluate(()=>{
   const e=document.querySelector('#editor'),api=window.__novaEditableFixture,root=document.querySelector('#form')
   function focusAt(offset){e.focus();const r=document.createRange();r.setStart(e.querySelector('b').firstChild,offset);r.collapse(true);const s=getSelection();s.removeAllRanges();s.addRange(r)}
   focusAt(3);let ticket=api.capture(),capture=ticket!=='unsupported',commit=api.commit(ticket,'Ω🙂'),afterApplied=api.cancel(ticket)
   let formatted=e.querySelector('b')?.textContent==='fixΩ🙂ture'
   let secondTicket=api.capture(),secondCommit=api.commit(secondTicket,'!'),secondFormatted=e.querySelector('b')?.textContent==='fixΩ🙂!ture'
   e.innerHTML='<b>fixture</b>';focusAt(0);ticket=api.capture();root.dataset.novaFixtureContext='other';root.dataset.novaFixtureContext='synthetic-conversation';let context=api.commit(ticket,'x')
   e.innerHTML='<b>fixture</b>';focusAt(0);ticket=api.capture();let cancelled=api.cancel(ticket),afterCancel=api.commit(ticket,'x')
   e.innerHTML='<span contenteditable="false">fixture</span>';e.focus();let unsupported=api.capture()
   return {capture,commit,afterApplied,formatted,secondCommit,secondFormatted,context,cancelled,afterCancel,unsupported}
  })
  console.log(JSON.stringify({editable}))
  if(!editable.capture||editable.commit!=='submitted-unverified'||editable.afterApplied!=='possibly-applied'||!editable.formatted||editable.secondCommit!=='submitted-unverified'||!editable.secondFormatted||editable.context!=='blocked'||editable.cancelled!=='canceled'||editable.afterCancel!=='blocked'||editable.unsupported!=='unsupported')throw Error('Editable fixture failed')
  await page.goto(pathToFileURL(path.join(root,'cross_app_scenarios.html')).href);await page.bringToFront()
  await page.addScriptTag({path:path.join(root,'compat','field_adapter.js')});await page.addScriptTag({path:path.join(root,'compat','editable_adapter.js')})
  const scenarios=await page.evaluate(()=>{
   const plain=window.__novaFixtureAdapter,rich=window.__novaEditableFixture
   const ai=document.querySelector('#ai-compose'),aiRoot=document.querySelector('#ai'),a=document.querySelector('#mail-compose-a'),b=document.querySelector('#mail-compose-b')
   ai.focus();ai.setSelectionRange(0,0);let t=plain.capture();aiRoot.dataset.novaFixtureContext='thread-b';let aiThread=plain.commit(t,'x')
   a.focus();a.setSelectionRange(0,0);t=plain.capture();b.focus();let wrongMail=plain.commit(t,'x'),otherMailUntouched=b.value==='draft'
   const teams=document.querySelector('#teams-compose');teams.focus()
   const mention=document.querySelector('#mention').firstChild,r=document.createRange();r.setStart(mention,1);r.collapse(true);const sel=getSelection();sel.removeAllRanges();sel.addRange(r)
   let mentionBlocked=rich.capture()
   const docs=document.querySelector('#docs-hidden-proxy');docs.focus();docs.setSelectionRange(0,0);let docsProxy=plain.capture()
   return {aiThread,wrongMail,otherMailUntouched,mentionBlocked,docsProxy}
  })
  console.log(JSON.stringify({scenarios}))
  if(scenarios.aiThread!=='blocked'||scenarios.wrongMail!=='blocked'||!scenarios.otherMailUntouched||scenarios.mentionBlocked!=='unsupported'||scenarios.docsProxy!=='unsupported')throw Error('Scenario safety fixture failed')
  const sideEffect=await page.evaluate(()=>{
   const api=window.__novaFixtureAdapter,form=document.querySelector('#mail-a'),e=document.querySelector('#mail-compose-a')
   let submissions=0;form.addEventListener('submit',event=>{event.preventDefault();submissions++})
   e.addEventListener('input',()=>form.requestSubmit(),{once:true})
   e.focus();e.setSelectionRange(0,0);let ticket=api.capture(),status=api.commit(ticket,'x')
   return {status,submissions}
  })
  console.log(JSON.stringify({sideEffect}))
  if(sideEffect.status!=='submitted-unverified'||sideEffect.submissions!==1)throw Error('Page side-effect fixture failed')
 }finally{
  if(context)await context.close()
  if(helper)helper.kill()
  const resolved=path.resolve(dir),base=path.resolve(os.tmpdir())+path.sep
  if(resolved.startsWith(base)&&path.basename(resolved).startsWith('nova-browser-test-'))fs.rmSync(resolved,{recursive:true,force:true})
 }
})().catch(e=>{console.error('Browser fixture failed:',e.message);process.exitCode=1})
