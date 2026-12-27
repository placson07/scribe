from pathlib import Path
p=Path('work/cross_app_stage/broker.cjs');s=p.read_text(encoding='utf-8-sig')
s=s.replace(" start(target){\n  if(this.attempt||", " start(target){\n  if(this.attempt&&this.attempt.stage==='captured'&&this.clock()>=this.attempt.target.deadline){this.attempt.cancelled=true;this.attempt=null}\n  if(this.attempt||")
s=s.replace("   const text=await this.ledger.begin(a.target.ticket);begun=typeof text==='string'&&text.length>0\n   if(!begun){await this.ledger.cancelReserved(a.target.ticket);return 'blocked'}", "   const text=await this.ledger.begin(a.target.ticket);begun=typeof text==='string'\n   if(!begun){return await this.ledger.cancelReserved(a.target.ticket)===true?'blocked':'uncertain'}\n   if(!text){return await this.ledger.cancelBeforeDispatch(a.target.ticket)===true?'blocked':'uncertain'}")
p.write_text(s,encoding='utf-8')
