"""Small typed bindings for the native macOS screen and hotkey bridge."""
from __future__ import annotations
import ctypes as ct
from functools import lru_cache
from pathlib import Path
from threading import Lock
from time import monotonic
import numpy as np


class Window(ct.Structure):
    _fields_=[("wid",ct.c_uint32),("x",ct.c_int),("y",ct.c_int),("w",ct.c_int),("h",ct.c_int)]


@lru_cache(maxsize=1)
def api():
    lib=ct.CDLL(str(Path(__file__).resolve().parent/"libScreen.dylib"))
    ptr=ct.c_void_p
    uint=ct.c_uint32
    for name,output,arguments in (
            ("st_authorized",ct.c_bool,[ct.c_bool]),
            ("st_windows",ct.c_int,[ct.POINTER(Window),ct.c_int,ct.POINTER(uint)]),
            ("st_open",ptr,[ct.c_int]*4),
            ("st_read",ct.c_int,[ptr,ptr,ct.c_int]),
            ("st_close",None,[ptr]),
            ("st_keys",ct.c_bool,[ptr]),
            ("st_bind",ptr,[uint]*3),
            ("st_unbind",None,[ptr])):
        fn=getattr(lib,name)
        fn.restype=output
        fn.argtypes=arguments
    return lib


def authorized():
    return api().st_authorized(True)


_snapshot=(0.,None,())
_guard=Lock()


def windows():
    global _snapshot
    with _guard:
        now=monotonic()
        if now-_snapshot[0]>.018:
            entries=(Window*160)()
            active=ct.c_uint32()
            n=api().st_windows(entries,len(entries),ct.byref(active))
            _snapshot=now,active.value or None,tuple((w.wid,(w.x,w.y,w.w,w.h)) for w in entries[:n])
        return _snapshot[1:]


def active_handle():
    return windows()[0]


class Desktop:
    name="ScreenCaptureKit"

    def __init__(self,rect):
        self.frame=np.zeros((rect[3],rect[2],4),np.uint8)
        if not api().st_authorized(False):
            raise PermissionError("mac")
        self.session=api().st_open(*rect)
        if not self.session:
            raise OSError("Cannot exclude the translator")
        self.start=monotonic()

    def read(self):
        updated=api().st_read(self.session,self.frame.ctypes.data,self.frame.strides[0])
        if updated<0 or (not updated and self.start and monotonic()-self.start>=6):
            raise OSError("ScreenCaptureKit stopped")
        if updated:
            self.start=None
            return self.frame
        return None

    def close(self):
        if self.session:
            api().st_close(self.session)
            self.session=None


_CODES=dict(zip("ASDFHGZXCVBQWERYT1234659870",
                (0,1,2,3,4,5,6,7,8,9,11,12,13,14,15,16,17,18,19,20,21,22,23,25,26,28,29)))
_CODES.update({"O":31,"U":32,"I":34,"P":35,"L":37,"J":38,"K":40,"N":45,"M":46,
               "Space":49,"Home":115,"End":119,"Insert":114,"PageUp":116,"PageDown":121,
               "Left":123,"Right":124,"Down":125,"Up":126})
_CODES.update({f"F{i}":v for i,v in enumerate((122,120,99,118,96,97,98,100,101,109,103,111),1)})
_FLAGS={"Ctrl":4096,"Alt":2048,"Shift":512,"Meta":256}


class Keys:
    def __init__(self,activate):
        self.refs={}
        self.callback=ct.CFUNCTYPE(None,ct.c_uint32)(activate)
        self.ready=api().st_keys(self.callback)

    def bind(self,identifier,spec):
        *mods,key=spec.split("+")
        if not self.ready or key not in _CODES:
            return False
        ref=api().st_bind(_CODES[key],sum(_FLAGS[x] for x in mods),identifier)
        if ref:
            self.refs[identifier]=ref
        return bool(ref)

    def unbind(self,identifier):
        api().st_unbind(self.refs.pop(identifier))

    def close(self):
        api().st_keys(None)
