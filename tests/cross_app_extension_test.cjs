// Fixture-only MV3 isolated-world transport, in a disposable browser profile.
const {chromium}=require('playwright')
const http=require('http'),fs=require('fs'),os=require('os'),path=require('path')
const {spawn}=require('child_process'),{FixtureRouter}=require('../compat/session_router.cjs'),{FixtureRpc}=require('../compat/fixture_rpc.cjs')
;(async()=>{
 const work=path.resolve(__dirname,'..'),base=fs.mkdtempSync(path.join(os.tmpdir(),'nova-extension-test-'))
 const profile=path.join(base,'profile'),ext=path.join(base,'extension')
 fs.mkdirSync(ext);fs.copyFileSync(path.join(work,'compat','fixture_extension','manifest.json'),path.join(ext,'manifest.json'))
 fs.copyFileSync(path.join(work,'compat','fixture_extension','background.js'),path.join(ext,'background.js'))
 fs.copyFileSync(path.join(work,'compat','field_adapter.js'),path.join(ext,'field_adapter.js'))
 const html=fs.readFileSync(path.join(work,'cross_app_browser_fixture.html'))
 const server=http.createServer((req,res)=>{res.writeHead(200,{'Content-Type':'text/html'});res.end(req.url.startsWith('/child_fixture.html')?fs.readFileSync(path.join(work,'child_fixture.html')):html)})
 const otherServer=http.createServer((_req,res)=>{res.writeHead(200,{'Content-Type':'text/html'});res.end(fs.readFileSync(path.join(work,'child_fixture.html')))})
 await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve))
 await new Promise(resolve=>otherServer.listen(0,'127.0.0.1',resolve))
 let ctx,ledgerChild,ledgerRpc
 try{
  ctx=await chromium.launchPersistentContext(profile,{executablePath:'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe',headless:false,
   args:['--disable-background-networking','--no-proxy-server','--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1',`--disable-extensions-except=${ext}`,`--load-extension=${ext}`]})
  const page=ctx.pages()[0]||await ctx.newPage()
  await page.goto(`http://127.0.0.1:${server.address().port}/`);await page.bringToFront()
  let workers=ctx.serviceWorkers();if(!workers.length)workers=[await ctx.waitForEvent('serviceworker',{timeout:10000})]
  const worker=workers.find(x=>x.url().startsWith('chrome-extension://'));if(!worker)throw Error('Fixture extension unavailable')
  await page.locator('#input').click();await page.bringToFront();await page.waitForTimeout(250)
  const result=await worker.evaluate(async()=>{
   const tabs=await chrome.tabs.query({active:true,lastFocusedWindow:true});if(tabs.length!==1)throw Error('Ambiguous fixture tab')
   const id=tabs[0].id
   await chrome.scripting.executeScript({target:{tabId:id,allFrames:true},files:['field_adapter.js']})
   const capture=await fixtureCapture(id)
   const commit=await fixtureCommit(capture,'Fixture Ω',Date.now()+5000)
   const duplicate=await fixtureCommit(capture,'Fixture Ω',Date.now()+5000)
   return {capture:typeof capture==='string'&&capture!=='unsupported',commit,duplicate}
  })
  const actual=await page.locator('#input').inputValue()
  const isolated=await page.evaluate(()=>typeof window.__novaFixtureAdapter==='undefined')
  console.log(JSON.stringify({...result,syntheticInserted:actual.includes('Fixture Ω'),isolated}))
  if(!result.capture||result.commit!=='submitted-unverified'||result.duplicate!=='blocked'||!actual.includes('Fixture Ω')||!isolated)throw Error('Extension fixture failed')
  const receipt=await worker.evaluate(async()=>{
   const [tab]=await chrome.tabs.query({active:true,lastFocusedWindow:true})
   const canceledTicket=await fixtureCapture(tab.id),canceled=await fixtureCancel(canceledTicket)
   const blocked=await fixtureCommit(canceledTicket,'x',Date.now()+5000)
   const appliedTicket=await fixtureCapture(tab.id),applied=await fixtureCommit(appliedTicket,'receipt',Date.now()+5000)
   return {canceled,blocked,applied,afterApplied:await fixtureCancel(appliedTicket)}
  })
  if(receipt.canceled!=='canceled'||receipt.blocked!=='blocked'||receipt.applied!=='submitted-unverified'||receipt.afterApplied!=='possibly-applied')throw Error('Receiver cancellation receipt failed')
  await page.locator('#input').click();await page.bringToFront();await page.waitForTimeout(250)
  const delayed=await worker.evaluate(async()=>{const [t]=await chrome.tabs.query({active:true,lastFocusedWindow:true});return {id:t.id,ticket:await fixtureCapture(t.id)}})
  if(!/^[-0-9a-f]{36}$/i.test(delayed.ticket))throw Error('Context fixture was not captured')
  const wrongTicket=await worker.evaluate(async()=>fixtureCommit('wrong-ticket','x',Date.now()+5000))
  if(wrongTicket!=='blocked')throw Error('Wrong ticket accepted')
  await page.evaluate(()=>{const f=document.querySelector('#form');f.dataset.novaFixtureContext='second';f.dataset.novaFixtureContext='synthetic-conversation'})
  const changed=await worker.evaluate(async x=>fixtureCommit(x.ticket,'x',Date.now()+5000),delayed)
  const parentValue=await page.locator('#input').inputValue()
  await page.frameLocator('#child').locator('#child-input').click();await page.bringToFront();await page.waitForTimeout(250)
  const frameResult=await worker.evaluate(async()=>{
   const [tab]=await chrome.tabs.query({active:true,lastFocusedWindow:true})
   const frames=await chrome.webNavigation.getAllFrames({tabId:tab.id}),child=frames.find(x=>x.frameId!==0)
   if(!child)return {capture:false}
   const ticket=await fixtureCapture(tab.id,child.frameId)
   return {capture:/^[-0-9a-f]{36}$/i.test(ticket),commit:await fixtureCommit(ticket,'inner',Date.now()+5000)}
  })
  const childValue=await page.frameLocator('#child').locator('#child-input').inputValue()
  if(!frameResult.capture||frameResult.commit!=='submitted-unverified'||!childValue.includes('inner')||await page.locator('#input').inputValue()!==parentValue)throw Error('Frame-specific fixture failed')
  await page.evaluate(src=>{const f=document.createElement('iframe');f.id='foreign';f.src=src;document.body.append(f)},`http://127.0.0.1:${otherServer.address().port}/`)
  await page.frameLocator('#foreign').locator('#child-input').click();await page.bringToFront();await page.waitForTimeout(250)
  const foreign=await worker.evaluate(async port=>{
   const [tab]=await chrome.tabs.query({active:true,lastFocusedWindow:true})
   const frames=await chrome.webNavigation.getAllFrames({tabId:tab.id}),child=frames.find(x=>x.url.includes(':'+port+'/'))
   if(!child)return {receiverReady:false,result:'missing'}
   await chrome.scripting.executeScript({target:{tabId:tab.id,frameIds:[child.frameId]},files:['field_adapter.js']})
   const receiver=await chrome.tabs.sendMessage(tab.id,{operation:'capture'},{frameId:child.frameId})
   return {receiverReady:/^[-0-9a-f]{36}$/i.test(receiver.result),result:await fixtureCapture(tab.id,child.frameId)}
  },otherServer.address().port)
  if(!foreign.receiverReady||foreign.result!=='blocked')throw Error('Foreign frame was accepted')
  await page.evaluate(()=>{const f=document.createElement('iframe');f.id='opaque';f.sandbox='allow-scripts';f.src='/child_fixture.html?opaque';document.body.append(f)})
  await page.frameLocator('#opaque').locator('#child-input').click();await page.bringToFront();await page.waitForTimeout(250)
  const opaque=await worker.evaluate(async()=>{
   const [tab]=await chrome.tabs.query({active:true,lastFocusedWindow:true})
   const frames=await chrome.webNavigation.getAllFrames({tabId:tab.id}),child=frames.find(x=>x.url.includes('?opaque'))
   if(!child)return {origin:'missing',result:'missing'}
   const execution=await chrome.scripting.executeScript({target:{tabId:tab.id,frameIds:[child.frameId]},func:()=>self.origin})
   await chrome.scripting.executeScript({target:{tabId:tab.id,frameIds:[child.frameId]},files:['field_adapter.js']})
   const receiver=await chrome.tabs.sendMessage(tab.id,{operation:'capture'},{frameId:child.frameId})
   return {origin:execution[0].result,receiverReady:/^[-0-9a-f]{36}$/i.test(receiver.result),result:await fixtureCapture(tab.id,child.frameId)}
  })
  if(opaque.origin!=='null'||!opaque.receiverReady||opaque.result!=='blocked')throw Error('Opaque frame was accepted')
  await page.locator('#input').click();await page.bringToFront();await page.waitForTimeout(250)
  const expired=await worker.evaluate(async()=>{const [t]=await chrome.tabs.query({active:true,lastFocusedWindow:true});const ticket=await fixtureCapture(t.id);return fixtureCommit(ticket,'late',Date.now()-1)})
  if(expired!=='blocked')throw Error('Expired delivery was accepted')
  const scoped=await worker.evaluate(async()=>{const [t]=await chrome.tabs.query({active:true,lastFocusedWindow:true});const ticket=await fixtureCapture(t.id);const stale=fixtureRevoke('stale-ticket');return {stale,commit:await fixtureCommit(ticket,'scoped',Date.now()+5000)}})
  if(scoped.stale!==false||scoped.commit!=='submitted-unverified')throw Error('Stale cancellation affected a new request')
  const oldTicket=await worker.evaluate(async()=>{const [t]=await chrome.tabs.query({active:true,lastFocusedWindow:true});return fixtureCapture(t.id)})
  if(!/^[-0-9a-f]{36}$/i.test(oldTicket))throw Error('Old overlapping request was not captured')
  const oldCommit=worker.evaluate(async ticket=>fixtureCommit(ticket,'old-write',Date.now()+5000,250),oldTicket)
  for(let i=0;i<20&&!await worker.evaluate(ticket=>fixtureInflight(ticket),oldTicket);i++)await page.waitForTimeout(10)
  if(!await worker.evaluate(ticket=>fixtureInflight(ticket),oldTicket))throw Error('Old request did not reach staging')
  const newTicket=await worker.evaluate(async()=>{const [t]=await chrome.tabs.query({active:true,lastFocusedWindow:true});return fixtureCapture(t.id)})
  if(!/^[-0-9a-f]{36}$/i.test(newTicket))throw Error('New overlapping request was not captured')
  const overlapBefore=await page.locator('#input').evaluate(e=>({value:e.value,at:e.selectionStart}))
  const overlap=await worker.evaluate(async x=>{const revoked=fixtureRevoke(x.oldTicket);return {revoked,commit:await fixtureCommit(x.newTicket,'new-write',Date.now()+5000)}},{oldTicket,newTicket})
  const oldResult=await oldCommit
  const overlapValue=await page.locator('#input').inputValue()
  if(!overlap.revoked||overlap.commit!=='submitted-unverified'||oldResult!=='blocked'||overlapValue!==overlapBefore.value.slice(0,overlapBefore.at)+'new-write'+overlapBefore.value.slice(overlapBefore.at))throw Error('Old request disrupted a newer request')
  const staged=await worker.evaluate(async()=>{const [t]=await chrome.tabs.query({active:true,lastFocusedWindow:true});return fixtureCapture(t.id)})
  if(!/^[-0-9a-f]{36}$/i.test(staged))throw Error('Revocation fixture was not captured')
  const beforeRevoke=await page.locator('#input').inputValue()
  const stagedCommit=worker.evaluate(async ticket=>fixtureCommit(ticket,'revoked',Date.now()+5000,250),staged)
  await page.waitForTimeout(50);await worker.evaluate(ticket=>fixtureRevoke(ticket),staged)
  const revoked=await stagedCommit
  if(revoked!=='blocked'||await page.locator('#input').inputValue()!==beforeRevoke)throw Error('Revoked delivery was applied')
  const pending=await worker.evaluate(async()=>{const [t]=await chrome.tabs.query({active:true,lastFocusedWindow:true});return {id:t.id,ticket:await fixtureCapture(t.id)}})
  if(!/^[-0-9a-f]{36}$/i.test(pending.ticket))throw Error('Tab fixture was not captured')
  const second=await ctx.newPage();await second.goto(`http://127.0.0.1:${server.address().port}/`);await second.bringToFront();await second.locator('#input').click()
  const pageStates={old:await page.evaluate(()=>({visible:document.visibilityState,focused:document.hasFocus()})),next:await second.evaluate(()=>({visible:document.visibilityState,focused:document.hasFocus()}))}
  const switched=await worker.evaluate(async x=>fixtureCommit(x.ticket,'x',Date.now()+5000),pending)
  console.log(JSON.stringify({contextChange:changed,expired,revoked,tabSwitch:switched,secondUntouched:await second.locator('#input').inputValue()==='fixture',pageStates}))
  if(changed!=='blocked'||switched!=='blocked'||await second.locator('#input').inputValue()!=='fixture')throw Error('Extension isolation failed')
  const unapproved=await ctx.newPage();await unapproved.goto('about:blank');await unapproved.bringToFront()
  const rejectedOrigin=await worker.evaluate(async()=>{const [t]=await chrome.tabs.query({active:true,lastFocusedWindow:true});return fixtureCapture(t.id)})
  if(rejectedOrigin!=='blocked')throw Error('Unapproved origin was accepted')
  await unapproved.close()
  await page.bringToFront();await page.locator('#input').click();await page.waitForTimeout(250)
  const beforeInsert=await page.locator('#input').evaluate(e=>({value:e.value,start:e.selectionStart,end:e.selectionEnd}))
  if(beforeInsert.start!==beforeInsert.end)throw Error('Fixture caret not collapsed')
  const real=await worker.evaluate(async()=>{const [t]=await chrome.tabs.query({active:true,lastFocusedWindow:true});const ticket=await fixtureCapture(t.id);return {ticket,state:fixtureState()}})
  if(!real.state||!/^[-0-9a-f]{36}$/i.test(real.ticket))throw Error('End-to-end capture failed')
  const ledgerDir=path.join(base,'ledger');fs.mkdirSync(ledgerDir)
  const python=path.resolve(work,'../../wja/work/bench/Scripts/python.exe')
  ledgerChild=spawn(python,['-B',path.join(work,'compat','ledger_fixture_service.py')],{windowsHide:true,env:{...process.env,NOVA_LEDGER_FIXTURE:ledgerDir}})
  ledgerRpc=new FixtureRpc(ledgerChild);const call=op=>ledgerRpc.call(op)
  const record=await call({op:'new'})
  const store={claim:(id,ticket,record,revision,deadline)=>ledgerRpc.call({op:'claim',id,ticket,record,revision,deadline},{onLate:v=>v===true?call({op:'cancelReserved',id}):undefined}),begin:id=>ledgerRpc.call({op:'begin',id},{onLate:v=>typeof v==='string'&&v?call({op:'cancelBeforeDispatch',id}):undefined}),
   cancelReserved:id=>call({op:'cancelReserved',id}),cancelBeforeDispatch:id=>call({op:'cancelBeforeDispatch',id}),finish:id=>call({op:'finish',id})}
  const origin=`http://127.0.0.1:${server.address().port}`
  const ctxFromState=s=>s&&({origin:s.origin,tabId:s.tabId,frameId:s.frameId,documentId:s.documentId,windowId:s.windowId,generation:s.generation})
  const router=new FixtureRouter({originAllowed:o=>o===origin,currentContext:async()=>ctxFromState(await worker.evaluate(()=>fixtureState())),
   send:async(context,payload)=>{
    const now=ctxFromState(await worker.evaluate(()=>fixtureState()))
    if(!FixtureRouter.same(context,now)||payload.signal.aborted)return 'blocked'
    const {signal,...message}=payload
    const abort=()=>{worker.evaluate(ticket=>fixtureRevoke(ticket),message.ticket).catch(()=>{})}
    signal.addEventListener('abort',abort,{once:true})
    try{return await worker.evaluate(async p=>fixtureCommit(p.ticket,p.text,p.deadline),message)}
    finally{signal.removeEventListener('abort',abort)}
   },store})
  if(!await router.capture('fixture-request',ctxFromState(real.state),real.ticket,Date.now()+50000)||!router.bindRecord('fixture-request',record.id))throw Error('Router capture failed')
  const delivery=await router.deliver('fixture-request',record.revision)
  const persisted=await call({op:'status',id:'fixture-request'})
  const fixtureText=await page.locator('#input').inputValue()
  const exact=fixtureText===beforeInsert.value.slice(0,beforeInsert.start)+'synthetic fixture'+beforeInsert.value.slice(beforeInsert.end)
  console.log(JSON.stringify({endToEnd:delivery,ledger:persisted,exactSyntheticInsertion:exact}))
  if(delivery!=='uncertain'||persisted!=='uncertain'||!exact)throw Error('End-to-end fixture failed')
  const navigationTicket=await worker.evaluate(async()=>{const [t]=await chrome.tabs.query({active:true,lastFocusedWindow:true});return fixtureCapture(t.id)})
  if(!/^[-0-9a-f]{36}$/i.test(navigationTicket))throw Error('Navigation fixture was not captured')
  await page.reload();await page.waitForTimeout(150)
  const navigationReceipt=await worker.evaluate(ticket=>fixtureCancel(ticket),navigationTicket)
  if(navigationReceipt!=='unknown')throw Error('Lost document was incorrectly confirmed')
 }finally{
  if(ledgerRpc)await ledgerRpc.close()
  if(ctx)await ctx.close();await new Promise(resolve=>server.close(resolve));await new Promise(resolve=>otherServer.close(resolve))
  const resolved=path.resolve(base),tmp=path.resolve(os.tmpdir())+path.sep
  if(resolved.startsWith(tmp)&&path.basename(resolved).startsWith('nova-extension-test-'))fs.rmSync(resolved,{recursive:true,force:true})
 }
})().catch(e=>{console.error('Extension fixture:',e.message);process.exitCode=1})
