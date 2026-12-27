"""Bounded, synchronized physical shortcut edge state."""
from collections import deque
from threading import Lock
import time

MODIFIERS = {16:4, 160:4, 161:4, 17:2, 162:2, 163:2, 18:1, 164:1, 165:1, 91:8, 92:8}

class ShortcutState:
    def __init__(self, clock=time.monotonic, capacity=64):
        self.lock=Lock(); self.clock=clock; self.capacity=capacity
        self.events=deque(); self.binding=None; self.enabled=False; self.accept=True
        self.key_down=False; self.suppress=False; self.live=None; self.active=None; self.cancel_serial=None; self.serial=0; self.overflow=False
    def configure(self, binding, key_down=False):
        with self.lock:
            if self.suppress: raise RuntimeError('Release shortcut before changing it')
            self.binding=dict(binding); self.enabled=True; self.accept=True; self.key_down=key_down
            self.live=None; self.active=None; self.cancel_serial=None; self.events.clear(); self.overflow=False
    def disable(self):
        with self.lock:
            self.enabled=False; self.live=None; self.active=None; self.cancel_serial=None; self.events.clear(); self.overflow=False
    def finish(self):
        with self.lock:
            self.active=None;self.cancel_serial=None;self.events.clear();self.overflow=False;self.accept=False
    def ready(self):
        with self.lock:self.accept=True
    def manual_start(self):
        with self.lock:
            self.events.clear();self.overflow=False;self.cancel_serial=None;self.accept=True;self.active=0
    def held(self):
        with self.lock:return self.suppress
    def _push(self, kind, serial):
        if len(self.events)>=self.capacity:
            self.events.clear(); self.overflow=True
        else:self.events.append((kind,serial,self.clock()))
    def event(self, vk, is_down, mods, injected=False):
        with self.lock:
            if injected or not self.binding:return False
            if vk==27 and is_down:
                if self.active is not None:self.cancel_serial=self.active
                else:self.events.clear();self.live=None;self.overflow=False
                return False
            key=self.binding['key']
            if vk!=key:
                bit=MODIFIERS.get(vk,0)
                if self.live is not None and bit and mods!=self.binding['mods']:
                    self._push('release',self.live); self.live=None
                return False
            if not is_down:
                self.key_down=False
                if self.live is not None:self._push('release',self.live);self.live=None
                self.suppress=False
                return False
            was_down=self.key_down;self.key_down=True
            if not was_down and self.enabled and mods==self.binding['mods']:
                self.suppress=True
                if self.accept:
                    self.serial+=1;self.live=self.serial;self._push('press',self.live)
                return False
            return was_down and self.suppress
    def poll(self, recording=False, toggle=False):
        with self.lock:
            if recording and self.cancel_serial is not None and self.cancel_serial==self.active:
                self.events.clear();self.overflow=False;self.cancel_serial=None;return 'cancel'
            if self.overflow:
                self.overflow=False;self.events.clear();return 'lost'
            if not recording and toggle:
                presses=[(serial,stamp) for kind,serial,stamp in self.events if kind=='press' and self.clock()-stamp<.25]
                if len(presses)>=2:
                    self.events.clear()
                    if len(presses)%2==0:return ''
                    serial,stamp=presses[-1]
                    if self.clock()-stamp<.25:self.active=serial;return 'press'
                    return ''
            while self.events:
                kind,serial,stamp=self.events.popleft()
                if kind=='cancel':
                    if recording and serial==self.active:return 'cancel'
                elif kind=='release':
                    if recording and not toggle and serial==self.active:return 'release'
                elif recording:
                    if toggle and serial!=self.active:return 'press'
                elif self.clock()-stamp<.25 and (toggle or self.live==serial):
                    self.active=serial;return 'press'
            return ''
