"""Prototype shortcut edge state machine; not connected to a Nova build."""
from collections import deque
from threading import Lock
import time

MODIFIERS = {16:4, 160:4, 161:4, 17:2, 162:2, 163:2, 18:1, 164:1, 165:1, 91:8, 92:8}

class ShortcutState:
    def __init__(self, clock=time.monotonic, capacity=64):
        self.lock=Lock(); self.clock=clock; self.capacity=capacity
        self.events=deque(); self.binding=None; self.enabled=False
        self.key_down=False; self.suppress=False; self.live=None; self.active=None; self.serial=0; self.overflow=False
    def configure(self, binding, key_down=False):
        with self.lock:
            if self.suppress: raise RuntimeError('Release shortcut before changing it')
            self.binding=dict(binding); self.enabled=True; self.key_down=key_down
            self.live=None; self.active=None; self.events.clear(); self.overflow=False
    def disable(self):
        with self.lock:
            self.enabled=False; self.live=None; self.active=None; self.events.clear(); self.overflow=False
    def finish(self):
        with self.lock:
            self.active=None;self.events.clear();self.overflow=False
    def _push(self, kind, serial):
        if len(self.events)>=self.capacity:
            self.events.clear(); self.overflow=True
        else:self.events.append((kind,serial,self.clock()))
    def event(self, vk, is_down, mods, injected=False):
        with self.lock:
            if injected or not self.binding:return False
            key=self.binding['key']
            if vk!=key:
                bit=MODIFIERS.get(vk,0)
                if self.live is not None and bit and ((not is_down and self.binding['mods'] & bit) or (is_down and not self.binding['mods'] & bit)):
                    self._push('release',self.live); self.live=None
                return False
            if not is_down:
                self.key_down=False
                if self.live is not None:self._push('release',self.live);self.live=None
                self.suppress=False
                return False
            was_down=self.key_down;self.key_down=True
            if not was_down and self.enabled and mods==self.binding['mods']:
                self.serial+=1;self.live=self.serial;self.suppress=True;self._push('press',self.live)
                return False
            return was_down and self.suppress
    def poll(self, recording=False, toggle=False):
        with self.lock:
            if self.overflow:
                self.overflow=False;self.events.clear();return 'lost'
            while self.events:
                kind,serial,stamp=self.events.popleft()
                if kind=='release':
                    if recording and not toggle and serial==self.active:return 'release'
                elif recording:
                    if toggle:return 'press'
                elif self.clock()-stamp<.25 and (toggle or self.live==serial):
                    self.active=serial;return 'press'
            return ''
