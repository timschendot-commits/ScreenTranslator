"""Recognition and emphasis under repeat users, motion and overlapping windows."""
from dataclasses import replace
from unittest import TestCase
from unittest.mock import patch

import cv2
import numpy as np
from PySide6.QtCore import QRect
from PySide6.QtGui import QImage,QPainter,QColor,QFont,QFontMetricsF,QFontDatabase
from PySide6.QtWidgets import QApplication

from app.capture import Layers
from app.emphasis import Emphasis,measure,translated_word
from app.ocr import OCR
from app.overlay import _layout
from app.reading import Face,prepare
from app.social import SpeakerColors,detect,identity_of,tone
from app.stability import Stabilizer
from app.tracking import Tracker,_stroke_map,_same_strokes
from app.translation import Translator
from app.typography import _format
from tests.pages import latin,frame,article


class SemanticTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.q=QApplication.instance() or QApplication([])
        cv2.setNumThreads(1)
        for name in ("segoeui.ttf","segoeuib.ttf","segoeuii.ttf"):
            QFontDatabase.addApplicationFont("C:/Windows/Fonts/"+name)
        cls.ocr=OCR(boundaries=True)
        rng=np.random.default_rng(43)
        cls.bg=cv2.resize(rng.integers(10,100,(10,58,3),dtype=np.uint8),
                          (2640,378),interpolation=cv2.INTER_CUBIC)

    def test_identity_reuse_theme_and_bound(self):
        colors=SpeakerColors()
        day,night=(246,246,246),(16,23,35)
        first=identity_of("Ginger @Foxie")
        self.assertEqual(first,identity_of("u/FOXIE"))
        f=colors.for_person(first,"post",night)
        tones=[colors.for_person("speaker"+str(i),"post",night) for i in range(7)]
        self.assertEqual(len(set(tones+[f])),8)
        self.assertEqual(colors.for_person(first,"reply",night),f)
        self.assertEqual(colors.for_person(first,"nested",day),tone("post",day))
        for i in range(180):
            colors.for_person(str(i),"reply",night)
        self.assertEqual(len(colors.assigned),128)

    def test_names_and_content_with_separate_timestamps(self):
        rows=[(62,60,148,21,"Jun cedar",.97),(227,63,51,18,"17:24",.91),
              (62,104,401,22,"We are almost there.",.97),
              (62,158,190,23,"Sam fox  17:26",.99),
              (62,202,160,24,"See you soon!",.97)]
        result=detect(rows,{})
        self.assertEqual(result[rows[0]].name,"Jun cedar")
        self.assertEqual(result[rows[1]].role,"meta")
        self.assertEqual(result[rows[2]].role,"post")
        self.assertEqual(result[rows[3]].name,"Sam fox")
        self.assertEqual(result[rows[4]].role,"next")

    def test_three_layer_clip_is_local(self):
        data=frame(article())
        row=self.ocr.read(data)[0]
        x,y,w,h=row[:4]
        cx=x+w+1
        blocker=(cx,y-4,998,y+h+48)
        far=(830,312,1016,602)
        desktop=(0,0,1016,622)
        depth=Layers((far,blocker,desktop))
        self.assertEqual(depth.owner(row),2)
        self.assertEqual(depth.owner((910,401,54,20)),0)
        self.assertEqual(depth.owner((cx+19,y,100,h)),1)
        b=prepare(data,[row],edges=depth)[0]
        self.assertTrue(b.face.obscured and b.face.incomplete)
        self.assertEqual(b.face.avoid,(blocker,))
        boxes=_layout(1016,622,[(*b.row[:4],"旅行指南")],(b.face,))
        self.assertEqual(len(boxes),1)
        self.assertFalse(boxes[0][0].intersects(QRect(cx,y-4,998-cx,h+52)))
        full=prepare(data,[row],edges=Layers((desktop,blocker)))[0]
        self.assertFalse(full.face.incomplete or full.face.avoid)

    def test_font_emphasis_and_lexical_alignment(self):
        def detect_style(strong):
            text="Open the map and use the blue key to enter the castle"
            im=QImage(1280,104,QImage.Format.Format_ARGB32_Premultiplied)
            im.fill(QColor("#fbfbfa"))
            x=4
            with QPainter(im) as p:
                for word in text.split():
                    f=latin(32)
                    if strong and word in ("map","castle"):
                        f.setWeight(QFont.Weight.Bold)
                    f.setItalic(strong and word=="blue")
                    f.setUnderline(strong and word=="key")
                    p.setFont(f)
                    p.setPen(QColor("#047696" if strong and word=="key" else "#272b31"))
                    p.drawText(x,65,word)
                    x+=round(QFontMetricsF(f).horizontalAdvance(word+" "))
            tile=frame(im)[:,:x,:3]
            mask=cv2.cvtColor(tile,cv2.COLOR_BGR2GRAY)<215
            ys=np.flatnonzero(mask.any(axis=1))
            return {m.source:m for m in measure(text,tile,mask,ys[0],ys[-1]+1)}
        marks=detect_style(True)
        self.assertTrue(marks["map"].bold and marks["castle"].bold)
        self.assertTrue(marks["key"].underline and marks["key"].color)
        self.assertTrue(marks["blue"].italic)
        self.assertFalse(detect_style(False))
        source="The last train leaves at midnight."
        translator=Translator()
        answer=translator.translate([source],align=True)[0]
        with patch.object(translator,"_infer",side_effect=AssertionError):
            self.assertEqual(translator.lookup(source),answer)
            face=translator.decorate(source,Face(20,emphasis=(Emphasis("midnight",bold=True),)))
            a,b=translated_word(face.emphasis[0],answer)
        self.assertEqual(answer[a:b],"午夜")
        formats=_format(answer,face)
        self.assertEqual((formats[0].start,formats[0].length),(a,b-a))
        self.assertFalse(_format(answer,replace(face,incomplete=True)))

    def dialogue(self,text,index,cover=None):
        start=(index*19)%1370
        source=self.bg[:,start:start+1080]
        data=cv2.cvtColor(source,cv2.COLOR_BGR2BGRA)
        im=QImage(data.data,1080,378,data.strides[0],QImage.Format.Format_ARGB32_Premultiplied)
        with QPainter(im) as p:
            p.setPen(QColor("#ebcb7d"))
            p.setFont(latin(27))
            p.drawText(80,250,"Ava | Detective:")
            p.setPen(QColor("#fafafa"))
            p.drawText(80+int(QFontMetricsF(p.font()).horizontalAdvance("Ava | Detective: ")),250,text)
            if cover:
                l,r=cover
                p.fillRect(l,198,r-l,94,QColor("#141414"))
        return data

    def test_digit_changes_survive_moving_background(self):
        samples=[_stroke_map(self.dialogue(f"Collect {k} crystals and go back to the village.",k),
                             (82,223,920,38)) for k in range(10)]
        for i,one in enumerate(samples):
            for j,other in enumerate(samples):
                self.assertEqual(_same_strokes(one,other),i==j,(i,j))

    def replay(self,sequence):
        tracker=Tracker(raw=True)
        s=Stabilizer()
        rendered=[]
        for k,(text,block) in enumerate(sequence):
            now=.065*k
            image=self.dialogue(text,k,block)
            rows=tracker.scan(image,self.ocr,now)
            items=prepare(image,rows) if rows is not None else None
            update=s.update(items,now)
            if update is not None:
                rendered.append(update)
        return rendered

    def test_real_moving_ocr_short_and_long_covers(self):
        same="Something to drink please."
        short=self.replay([(same,None)]*16+[(same,(450,600))]*7+[(same,None)]*17)
        self.assertEqual(len(short),1)
        self.assertFalse(short[0][0].face.incomplete)
        long=self.replay([(same,None)]*7+[(same,(460,830))]*18+[(same,None)]*7)
        self.assertEqual([row[0].face.incomplete for row in long],[False,True,False])
        self.assertTrue(long[1][0].face.obscured)
        self.assertEqual(long[0][0].row,long[2][0].row)

    def test_real_typewriter_publishes_two_complete_steps(self):
        text="The bridge is broken. Can you help me find another way?"
        steps=self.replay([(text[:i],None) for i in range(1,len(text)+1)]+[(text,None)]*15)
        self.assertEqual(len(steps),2)
        self.assertTrue(all(v[0].face.typing for v in steps))
        self.assertTrue(steps[0][0].row[4].endswith("The bridge is broken."))
        self.assertTrue(steps[1][0].row[4].endswith(text))
