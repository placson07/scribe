from pathlib import Path
p=Path('work/cross_app_stage/broker.cjs');s=p.read_text(encoding='utf-8-sig')
s=s.replace("const a={target,cancelled:false,stage:'captured'}","const a={target,cancelled:false,stage:'captured',controller:new AbortController()}")
s=s.replace("  a.cancelled=true\n  if(a.stage", "  a.cancelled=true\n  a.controller.abort()\n  if(a.stage")
s=s.replace("  a.stage='preparing';let claimed=false,begun=false,dispatched=false\n  try{", """  a.stage='preparing'
  const work=this.run(a)
  let timer
  const timeout=new Promise(resolve=>{timer=setTimeout(()=>{a.cancelled=true;a.controller.abort();resolve('uncertain')},Math.max(0,a.target.deadline-this.clock()))})
  try{return await Promise.race([work,timeout])}finally{clearTimeout(timer)}
 }
 async run(a){
  let claimed=false,begun=false,dispatched=false,claimStarted=false
  try{""")
s=s.replace("this.transport.validate(Broker.recipientTarget(a.target))", "this.transport.validate(Broker.recipientTarget(a.target),a.controller.signal)")
s=s.replace("   claimed=await this.ledger.claim", "   claimStarted=true\n   claimed=await this.ledger.claim")
s=s.replace("this.transport.send(Broker.recipientTarget(a.target),text)","this.transport.send(Broker.recipientTarget(a.target),text,a.controller.signal)")
s=s.replace("   // An asynchronous claim can succeed after an error; conservatively report unknown.\n   return 'uncertain'", "   // A failed claim can complete later; before claim no text was released.\n   return claimStarted?'uncertain':'blocked'")
p.write_text(s,encoding='utf-8')
