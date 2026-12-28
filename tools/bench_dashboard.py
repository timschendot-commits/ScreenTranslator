"""Drive the shipping controller with deterministic pixels and save its real counters.

No desktop capture, global shortcuts, user settings or native overlay are used.
The dashboard image is for visual QA and is labelled as an offscreen replay.
"""
from contextlib import ExitStack
import json
import os
from pathlib import Path
from unittest.mock import Mock, patch
os.environ.update(QT_QPA_PLATFORM="offscreen",QT_SCALE_FACTOR="2")
from app.main import QApplication, Controller, QTimer
from PySide6.QtGui import QFontDatabase
from tests.scene import scene
from tests.pages import article, bulletin, forum, frame
from tools.bench_live import SCRIPT
import numpy as np

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/".build"
AREA=(0,0,1280,900)


class Replay:
    name="离屏回放"
    handle=200
    image=None

    def __init__(self,rect):
        assert rect==AREA

    def read(self):
        data,self.image=self.image,None
        return data

    def close(self):
        pass


def main():
    app=QApplication([])
    app.setQuitOnLastWindowClosed(False)
    assert app.platformName()=="offscreen"
    for path in ("segoeui.ttf","seguisb.ttf","segoeuib.ttf","msyh.ttc","NotoSansSC-VF.ttf"):
        QFontDatabase.addApplicationFont("C:/Windows/Fonts/"+path)
    calls=[(lambda value=v:scene(1280,value),17) for v in SCRIPT[:4]]
    calls.extend(((article,5),(bulletin,5),(forum,9),(lambda:forum(True),9)))
    calls.extend((lambda value=v:scene(1280,value),17) for v in SCRIPT[4:8])
    records=[]
    errors=[]
    finished=False
    with ExitStack() as stack:
        for target,value in (("app.capture.Desktop",Replay),
                             ("app.main.monitors",lambda:[AREA]),
                             ("app.main.foreground",lambda _: (Replay.handle,AREA)),
                             ("app.main.active_handle",lambda:Replay.handle),
                             ("app.capture.active_handle",lambda:Replay.handle),
                             ("app.main.occluders",lambda *_:()),
                             ("app.capture.occluders",lambda *_:()),
                             ("app.main.Hotkeys",Mock(return_value=Mock(
                                 enabled=("Ctrl + Alt + F8","Ctrl + Alt + D")))),
                             ("app.main.user",Mock())):
            stack.enter_context(patch(target,value))
        c=Controller(app)
        c.overlay.capture_excluded=True
        waiting=False

        def fail(message):
            errors.append(message)
            app.quit()

        def advance():
            nonlocal waiting
            pic=frame(calls[len(records)][0]())
            h,w=pic.shape[:2]
            buf=np.full((AREA[3],AREA[2],4),255,np.uint8)
            buf[:h,:w]=pic
            Replay.image=buf
            Replay.handle+=1
            waiting=True
            if not c.panel.running:
                c.toggle()
            else:
                c.follow()

        def finish():
            nonlocal finished
            c.panel.showNormal()
            c.panel.refresh()
            graph=c.panel.graph
            OUT.mkdir(parents=True,exist_ok=True)
            ok=c.panel.grab().save(str(OUT/"dashboard.png"))
            c.panel.fit_height(492)
            c.panel.layout().activate()
            ok=ok and c.panel.height()<=492 and c.panel.grab().save(str(OUT/"compact.png"))
            if not ok or not graph.samples or len(graph.samples)!=len(graph.firsts):
                fail("Dashboard not ready")
                return
            finished=True
            c.request_quit()

        def receive(s,lines,complete):
            nonlocal waiting
            if not waiting or not complete or s.session!=c.epoch or s.serial!=c.live.serial:
                return
            if len(lines)<calls[len(records)][1]:
                return
            waiting=False
            graph=c.panel.graph
            if not graph.samples or graph.pending or not c.overlay.visible_translations():
                fail("Missing fresh dashboard sample")
                return
            first,total=graph.firsts[-1],graph.samples[-1]
            if first>total or first<0:
                fail("Invalid latency pair")
                return
            records.append({"index":len(records),"first_ms":round(first,2),"complete_ms":round(total,2),
                            "units":len(lines),"placed":len(c.overlay._placed),
                            "samples":len(graph.samples)})
            QTimer.singleShot(130,advance if len(records)<len(calls) else finish)

        c.live.ready.connect(advance)
        c.live.result.connect(receive)
        c.live.error.connect(lambda _,message:fail(message))
        QTimer.singleShot(25000,lambda:fail("Replay timeout"))
        try:
            app.exec()
        finally:
            c.close()
        assert not errors and finished and len(records)==len(calls),(errors,records)
        assert not c.live.reader.is_alive() and not c.live.worker.is_alive()
        assert any(r["first_ms"]<r["complete_ms"] for r in records)
        assert len(c.panel.graph.samples)==len(calls)
        (OUT/"dashboard.json").write_text(json.dumps(records,indent=2),encoding="utf-8")
        print("Offscreen controller:",len(records),"frames,",len(c.panel.graph.samples),
              "complete samples. Last frame",records[-1])


if __name__=="__main__":
    main()
