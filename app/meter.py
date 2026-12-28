"""Latency samples are keyed by capture time, not overlay paint calls."""
from __future__ import annotations
from collections import deque
from functools import lru_cache
import math
import sys

from PySide6.QtCore import Qt, QRect, QRectF, QPointF
from PySide6.QtGui import (QColor, QFont, QFontDatabase, QPainter, QPainterPath,
                           QPen, QLinearGradient, QFontMetricsF)
from PySide6.QtWidgets import QWidget

from .pixel_art import DARK,GOLD,landscape,rect,bevel
from .typography import pixel_family,_family

CANVAS="#d2d0c8"
INK="#282629"
MUTED="#49464a"
MINT="#a9f578"
LEFT=Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft
RIGHT=Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight
CENTER=Qt.AlignmentFlag.AlignCenter


@lru_cache(maxsize=64)
def font(px=12,weight=400):
    pixel=pixel_family()
    f=QFont(pixel or _family())
    # Native 12 px cells, two or three cells for headings and numbers.
    size=12 if px<=14 else 16 if px<19 else 24 if px<30 else 36
    f.setPixelSize(size)
    if pixel:
        f.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
        if size%12==0:
            f.setStyleStrategy(QFont.StyleStrategy.NoAntialias)
    return f


def text(p,box,value,px=14,color=INK,weight=400,align=LEFT,shadow=False):
    p.setFont(font(px,weight))
    if shadow:
        p.setPen(QColor("#272630" if shadow is True else shadow))
        p.drawText(QRect(*box).translated(2 if px>=19 else 1,2 if px>=19 else 1),align,value)
    p.setPen(QColor(color))
    p.drawText(QRect(*box),align,value)


class Performance(QWidget):
    def __init__(self):
        super().__init__()
        self.samples=deque(maxlen=60)
        self.firsts=deque(maxlen=60)
        self.pending=self.last_capture=self.stages=None
        self.active=False
        self.english=False
        self.status=""
        self.subtitle=""
        self.status_color=MINT
        self.reason=""

    def reset(self):
        self.samples.clear()
        self.firsts.clear()
        self.last_capture=None
        self.stages=None
        self.cancel()

    def cancel(self):
        self.pending=None
        self.update()

    def observe(self,scene,elapsed,complete,new_ink):
        key=(scene.session,scene.started)
        continuing=key==self.last_capture
        if self.pending and key!=self.pending[0]:
            self.pending=None
        if new_ink and self.pending is None:
            self.pending=(key,self.firsts[-1] if continuing else elapsed)
            self.update()
        if not complete or self.pending is None:
            return False
        inference=scene.inference
        if continuing:
            self.samples[-1]=max(self.samples[-1],elapsed)
            inference+=self.stages[2]
        else:
            self.firsts.append(min(self.pending[1],elapsed))
            self.samples.append(elapsed)
        self.last_capture=key
        self.pending=None
        self.stages=scene.grab,scene.ocr,inference
        self.describe()
        self.update()
        return True

    def describe(self):
        if self.english:
            tip="Time from capture to the first translation and the full result.\nP95 covers up to 60 updates. Scrolling and repeated text don't count."
            stages="Capture {:.0f} ms   OCR {:.0f} ms   Translation {:.0f} ms"
        else:
            tip="从采集到首条译文、全部译文出现的用时。P95 统计最近 60 次完整结果。\n包含稳定等待与排版，忽略滚动复用，不计动画播放时间。"
            stages="采集 {:.0f} ms   识别 {:.0f} ms   翻译 {:.0f} ms"
        if self.stages:
            tip+="\n"+stages.format(*self.stages)
        self.setToolTip(self.reason or tip)
        self.setAccessibleName("Latency" if self.english else "翻译延迟")
        if self.samples:
            value=("First {:.0f} ms, full {:.0f} ms" if self.english else "首条 {:.0f} 毫秒，全部 {:.0f} 毫秒")
            self.setAccessibleDescription(value.format(self.firsts[-1],self.samples[-1]))

    def chart(self,p,x,y,w,h):
        total=list(self.samples)
        first=list(self.firsts)
        peak=max(80.,max(total or [0])*1.16)
        for i in range(3):
            p.fillRect(x,y+round(h*i/2),w,1,QColor("#30423f"))
        for data,col in ((total,GOLD),(first,MINT)):
            if not data:
                continue
            nodes=[QPointF(x+w-(len(data)-1-i)*w/max(18,len(data)-1),
                           y+h-h*min(v/peak,1)) for i,v in enumerate(data)]
            path=QPainterPath(nodes[0])
            for pt in nodes[1:]:
                path.lineTo(pt)
            p.setPen(QPen(QColor(col),1.8,Qt.PenStyle.SolidLine,
                          Qt.PenCapStyle.RoundCap,Qt.PenJoinStyle.RoundJoin))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(path)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(col))
            p.fillRect(round(nodes[-1].x())-2,round(nodes[-1].y())-2,5,5,QColor(col))

    def paintEvent(self,event):
        w,h=self.width(),self.height()
        small=h<112
        en=self.english
        live=bool(self.samples or self.pending)
        with QPainter(self) as p:
            rect(p,0,0,w,h,DARK)
            if not self.reason:
                p.drawImage(QRect(0,0,w,h),landscape(w,h))
                if live:
                    rect(p,0,0,w,h,"#aa151925")
            x=16
            top=7 if small else 15
            if self.reason:
                text(p,(x,top,w-2*x,20),self.status,14,"#ffad91")
                p.setFont(font(13))
                p.setPen(QColor("#f3f6ef"))
                p.drawText(QRect(x,top+22,w-2*x,h-top-25),
                           Qt.AlignmentFlag.AlignLeft|Qt.TextFlag.TextWordWrap,self.reason)
                return
            rect(p,x,top+7,8,8,self.status_color)
            rect(p,x,top+7,8,2,"#d6efb1")
            text(p,(x+15,top,w-2*x-15,22),self.status,13,"#ffffee",shadow=True)
            if live:
                a=self.pending[1] if self.pending else self.firsts[-1]
                value=f"{a:.0f}"
                size=24 if small else 35
                y=top+(18 if small else 23)
                text(p,(x,y,180,size+10),value,size,"#fffdf2",shadow=True)
                width=round(QFontMetricsF(font(size,600)).horizontalAdvance(value))+7
                text(p,(x+width,y+size//3,130,23),"ms  "+("first" if en else "首条"),13,MINT,shadow=True)
                self.chart(p,w-185,top+10,158,h-(42 if small else 56))
                if self.samples:
                    p95=sorted(self.samples)[math.ceil(.95*len(self.samples))-1]
                    full=("Full" if en else "全部")+f"  {self.samples[-1]:.0f} ms"
                    text(p,(x,h-(24 if small else 33),180,19),full,13,GOLD,shadow=True)
                    text(p,(x+117,h-(24 if small else 33),200,19),f"P95  {p95:.0f} ms",13,"#eeeedd",shadow=True)
            else:
                title="Latency" if en else "翻译延迟"
                text(p,(x,top+(16 if small else 26),240,34),title,24,"#fffdf6",shadow=True)
                text(p,(x,h-(25 if small else 36),w-2*x,20),self.subtitle,12,"#fff5dc",shadow=True)


class Resources(QWidget):
    def __init__(self,graph):
        super().__init__()
        self.graph=graph
        self.values=("—","—","—")
        self.fractions=()

    def paintEvent(self,e):
        w,h=self.width(),self.height()
        labels=("CPU","Memory","Cache") if self.graph.english else ("CPU","内存","命中率")
        with QPainter(self) as p:
            rect(p,0,0,w,h,"#2d2c33")
            rect(p,0,0,w,2,"#211e25")
            for i,(name,value) in enumerate(zip(labels,self.values)):
                x=(0,127,289)[i]
                width=(127,162,w-289)[i]
                if i:
                    rect(p,x,h//2-7,2,14,"#53525c")
                text(p,(x+16,0,width-28,h),name,12,"#ceced4")
                text(p,(x+10,0,width-27,h),"—" if value=="--" else value,13,"#fffced",600,RIGHT)
