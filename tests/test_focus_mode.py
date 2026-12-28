"""Deterministic coverage of hover, reflow and duplicate suppression."""
from unittest import TestCase
from unittest.mock import patch
from dataclasses import replace

import numpy as np
from PySide6.QtWidgets import QApplication

from app.duplicates import detections
from app.engine import Observation
from app.focus import Hover,Lens
from app.overlay import Overlay
from app.reading import Face,Reading
from app.stability import Stabilizer
from tests import test_session


class HoverTests(TestCase):
    def test_wait_then_crop_with_negative_origin_and_jitter(self):
        displays=[(0,0,1920,1080),(-1280,-90,1280,900)]
        h=Hover()
        self.assertEqual(h.at((-1279,-89),displays,1),(None,None))
        self.assertEqual(h.at((-1278,-88),displays,1.10),(None,None))
        rect,lens=h.at((-1278,-88),displays,1.15)
        self.assertEqual(rect[:2],(-1280,-90))
        self.assertEqual((lens.x,lens.y),(2,2))
        self.assertLess(rect[2]*rect[3],1280*900//3)
        self.assertEqual(h.at((-1268,-83),displays,1.19),(rect,lens))
        self.assertEqual(h.at((150,350),displays,1.21),(None,None))
        self.assertEqual(h.at(None,displays,1.26),(None,None))
        self.assertEqual(h.at((-20,1030),displays,2),(None,None))

    def test_never_expand_to_all_monitors(self):
        h=Hover()
        screens=[(0,0,1920,1080),(1920,0,1920,1080)]
        h.at((1918,1070),screens,0)
        bounds,_=h.at((1918,1070),screens,.2)
        self.assertEqual(bounds,(1024,800,896,280))
        self.assertEqual(h.at((1921,1070),screens,.21),(None,None))

    def test_eight_nearest_only_and_real_ocr_stage_bounds(self):
        rows=[(10,8,170,22,"Settings",.98),(190,110,200,21,"Open map",.99),
              (612,115,160,23,"Save game",.97)]
        class Stub:
            def read(self,frame,**kwargs):
                return rows
        near=Lens(230,121,150,50)
        obs=Observation(Stub(),False,lens=near)
        result,_,_=obs.scan(np.full((250,820,4),245,np.uint8),1.,1.001,())
        self.assertEqual([r.row[4] for r in result],["Open map"])
        self.assertLessEqual(len(near.nearby(rows*12)),8)

    def test_moving_mouse_retires_the_capture_and_stale_worker(self):
        case=test_session.SessionTests()
        case.setUpClass()
        case.setUp()
        self.addCleanup(case.doCleanups)
        c=case.c
        x,y=case.area[:2]
        c.panel.scope.button(2).click()
        with patch("app.main.pointer",return_value=(x+440,y+140)) as point, \
             patch("app.main.perf_counter",return_value=2.) as now:
            c.toggle()
            self.assertIsNone(c.live.rect)
            now.return_value=2.21
            c.follow()
            self.assertIsNotNone(c.live.lens)
            self.assertLess(c.live.rect[2],case.area[2])
            scene,lines=case.sample()
            scene=replace(scene,rect=c.live.rect)
            c.paint(scene,lines,True)
            self.assertTrue(c.overlay.isVisible())
            point.return_value=(x+270,y+460)
            c.follow()
            self.assertIsNone(c.live.rect)
            self.assertFalse(c.overlay.isVisible())
            c.paint(scene,lines,True)
            self.assertFalse(c.overlay.isVisible())
            c.toggle()


class DuplicateTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])

    def test_nested_detections_merge_but_two_buttons_survive(self):
        left=(30,75,144,23,"Open map",.97)
        right=(300,75,144,23,"Open map",.99)
        copy=(31,76,143,23,"Open map",.95)
        piece=(105,75,68,23,"map",.97)
        self.assertEqual(detections([left,right,copy,piece]),[left,right])
        layer=Overlay()
        self.addCleanup(layer.close)
        layer.set_lines((0,0,620,460),[(*v[:4],"打开地图") for v in (left,right,copy)])
        self.assertEqual(len(layer.visible_translations()),2)
        self.assertEqual(len(layer._labels),2)

    def test_moving_one_caption_cannot_fade_at_two_anchors(self):
        layer=Overlay()
        self.addCleanup(layer.close)
        rect=(0,0,1000,680)
        first=(100,48,320,32,"请打开地图。")
        second=(380,280,320,32,"请打开地图。")
        layer.set_lines(rect,[first],(Face(21),))
        layer.set_lines(rect,[second],(Face(21),))
        self.assertFalse(layer._out)
        self.assertEqual(len(layer._labels),1)
        self.assertEqual(layer.visible_translations(),{second})
        self.assertFalse(layer._in)

    def test_same_ink_read_twice_with_a_spelling_error(self):
        row=(85,77,162,24,"Settings",.98)
        alternative=(88,79,159,24,"Sett1ngs",.77)
        other=(86,110,160,24,"Settings",.99)
        self.assertEqual(detections([row,alternative,other]),[row,other])
        self.assertEqual(detections([alternative,row]),[row])

    def test_late_neighbour_moves_the_same_source_without_an_echo(self):
        layer=Overlay()
        self.addCleanup(layer.close)
        area=(0,0,800,480)
        first=(260,72,174,26,"打开地图")
        layer.set_lines(area,[first],(Face(19),))
        before=next(iter(layer._placed.values()))[0][0]
        neighbour=(*before.getRect(),"")
        layer.set_lines(area,[first,neighbour],(Face(19),Face(19)))
        after=next(iter(layer._placed.values()))[0][0]
        self.assertNotEqual(before,after)
        self.assertFalse(layer._out)
        self.assertFalse(layer._in)

    def test_split_paragraph_retires_old_group_when_replacement_is_ready(self):
        tr=Stabilizer()
        doc=Reading((10,100,480,58,"Click on the key to open the door.",.99),
                    Face(18,slots=((20,18),(62,17)),column=480))
        rows=[Reading((10,100,410,22,"Click on the key",.99),Face(18)),
              Reading((10,133,400,22,"to open the door.",.99),Face(18))]
        tr.update([doc],0.)
        self.assertEqual(tr.update(None,.1),[doc])
        tr.update(rows,.2)
        visible=tr.update(None,.49)
        self.assertEqual(visible,rows)
        self.assertNotIn(doc,tr.last)
