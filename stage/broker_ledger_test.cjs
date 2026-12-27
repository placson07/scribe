'use strict'
const assert=require('assert'),fs=require('fs'),os=require('os'),path=require('path'),{spawn}=require('child_process')
const {Broker}=require('./broker.cjs'),{FixtureRpc}=require('../compat/fixture_rpc.cjs')
const root=fs.mkdtempSync(path.join(os.tmpdir(),'nova-broker-integration-'))
const child=spawn(process.env.NOVA_TEST_PY,[path.join(__dirname,'../compat/ledger_fixture_service.py')],{env:{...process.env,NOVA_LEDGER_FIXTURE:root},stdio:['pipe','pipe','pipe']})
const rpc=new FixtureRpc(child)
const store={
 claim:(id,record,revision,deadline)=>rpc.call({op:'claim',id,ticket:id+'-ticket',record,revision,deadline}),
 begin:id=>rpc.call({op:'begin',id}),cancelReserved:id=>rpc.call({op:'cancelReserved',id}),
 cancelBeforeDispatch:id=>rpc.call({op:'cancelBeforeDispatch',id}),finish:id=>rpc.call({op:'finish',id})
}
;(async()=>{
 const item=await rpc.call({op:'new'});let sent=0
 const broker=new Broker({ledger:store,authorize:()=>true,transport:{validate:async()=>true,send:async(_t,text)=>{assert.equal(text,'synthetic fixture');sent++}}})
 const t={connection:'connection',profile:'profile',origin:'https://example.test',document:'doc',editor:'field',recipient:'recipient',ticket:'attempt',record:item.id,revision:item.revision,tab:1,window:1,frame:0,generation:1,deadline:Date.now()+5000}
 assert(broker.start(t));assert.equal(await broker.deliver('attempt','connection'),'uncertain');assert.equal(sent,1)
 assert.equal(await rpc.call({op:'status',id:'attempt'}),'uncertain')
 assert(!broker.start({...t,ticket:'attempt2',deadline:Date.now()+5000}));assert.equal(sent,1)
 console.log('PASS staged broker to SQLite fixture, uncertain persistence and duplicate-record block')
})().catch(e=>{console.error(e);process.exitCode=1}).finally(async()=>{
 await rpc.close()
 const parent=fs.realpathSync(os.tmpdir()),resolved=fs.realpathSync(root)
 if(fs.lstatSync(root).isSymbolicLink()||path.dirname(resolved)!==parent||!path.basename(resolved).startsWith('nova-broker-integration-'))throw Error('unsafe cleanup')
 fs.rmSync(resolved,{recursive:true,force:true})
})
