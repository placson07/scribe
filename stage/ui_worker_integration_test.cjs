'use strict'
const {chromium}=require('playwright')
const path=require('path'),fs=require('fs'),crypto=require('crypto'),readline=require('readline'),{spawn,execFileSync}=require('child_process'),{pathToFileURL}=require('url'),assert=require('assert')
const stage=__dirname,python=process.env.NOVA_TEST_PY
async function runCase(browser,decision){
 const name='ui-ipc-'+crypto.randomBytes(8).toString('hex'),root=path.join(stage,'profiles',name),env={...process.env,NOVA_STAGE_PROFILE:name}
 const uid=execFileSync(python,['-B',path.join(stage,'ui_ipc_seed.py')],{env,encoding:'utf8'}).trim()
 const worker=spawn(python,['-B',path.join(stage,'speech21.py')],{env,stdio:['pipe','pipe','pipe'],windowsHide:true})
 const lines=readline.createInterface({input:worker.stdout});let pending=[],queue=Promise.resolve()
 lines.on('line',line=>{const resolve=pending.shift();if(resolve)resolve(line)})
 function request(cmd){const next=queue.then(()=>new Promise((resolve,reject)=>{const timer=setTimeout(()=>reject(Error('worker timeout')),5000);pending.push(line=>{clearTimeout(timer);resolve(line)});worker.stdin.write(cmd+'\n')}));queue=next.catch(()=>{});return next}
 let page
 try{
  page=await browser.newPage()
  await page.exposeFunction('stageWorker',request)
  await page.addInitScript(()=>{
   window.allow=true;window.confirm=()=>window.allow
   window.nova=async cmd=>{
    if(cmd==='status'||cmd.startsWith('db:')||cmd==='diagnostic-status')return await window.stageWorker(cmd)
    await new Promise(r=>setTimeout(r,10));let out={}
    if(cmd==='mode')out=false
    else if(cmd==='controls')out={settings:{device:'',mode:'hold',position:0,size:100,sounds:false,review:false},devices:[],startup:false}
    else if(cmd==='engine-status')out={mode:'auto',model:'synthetic',hardware:{},devices:[]}
    else if(cmd==='cleanup-settings')out={mode:'balanced',style:'natural',effective_profile:'balanced_natural',version:'fixture'}
    else if(cmd==='settings')out={settings:{mods:1,key:90,phrase:''}}
    else if(cmd==='native:window-active')out=true
    return JSON.stringify(out)
   }
  })
  await page.goto(pathToFileURL(path.join(stage,'app/ui/index.html')).href)
  await page.waitForFunction(()=>document.getElementById('held').textContent==='synthetic text',{timeout:10000})
  const status=JSON.parse(await request('db:'+JSON.stringify({op:'delivery-status',id:uid})))
  assert.equal(status.state,'uncertain')
  await page.evaluate(async which=>{await document.getElementById(which).onclick()},decision)
  const check=JSON.parse(await request('db:'+JSON.stringify({op:'delivery-status',id:uid})))
  assert(!check.error)
  assert(!check.state)
  const item=JSON.parse(await request('db:'+JSON.stringify({op:'select',id:uid})))
  assert(!item.error)
  assert(!item.id)
  console.log('PASS staged UI and real worker: '+decision+' resolves synthetic uncertain item')
 }finally{
  if(page)await page.close()
  worker.stdin.end();await new Promise(resolve=>{if(worker.exitCode!==null)return resolve();worker.once('exit',resolve);setTimeout(()=>{worker.kill();resolve()},3000)})
  lines.close()
  const parent=fs.realpathSync(path.join(stage,'profiles')),resolved=fs.realpathSync(root)
  if(fs.lstatSync(root).isSymbolicLink()||path.dirname(resolved)!==parent||path.basename(resolved)!==name||!name.startsWith('ui-ipc-'))throw Error('unsafe cleanup')
  fs.rmSync(resolved,{recursive:true,force:true})
 }
}
;(async()=>{
 const browser=await chromium.launch({headless:true,executablePath:'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe',args:['--disable-background-networking','--no-proxy-server','--host-resolver-rules=MAP * ~NOTFOUND']})
 try{await runCase(browser,'resolved');await runCase(browser,'discard')}finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
