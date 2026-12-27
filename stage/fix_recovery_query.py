from pathlib import Path
p=Path('work/cross_app_stage/recovery.py');s=p.read_text(encoding='utf-8-sig')
s=s.replace("""        WHERE record_id=? AND state IN ('reserved','sending','uncertain','confirmed')
        ORDER BY updated DESC LIMIT 1""", """        WHERE record_id=? AND local_discarded=0 AND
          (state IN ('reserved','sending','uncertain') OR
           (state='confirmed' AND EXISTS(SELECT 1 FROM records r WHERE r.id=delivery_intents.record_id AND r.rev=delivery_intents.revision)))
        ORDER BY CASE WHEN state IN ('reserved','sending','uncertain') THEN 0 ELSE 1 END, updated DESC LIMIT 1""")
p.write_text(s,encoding='utf-8')
