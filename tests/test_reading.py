from dataclasses import replace
import unittest

from PySide6.QtCore import QRect
from PySide6.QtWidgets import QApplication
import cv2
import numpy as np

from app.engine import Scene
from app.ocr import OCR
from app.overlay import _layout,Overlay
from app.reading import Face,prepare
from app.social import detect,tone
from app.translation import Translator
from app.typography import ink_for,sprite,visible_text
from tests.pages import article,forum,frame
from tests.scene import scene


class ReadingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])
        cv2.setNumThreads(1)
        cls.ocr=OCR(boundaries=True)
        cls.tr=Translator()

    def scan(self,image,reading=True):
        data=frame(image)
        raw=self.ocr.read(data)
        blocks=prepare(data,raw,reading=reading)
        faces=tuple(b.face for b in blocks)
        draw=Scene(1,1,(0,0,image.width(),image.height()),tuple(r.row for r in blocks),0,0,0,faces=faces)
        strings=[b.row[4] for b in blocks if b.face.role!="author"]
        lines=draw.display(dict(zip(strings,self.tr.translate(strings))))
        return blocks,faces,lines

    def test_real_ocr_post_roles_both_themes(self):
        for dark in (False,True):
            blocks,faces,lines=self.scan(forum(dark))
            roles=[f.role for f in faces]
            self.assertEqual(roles,["author","post","author","quote","reply","author","nested","author","next"])
            self.assertEqual([l[4] for f,l in zip(faces,lines) if f.role=="author"],
                             ["CedarFox","BluePine","LunaVale","FernHill"])
            self.assertEqual(len(set(f.color for f in faces)),6)
            for f in faces:
                self.assertEqual(f.color,tone(f.role,f.paper))
            self.assertEqual(len(faces[1].slots),2)
            self.assertTrue(all("ago" not in b.row[4] for b in blocks))
            self.assertNotIn("bridge",blocks[4].row[4])
            labels=_layout(1000,840,lines,faces)
            self.assertEqual(len(labels),11)
            for i,(box,img) in enumerate(labels):
                self.assertEqual(box.size(),img.size())
                self.assertFalse(any(box.intersects(other) for other,_ in labels[i+1:]))

    def test_word_wrap_title_and_real_link(self):
        blocks,faces,lines=self.scan(article())
        self.assertEqual(len(lines),5)
        self.assertEqual([f.bold for f in faces],[True,False,False,True,False])
        self.assertEqual(len(set(b.row[0] for b in blocks)),1)
        self.assertEqual([len(f.slots) for f in faces],[1,2,2,1,2])
        self.assertTrue(all(faces[i].size==faces[1].size for i in (2,4)))
        self.assertGreater(faces[0].size,faces[1].size)
        self.assertIn("Forest-Express-Pack",lines[-1][4])
        self.assertIn("匿名配送",lines[-1][4])
        self.assertTrue(faces[-1].links)
        labels=_layout(1016,622,lines,faces)
        self.assertEqual(len({box.left() for box,_ in labels}),1)
        self.assertTrue(all(any(b.row[1]+offset<=box.y() and
                            box.y()+box.height()<=b.row[1]+offset+gap
                            for b in blocks for offset,gap in b.face.slots) for box,_ in labels))
        # Both the body ink and the coloured run must survive Qt shaping.
        link=frame(labels[-1][1])
        self.assertGreater(np.count_nonzero((link[:,:,1].astype(int)-link[:,:,2]>65)
                                            & (link[:,:,3]>160)),15)

    def test_menu_rows_use_one_size_even_with_descenders(self):
        blocks,faces,lines=self.scan(scene(),False)
        values={b.row[4]:b.face for b in blocks}
        self.assertEqual(len({values[t].size for t in ("Continue","New journey","Settings","Exit")}),1)
        self.assertLess(max(values["Map"].color),75)
        self.assertGreater(min(values["Continue"].color),180)
        self.assertEqual(len(_layout(1280,720,lines,faces)),len(lines))

    def test_cut_at_occluding_edge_and_single_teal_ellipsis(self):
        data=frame(article())
        row=self.ocr.read(data)[0]
        x,y,w,h=row[:4]
        block=prepare(data,[row],edges=((x+w+1,y-1,1000,y+h+1),))[0]
        self.assertTrue(block.face.incomplete)
        face=replace(block.face,accent=(250,80,30),links=(("标题",(0,0,0)),))
        self.assertEqual(visible_text("标题……",face),"标题…")
        self.assertEqual(visible_text("标题。",face),"标题…")
        for paper in [(245,245,245),(24,30,42)]:
            f=replace(face,paper=paper)
            red,green,blue=ink_for(f)
            self.assertLess(red,min(green,blue))
            ink=frame(sprite("标题。",21,300,f))
            alpha=ink[:,:,3]
            self.assertTrue(105<=int(alpha.max())<=112)
            pixels=ink[alpha==alpha.max(),:3].astype(float)
            self.assertGreater(np.median(pixels[:,1]-pixels[:,2]),30)

    def test_split_timestamp_chat_and_unrelated_columns(self):
        def row(x,y,s):
            return x,y,125,22,s,.99
        rows=[row(20,20,"PineFox"),row(159,21,"2 minutes ago"),row(605,30,"Game options"),
              row(20,58,"Great!"),row(20,103,"@RiverLake"),row(625,110,"Save Game"),
              row(20,145,"Where did you find it?"),row(20,186,"Like Reply Share")]
        roles=detect(rows,{})
        self.assertEqual([roles[rows[j]].role for j in (0,3,4,6)],["author","post","author","next"])
        self.assertNotIn(rows[2],roles)
        self.assertNotIn(rows[5],roles)
        inline=[row(40,150,"Alice: I found the gold."),row(40,205,"Bo: Well done!")]
        groups=detect(inline,{})
        self.assertEqual(groups[inline[0]].name,"Alice")
        self.assertEqual(groups[inline[0]].body,"I found the gold.")
        self.assertEqual(groups[inline[1]].role,"next")
        self.assertEqual(detect([row(4,4,"Settings"),row(4,44,"Save Game"),row(4,84,"Exit")],{}),{})

    def test_unrelated_overlay_does_not_animate(self):
        w=Overlay()
        self.addCleanup(w.close)
        rect=(0,0,720,480)
        old=[(34,23,125,22,"设置"),(78,300,287,23,"开门。")]
        w.set_lines(rect,old)
        self.assertEqual(w._in,{0,1})
        w._start-=1
        w._advance()
        before=w._labels[0][1].cacheKey()
        self.assertFalse(w.set_lines(rect,old))
        self.assertFalse(w._transition.isActive())
        w.set_lines(rect,[old[0],(*old[1][:4],"请开门。")])
        self.assertTrue(w._transition.isActive())
        self.assertEqual(w._labels[0][1].cacheKey(),before)
        self.assertEqual(w._in,{1})
        self.assertEqual(len(w._out),1)
        w._start-=1
        w._advance()
        self.assertFalse(w._transition.isActive())
        w.clear()
        self.assertFalse(w.isVisible())
