"""Two user-selected global shortcuts. No keyboard hook or keystroke history."""
from __future__ import annotations
import ctypes as ct
from ctypes import wintypes
import sys
import string

from PySide6.QtCore import QAbstractNativeEventFilter, Qt, QTimer

DEFAULTS=("Ctrl+Alt+F8","Ctrl+Alt+D")
ALTERNATIVES=(("Ctrl+Alt+T","Ctrl+Alt+F9"),("Ctrl+Alt+F10","Ctrl+Alt+P"))
KEYS={key:ord(key) for key in string.ascii_uppercase+string.digits}
KEYS.update({f"F{i+1}":0x70+i for i in range(12)})
KEYS.update({"Space":0x20,"Home":0x24,"End":0x23,"Insert":0x2D,
             "Up":0x26,"Down":0x28,"Left":0x25,"Right":0x27,
             "PageUp":0x21,"PageDown":0x22})
MODS={"Ctrl":2,"Alt":1,"Shift":4,"Meta":8}
QT_KEYS={getattr(Qt.Key,"Key_"+key):key for key in KEYS}


def parse(spec):
    parts=spec.replace(" ","").split("+")
    key=parts[-1]
    mods=set(parts[:-1])
    if key not in KEYS or len(mods)!=len(parts)-1 or not mods.issubset(MODS):
        return None
    if not (mods-{"Shift"}) and not (key.startswith("F") and len(key)>1):
        return None
    return "+".join([x for x in MODS if x in mods]+[key])


def from_event(event):
    key=QT_KEYS.get(event.key())
    if not key or event.modifiers() & Qt.KeyboardModifier.KeypadModifier:
        return None
    m=Qt.KeyboardModifier
    flags=(m.ControlModifier,m.AltModifier,m.ShiftModifier,m.MetaModifier)
    if sys.platform=="darwin":
        # Qt maps physical Command to Control on macOS.
        flags=(m.MetaModifier,m.AltModifier,m.ShiftModifier,m.ControlModifier)
    return parse("+".join([k for k,flag in zip(MODS,flags) if event.modifiers()&flag]+[key]))


def label(spec):
    if not spec:
        return ""
    if sys.platform=="darwin":
        return spec.replace("Alt","Opt").replace("Meta","Cmd")
    return spec.replace("Meta","Win" if sys.platform=="win32" else "Super")


class Windows(QAbstractNativeEventFilter):
    def __init__(self,app,activate):
        super().__init__()
        self.app=app
        self.activate=activate
        app.installNativeEventFilter(self)

    def bind(self,identifier,spec):
        *mods,key=spec.split("+")
        return bool(ct.windll.user32.RegisterHotKey(None,identifier,0x4000|sum(MODS[x] for x in mods),KEYS[key]))

    def unbind(self,identifier):
        ct.windll.user32.UnregisterHotKey(None,identifier)

    def nativeEventFilter(self,kind,message):
        if kind in (b"windows_generic_MSG",b"windows_dispatcher_MSG"):
            msg=wintypes.MSG.from_address(int(message))
            if msg.message==0x312 and self.activate(msg.wParam):
                return True,0
        return False,0

    def close(self):
        self.app.removeNativeEventFilter(self)


class Hotkeys:
    def __init__(self,app,control,backend=None):
        self.actions={}
        self._callbacks=(control.toggle,control.show_panel)
        self.panel=control.panel
        self.settings=self.panel.settings
        self.enabled=[None,None]
        self._ids=[None,None]
        self.backend=None
        if backend is not None:
            self.backend=backend
        elif sys.platform=="win32":
            self.backend=Windows(app,self.activate)
        elif sys.platform=="darwin":
            from .mac import Keys
            self.backend=Keys(self.activate)
        elif app.platformName()=="xcb":
            from .x11 import Keys
            self.backend=Keys(self.activate)
        for index,default in enumerate(DEFAULTS):
            saved=self.settings.value("hotkey"+str(index),"",type=str) if self.settings is not None else ""
            # A saved binding must never quietly move to a different key.
            for option in ((saved,) if saved else (default,*ALTERNATIVES[index])):
                if self.change(index,option,save=False):
                    break

    def change(self,index,spec,*,save=True):
        spec=parse(spec)
        if not self.backend or not spec or spec==self.enabled[1-index]:
            return False
        if self.enabled[index]==spec:
            return True
        # Reserve the new binding first. Conflict leaves the old one live.
        identifier=next(i for i in range(0x7300,0x7304) if i not in self.actions)
        if not self.backend.bind(identifier,spec):
            return False
        old=self._ids[index]
        if old is not None:
            self.backend.unbind(old)
            del self.actions[old]
        self._ids[index]=identifier
        self.actions[identifier]=self._callbacks[index]
        self.enabled[index]=spec
        if save and self.settings is not None:
            self.settings.setValue("hotkey"+str(index),spec)
        return True

    def activate(self,identifier):
        if identifier not in self.actions:
            return False
        if not self.panel.recording:
            action=self.actions[identifier]
            QTimer.singleShot(0,lambda: action() if self.actions.get(identifier)==action else None)
        return True

    def close(self):
        if self.backend:
            for identifier in self.actions:
                self.backend.unbind(identifier)
            self.backend.close()
            self.actions.clear()
            self.backend=None
