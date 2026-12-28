"""Short, physical-pixel effects for activation, new dialogue and shutdown."""
from __future__ import annotations
from bisect import bisect_right
from dataclasses import dataclass
from functools import lru_cache
from math import ceil,sqrt
from random import Random
from time import perf_counter
import ctypes
import sys

import numpy as np
from PySide6.QtCore import QObject,QRect,QTimer,Qt
from PySide6.QtGui import QColor,QGuiApplication,QImage,QPainter
from PySide6.QtWidgets import QWidget

SCAN_SECONDS=.91
BREAK_SECONDS=.54
FADE_SECONDS=.095
MAX_SHARDS=480


class CaptureExclusionError(RuntimeError):
    """Windows could not keep the translator's own ink out of the next frame."""


def exclude_surface(user,hwnd):
    if not user.SetWindowDisplayAffinity(hwnd,0x11):
        return False
    # An older compositor can silently substitute WDA_MONITOR (a black
    # rectangle). Some backends cannot query an as-yet hidden surface.
    value=ctypes.c_uint32()
    if user.GetWindowDisplayAffinity(hwnd,ctypes.byref(value)):
        return value.value==0x11
    return True


class Surface(QWidget):
    """Native, non-activating and excluded from capture before its first paint."""
    def __init__(self):
        f=Qt.WindowType
        super().__init__(None,f.Tool|f.FramelessWindowHint|f.WindowStaysOnTopHint|
                        f.WindowTransparentForInput|f.WindowDoesNotAcceptFocus|f.NoDropShadowWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.capture_excluded=False

    def canvas_scale(self):
        return 1. if sys.platform=="darwin" and QGuiApplication.platformName()=="cocoa" else self.devicePixelRatioF()

    def place(self,area):
        if sys.platform=="win32" and QGuiApplication.platformName()=="windows":
            user=ctypes.windll.user32
            if not self.isVisible():
                # Avoid allocating four default-size translucent backing stores
                # for what are only a few physical pixels of screen edge.
                dpr=self.devicePixelRatioF()
                self.resize(max(1,round(area.width()/dpr)),max(1,round(area.height()/dpr)))
            hwnd=ctypes.c_void_p(int(self.winId()))
            if not self.isVisible():
                self.capture_excluded=exclude_surface(user,hwnd)
                if not self.capture_excluded:
                    return False
                self.show()
            if not user.SetWindowPos(hwnd,ctypes.c_void_p(-1),area.x(),area.y(),
                                     area.width(),area.height(),0x0010):
                self.hide()
                raise ctypes.WinError()
        else:
            self.setGeometry(area)
            if QGuiApplication.platformName()=="xcb":
                from .x11 import exclude
                exclude(self.winId())
            if QGuiApplication.platformName() in ("cocoa","xcb"):
                # These backends read the original window surfaces and explicitly omit us.
                self.capture_excluded=True
            self.show()
        return True


def strip_rects(bounds):
    """Four thin surfaces instead of compositing an empty full-screen canvas."""
    x,y,w,h=bounds
    thick=max(7,min(20,round(min(w,h)*.012)))
    return (QRect(x,y,w,thick),QRect(x+w-thick,y,thick,h),
            QRect(x,y+h-thick,w,thick),QRect(x,y,thick,h))


def paint_strip(p,side,width,height,depth,phase):
    """Clockwise stepped gold ribbon. One lap only, fading cleanly at the join."""
    if not 0.<=phase<1.:
        return
    start=(0,width,width+height,2*width+height)[side]
    length=(width,height,width,height)[side]
    circuit=2*(width+height)
    unit=max(1,round(depth/4))
    # Transform each strip so that x points in the direction of motion.
    p.save()
    if side==1:
        p.translate(depth,0)
        p.rotate(90)
    elif side==2:
        p.translate(width,depth)
        p.rotate(180)
    elif side==3:
        p.translate(0,height)
        p.rotate(-90)
    progress=phase+.042*(2*phase-1)*phase*(1-phase)
    head=round(progress*circuit)
    fade=min(1.,phase*18+.17,(1-phase)*11)
    def band(a,b,y,h,rgb,alpha):
        a,b=max(0,a-start),min(length,b-start)
        if b>a:
            p.fillRect(a,y,b-a,h,QColor(*rgb,round(alpha*fade)))
    gold=(255,211,46)
    yellow=(255,239,118)
    ivory=(255,251,207)
    # Subtle newly traversed track with dark edging for light web pages.
    band(start,head,unit,unit*2,(90,53,9),67)
    band(start,head,unit,unit,gold,118)
    for k in [0,length-7*unit]:
        band(start+k,start+k+7*unit,0,unit*2,gold,107)
        band(start+k,start+k+2*unit,0,unit*4,yellow,162)
    trail=max(50,round(.19*circuit))
    steps=18
    for i in range(steps):
        a=max(0,head-(i+1)*trail//steps)
        b=head-i*trail//steps
        if b<=start or a>=start+length:
            continue
        t=1-i/steps
        band(a,b,0,unit*4,(248,167,23),round(73*t*t))
        band(a,b,unit,unit*(2 if i<7 else 1),gold,round(247*t**.68))
        if i<6:
            band(a,b,unit,unit,ivory,round(240*t*t))
        if 1<=i<=7:
            band(a,a+unit*2,3*unit,unit,yellow,round(158*t))
    band(max(0,head-unit*16),head+unit,0,unit*3,gold,238)
    band(max(0,head-unit*11),head+unit,unit,unit,ivory,255)
    band(max(0,head-unit*3),head+unit,0,unit*4,ivory,235)
    band(max(0,head-unit*6),head-3*unit,unit*3,unit,yellow,220)
    p.restore()


class _Edge(Surface):
    def __init__(self,index):
        super().__init__()
        self.side=index
        self.phase=0.
        self.dims=0,0,0

    def paintEvent(self,event):
        with QPainter(self) as p:
            scale=1/self.canvas_scale()
            p.scale(scale,scale)
            paint_strip(p,self.side,*self.dims,self.phase)


class Sweep(QObject):
    def __init__(self):
        super().__init__()
        self.parts=[]
        self.timer=QTimer(self)
        self.timer.setInterval(22)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.timeout.connect(self.tick)

    def start(self,bounds):
        self.stop()
        if not bounds or min(bounds[2:])<24:
            return
        areas=strip_rects(bounds)
        if not self.parts:
            self.parts=[_Edge(i) for i in range(4)]
        try:
            for part,rect in zip(self.parts,areas):
                part.dims=(*bounds[2:],areas[0].height())
                part.phase=0.
                if not part.place(rect):
                    self.stop()
                    return
        except OSError:
            self.stop()
            return
        self.since=perf_counter()
        self.timer.start()
        self.tick()

    def tick(self):
        phase=(perf_counter()-self.since)/SCAN_SECONDS
        if phase>=1.:
            self.stop()
            return
        for part in self.parts:
            part.phase=phase
            part.update()

    def stop(self):
        self.timer.stop()
        for part in self.parts:
            part.hide()


@dataclass(slots=True)
class Shard:
    img:QImage
    src:QRect
    x:int
    y:int
    vx:float
    vy:float
    gravity:float
    delay:float
    fade:float
    twist:int
    facet:QImage | None


@lru_cache(maxsize=36)
def _facet(r,g,b):
    """A small bevel keyed to the original text, shared by all its fragments."""
    tile=QImage(8,8,QImage.Format.Format_ARGB32_Premultiplied)
    hue=QColor(r,g,b)
    tile.fill(hue.darker(141))
    with QPainter(tile) as p:
        p.fillRect(0,0,8,1,hue.lighter(125))
        p.fillRect(0,1,1,6,hue)
        p.fillRect(1,6,7,2,hue.darker(217))
        p.fillRect(7,1,1,5,hue.darker(184))
    return tile


def fragment(labels,scale=1.):
    """Split existing ink into square source rectangles, sharing the images."""
    if not labels:
        return []
    area=sum(b.width()*b.height() for b,_ in labels)
    side=max(5,round(6*scale),ceil(sqrt(area/MAX_SHARDS)))
    while sum(ceil(b.width()/side)*ceil(b.height()/side) for b,_ in labels)>max(MAX_SHARDS,len(labels)):
        side+=max(1,side//10)
    rng=Random(39107+area)
    pieces=[]
    for box,img in labels:
        pixels=np.frombuffer(img.constBits(),np.uint8).reshape(img.height(),img.width(),4)
        alpha=pixels[:,:,3]
        # Never brighten dimmed labels or produce giant tiles on dense pages.
        hue=getattr(img,"ink",None)
        chip=_facet(*hue) if hue and side<=max(14,round(16*scale)) else None
        for y in range(0,img.height(),side):
            for x in range(0,img.width(),side):
                if not alpha[y:y+side,x:x+side].any():
                    continue
                src=QRect(x,y,min(side,img.width()-x),min(side,img.height()-y))
                pieces.append(Shard(img,src,box.x()+x,box.y()+y,
                    rng.uniform(-86,86)*scale,-rng.uniform(26,129)*scale,
                    rng.uniform(1480,2320)*scale,rng.uniform(0,.051),
                    rng.uniform(.56,.79),rng.choice((-1,0,0,0,1)),
                    chip if min(src.width(),src.height())>=4 and rng.random()<.46 else None))
    return pieces


def draw_shards(p,pieces,elapsed):
    if elapsed>=BREAK_SECONDS:
        return
    for part in pieces:
        t=max(0.,elapsed-part.delay)
        phase=t/(BREAK_SECONDS-part.delay)
        a=1-max(0.,(phase-part.fade)/(1-part.fade))
        if a<=0:
            continue
        x=part.x+round(part.vx*t)
        y=part.y+round(part.vy*t+part.gravity*t*t*.5)
        dest=QRect(x,y,part.src.width(),part.src.height())
        rotate=part.twist and phase>.26
        if rotate:
            p.save()
            c=dest.center()
            p.translate(c)
            p.rotate(part.twist*round(phase*phase*8)*11.25)
            p.translate(-c)
        if part.facet is not None and t>0:
            p.setOpacity(a*min(.72,phase*5.2))
            p.drawImage(dest,part.facet)
        p.setOpacity(a)
        p.drawImage(dest,part.img,part.src)
        if rotate:
            p.restore()
    p.setOpacity(1.)


@dataclass(frozen=True,slots=True)
class TypeRun:
    start:float
    duration:float
    size:int
    skip:int=0
    cursor:bool=True
    light:bool=False

    @property
    def end(self):
        return self.start+self.duration+(.10 if self.cursor else 0.)


@lru_cache(maxsize=32)
def _rune(size,frame,light):
    # A transient 5x5 scrambled matrix, never a fabricated word or digit.
    cell=max(1,size//7)
    sprite=QImage(5*cell,5*cell,QImage.Format.Format_ARGB32_Premultiplied)
    sprite.fill(Qt.GlobalColor.transparent)
    rng=Random(1487+frame)
    with QPainter(sprite) as p:
        for y in range(5):
            for x in range(5):
                if rng.random()>.45:
                    p.fillRect(x*cell,y*cell,cell,cell,QColor("#a56a0b" if light else "#ffe579"))
    return sprite


def draw_typing(p,box,img,run,now):
    """Reveal glyph-width steps with one resolving cell and a blinking caret."""
    age=now-run.start
    if age<0:
        return
    if now>=run.end:
        p.drawImage(box.topLeft(),img)
        return
    width,height=img.width(),img.height()
    rows=getattr(img,"glyph_rows",None)
    if not rows:
        rows=((0,0,height,tuple(range(max(1,run.size),width,max(1,run.size)))+(width,)),)
    total=sum(len(row[-1]) for row in rows)
    skip=bisect_right(rows[0][-1],run.skip+2) if run.skip else 0
    t=min(1.,age/run.duration)
    step=min(total,skip+int((total-skip)*(1-(1-t)**1.32)))
    col=step
    for x,y,pitch,ends in rows:
        if col<len(ends):
            break
        col-=len(ends)
    if step==total:
        p.drawImage(box.topLeft(),img)
        cx=x+ends[-1]-2
    else:
        across=x+(ends[col-1] if col else 0)
        if guide:=getattr(img,"guide",None):
            # Make the association clear from the first character onward.
            p.drawImage(box.topLeft()+guide.topLeft(),img,guide)
        if y:
            p.drawImage(box.topLeft(),img,QRect(0,0,width,y))
        if col:
            p.drawImage(box.x(),box.y()+y,img,0,y,across,pitch)
        cx=across
    if run.cursor:
        if step<total:
            rune=_rune(max(10,run.size),int(age/.043)%7,run.light)
            p.setOpacity(.84)
            rune_x=max(0,min(width-rune.width(),across))
            p.drawImage(box.x()+rune_x,box.y()+y+max(0,round((pitch-rune.height())/2)),rune)
            p.setOpacity(1.)
            cx=rune_x+rune.width()+1
        if age% .166 < .098 or t>=1:
            bar=max(2,round(run.size/9))
            p.fillRect(box.x()+min(width-bar,cx),box.y()+y+1,bar,max(2,round(pitch)-2),
                       QColor("#ab720d" if run.light else "#ffdb54"))
