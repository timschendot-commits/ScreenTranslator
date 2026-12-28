"""Deterministic synthetic pages. No desktop pixels, external files or network."""
from pathlib import Path

import numpy as np
from PySide6.QtCore import QPointF, Qt, QRectF
from PySide6.QtGui import QColor, QFont, QFontDatabase, QFontMetricsF, QImage, QPainter


def frame(image):
    return np.frombuffer(image.constBits(),np.uint8).reshape(image.height(),image.width(),4).copy()


def latin(px,bold=False):
    if "Segoe UI" not in QFontDatabase.families():
        for path in ("segoeui.ttf","seguisb.ttf","segoeuib.ttf"):
            QFontDatabase.addApplicationFont(str(Path("C:/Windows/Fonts")/path))
    f=QFont("Segoe UI")
    f.setPixelSize(px)
    if bold:
        f.setWeight(QFont.Weight.DemiBold)
    return f


def forum(dark=False):
    image=QImage(1000,840,QImage.Format.Format_ARGB32_Premultiplied)
    paper,band,line,ink,sub,author=(
        ("#191e2a","#212938","#364254","#e1e7f0","#97a8c0","#f1f3fb") if dark else
        ("#f3f5f9","#ffffff","#dfe5ee","#313a4d","#66758b","#1c2437"))
    image.fill(QColor(paper))
    with QPainter(image) as p:
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        def body(x,y,s,px=26,color=ink,bold=False):
            f=latin(px,bold)
            p.setFont(f)
            p.setPen(QColor(color))
            box=QFontMetricsF(f).tightBoundingRect(s)
            p.drawText(QPointF(x-box.x(),y-box.y()),s)
            return int(box.width())
        def post(x,y,name,time,tint):
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(tint))
            p.drawEllipse(QPointF(x-44,y+13),20,20)
            p.setBrush(QColor(255,255,255,135))
            p.drawEllipse(QPointF(x-47,y+9),9,9)
            length=body(x,y,name,24,author,True)
            body(x+length+20,y+3,time,21,sub)
        for y,h in ((27,554),(605,206)):
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(band))
            p.drawRoundedRect(QRectF(28,y,944,h),20,20)
        post(122,62,"CedarFox","2 hours ago","#cb8054")
        body(122,106,"How do I get to the other side of the river?")
        body(122,157,"The bridge is broken and the boat is gone.")
        p.fillRect(79,224,836,2,QColor(line))
        p.fillRect(79,247,3,297,QColor(line))
        post(184,254,"BluePine","1 hour ago","#4f8bc5")
        p.fillRect(188,298,4,46,QColor("#8799b3"))
        body(212,298,"The bridge is broken.",24,sub)
        body(184,361,"You can reach the tower from the east gate.")
        p.fillRect(140,437,3,105,QColor(line))
        post(247,443,"LunaVale","28 minutes ago","#9675d5")
        body(247,487,"That worked for me too. Thanks for sharing!")
        post(122,637,"FernHill","10 minutes ago","#499870")
        body(122,681,"Where can I find the key to the old library?")
        body(122,733,"I already checked the room upstairs.")
    return image


def article():
    image=QImage(1016,622,QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(QColor("#f7f5ee"))
    with QPainter(image) as p:
        def put(x,y,text,bold=False,link=False):
            f=latin(34 if bold else 26,bold)
            f.setUnderline(link)
            p.setFont(f)
            p.setPen(QColor("#167f8c" if link else "#253344"))
            p.drawText(x,y,text)
            return x+round(QFontMetricsF(f).horizontalAdvance(text))
        put(78,80,"Travel guide",True)
        put(78,168,"The last train leaves the station at midnight. If you miss it,")
        put(78,215,"you can take a bus to the city center.")
        put(78,289,"The old bridge is closed for repairs. Follow the signs to")
        put(78,336,"the east gate and turn left at the bookstore.")
        put(78,418,"About shipping",True)
        x=put(78,505,"Items shipped by ")
        x=put(x,505,"Forest-Express-Pack",link=True)
        put(x,505," will be delivered")
        put(78,552,"anonymously.")
    return image


def bulletin():
    """Dense type with a clear outer margin and three tightly spaced paragraphs."""
    image=QImage(1280,552,QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(QColor("#f9faf7"))
    with QPainter(image) as p:
        def row(y,text,px=24,bold=False,ink="#243141"):
            p.setFont(latin(px,bold))
            p.setPen(QColor(ink))
            p.drawText(62,y,text)
        p.fillRect(0,0,1280,6,QColor("#147c82"))
        p.fillRect(62,122,1156,2,QColor("#d9dedf"))
        p.fillRect(62,497,1156,2,QColor("#d9dedf"))
        for x,y,size,col in [(1174,44,20,"#97ccc6"),(1196,44,20,"#116976"),
                             (1174,66,20,"#eeae50"),(1196,66,20,"#4d9d9f")]:
            p.fillRect(x,y,size,size,QColor(col))
        row(68,"Travel guide",36,True)
        row(166,"The last train leaves the station at midnight. If you miss it,")
        row(197,"you can take a bus to the city center.")
        row(229,"The old bridge is closed for repairs. Follow the signs to")
        row(260,"the east gate and turn left at the bookstore.")
        row(290,"The museum is open every day except Monday. Please")
        row(321,"leave your bags at the front desk.")
        row(421,"Where can I buy a ticket?",26,True)
    return image
