"""Windows instance gate for the standalone staging worker.

The default name matches Nova 1.9.1's per-session mutex. This does not fence
legacy processes in other Windows sessions and is not a production launcher.
"""
import ctypes
from ctypes import wintypes

_kernel = ctypes.WinDLL('kernel32', use_last_error=True)
_kernel.CreateMutexW.argtypes = (ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR)
_kernel.CreateMutexW.restype = wintypes.HANDLE
_kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
_kernel.CloseHandle.restype = wintypes.BOOL

class InstanceGate:
    def __init__(self, name=r'Local\NovaLabPhase11'):
        self.handle = _kernel.CreateMutexW(None, False, name)
        if not self.handle:
            raise ctypes.WinError(ctypes.get_last_error())
        if ctypes.get_last_error() == 183:
            _kernel.CloseHandle(self.handle)
            self.handle = None
            raise RuntimeError('Another Nova instance is running')
    def close(self):
        if self.handle:
            _kernel.CloseHandle(self.handle)
            self.handle = None
