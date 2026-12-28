"""Windows integration. Only the generated test card is sampled. The real mouse is not moved."""
import os
import sys
from time import perf_counter
from unittest.mock import patch

from app.main import QApplication,Controller,Qt,QTimer,dpi_aware
from app.capture import Desktop,monitors
from app.effects import Surface
from app.typography import pixel_family
from PySide6.QtGui import QFont,QPainter,QColor
from PySide6.QtWidgets import QWidget


class Guard(Desktop):
    expected=None
    def __init__(self,rect):
        assert rect==self.expected,(rect,self.expected)
        super().__init__(rect)


class Card(QWidget):
    def __init__(self):
        super().__init__(None,Qt.WindowType.FramelessWindowHint|Qt.WindowType.WindowStaysOnTopHint|
            Qt.WindowType.Tool|Qt.WindowType.WindowDoesNotAcceptFocus|Qt.WindowType.WindowTransparentForInput)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setGeometry(60,80,660,232)

    def paintEvent(self,event):
        with QPainter(self) as p:
            p.fillRect(self.rect(),QColor("#183047"))
            font=QFont(pixel_family())
            font.setPixelSize(24)
            p.setFont(font)
            p.setPen(QColor("white"))
            p.drawText(34,66,"Settings")
            p.drawText(430,66,"Inventory")
            p.drawText(34,174,"打开地图")
            p.drawText(430,174,"新游戏")


class Check(Controller):
    def __init__(self,app):
        super().__init__(app)
        self.panel.hide()
        self.card=Card()
        self.ok=False
        self.stage=0
        self.pos=None
        self.results=[]
        self.live.ready.connect(self.begin)
        self.live.result.connect(self.check)
        self.live.error.connect(lambda e,why:self.fail_check(why))
        QTimer.singleShot(12000,app.quit)

    def fail_check(self,msg):
        print("Integration failed:",msg,flush=True)
        self.app.quit()

    def begin(self):
        self.card.show()
        self.card.raise_()
        QTimer.singleShot(220,self.start)

    def start(self):
        dpr=self.card.devicePixelRatioF()
        self.box=tuple(round(v*dpr) for v in self.card.geometry().getRect())
        self.first=self.box[0]+round(68*dpr),self.box[1]+round(58*dpr)
        self.second=self.box[0]+round(76*dpr),self.box[1]+round(166*dpr)
        self.panel.displays=[self.box]
        self.panel.scope.button(2).click()
        self.pos=self.first
        from app.focus import Hover
        h=Hover()
        h.at(self.first,[self.box],0)
        Guard.expected=h.at(self.first,[self.box],1)[0]
        self.since=perf_counter()
        self.toggle()

    def move(self):
        self.pos=self.second
        self.follow()
        if self.live.rect is not None or self.overlay.isVisible():
            return self.fail_check("Translation survived pointer travel")
        self.stage=1
        self.panel.swap()
        self.since=perf_counter()
        from app.focus import Hover
        h=Hover()
        h.at(self.second,[self.box],0)
        Guard.expected=h.at(self.second,[self.box],1)[0]

    def check(self,scene,lines,complete):
        if not complete or scene.session!=self.epoch or scene.serial!=self.live.serial:
            return
        actual=[r[4] for r in lines if r[4]]
        wanted=["设置" if not self.stage else "Open map"]
        if (actual!=wanted or not self.overlay.capture_excluded or
                len(self.overlay.visible_translations())!=1):
            return self.fail_check(("Result count",len(actual),"Expected target present",wanted[0] in actual))
        if self.stage==len(self.results):
            latency=(perf_counter()-self.since)*1000
            self.results.append(latency)
            print(self.panel.backend,wanted,round(latency),"ms including dwell",flush=True)
            QTimer.singleShot(850,self.move if not self.stage else self.done)

    def done(self):
        self.ok=len(self.results)==2 and len(self.overlay.visible_translations())==1
        self.card.hide()
        self.request_quit()


if __name__=="__main__":
    dpi_aware()
    app=QApplication([])
    app.setQuitOnLastWindowClosed(False)
    with patch("app.capture.Desktop",Guard),patch("app.main.pointer",lambda:check.pos):
        check=Check(app)
        try:
            app.exec()
        finally:
            check.close()
        if not check.ok:
            sys.exit("Hover integration failed")
