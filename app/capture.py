"""Desktop geometry plus Windows capture. All frame buffers stay on the recognition thread."""
from __future__ import annotations

import ctypes
from ctypes import wintypes
from dataclasses import dataclass
import os
from time import perf_counter

import numpy as np


def dpi_aware():
    if hasattr(ctypes.windll.user32, "SetProcessDpiAwarenessContext"):
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))


def monitors():
    import mss
    with mss.mss() as desktop:
        rects = [tuple(m[k] for k in ("left", "top", "width", "height"))
                 for m in desktop.monitors[1:]]
    return sorted(rects, key=lambda r: r[:2] != (0, 0))


def desktop_bounds(displays):
    x=min(r[0] for r in displays)
    y=min(r[1] for r in displays)
    return x,y,max(r[0]+r[2] for r in displays)-x,max(r[1]+r[3] for r in displays)-y


def clip_rect(rect,bounds):
    x,y,w,h=rect
    l,t,r,b=bounds
    a=max(x,l)
    c=max(y,t)
    return a,c,max(0,min(x+w,l+r)-a),max(0,min(y+h,t+b)-c)


def relative(rect,bounds):
    """Clip a native rectangle and return local left, top, right, bottom."""
    x,y,w,h=clip_rect(rect,bounds)
    return x-bounds[0],y-bounds[1],x-bounds[0]+w,y-bounds[1]+h


def active_handle():
    user=ctypes.windll.user32
    user.GetForegroundWindow.restype=wintypes.HWND
    return user.GetForegroundWindow()


def _bounds(hwnd):
    user=ctypes.windll.user32
    handle=wintypes.HWND(hwnd)
    if not user.IsWindowVisible(handle) or user.IsIconic(handle):
        return None
    pid=wintypes.DWORD()
    user.GetWindowThreadProcessId(handle,ctypes.byref(pid))
    if not pid.value or pid.value==os.getpid():
        return None
    rect=wintypes.RECT()
    dwm=ctypes.windll.dwmapi.DwmGetWindowAttribute
    cloaked=wintypes.DWORD()
    if dwm(handle,14,ctypes.byref(cloaked),ctypes.sizeof(cloaked))==0 and cloaked.value:
        return None
    if dwm(handle,9,ctypes.byref(rect),ctypes.sizeof(rect))!=0:
        if not user.GetWindowRect(handle,ctypes.byref(rect)):
            return None
    return rect.left,rect.top,rect.right-rect.left,rect.bottom-rect.top


def foreground(displays):
    """Query visible bounds only. No process titles, hooks or window contents."""
    hwnd=active_handle()
    rect=_bounds(hwnd) if hwnd else None
    if not rect:
        return None,None
    name=ctypes.create_unicode_buffer(128)
    ctypes.windll.user32.GetClassNameW(wintypes.HWND(hwnd),name,128)
    if name.value in ("Progman","WorkerW","Shell_TrayWnd","Shell_SecondaryTrayWnd"):
        return None,None
    rect=clip_rect(rect,desktop_bounds(displays))
    if rect[2]<56 or rect[3]<24:
        return None,None
    return hwnd,rect


def _decoration(hwnd):
    # Screen-wide, input-transparent pointer/decoration layers often report
    # the entire desktop as their rectangular bounds.
    user=ctypes.windll.user32
    handle=wintypes.HWND(hwnd)
    style=user.GetWindowLongW(handle,-20)
    if style & 0x80020 != 0x80020:
        return False
    alpha=ctypes.c_ubyte()
    flags=wintypes.DWORD()
    info=user.GetLayeredWindowAttributes(handle,None,ctypes.byref(alpha),ctypes.byref(flags))
    return bool(style&0x08000000 or info and (flags.value&1 or flags.value&2 and not alpha.value))


@dataclass(frozen=True,slots=True)
class Layers:
    boxes: tuple

    def owner(self,row):
        x,y,w,h=row[:4]
        mid=x+w*.5,y+h*.5
        for i,(l,t,r,b) in enumerate(self.boxes):
            if l<=mid[0]<r and t<=mid[1]<b:
                return i
        return len(self.boxes)


def visible_layers(rect):
    """Z-order for all-screen mode. Work entirely with rectangles, not titles."""
    user=ctypes.windll.user32
    user.GetTopWindow.restype=wintypes.HWND
    user.GetWindow.restype=wintypes.HWND
    hwnd=user.GetTopWindow(None)
    visited=set()
    boxes=[]
    while hwnd and hwnd not in visited and len(visited)<160:
        visited.add(hwnd)
        bounds=_bounds(hwnd)
        if bounds and not _decoration(hwnd):
            l,t,r,b=relative(bounds,rect)
            if (r-l>=16 and b-t>=10 and
                not any(a<=l and c<=t and d>=r and e>=b for a,c,d,e in boxes)):
                boxes.append((l,t,r,b))
                if (l,t,r,b)==(0,0,*rect[2:]) or len(boxes)>=28:
                    break
        hwnd=user.GetWindow(wintypes.HWND(hwnd),2)
    return Layers(tuple(boxes))


def occluders(hwnd,rect):
    """Visible higher windows can cover a corner of the active window."""
    user=ctypes.windll.user32
    user.GetWindow.restype=wintypes.HWND
    above=hwnd
    result=[]
    visited={hwnd}
    for _ in range(96):
        above=user.GetWindow(wintypes.HWND(above),3)  # GW_HWNDPREV
        if not above or above in visited:
            break
        visited.add(above)
        candidate=_bounds(above)
        if not candidate or _decoration(above):
            continue
        l,t,r,b=relative(candidate,rect)
        if r-l>=8 and b-t>=8:
            result.append((l,t,r,b))
    return tuple(result)


def mask_overlaps(frame,boxes):
    if not boxes:
        return frame
    frame=frame.copy()
    for l,t,r,b in boxes:
        frame[t:b,l:r,:3]=0
    return frame


class Desktop:
    """Poll DXGI only when ready for another frame. No accumulating frame queue."""
    def __init__(self, rect):
        self.rect = rect
        self.camera = self.compat = None
        self.name = "DXGI"

    def prime(self):
        # A small GDI read avoids a fresh Desktop Duplication session for
        # each pointer stop. It can also feed OCR during DXGI initialization.
        self._fallback()

    def promote(self):
        rect=self.rect
        try:
            import dxcam
            # Match the monitor by physical desktop rect, even on multi-GPU PCs.
            factory = dxcam.DXFactory._instances[dxcam.DXFactory]
            for dev_id, outputs in enumerate(factory.outputs):
                for out_id, output in enumerate(outputs):
                    output.update_desc()
                    b = output.desc.DesktopCoordinates
                    screen=(b.left,b.top,*output.resolution)
                    if clip_rect(rect,screen)==rect:
                        self.region=relative(rect,screen)
                        self.camera = dxcam.create(device_idx=dev_id, output_idx=out_id,
                                                   output_color="BGRA", max_buffer_len=2)
                        self.waiting_since = perf_counter()
                        self.name="DXGI"
                        if self.compat is not None:
                            self.compat.close()
                            self.compat=None
                        return
        except Exception:
            pass
        if self.compat is None:
            self._fallback()

    def _fallback(self):
        import mss
        self.close()
        self.compat = mss.mss()
        self.name = "GDI"

    def read(self):
        if self.camera is None and self.compat is None:
            self.promote()
        if self.camera is not None:
            try:
                frame = self.camera.grab(region=self.region,copy=False)
                if frame is not None:
                    self.waiting_since = None
                    return frame
                if self.waiting_since is None or perf_counter() - self.waiting_since < 0.7:
                    return None
            except Exception:
                pass
            self._fallback()
        x, y, w, h = self.rect
        return np.asarray(self.compat.grab((x, y, x+w, y+h)))

    def close(self):
        if self.camera is not None:
            self.camera.release()
            self.camera = None
        if self.compat is not None:
            self.compat.close()
            self.compat = None


def qt_displays():
    from PySide6.QtGui import QGuiApplication
    return [screen.geometry().getRect() for screen in QGuiApplication.screens()]


def dpi_default():
    pass


class NativeWindows:
    """Window lists are top to bottom. Only intersecting higher windows can obscure a source."""
    def __init__(self,query):
        self.query=query

    def foreground(self,displays):
        current,windows=self.query()
        if current is not None:
            for handle,area in windows:
                if handle==current:
                    rect=clip_rect(area,desktop_bounds(displays))
                    if rect[2]>=56 and rect[3]>=24:
                        return current,rect
        return None,None

    def visible_layers(self,rect):
        boxes=[]
        for _,area in self.query()[1]:
            l,t,r,b=relative(area,rect)
            if r-l<16 or b-t<10 or any(x<=l and y<=t and u>=r and v>=b for x,y,u,v in boxes):
                continue
            boxes.append((l,t,r,b))
            if len(boxes)>=28 or (l,t,r,b)==(0,0,*rect[2:]):
                break
        return Layers(tuple(boxes))

    def occluders(self,handle,rect):
        result=[]
        for key,area in self.query()[1]:
            if key==handle:
                break
            l,t,r,b=relative(area,rect)
            if r-l>=8 and b-t>=8:
                result.append((l,t,r,b))
        return tuple(result)


import sys
if sys.platform!="win32":
    dpi_aware=dpi_default
    monitors=qt_displays
    if sys.platform=="darwin":
        from .mac import Desktop, active_handle, windows
    else:
        from .x11 import Desktop, active_handle, windows
    _native=NativeWindows(windows)
    foreground=_native.foreground
    occluders=_native.occluders
    visible_layers=_native.visible_layers
