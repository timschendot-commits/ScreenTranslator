"""Brief interactive Windows integration check. Captured desktop pixels are never saved."""
from app.main import QApplication, QTimer, Controller, dpi_aware, Qt, perf_counter, user, ct
from PySide6.QtGui import QPainter, QColor
from PySide6.QtWidgets import QWidget
from tests.scene import scene
import os
import psutil
import sys
from pathlib import Path
import json
import numpy as np
import cv2
import app.capture


class CheckSource(app.capture.Desktop):
    """Count unusually different pixels, without storing desktop pixels."""
    def read(self):
        frame = super().read()
        ref = getattr(self, "ref", None)
        if frame is not None and ref is not None:
            subset = frame[:ref.shape[0]*16:16, :ref.shape[1]*16:16, :3]
            if subset.shape == ref.shape:
                diff = np.max(np.abs(subset.astype(np.int16) - ref),axis=2)
                CheckSource.diff = float(np.mean(diff > 35))
                corr=float(cv2.matchTemplate(subset.astype(np.float32),ref.astype(np.float32),
                                              cv2.TM_CCOEFF_NORMED)[0,0])
                if not hasattr(self,"compared"):
                    self.compared=True
                    print("Sample geometry",frame.shape,"template correlation",round(corr,3),
                          "colour difference",round(CheckSource.diff,3),flush=True)
                if corr<.56:
                    return None
        return frame

SCRIPT = [
    "The last ship left at dawn. Why are you still here?",
    "We need to leave before the sun rises.",
    "Can you open the gate for me?",
    "Where is the merchant?",
    "We need to leave before the sun rises.",
    "Can you open the gate for me?",
    "Where is the merchant?",
    "I will wait for you at the bridge.",
    "You must find another way out.",
    "What happened to the village?",
    "I will wait for you at the bridge.",
    "We need to leave before the sun rises.",
    "Can you open the gate for me?",
    "Where is the merchant?",
]


class Screen(QWidget):
    def __init__(self, app):
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                         |Qt.WindowType.WindowDoesNotAcceptFocus|Qt.WindowType.Tool)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        screen = app.primaryScreen()
        self.setGeometry(screen.geometry())
        self.dpr = screen.devicePixelRatio()
        if "--window" in sys.argv:
            self.setGeometry(50,104,round(1280/self.dpr),round(720/self.dpr))
        self.update_scene(0)

    def update_scene(self, idx):
        self.image = scene(round(self.width()*self.dpr), SCRIPT[idx])
        samples = np.frombuffer(self.image.constBits(), dtype=np.uint8).reshape(
            self.image.height(), self.image.width(), 4)
        CheckSource.ref = samples[::16,::16,:3].astype(np.int16)
        self.repaint()

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.fillRect(self.rect(), QColor("#101c2b"))
            p.scale(1/self.dpr,1/self.dpr)
            p.drawImage(0,0,self.image)


class Test(Controller):
    def __init__(self, app):
        super().__init__(app)
        self.idx = 0
        self.completed = []
        self.screen = Screen(app)
        self.proc = psutil.Process()
        self.latest = 0
        self.waiting = False
        self.success = False
        self.live.ready.connect(self.begin)
        self.live.result.connect(self.seen)
        self.live.error.connect(lambda e, msg: print("ERROR", e, msg,flush=True))
        self.first_draw=None
        self.first_full=None
        self.saturation=[]
        self.max_count=0
        self.had_typing=False
        self.had_sweep=False
        self.effects_complete=None
        self.effects_timer=QTimer(self)
        self.effects_timer.setInterval(16)
        self.effects_timer.timeout.connect(self.inspect_effects)
        QTimer.singleShot(22000, app.quit)

    def begin(self):
        self.panel.scope.button(1).click()
        if len(self.panel.displays)>1:
            self.panel.screen_select.setCurrentIndex(1)
        print("Panel",self.panel.size(), "hotkeys",self.keys.enabled,flush=True)
        self.panel.refresh()
        self.panel.grab().save(".build/panel-idle.png")
        self.panel.showMinimized()
        if "--window" in sys.argv:
            self.screen.show()
            pos=self.screen.geometry()
            self.panel.displays=[tuple(round(v*self.screen.dpr) for v in pos.getRect())]
        else:
            self.screen.showFullScreen()
        self.screen.raise_()
        QTimer.singleShot(160, self.run)

    def run(self):
        self.zero = perf_counter()
        psutil.cpu_percent(None)
        self.proc.cpu_percent()
        self.last_change = self.zero
        self.waiting = True
        self.effects_timer.start()
        # Deliver the same WM_HOTKEY event to our own process only.
        if self.keys.enabled[0]:
            kid = next(iter(self.keys.actions))
            assert user.PostThreadMessageW(ct.windll.kernel32.GetCurrentThreadId(),
                                           0x312, kid, (kid & 0xff) << 16 | 3)
        else:
            self.toggle()

    def inspect_effects(self):
        self.had_sweep |= len(self.sweep.parts)==4 and all(
            s.isVisible() and s.capture_excluded for s in self.sweep.parts)
        self.had_typing |= bool(self.overlay._typing)
        if self.had_typing and self.first_full and not self.overlay._typing:
            self.effects_complete=(perf_counter()-self.zero)*1000
            self.effects_timer.stop()

    def advance(self):
        self.idx += 1
        self.screen.update_scene(self.idx)
        self.last_change = perf_counter()
        self.waiting = True

    def seen(self, s, lines, complete):
        if s.serial==self.live.serial and self.overlay.isVisible():
            elapsed=(perf_counter()-self.zero)*1000
            if self.first_draw is None:
                self.first_draw=elapsed
            self.max_count=max(self.max_count,len(s.rows))
            if self.first_full is None and complete and len(s.rows)>=17:
                self.first_full=elapsed
            if self.idx==0:
                print("initial",round(elapsed),len(s.rows),"complete",complete,flush=True)
        if (not self.waiting or not complete or not self.overlay.isVisible() or self.latest==s.serial
                or s.serial!=self.live.serial):
            return
        if not any(r[4].lower().startswith(SCRIPT[self.idx][:10].lower()) for r in s.rows):
            print("Unmatched, count",len(s.rows),"difference",round(getattr(CheckSource,"diff",0),3),flush=True)
            return
        self.latest = s.serial
        self.waiting = False
        self.saturation.append(psutil.cpu_percent(None))
        stats = dict(frame=self.idx, lines=len(lines), matched=s.matched, grab=s.grab, ocr=s.ocr,
                     neural=s.inference, paint_complete=self.panel.graph.samples[-1],
                     intra_threads=self.live.translator.threads,
                     source_to_paint=(perf_counter()-self.last_change)*1000,
                     diff_percent=getattr(CheckSource,"diff",0)*100,
                     proc_rss=self.proc.memory_info().rss/1048576)
        self.completed.append(stats)
        print(self.panel.backend, self.overlay.capture_excluded, {k:round(v,1) for k,v in stats.items()},flush=True)
        if self.idx+1 < len(SCRIPT):
            QTimer.singleShot(750 if not self.idx else 90 + (self.idx*29)%72, self.advance)
        else:
            self.live.result.disconnect(self.seen)
            self.cpu = self.proc.cpu_percent()/os.cpu_count()
            QTimer.singleShot(1250,self.finish)

    def finish(self):
        self.idle = self.proc.cpu_percent()/os.cpu_count()
        print(f"CPU active {self.cpu:.2f}% static {self.idle:.2f}%",flush=True)
        self.show_panel()
        self.panel.grab().save(".build/panel-live.png")
        self.overlay.vanished.connect(self.ended)
        self.stopping=perf_counter()
        self.toggle()
        self.shard_count=len(self.overlay._shards)
        print("Capture stopped",self.live.rect is None,"shards",self.shard_count,flush=True)
        if not self.shard_count:
            self.ended()

    def ended(self):
        closing=(perf_counter()-self.stopping)*1000
        effects=dict(sweep=self.had_sweep,typing=self.had_typing,
                     final_glyph_ms=self.effects_complete,shards=self.shard_count,
                     end_ms=closing)
        print("Effects",effects,flush=True)
        Path(".build/bench-live.json").write_text(json.dumps(dict(
            display=self.panel.displays[0],backend=self.panel.backend,active=self.cpu,static=self.idle,
            first_draw=self.first_draw,first_full=self.first_full,max_count=self.max_count,
            effects=effects,system_cpu=self.saturation,samples=self.completed),indent=2),encoding="utf-8")
        self.success = (not self.overlay.isVisible() and not self.panel.running and
                        self.had_sweep and self.had_typing and self.shard_count and
                        self.live.rect is None and not self.sweep.timer.isActive() and
                        not self.overlay._transition.isActive())
        self.screen.hide()
        self.app.quit()


if __name__ == "__main__":
    dpi_aware()
    app.capture.Desktop = CheckSource
    Path(".build").mkdir(exist_ok=True)
    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)
    test = Test(app)
    try:
        app.exec()
    finally:
        test.close()
    if not test.success:
        sys.exit("Integration check failed or timed out")
