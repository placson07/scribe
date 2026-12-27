from pathlib import Path
p=Path('work/cross_app_stage/recovery_test.py');s=p.read_text(encoding='utf-8-sig')
s=s.replace("print('PASS staged recovery explicit confirmation, stale requests, restart, and statistics')", """with tempfile.TemporaryDirectory(prefix='nova-recovery-stale-') as root:
    with DeliveryStore(root) as owner:
        s,l=owner.store,owner.ledger
        uid=s.new();s.queue(uid);gen=s.claim(uid);s.commit(uid,gen,'synthetic text',10)
        assert deliver(l,s,Keys(),('fixture',),uid,'synthetic text')=='uncertain'
        d=status(s,uid);s.edit(uid,d['revision'],'edited synthetic text')
        assert not confirm_delivered(s,l,uid,d['request'],d['revision'],True)
        assert l.status(d['request'])=='uncertain'
        assert not l.claim('newrequest','newticket',uid,d['revision']+1)
print('PASS staged recovery explicit confirmation, stale requests, restart, and statistics')""")
p.write_text(s,encoding='utf-8')
