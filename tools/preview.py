"""Render real offline translations on deterministic synthetic pages."""
import os
os.environ.update(QT_QPA_PLATFORM="offscreen",QT_SCALE_FACTOR="2")
from pathlib import Path
from dataclasses import replace
from PIL import Image
from PySide6.QtGui import QFontDatabase,QPainter
import cv2

from app.main import QApplication, Panel
from app.engine import Scene
from app.ocr import OCR
from app.overlay import _layout,render_overlay,pixel_family
from app.pixel_art import cube
from app.reading import prepare
from app.translation import Translator
from tests.scene import scene
from tests.pages import article,bulletin,forum,frame


ROOT=Path(__file__).resolve().parents[1]
DOCS=ROOT/"docs"
DOCS.mkdir(exist_ok=True)
app=QApplication([])
for f in ("msyh.ttc","msyhbd.ttc","segoeui.ttf","seguisb.ttf","segoeuib.ttf","NotoSansSC-VF.ttf"):
    QFontDatabase.addApplicationFont("C:/Windows/Fonts/"+f)
assert pixel_family()
cv2.setNumThreads(1)
ocr=OCR(boundaries=True)
tr=Translator(busy=True)
p=Panel([(0,0,2560,1600)])
p.english=False
p.localize()
p.show()
app.processEvents()
p.state("idle")
p.refresh()
app.processEvents()
assert p.grab().save(str(DOCS/"看板.png"))
p.change_language()
p.swap()
p.scope.button(2).click()
p.refresh()
app.processEvents()
assert p.grab().save(str(DOCS/"panel-en.png"))

for name,im in [("游戏翻译预览",scene(1280)),("帖子分区",forum()),("深色帖子",forum(True)),
                ("网页排版",article()),("侧边译文",bulletin())]:
    data=frame(im)
    blocks=prepare(data,ocr.read(data),reading=name!="游戏翻译预览")
    rows=tuple(r.row for r in blocks)
    faces=tuple(r.face for r in blocks)
    strings=[b.row[4] for b in blocks if b.face.role!="author"]
    answers=dict(zip(strings,tr.translate(strings,align=any(f.emphasis for f in faces))))
    view=Scene(1,1,(0,0,im.width(),im.height()),rows,0,0,0,faces=faces)
    lines=view.display(answers)
    print(name,len(lines),"blocks",len(strings),"translation units")
    styled=view.styled(tr).faces
    if name=="侧边译文":
        labels=_layout(im.width(),im.height(),lines,styled)
        assert sum(hasattr(img,"anchor") for _,img in labels)>=2
    if name in ("网页排版","侧边译文"):
        sans=im.copy()
        alternative=tuple(replace(face,typeface="sans") for face in styled)
        with QPainter(sans) as painter:
            painter.drawImage(0,0,render_overlay(im.width(),im.height(),lines,alternative))
        assert sans.save(str(DOCS/("黑体阅读.png" if name=="网页排版" else "侧边译文黑体.png")))
    layer=render_overlay(im.width(),im.height(),lines,styled)
    with QPainter(im) as painter:
        painter.drawImage(0,0,layer)
    assert im.save(str(DOCS/(name+".png")))

# Generate a transparent multi-resolution icon from the procedural block.
block=cube().convertToFormat(cube().Format.Format_RGBA8888)
logo=Image.frombytes("RGBA",(22,22),bytes(block.constBits()))
sizes=[(i,i) for i in (16,24,32,48,64,128,256)]
large=logo.resize((256,256),Image.Resampling.NEAREST)
large.save(str(ROOT/"assets/app.ico"),sizes=sizes,
           append_images=[logo.resize(s,Image.Resampling.NEAREST) for s in sizes[:-1]])
