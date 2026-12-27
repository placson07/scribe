'use strict'
const assert=require('assert');const {Broker}=require('./broker.cjs')
const base={connection:'connection',profile:'profile',origin:'https://example.test',document:'doc',editor:'field',recipient:'recipient',ticket:'ticket',record:'record',revision:1,tab:1,window:1,frame:0,generation:1,deadline:10000}
const defer=()=>{let resolve;const promise=new Promise(r=>resolve=r);return {promise,resolve}}
const ledger=()=>({claimed:0,begun:0,finished:0,async claim(){this.claimed++;return true},async begin(){this.begun++;return 'synthetic text'},async finish(){this.finished++;return true},async cancelReserved(){return true},async cancelBeforeDispatch(){return true}})
;(async()=>{
 let l=ledger(),sent=0,gate=defer(),t={validate:async()=>true,send:async()=>{sent++;await gate.promise}}
 let b=new Broker({ledger:l,transport:t,authorize:()=>true,clock:()=>0})
 assert(b.start(base));let pending=b.deliver('ticket','connection');await new Promise(r=>setImmediate(r))
 assert.equal(sent,1);assert.equal(b.start({...base,ticket:'ticket2'}),false);assert.equal(await b.deliver('ticket','connection'),'blocked')
 assert.equal(b.cancel('ticket','wrong'),'unknown');assert.equal(b.cancel('ticket','connection'),'uncertain');gate.resolve();assert.equal(await pending,'uncertain');assert.equal(l.finished,1)
 assert.equal(b.start(base),false)
 l=ledger();let waiting=defer();l.claim=async()=>{await waiting.promise;return true};sent=0
 b=new Broker({ledger:l,transport:{validate:async()=>true,send:async()=>sent++},authorize:()=>true,clock:()=>0});assert(b.start({...base,ticket:'cancel'}))
 pending=b.deliver('cancel','connection');await new Promise(r=>setImmediate(r));assert.equal(b.cancel('cancel','connection'),'cancelling');waiting.resolve();assert.equal(await pending,'blocked');assert.equal(sent,0)
 l=ledger();let allowed=true;b=new Broker({ledger:l,transport:{validate:async()=>{allowed=false;return true},send:async()=>{throw Error('must not send')}},authorize:()=>allowed,clock:()=>0});assert(b.start({...base,ticket:'revoked'}));assert.equal(await b.deliver('revoked','connection'),'blocked');assert.equal(l.claimed,0)
 assert(!b.start({...base,ticket:'foreign',frame:1}));assert(!b.start({...base,ticket:'insecure',origin:'http://example.test'}))
 l=ledger();let cleaned=0;l.begin=async()=>'';l.cancelBeforeDispatch=async()=>{cleaned++;return true}
 b=new Broker({ledger:l,transport:{validate:async()=>true,send:async()=>{throw Error('empty sent')}},authorize:()=>true,clock:()=>0})
 assert(b.start({...base,ticket:'empty'}));assert.equal(await b.deliver('empty','connection'),'blocked');assert.equal(cleaned,1)
 let now=0;b=new Broker({ledger:ledger(),transport:{},authorize:()=>true,clock:()=>now});assert(b.start({...base,ticket:'expired',deadline:10}));now=11;assert(b.start({...base,ticket:'fresh',deadline:20}))
 let observed;l=ledger();b=new Broker({ledger:l,transport:{validate:async t=>{observed=t;return true},send:async()=>{}},authorize:()=>true,clock:()=>0})
 assert(b.start({...base,ticket:'minimized'}));assert.equal(await b.deliver('minimized','connection'),'uncertain');assert(!('record' in observed));assert(!('revision' in observed));assert(!('profile' in observed))
 const getter={...base};Object.defineProperty(getter,'ticket',{get(){throw Error('getter executed')}});assert(!b.start(getter))
 let checks=0,clockValue=0,lateSends=0;l=ledger()
 b=new Broker({ledger:l,clock:()=>clockValue,authorize:()=>{checks++;if(checks===6)clockValue=10000;return true},transport:{validate:async()=>true,send:async()=>lateSends++}})
 assert(b.start({...base,ticket:'deadline-race'}));assert.equal(await b.deliver('deadline-race','connection'),'blocked');assert.equal(lateSends,0)
 checks=0;l=ledger();let nested
 b=new Broker({ledger:l,clock:()=>0,authorize:()=>{checks++;if(checks===1)nested=b.start({...base,ticket:'nested'});return true},transport:{}})
 assert(b.start({...base,ticket:'outer'}));assert.equal(nested,false);assert.equal(b.cancel('outer','connection'),'blocked')
 // A timed-out pre-dispatch validation remains owned until the late callback returns.
 let slow=defer();l=ledger();b=new Broker({ledger:l,transport:{validate:()=>slow.promise,send:async()=>{throw Error('late dispatch')}},authorize:()=>true})
 assert(b.start({...base,ticket:'slow-validation',deadline:Date.now()+30}));assert.equal(await b.deliver('slow-validation','connection'),'uncertain')
 assert(!b.start({...base,ticket:'while-stalled',deadline:Date.now()+5000}));slow.resolve(true);await new Promise(r=>setImmediate(r));assert.equal(l.claimed,0)
 assert(b.start({...base,ticket:'after-drain',deadline:Date.now()+5000}));assert.equal(b.cancel('after-drain','connection'),'blocked')
 // A transport that ignores abort leaves the connection quarantined after it settles.
 slow=defer();l=ledger();let signal
 b=new Broker({ledger:l,transport:{validate:async()=>true,send:async(_t,_x,s)=>{signal=s;await slow.promise}},authorize:()=>true})
 assert(b.start({...base,ticket:'slow-send',deadline:Date.now()+30}));assert.equal(await b.deliver('slow-send','connection'),'uncertain');assert(signal.aborted)
 assert(!b.start({...base,ticket:'while-send-stalled',deadline:Date.now()+5000}));slow.resolve();await new Promise(r=>setImmediate(r))
 assert.equal(l.finished,1);assert(!b.start({...base,ticket:'after-send',deadline:Date.now()+5000}))
 console.log('PASS broker serialization, cancel, revocation and target policy')
})().catch(e=>{console.error(e);process.exit(1)})
