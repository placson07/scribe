from pathlib import Path
p=Path('work/cross_app_stage/broker_test.cjs');s=p.read_text(encoding='utf-8-sig')
needle=" console.log('PASS broker serialization, cancel, revocation and target policy')"
insert=""" // A timed-out pre-dispatch validation remains owned until the late callback returns.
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
"""
assert needle in s;s=s.replace(needle,insert+needle);p.write_text(s,encoding='utf-8')
