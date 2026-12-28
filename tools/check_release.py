"""Smoke test against the freshly extracted archive, without using a screen."""
from pathlib import Path
import sys

root = Path(sys.argv[1]).resolve()
from app.main import QApplication, Panel, Live, QTimer
from app.engine import Scene
from app.ocr import OCR, _compact
from app.overlay import Overlay,render_overlay,pixel_family,_layout
from app.effects import Sweep
from app.language import meaningful
from app.reading import prepare, Face
from app.literals import exact_values
from app.typography import GOLD
from app.translation import Translator
import cv2
import numpy as np
import dxcam
import app

assert Path(app.__file__).resolve().is_relative_to(root)
assert Path(sys.executable).resolve().is_relative_to(root)
q = QApplication(["test","-platform","offscreen"])
from PySide6.QtGui import QFontDatabase
for f in ("segoeui.ttf","msyh.ttc","NotoSansSC-VF.ttf"):
    QFontDatabase.addApplicationFont("C:/Windows/Fonts/"+f)
p=Panel([(0,0,1920,1080)])
p.show()
p.state("idle")
q.processEvents()
assert p.button.isEnabled()
assert p.width() == 470
assert p.direction.isEnabled() and p.scope.button(2).isEnabled()
assert pixel_family() and p.typeface=="pixel" and not p.whole_screen
p.fit_height(492)
q.processEvents()
assert p.height()<=492 and p.keys.geometry().bottom()<p.height()
one=Scene(1,1,(0,0,1920,1080),(),1.,2.,40.)
p.graph.observe(one,86,True,True)
p.graph.observe(one,162,True,True)
assert list(p.graph.samples)==[162] and list(p.graph.firsts)==[86]
p.graph.reset()
assert not any(map(meaningful,["ni hao","120 FPS","12/300"]))
assert meaningful("Please send this note to reader@example.org.")
assert exact_values("Pay US$2.50 on 12 March.","3月12日支付2.50美元。")
crowded=Face(22,(26,34,46),slots=((24,3),(51,1)),paper=(252,253,254),column=490,
             source_boxes=((0,0,490,24),(0,27,490,24)))
labels=_layout(960,64,[(30,7,490,51,"到达车站后请从东门出站。")],(crowded,))
assert len(labels)==1
note=labels[0][1]
assert note.callout=="right" and note.ink==GOLD and note.pixelColor(0,0).alpha()==0
frame = np.zeros((240,900,4), np.uint8)
cv2.putText(frame, "Settings", (70,100),cv2.FONT_HERSHEY_SIMPLEX,1.3,(255,255,255,255),2,cv2.LINE_AA)
reader=OCR(boundaries=True)
lines = reader.read(frame)
assert len(lines)==1 and lines[0][4] == "Settings",lines
large=np.zeros((1440,3840,4),np.uint8)
for x,y,word in ((74,94,"Settings"),(3100,1260,"Inventory"),(2100,630,"Continue")):
    cv2.putText(large,word,(x,y),cv2.FONT_HERSHEY_SIMPLEX,.7,(255,255,255,255),1,cv2.LINE_AA)
assert _compact(large) is not None
wide=reader.read(large)
assert [r[4] for r in wide]==["Settings","Continue","Inventory"] and wide[-1][0]>3000,wide
del large
translator=Translator(busy=True)
assert translator.lookup("Press [Ctrl] + [S] to save.")=="按 [Ctrl] + [S] 保存。"
assert translator.lookup("Time left: 24s")=="剩余时间：24秒"
assert translator.lookup("Do not open the gate.")=="不要打开大门。"
result = translator.translate([lines[0][4],"Where is the merchant?",
                                        "Ava | Detective: Something to drink please."])
assert result[0]=="设置" and "商人" in result[1],result
assert result[2]=="Ava｜侦探：麻烦给我来杯喝的。"
style=prepare(frame,lines)[0].face
data=[(*lines[0][:4],result[0])]
layer=render_overlay(900,240,data,(style,))
assert any(layer.constBits())
w=Overlay()
sweep=Sweep()
rect=(0,0,900,240)
sweep.start(rect)
assert len(sweep.parts)==4 and sweep.timer.isActive()
w.arm_intro()
w.set_lines(rect,data,(style,))
assert w._typing and w.isVisible()
q.processEvents()
sweep.stop()
p.typeface_changed.connect(w.set_typeface)
p.type_choice.button(1).click()
assert w.typeface=="sans" and not w._typing
assert w.shatter() and w._shards
w._start-=1
w._advance()
assert not w.isVisible() and not w._transition.isActive()
print("Verified archive only", lines[0][4], result)
