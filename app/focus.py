"""Local, stationary pointer capture. Coordinates share the desktop capture units."""
from __future__ import annotations

from dataclasses import dataclass
import sys


def pointer():
    if sys.platform=="win32":
        import ctypes
        from ctypes import wintypes
        here=wintypes.POINT()
        if ctypes.windll.user32.GetCursorPos(ctypes.byref(here)):
            return here.x,here.y
        return None
    from PySide6.QtGui import QCursor
    p=QCursor.pos()
    return p.x(),p.y()


@dataclass(frozen=True,slots=True)
class Lens:
    x:int
    y:int
    rx:int
    ry:int

    def nearby(self,rows):
        """The outer strip gives OCR context, but only translate the inner lines."""
        result=[]
        for row in rows:
            x,y,w,h=row[:4]
            dx=max(0,x-self.x,self.x-x-w)
            dy=max(0,y-self.y,self.y-y-h)
            if dx>self.rx or dy>self.ry:
                continue
            distance=(dx/self.rx)**2+(dy/self.ry)**2
            if distance<=1.:
                result.append((distance,row))
        return [row for _,row in sorted(result,key=lambda item:item[0])[:8]]


class Hover:
    """Ignore tremor, cancel on travel, avoid reacquiring the monitor while moving."""
    delay=.135

    def __init__(self):
        self.reset()

    def reset(self):
        self.anchor=None
        self.since=0.
        self.area=(None,None)
        self.display=None

    def at(self,point,displays,now):
        if not point:
            self.reset()
            return self.area
        px,py=point
        display=next((r for r in displays if r[0]<=px<r[0]+r[2] and r[1]<=py<r[1]+r[3]),None)
        if not display:
            self.reset()
            return self.area
        x,y,w,h=display
        scale=max(.8,min(1.85,h/1080))
        margin=round((27 if self.area[0] else 8)*scale)
        if (display!=self.display or self.anchor is None or
                abs(self.anchor[0]-px)>margin or abs(self.anchor[1]-py)>margin):
            self.display=display
            self.anchor=point
            self.since=now
            self.area=(None,None)
        if self.area[0] is not None or now-self.since<self.delay:
            return self.area
        # Keep the crop within a single physical display, including negative origins.
        cw,ch=min(w,round(896*scale)),min(h,round(280*scale))
        left=min(x+w-cw,max(x,px-cw//2))
        top=min(y+h-ch,max(y,py-ch//2))
        self.area=((left,top,cw,ch),Lens(px-left,py-top,round(184*scale),round(52*scale)))
        return self.area
