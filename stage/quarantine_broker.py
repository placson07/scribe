from pathlib import Path
p=Path('work/cross_app_stage/broker.cjs');s=p.read_text(encoding='utf-8-sig')
s=s.replace("return a.stage==='dispatched'?'uncertain':'cancelling'", "return ['dispatched','quarantined'].includes(a.stage)?'uncertain':'cancelling'")
s=s.replace("  }finally{if(this.attempt===a)this.attempt=null}", "  }finally{if(this.attempt===a){if(dispatched)a.stage='quarantined';else this.attempt=null}}")
p.write_text(s,encoding='utf-8')
p=Path('work/cross_app_stage/broker_ledger_test.cjs');s=p.read_text(encoding='utf-8-sig')
s=s.replace(" assert(broker.start({...t,ticket:'attempt2',deadline:Date.now()+5000}));assert.equal(await broker.deliver('attempt2','connection'),'blocked');assert.equal(sent,1)", " assert(!broker.start({...t,ticket:'attempt2',deadline:Date.now()+5000}));assert.equal(sent,1)")
p.write_text(s,encoding='utf-8')
