from pathlib import Path
p=Path('work/cross_app_stage/speech21.py');s=p.read_text(encoding='utf-8-sig')
old='''        done = threading.Event()
        def monitor():
            while not done.wait(.025):
                if keys.capture() != keys.dest:
                    keys.dest = None
                    break
        threading.Thread(target=monitor, daemon=True).start()'''
new='''        done = threading.Event()
        monitored_dest = keys.dest
        def monitor():
            while not done.wait(.025):
                changed = keys.capture() != monitored_dest
                if done.is_set(): return
                if changed:
                    if keys.dest is monitored_dest: keys.dest = None
                    return
        monitor_thread = threading.Thread(target=monitor, daemon=True)
        monitor_thread.start()'''
assert old in s;s=s.replace(old,new)
p.write_text(s,encoding='utf-8')
p=Path('work/cross_app_stage/app/ui/app.js');s=p.read_text(encoding='utf-8')
old="if(!deliver(dest,result.text)){await refreshEngine();hold(result.text,result.id);badge(token==='review'?12:5);await refresh();return}"
new="if(!deliver(dest,result.text)){await refreshEngine();hold(result.text,result.id);if(result.delivery_state==='uncertain')show('held','Insertion outcome uncertain · Check the original editor before resolving');else if(result.delivery_state==='blocked')show('held','Insertion blocked · Text kept for review');badge(token==='review'?12:5);await refresh();return}"
assert old in s;s=s.replace(old,new);p.write_text(s,encoding='utf-8')
