// Staging-only delivery coordinator. The caller must authenticate transport,
// authorization and target capture. This file is not a native host.
'use strict'
class Broker {
 constructor({ledger,transport,authorize,clock=Date.now}){
  this.ledger=ledger;this.transport=transport;this.authorize=authorize;this.clock=clock
  this.attempt=null;this.used=new Set();this.starting=false
 }
 static snapshot(input){
  if(!input||typeof input!=='object')return null
  const fields=['connection','profile','origin','document','editor','recipient','ticket','record','revision','tab','window','frame','generation','deadline']
  const out=Object.create(null)
  for(const k of fields){const d=Object.getOwnPropertyDescriptor(input,k);if(!d||!('value' in d))return null;out[k]=d.value}
  return Object.freeze(out)
 }
 static recipientTarget(t){const {connection,origin,document,editor,recipient,ticket,tab,window,frame,generation,deadline}=t;return Object.freeze({connection,origin,document,editor,recipient,ticket,tab,window,frame,generation,deadline})}
 static valid(t){
  if(!t||typeof t!=='object'||!['connection','profile','origin','document','editor','recipient','ticket','record'].every(k=>typeof t[k]==='string'&&t[k].length>0&&t[k].length<=256))return false
  if(!Number.isSafeInteger(t.revision)||t.revision<1||!Number.isSafeInteger(t.tab)||t.tab<0||!Number.isSafeInteger(t.window)||t.window<0||t.frame!==0||!Number.isSafeInteger(t.generation)||t.generation<0||!Number.isFinite(t.deadline))return false
  try{const u=new URL(t.origin);return u.protocol==='https:'&&u.origin===t.origin}catch{return false}
 }
 alive(a){
  const current=()=>this.attempt===a&&!a.cancelled&&!a.controller.signal.aborted&&this.clock()<a.target.deadline
  if(!current())return false
  try{return this.authorize(a.target)===true&&current()}catch{return false}
 }
 start(input){
  const target=Broker.snapshot(input)
  if(this.attempt&&this.attempt.stage==='captured'&&this.clock()>=this.attempt.target.deadline){this.attempt.cancelled=true;this.attempt=null}
  if(this.starting||this.attempt||this.used.size>=4096||!Broker.valid(target)||this.used.has(target.ticket)||target.deadline<=this.clock()||target.deadline>this.clock()+300000)return false
  this.starting=true
  try{
   if(this.authorize(target)!==true||this.attempt||target.deadline<=this.clock())return false
   const a={target,cancelled:false,stage:'captured',controller:new AbortController()}
   this.used.add(target.ticket);this.attempt=a;return true
  }catch{return false}finally{this.starting=false}
 }
 cancel(ticket,connection){
  const a=this.attempt
  if(!a||a.target.ticket!==ticket||a.target.connection!==connection)return 'unknown'
  a.cancelled=true
  a.controller.abort()
  if(a.stage==='captured'){this.attempt=null;return 'blocked'}
  return ['dispatched','quarantined'].includes(a.stage)?'uncertain':'cancelling'
 }
 async deliver(ticket,connection){
  const a=this.attempt
  if(!a||a.target.ticket!==ticket||a.target.connection!==connection||a.stage!=='captured')return 'blocked'
  a.stage='preparing'
  const work=this.run(a)
  let timer
  const timeout=new Promise(resolve=>{timer=setTimeout(()=>{a.cancelled=true;a.controller.abort();resolve('uncertain')},Math.max(0,a.target.deadline-this.clock()))})
  try{return await Promise.race([work,timeout])}finally{clearTimeout(timer)}
 }
 async run(a){
  let claimed=false,begun=false,dispatched=false,claimStarted=false
  try{
   if(!this.alive(a)||await this.transport.validate(Broker.recipientTarget(a.target),a.controller.signal)!==true||!this.alive(a))return 'blocked'
   claimStarted=true
   claimed=await this.ledger.claim(a.target.ticket,a.target.record,a.target.revision,a.target.deadline)
   if(claimed!==true)return 'blocked'
   if(!this.alive(a)){return await this.ledger.cancelReserved(a.target.ticket)===true?'blocked':'uncertain'}
   const text=await this.ledger.begin(a.target.ticket);begun=typeof text==='string'
   if(!begun){return await this.ledger.cancelReserved(a.target.ticket)===true?'blocked':'uncertain'}
   if(!text){return await this.ledger.cancelBeforeDispatch(a.target.ticket)===true?'blocked':'uncertain'}
   if(!this.alive(a)||await this.transport.validate(Broker.recipientTarget(a.target),a.controller.signal)!==true||!this.alive(a)){
    return await this.ledger.cancelBeforeDispatch(a.target.ticket)===true?'blocked':'uncertain'
   }
   // After this assignment transport invocation is treated as possibly applied.
   a.stage='dispatched';dispatched=true
   try{await this.transport.send(Broker.recipientTarget(a.target),text,a.controller.signal)}catch{a.controller.abort()}
   await this.ledger.finish(a.target.ticket)
   return 'uncertain'
  }catch{
   if(dispatched)return 'uncertain'
   if(begun){try{if(await this.ledger.cancelBeforeDispatch(a.target.ticket)===true)return 'blocked'}catch{}return 'uncertain'}
   if(claimed){try{if(await this.ledger.cancelReserved(a.target.ticket)===true)return 'blocked'}catch{}return 'uncertain'}
   // A failed claim can complete later; before claim no text was released.
   return claimStarted?'uncertain':'blocked'
  }finally{
   if(this.attempt===a){
    if(dispatched){a.controller.abort();a.stage='quarantined';a.target=Object.freeze({connection:a.target.connection,ticket:a.target.ticket})}
    else this.attempt=null
   }
  }
 }
}
module.exports={Broker}

