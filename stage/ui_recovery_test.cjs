'use strict'
const {chromium}=require('playwright')
const path=require('path'),{pathToFileURL}=require('url'),assert=require('assert')
;(async()=>{
 const browser=await chromium.launch({headless:true,executablePath:'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe',args:['--disable-background-networking','--no-proxy-server','--host-resolver-rules=MAP * ~NOTFOUND']})
 try{
  const page=await browser.newPage()
  await page.addInitScript(()=>{
   window.ops=[];window.allow=false;window.rev=1;window.confirm=()=>window.allow
   window.nova=async cmd=>{
    await new Promise(r=>setTimeout(r,5))
    let out={}
    if(cmd==='mode')out=false
    else if(cmd==='controls')out={settings:{device:'',mode:'hold',position:0,size:100,sounds:false,review:false},devices:[],startup:false}
    else if(cmd==='engine-status')out={mode:'auto',model:'synthetic',hardware:{},devices:[]}
    else if(cmd==='cleanup-settings')out={mode:'balanced',style:'natural',effective_profile:'balanced_natural',version:'fixture'}
    else if(cmd==='settings')out={settings:{mods:1,key:90,phrase:''}}
    else if(cmd==='status')out={id:'synthetic-id',state:'held',held:'synthetic text'}
    else if(cmd==='diagnostic-status')out={armed:false,active:false}
    else if(cmd.startsWith('db:')){
      const req=JSON.parse(cmd.slice(3));window.ops.push(req)
      if(req.op==='list')out={rows:[],days:0}
      if(req.op==='delivery-status'){
       if(window.holdStatus)await new Promise(resolve=>{window.releaseStatus=resolve})
       out={state:'uncertain',request:'attempt',revision:1,current_revision:window.rev}
      }
    }
    else if(cmd==='native:window-active')out=true
    return JSON.stringify(out)
   }
  })
  await page.goto(pathToFileURL(path.join(__dirname,'app/ui/index.html')).href)
  await page.waitForFunction(()=>document.querySelector('#held').textContent==='synthetic text')
  await page.evaluate(async()=>{window.allow=false;await document.getElementById('resolved').onclick()})
  assert.equal(await page.evaluate(()=>window.ops.some(x=>x.op==='delivery-confirm')),false)
  await page.evaluate(async()=>{window.allow=true;await document.getElementById('resolved').onclick()})
  const confirm=await page.evaluate(()=>window.ops.find(x=>x.op==='delivery-confirm'))
  assert.deepEqual(confirm,{op:'delivery-confirm',id:'synthetic-id',request:'attempt',revision:1,acknowledged:true})
  await page.evaluate(()=>{hold('synthetic text','synthetic-id');window.holdStatus=true;window.pendingAction=document.getElementById('resolved').onclick()})
  await page.waitForFunction(()=>typeof window.releaseStatus==='function')
  await page.evaluate(async()=>{hold('different synthetic text','other-id');window.releaseStatus();await window.pendingAction;window.holdStatus=false})
  assert.equal(await page.evaluate(()=>window.ops.filter(x=>x.op==='delivery-confirm').length),1)
  await page.evaluate(()=>{window.rev=2;hold('synthetic text','synthetic-id')})
  await page.evaluate(async()=>{window.allow=false;await document.getElementById('discard').onclick()})
  assert.equal(await page.evaluate(()=>window.ops.some(x=>x.op==='delivery-discard')),false)
  await page.evaluate(async()=>{window.allow=true;await document.getElementById('discard').onclick()})
  const discard=await page.evaluate(()=>window.ops.find(x=>x.op==='delivery-discard'))
  assert.deepEqual(discard,{op:'delivery-discard',id:'synthetic-id',request:'attempt',revision:1,current_revision:2,acknowledged:true})
  assert.equal(await page.evaluate(()=>window.ops.some(x=>x.op==='delete')),false)
  console.log('PASS staged UI explicit confirmation, cancellation and local uncertain discard')
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exit(1)})

