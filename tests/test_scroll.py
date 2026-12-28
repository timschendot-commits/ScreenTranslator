from dataclasses import replace
import unittest

from PySide6.QtWidgets import QApplication
import cv2
import numpy as np

from app.capture import clip_rect,desktop_bounds,mask_overlaps,relative
from app.overlay import Overlay,_continue_threads
from app.reading import Face
from app.scroll import Motion,ScrollLens
from app.social import tone
from tests.pages import forum,frame


class ScrollTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])
        cv2.setNumThreads(1)
        cls.page=np.tile(frame(forum(True)),(5,1,1))

    def test_shift_and_reverse_with_fixed_header(self):
        lens=ScrollLens()
        offset=930
        for i,dy in enumerate((0,-1,-7,-42,-87,-191,52,128,3,111,34,0)):
            offset-=dy
            pic=self.page[offset:offset+840].copy()
            pic[:96]=35
            cv2.putText(pic,"Do not scroll",(82,47),cv2.FONT_HERSHEY_SIMPLEX,.83,(210,220,250,255),1)
            motion=lens.sample(pic,i/30)
            if dy:
                self.assertIsNotNone(motion,dy)
                self.assertEqual(motion.dy,dy)
                self.assertGreater(motion.box[1],56)
            else:
                self.assertIsNone(motion)

    def test_static_noise_and_local_counter_do_not_scroll(self):
        lens=ScrollLens()
        src=self.page[:840].copy()
        self.assertIsNone(lens.sample(src,0))
        self.assertIsNone(lens.sample(src,.01))
        src[241:259,310:460]=190
        self.assertIsNone(lens.sample(src,.03))
        rng=np.random.default_rng(942)
        for i in range(7):
            noisy=rng.integers(0,255,src.shape,dtype=np.uint8)
            self.assertIsNone(lens.sample(noisy,.05+i*.01))

    def test_cached_pixels_scroll_back_without_reshaping(self):
        w=Overlay()
        self.addCleanup(w.close)
        rect=(0,0,900,700)
        lines=[(40,16,105,22,"菜单"),(140,165,410,24,"过河的方法"),
               (130,455,480,24,"沿着右侧的小路走。"),(740,201,120,23,"侧栏")]
        w.set_lines(rect,lines,reading=True)
        keys={k[4]:v[0][1].cacheKey() for k,v in w._memory.items()}
        w.pan(rect,Motion(-165,(90,80,700,700)))
        self.assertEqual(len(w._labels),3)
        positions={k[4]:k[1] for k in w._memory}
        self.assertEqual(positions,{"菜单":16,"过河的方法":0,"沿着右侧的小路走。":290,"侧栏":201})
        w.set_lines(rect,[lines[0],(130,290,480,24,lines[2][4]),lines[3]],reading=True)
        self.assertTrue(any(k[4]=="过河的方法" for k in w._memory))
        w.pan(rect,Motion(165,(90,80,700,700)))
        self.assertEqual(len(w._labels),4)
        self.assertEqual(keys,{k[4]:v[0][1].cacheKey() for k,v in w._memory.items()})
        self.assertFalse(w._transition.isActive())
        w.clear()
        self.assertFalse(w._memory)

    def test_retention_is_bounded_after_long_scroll(self):
        w=Overlay()
        self.addCleanup(w.close)
        rect=(0,0,940,740)
        for i in range(35):
            lines=[(30+col*181,126+row*52,130,20,f"段落{i}-{row}-{col}")
                   for row in range(10) for col in range(5)]
            w.set_lines(rect,lines,reading=True)
            outside=[k for k in w._memory if k not in w._placed]
            self.assertLessEqual(len(outside),96)
            self.assertLessEqual(sum(s.sizeInBytes() for k in outside for _,s in w._memory[k]),10*1024*1024)
            w.pan(rect,Motion(-505,(0,0,940,740)))
            self.assertTrue(all(-2*740-k[3]<=k[1]<=740*3 for k in w._memory))

    def test_root_colour_follows_its_post(self):
        paper=(255,255,255)
        a=Face(16,tone("post",paper),role="post",paper=paper)
        b=replace(a,role="next",color=tone("next",paper))
        old={(56,80,200,23,"原来的第二帖",b):[]}
        now=[(54,81,198,22,"原来的第二帖"),(55,380,170,25,"第三帖")]
        self.assertEqual(_continue_threads(old,now,(a,b)),(b,a))


class BoundsTests(unittest.TestCase):
    def test_negative_monitor_and_window_clipping(self):
        screens=[(0,0,2560,1600),(-1920,-140,1920,1080)]
        all_area=desktop_bounds(screens)
        self.assertEqual(all_area,(-1920,-140,4480,1740))
        self.assertEqual(clip_rect((-2222,-300,800,720),all_area),(-1920,-140,498,560))
        self.assertEqual(relative((-650,30,540,210),screens[1]),(1270,170,1810,380))
        self.assertEqual(clip_rect((-450,202,750,216),screens[0]),(0,202,300,216))

    def test_occluded_pixels_are_masked_before_ocr(self):
        original=np.full((250,320,4),193,np.uint8)
        self.assertIs(mask_overlaps(original,()),original)
        redacted=mask_overlaps(original,((95,20,270,220),))
        self.assertFalse(np.any(redacted[20:220,95:270,:3]))
        self.assertTrue(np.all(redacted[:20]==193))
        self.assertTrue(np.all(original==193))
