"""A still frame, both local models and both languages. No real screen access."""
from __future__ import annotations


def verify_window():
    """Check native startup and shutdown without reading the screen or writing settings."""
    import sys
    from .main import QApplication, Controller, dpi_aware, QTimer
    dpi_aware()
    app=QApplication(["ScreenTranslator"])
    app.setQuitOnLastWindowClosed(False)
    platform=app.platformName()
    assert platform=={"win32":"windows","darwin":"cocoa","linux":"xcb"}[sys.platform], platform
    c=Controller(app)
    errors=[]
    def check():
        try:
            assert c.panel.isVisible() and c.panel.button.isEnabled()
            assert c.live.rect is None and not c.overlay.isVisible()
            assert not c.panel.grab().isNull()
            assert c.keys.change(0,"Ctrl+Shift+F5") or c.keys.enabled[0]
            assert c.keys.change(1,"Ctrl+Shift+F6") or c.keys.enabled[1]
            if platform=="cocoa":
                from .mac import windows
                windows()
            c.panel.scope.button(2).click()
            c.panel.direction.click()
            c.panel.locale_button.click()
            assert c.panel.hover_mode and not c.panel.running and c.live.rect is None
        except Exception as e:
            errors.append(e)
        app.exit(1 if errors else 0)
    c.live.ready.connect(lambda:QTimer.singleShot(120,check))
    c.live.error.connect(lambda *_:app.exit(2))
    QTimer.singleShot(25000,lambda:app.exit(3))
    try:
        code=app.exec()
        if errors:
            raise errors[0]
        assert code==0,(platform,code)
    finally:
        c.panel.hide()
        c.close()


def verify():
    import sys
    from pathlib import Path
    import cv2
    import numpy as np
    from .main import QApplication,Panel
    from .ocr import OCR
    from .translation import Translator
    from .reverse import ReverseTranslator
    from .reading import prepare
    from .overlay import Overlay, pixel_family
    from .hotkeys import KEYS
    from PySide6.QtGui import QColor,QImage,QFont,QPainter

    app=QApplication(["ScreenTranslator","-platform","offscreen"])
    assert app.platformName()=="offscreen"
    p=Panel([(0,0,1280,720)])
    p.state("idle")
    p.show()
    p.change_language()
    p.direction.click()
    p.scope.button(2).click()
    app.processEvents()
    assert not p.grab().isNull() and p.hover_mode and p.reverse and pixel_family()
    ocr=OCR(boundaries=True)
    data=np.zeros((220,760,4),np.uint8)
    cv2.putText(data,"Settings",(70,98),cv2.FONT_HERSHEY_SIMPLEX,1.3,(255,255,255,255),2,cv2.LINE_AA)
    items=prepare(data,ocr.read(data))
    assert items and items[0].row[4]=="Settings"
    forward=Translator(busy=True)
    assert forward.lookup("Settings")=="设置"
    assert forward.translate(["The green dragon sleeps in the forest."])[0]
    del forward

    im=QImage(760,220,QImage.Format.Format_ARGB32_Premultiplied)
    im.fill(QColor("#172134"))
    f=QFont(pixel_family())
    f.setPixelSize(36)
    with QPainter(im) as painter:
        painter.setPen(QColor("#f2f5fa"))
        painter.setFont(f)
        painter.drawText(40,55,"游戏设置")
    source=np.frombuffer(im.constBits(),np.uint8).reshape(im.height(),im.width(),4)
    items=prepare(source,ocr.read(source,detailed=True),reverse=True)
    assert items and items[0].row[4]=="游戏设置"
    reverse=ReverseTranslator(busy=True)
    assert reverse.lookup(items[0].row[4])=="Game settings"
    assert "12" in reverse.translate(["你需要 12 枚金币才能解锁下一关。"])[0]
    layer=Overlay()
    line=(*items[0].row[:4],"Game settings")
    layer.set_lines((0,0,760,220),[line,line],(items[0].face,)*2)
    assert len(layer._labels)==1
    layer.clear()
    p.close()
    if sys.platform=="darwin":
        from .mac import api,_CODES
        assert set(KEYS)==set(_CODES)
        api().st_authorized(False)
    if sys.platform.startswith("linux"):
        import Xlib.display,Xlib.ext.composite,Xlib.ext.damage
    if sys.platform=="win32":
        import dxcam,comtypes,mss
    return 0
