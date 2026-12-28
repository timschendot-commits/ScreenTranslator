"""Step the real clocks and render the Qt effects without a desktop capture."""
from dataclasses import replace
from unittest import TestCase
from unittest.mock import patch

import numpy as np
from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QApplication

from app.effects import (BREAK_SECONDS, FADE_SECONDS, MAX_SHARDS, SCAN_SECONDS,
                         Sweep, TypeRun, draw_shards, draw_typing, fragment,
                         paint_strip, strip_rects)
from app.overlay import Overlay
from app.reading import Face
from app.typography import blank, sprite
from tests.pages import frame


class MotionTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])

    def setUp(self):
        self.rect=(-12800,-4400,960,540)
        self.box=(88,158,370,31)
        self.face=Face(24)
        self.now=24.
        clock=patch("app.overlay.perf_counter",side_effect=lambda:self.now)
        clock.start()
        self.addCleanup(clock.stop)

    def window(self):
        w=Overlay()
        self.addCleanup(w.clear)
        return w

    def test_side_note_arrow_is_visible_before_the_text_finishes(self):
        w=self.window()
        w.arm_intro()
        face=Face(24,(18,27,36),column=440,slots=((23,1),(48,0)),
                  paper=(245,246,248),source_boxes=((0,0,440,23),(0,25,440,23)))
        w.set_lines((0,0,950,62),[(26,6,440,48,"过了桥后，沿小路走到车站。")],(face,))
        self.assertIn(0,w._typing)
        rect,img=w._labels[0]
        self.assertEqual(img.callout,"right")
        run=w._typing[0]
        page=blank(img.width(),img.height())
        with QPainter(page) as p:
            draw_typing(p,page.rect(),img,run,run.start)
        self.assertGreater(np.count_nonzero(frame(page.copy(img.guide))[:,:,3]),12)
        self.assertLess(np.count_nonzero(frame(page)[:,:,3]),np.count_nonzero(frame(img)[:,:,3]))
        self.now=run.end+.01
        w._advance()
        self.assertFalse(w._typing or w._transition.isActive())

    def test_sweep_hits_four_sides_in_order_and_stops(self):
        bounds=(0,0,1280,720)
        rects=strip_rects(bounds)
        area=sum(r.width()*r.height() for r in rects)
        self.assertLess(area,1280*720*.045)
        for hot,phase in enumerate((.17,.41,.66,.88)):
            weight=[]
            for side,r in enumerate(rects):
                im=blank(r.width(),r.height())
                with QPainter(im) as p:
                    paint_strip(p,side,1280,720,rects[0].height(),phase)
                a=frame(im)
                weight.append(np.count_nonzero((a[:,:,3]>218)&(a[:,:,1]>190)))
            self.assertEqual(int(np.argmax(weight)),hot)
        s=Sweep()
        self.addCleanup(s.stop)
        with patch("app.effects.perf_counter",return_value=2.) as now:
            s.start(self.rect)
            self.assertTrue(s.timer.isActive())
            self.assertEqual(len(s.parts),4)
            for part in s.parts:
                self.assertTrue(part.isVisible())
                self.assertTrue(part.windowFlags() & Qt.WindowType.WindowTransparentForInput)
                self.assertTrue(part.windowFlags() & Qt.WindowType.WindowDoesNotAcceptFocus)
            now.return_value+=SCAN_SECONDS+.001
            s.tick()
            self.assertFalse(s.timer.isActive())
            self.assertFalse(any(p.isVisible() for p in s.parts))
            s.start(None)
            self.assertFalse(s.timer.isActive())

    def test_first_batch_then_regular_and_dialogue(self):
        w=self.window()
        w.arm_intro()
        w.fade_out()
        source=(*self.box,"大桥断了。")
        menu=(50,54,175,30,"设置")
        w.set_lines(self.rect,[source],(self.face,))
        old=next(iter(w._typing.values()))
        self.assertTrue(old.cursor)
        self.assertLessEqual(old.duration,.43)
        self.now+=.05
        w.set_lines(self.rect,[menu,source],(self.face,)*2)
        self.assertIn(old,w._typing.values())
        self.assertEqual(len(w._typing),2)
        w.finish_intro()
        self.now+=.01
        notice=(50,325,155,24,"已保存")
        w.set_lines(self.rect,[menu,source,notice],(self.face,)*3)
        self.assertEqual(len(w._typing),2)
        self.assertEqual(w._in,{2})
        self.now+=.65
        w._advance()
        self.assertFalse(w._transition.isActive())
        old_box=next(v[0][0] for k,v in w._placed.items() if k[4]==source[-1])
        body=(88,158,649,31,"大桥断了。能帮我另找一条路吗？")
        w.set_lines(self.rect,[menu,body,notice],(self.face,replace(self.face,typing=True),self.face))
        self.assertEqual(set(w._typing),{1})
        new_box=next(v[0][0] for k,v in w._placed.items() if k[4]==body[-1])
        self.assertEqual(old_box.topLeft(),new_box.topLeft())
        self.assertEqual(w._typing[1].skip,old_box.width())
        self.assertLessEqual(w._typing[1].duration,.30)
        self.now+=.5
        w._advance()
        self.assertFalse(w._transition.isActive())
        w.fade_out()
        self.now+=.05
        w._advance()
        self.assertTrue(w.isVisible())
        self.now+=FADE_SECONDS
        w._advance()
        self.assertFalse(w.isVisible())
        self.assertFalse(w._transition.isActive())

    def test_glyph_positions_wrap_and_blink(self):
        for kind in ("pixel","sans"):
            img=sprite("Amy：今晚的末班车几点出发？",24,180,replace(self.face,typeface=kind))
            self.assertGreater(len(img.glyph_rows),1)
            self.assertGreater(len(set(np.diff((0,)+img.glyph_rows[0][-1]))),1)
            def draw(t,cursor=True):
                im=blank(img.width(),img.height())
                with QPainter(im) as p:
                    draw_typing(p,im.rect(),img,TypeRun(0,.39,24,cursor=cursor),t)
                return im
            self.assertFalse(frame(draw(-.01)).any())
            self.assertFalse(frame(draw(0,False)).any())
            self.assertTrue(frame(draw(0)).any())
            self.assertNotEqual(draw(.088),draw(.123))
            self.assertEqual(draw(.60),img)
            counts=[np.count_nonzero(frame(draw(t,False))[:,:,3]) for t in np.linspace(.001,.39,25)]
            self.assertEqual(counts,sorted(counts))
            self.assertGreater(len(set(counts)),8)

    def test_shards_reassemble_real_ink_then_fall(self):
        img=sprite("月光下的旅人",24,420,self.face)
        box=QRect(92,45,img.width(),img.height())
        parts=fragment([(box,img)])
        self.assertGreater(len(parts),8)
        self.assertLessEqual(len(parts),MAX_SHARDS)
        self.assertTrue(all(p.img is img for p in parts))
        def draw(t):
            im=blank(490,430)
            with QPainter(im) as p:
                draw_shards(p,parts,t)
            return frame(im)
        first=draw(0)
        self.assertTrue(np.array_equal(first[45:45+img.height(),92:92+img.width()],frame(img)))
        ys,xs=np.nonzero(draw(.39)[:,:,3])
        self.assertGreater(ys.mean(),box.center().y()+45)
        self.assertGreater(np.ptp(xs),img.width())
        self.assertFalse(draw(BREAK_SECONDS).any())
        self.assertLessEqual(len(fragment([(box,img)]*150)),MAX_SHARDS)

    def test_pause_while_typing_restart_then_stop(self):
        w=self.window()
        ended=[]
        w.vanished.connect(lambda:ended.append(True))
        self.assertFalse(w.shatter())
        w.arm_intro()
        w.set_lines(self.rect,[(*self.box,"要不要去一趟港口？")],(self.face,))
        self.now+=.055
        w._advance()
        self.assertTrue(w.shatter())
        parts=w._shards
        self.assertTrue(w.shatter())
        self.assertIs(w._shards,parts)
        self.assertLess(max(c.src.x()+c.src.width() for c in parts),w._labels[0][1].width())
        w.clear()
        w.arm_intro()
        w.set_lines(self.rect,[(*self.box,"从东门绕过去吧。")],(self.face,))
        self.now+=.85
        w._advance()
        self.assertFalse(ended)
        self.assertTrue(w.isVisible())
        self.assertFalse(w._shards)
        self.assertTrue(w.shatter())
        self.now+=BREAK_SECONDS+.01
        w._advance()
        self.assertEqual(ended,[True])
        self.assertFalse(w._transition.isActive())
        self.assertFalse(w.isVisible())
        self.assertFalse(w._memory)
