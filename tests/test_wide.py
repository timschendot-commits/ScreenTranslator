"""Large physical desktops with fine ink. Inputs are generated in memory."""
from collections import Counter
from unittest import TestCase
from unittest.mock import patch

import cv2
import numpy as np
from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import QApplication

from app.capture import Layers
from app.engine import Observation
from app.ocr import OCR,_compact,_Window
from app.reading import _sample,prepare
from app.scroll import DisplayScroll
from app.tracking import Tracker,_stroke_map
from tests.pages import frame,forum,article
from tests.test_ocr import interface,_ROWS
from tools.bench_ocr import CASES,TEXT,menu,normalized,article as dense_article


class WideTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.q=QApplication.instance() or QApplication([])
        QFontDatabase.addApplicationFont("C:/Windows/Fonts/segoeui.ttf")
        cv2.setNumThreads(1)
        cls.reader=OCR(boundaries=True)

    def test_sparse_physical_coordinates_and_same_size_body(self):
        for w,h,n,px in (CASES[2],CASES[4],CASES[5]):
            data=menu(w,h,n,px)
            self.assertIsNotNone(_compact(data))
            rows=self.reader.read(data)
            self.assertCountEqual((normalized(r[4]) for r in rows),
                                  (normalized(s) for s in TEXT*n))
            zones=Layers(tuple((i*w//n,0,(i+1)*w//n,h) for i in range(n)))
            self.assertEqual(Counter(zones.owner(r) for r in rows),Counter({i:12 for i in range(n)}))
            for x,y,r,b,s,_ in rows:
                col,row=divmod([normalized(t) for t in TEXT].index(normalized(s)),4)
                start=round((w//n)*(.045+.295*col))
                base=round(h*(.15+col*.18))+round(row*px*2.15)
                self.assertLess(abs(x%(w//n)-start),px*1.2)
                self.assertTrue(y-px//4<base<y+b+px//2)
                self.assertLessEqual(x+r,w)
            readings=prepare(data,rows,reading=True,edges=zones)
            self.assertFalse(any(b.face.bold for b in readings))
            self.assertTrue(all(b.face.size>=16 for b in readings))

    def test_dense_texture_is_not_mistaken_for_sparse_ui(self):
        data=np.random.default_rng(701).integers(0,256,(1080,1920,3),dtype=np.uint8)
        self.assertIsNone(_compact(data))

    def test_tiny_high_resolution_columns_and_native_margin_guard(self):
        data,words=dense_article(3840,2160,2,18)
        window=_compact(data)
        self.assertIsInstance(window,_Window)
        self.assertLess(window.bottom,1000)
        rows=self.reader.read(data)
        self.assertCountEqual((normalized(row[4]) for row in rows),map(normalized,words))
        self.assertEqual(sum(row[0]<1920 for row in rows),12)
        self.assertTrue(all(window.left<=row[0] and row[0]+row[2]<=window.right for row in rows))
        paragraphs=prepare(data,rows,reading=True)
        self.assertEqual(len(paragraphs),8)
        expected=[normalized(" ".join(words[i:i+3])) for i in range(0,12,3)]
        for right in (False,True):
            column=[r for r in paragraphs if (r.row[0]>1920)==right]
            self.assertEqual([normalized(r.row[4]) for r in column],expected)
            self.assertEqual(len({(r.row[0],r.face.size) for r in column}),1)
        # A tiny, low-contrast mark in the margin is invisible to the
        # gradient threshold. It must still prevent the tight crop.
        data[-125:-112,35:37,:3]-=12
        self.assertIsNone(_compact(data))

    def test_monitor_independence_and_reuse_of_measured_ink(self):
        w,h=3840,2160
        zones=((0,0,w,h),(w,0,2*w,h))
        data=np.full((h,2*w,4),255,np.uint8)
        data[:,:w]=interface(w)
        paper=frame(article())
        expected=Counter(normalized(r[2]) for r in _ROWS)
        expected.update([normalized(r[4]) for r in self.reader.read(paper)]*2)
        small=cv2.resize(paper,None,fx=.8,fy=.8,interpolation=cv2.INTER_AREA)
        a,b=small.shape[:2]
        l=w+(w-b)//2
        for pos in (60,90+a):
            data[pos:pos+a,l:l+b]=small
        obs=Observation(self.reader,False,displays=zones)
        layers=Layers(zones)
        first,_,_=obs.scan(data,0.,0.,layers)
        self.assertTrue(first)
        self.assertEqual(Counter(normalized(r[4]) for r in obs.track.lines),expected)
        changed=interface(w,18)
        data[:200,:580]=changed[:200,:580]
        with patch("app.reading._sample",wraps=_sample) as measure:
            result,_,dirty=obs.scan(data,.25,.25,layers)
        self.assertTrue(result)
        self.assertLess(dirty[2],w)
        self.assertIsNone(obs.track.views[1][1].region)
        self.assertIn("LEVEL 18",[r[4] for r in obs.track.lines])
        self.assertGreater(measure.call_count,0)
        self.assertTrue(all(call.args[1][0]<w for call in measure.call_args_list))
        self.assertIsNone(obs.scan(data,.5,.5,layers)[0])

    def test_vertical_offset_and_opposite_scroll_on_two_displays(self):
        sheet=np.tile(frame(forum(True)),(3,1,1))
        data=np.zeros((975,2000,4),np.uint8)
        zones=((1000,135,2000,975),(0,0,1000,840))
        motion=DisplayScroll(zones)
        data[:840,:1000]=sheet[50:890]
        data[135:,1000:]=sheet[200:1040]
        self.assertFalse(motion.sample(data,0))
        data[:840,:1000]=sheet[100:940]
        data[135:,1000:]=sheet[170:1010]
        shifts=motion.sample(data,.1)
        self.assertEqual([s.dy for s in shifts],[30,-50])
        self.assertGreaterEqual(shifts[0].box[0],1000)
        self.assertGreaterEqual(shifts[0].box[1],135)
        self.assertLessEqual(shifts[1].box[2],1000)

    def test_ocr_yields_before_second_line_after_window_switch(self):
        observation=Observation(self.reader,True,current=lambda:True)
        def predict(tile):
            observation.cancelled=True
            return "Old document",.99
        data=np.zeros((1080,1920,3),np.uint8)
        with patch.object(self.reader,"_detect",return_value=[(32,40+n*24,250,22) for n in range(18)]), \
             patch.object(self.reader,"_recognize",side_effect=predict) as rec:
            result=observation.scan(data,0,0,())
        self.assertEqual(rec.call_count,1)
        self.assertIsNone(result[0])
        self.assertEqual(observation.track.lines,[])

    def test_change_between_reference_samples_never_vanishes(self):
        # scale=8, INTER_LINEAR samples columns 3/4, 11/12 ... only. The
        # two extra strokes fall strictly between those sample positions.
        img=np.zeros((240,5440,4),np.uint8)
        cv2.putText(img,"Hold for 1 second",(40,118),0,.60,(215,215,215,255),1)
        row=(36,95,210,32,"Hold for 1 second",.99)
        tracker=Tracker(raw=True)
        tracker.changed(img,0)
        tracker.lines=[row]
        tracker.strokes={row:(0,_stroke_map(img,row))}
        tracker.fine_rows=(row,)
        self.assertIsNone(tracker.changed(img,.06))
        img[101:119,133:135]=255
        box=tracker.changed(img,.12)
        self.assertIsNotNone(box)
        self.assertLessEqual(box[0],36)
        self.assertGreaterEqual(box[2],246)
        self.assertLess(box[2]-box[0],1000)
        self.assertIsNone(tracker.changed(img,.15))
