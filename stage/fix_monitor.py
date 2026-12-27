from pathlib import Path
p=Path('work/cross_app_stage/speech21.py');s=p.read_text(encoding='utf-8-sig')
s=s.replace('''        done = threading.Event()
        monitored_dest = keys.dest''','''        done = threading.Event()
        monitor_lock = threading.Lock()
        monitored_dest = keys.dest''')
s=s.replace('''                if done.is_set(): return
                if changed:
                    if keys.dest is monitored_dest: keys.dest = None
                    return''','''                with monitor_lock:
                    if done.is_set(): return
                    if changed:
                        if keys.dest is monitored_dest: keys.dest = None
                        return''')
s=s.replace('''        finally:
            done.set()
            keys.dest = None
    if cmd == 'status':''','''        finally:
            with monitor_lock:
                done.set()
                keys.dest = None
    if cmd == 'status':''')
p.write_text(s,encoding='utf-8')
