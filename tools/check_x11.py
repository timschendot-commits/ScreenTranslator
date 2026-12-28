"""Run inside an isolated Xvfb session with an X11 compositing manager."""
import os
import sys
import subprocess
from time import monotonic,sleep
from pathlib import Path

if os.environ.get("ST_XVFB_TEST")!="1":
    raise SystemExit("For a disposable Xvfb display only")

from PySide6.QtCore import Qt,QTimer,QRect
from PySide6.QtGui import QColor,QPainter,QFont
from PySide6.QtWidgets import QWidget,QApplication
import numpy as np
from app import capture
from app.hotkeys import Hotkeys
from app.effects import Surface
from app.ocr import OCR
from app.panel import Panel
from app.translation import Translator


class Sample(QWidget):
    def paintEvent(self,event):
        with QPainter(self) as p:
            p.fillRect(self.rect(),QColor("#25415c"))
            p.setPen(QColor("white"))
            font=QFont("DejaVu Sans")
            font.setPixelSize(35)
            p.setFont(font)
            p.drawText(50,88,"Settings")


class Ink(Surface):
    def paintEvent(self,event):
        with QPainter(self) as p:
            p.fillRect(self.rect(),QColor("#ff2424"))


app=QApplication([])
if "--source" in sys.argv:
    panel=Sample(None,Qt.WindowType.Window|Qt.WindowType.FramelessWindowHint)
    panel.setGeometry(118,140,640,220)
    panel.show()
    panel.raise_()
    panel.activateWindow()
    QTimer.singleShot(500,lambda:print(int(panel.winId()),flush=True))
    QTimer.singleShot(35000,app.quit)
    raise SystemExit(app.exec())


def process(t):
    start=monotonic()
    while monotonic()-start<t:
        app.processEvents()
        sleep(.01)


def run():
    from Xlib import X,XK,display
    from Xlib.ext import xtest
    from app.x11 import windows,exclude

    child=subprocess.Popen([sys.executable,"-m","tools.check_x11","--source"],stdout=subprocess.PIPE,text=True)
    d=display.Display()
    source=keys=None
    try:
        wid=int(child.stdout.readline())
        app.processEvents()
        for _ in range(16):
            native,area=capture.foreground(capture.monitors())
            if native==wid:
                break
            process(.1)
        assert native==wid,(native,wid,windows())
        # Restrict the read to the centre of the test window. Ignore manager decorations.
        assert area[2]>=620 and area[3]>=200,area
        source=capture.Desktop(area)
        before=source.read()
        assert before is not None and before[:,:,:3].any(),(area,windows())
        ocr=OCR(boundaries=True)
        rows=ocr.read(before,detailed=True)
        assert any(r[4]=="Settings" for r in rows),rows
        assert Translator(busy=True).lookup("Settings")=="设置"
        layer=Ink()
        layer.place(QRect(area[0]+20,area[1]+20,420,148))
        process(.4)
        assert layer.capture_excluded and layer.isVisible()
        assert int(layer.winId()) not in [w for w,_ in windows()[1]]
        source.signature=None
        after=source.read()
        assert after is not None
        assert np.array_equal(before[35:150,30:420,:3],after[35:150,30:420,:3]),"overlay fed back into OCR"
        layer.hide()
        print("X Composite captured the source and excluded the overlay")
        calls=[]
        class Actions:
            panel=Panel(capture.monitors())
            def toggle(self):calls.append("toggle")
            def show_panel(self):calls.append("panel")
        actions=Actions()
        keys=Hotkeys(app,actions)
        assert keys.change(0,"Ctrl+F5")
        assert not keys.change(1,"Ctrl+F5")
        for key,ev in (("Control_L",X.KeyPress),("F5",X.KeyPress),("F5",X.KeyRelease),("Control_L",X.KeyRelease)):
            xtest.fake_input(d,ev,d.keysym_to_keycode(XK.string_to_keysym(key)))
        d.sync()
        process(.35)
        assert calls==["toggle"],calls
        print("X11 global key and collision handling OK")
    finally:
        if keys:keys.close()
        if source:source.close()
        d.close()
        child.terminate()
        child.wait(5)


run()
