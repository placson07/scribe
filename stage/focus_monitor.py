"""Staging-only monitoring of an owned capture session."""
import threading

class FocusMonitor:
    def __init__(self, keys, interval=.025):
        self.keys=keys
        self.destination=keys.dest
        self.interval=interval
        self.done=threading.Event()
        self.lock=threading.Lock()
        self.thread=threading.Thread(target=self._run, daemon=True)
    def start(self):
        self.thread.start()
        return self
    def _run(self):
        while not self.done.wait(self.interval):
            try: changed=self.keys.capture()!=self.destination
            except Exception: changed=True
            with self.lock:
                if self.done.is_set(): return
                if changed:
                    if self.keys.dest is self.destination:self.keys.dest=None
                    return
    def close(self):
        with self.lock:
            self.done.set()
            if self.keys.dest is self.destination:self.keys.dest=None
