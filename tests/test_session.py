"""Windows controller state transitions with isolated, synthetic frame sources."""
from time import perf_counter
from dataclasses import replace
from unittest import TestCase
from unittest.mock import Mock,patch

from PySide6.QtWidgets import QApplication

from app.engine import Scene
from app.main import Controller
from app.reading import Face


class SessionTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])

    def setUp(self):
        self.area=(-16900,-8800,960,540)
        self.focus=(11,self.area)
        self.keys=Mock(enabled=["F8","D"])
        patches=(patch("app.main.monitors",return_value=[self.area]),
                 patch("app.main.user",Mock()),patch("app.main.Hotkeys",return_value=self.keys),
                 patch("app.main.foreground",side_effect=lambda screens:self.focus),
                 patch("app.main.occluders",return_value=()),
                 patch("app.main.active_handle",side_effect=lambda:self.focus[0]),
                 patch("app.main.Live.launch"))
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.c=Controller(self.app)
        # Offscreen Qt has no Win32 display-affinity flag. The native
        # integration test checks that call on an actual HWND.
        self.c.overlay.capture_excluded=True
        self.c.ready()
        self.c.app=Mock()
        self.addCleanup(self.c.panel.hide)
        self.addCleanup(self.c.close)

    def sample(self):
        c=self.c
        c.live.serial+=1
        row=(60,90,260,23,"Open the map.",.99)
        return (Scene(c.epoch,c.live.serial,self.area,(row,),perf_counter(),0,0,faces=(Face(20),)),
                [(*row[:4],"打开地图。")])

    def test_wait_for_target_focus_switch_and_no_ghost_results(self):
        c=self.c
        self.focus=(None,None)
        c.toggle()
        self.assertFalse(c.sweep.timer.isActive())
        self.assertIsNone(c.live.rect)
        self.focus=(1,self.area)
        c.follow()
        self.assertTrue(c.sweep.timer.isActive())
        scene,lines=self.sample()
        c.paint(scene,lines,True)
        self.assertTrue(c.overlay._typing)
        self.focus=(2,self.area)
        c.follow()
        self.assertFalse(c.sweep.timer.isActive())
        self.assertFalse(c.overlay.isVisible())
        c.paint(scene,lines,True)
        self.assertFalse(c.overlay.isVisible())
        c.paint(*self.sample(),True)
        self.assertFalse(c.overlay._typing)
        self.assertTrue(c.overlay._in)

    def test_shutdown_during_pause_quits_after_shards_only(self):
        c=self.c
        c.toggle()
        s,lines=self.sample()
        c.paint(s,lines,True)
        c.toggle()
        self.assertIsNone(c.live.rect)
        self.assertFalse(c.focus_timer.isActive() or c.sweep.timer.isActive())
        self.assertTrue(c.overlay._shards)
        c.paint(s,lines,True)
        c.panel.quit.emit()
        c.app.quit.assert_not_called()
        c.toggle()
        self.assertFalse(c.panel.running)
        c.overlay._start-=1
        c.overlay._advance()
        c.app.quit.assert_called_once()
        self.assertFalse(c.overlay.isVisible())

    def test_rapid_resume_cancels_old_animation(self):
        c=self.c
        c.toggle()
        source=self.sample()
        c.paint(*source,True)
        c.toggle()
        c.toggle()
        self.assertTrue(c.panel.running)
        self.assertFalse(c.overlay._shards)
        self.assertFalse(c.overlay._transition.isActive())
        c.paint(*source,True)
        self.assertFalse(c.overlay.isVisible())
        c.paint(*self.sample(),True)
        self.assertTrue(c.overlay._typing and c.overlay.isVisible())
        self.assertTrue(c.sweep.timer.isActive())

    def test_exit_no_ink_does_not_wait(self):
        self.c.panel.quit.emit()
        self.c.app.quit.assert_called_once()
        self.assertTrue(self.c.exiting)
        self.assertFalse(self.c.overlay._transition.isActive())

    def test_failed_exclusion_stops_both_capture_and_effects(self):
        if self.app.platformName()!="offscreen":
            self.skipTest("offscreen simulates missing display affinity")
        c=self.c
        c.toggle()
        c.overlay.capture_excluded=False
        c.paint(*self.sample(),True)
        self.assertFalse(c.panel.running)
        self.assertIsNone(c.live.rect)
        self.assertFalse(c.overlay.isVisible() or c.sweep.timer.isActive())

    def test_no_ordinary_partial_result_can_erase_a_complete_scene(self):
        c=self.c
        c.toggle()
        c.paint(*self.sample(),True)
        old=c.overlay._last
        second,rows=self.sample()
        c.paint(second,[(60,190,170,22,"请稍等")],False)
        self.assertEqual(c.overlay._last,old)
        c.paint(second,[],True)
        self.assertTrue(c.overlay._out)
        c.overlay._start-=1
        c.overlay._advance()
        self.assertFalse(c.overlay.isVisible())

    def test_first_new_dialogue_and_finished_page_have_separate_metrics(self):
        c=self.c
        c.toggle()
        c.paint(*self.sample(),True)
        graph=c.panel.graph
        self.assertEqual(len(graph.samples),1)
        scene,_=self.sample()
        doc=(85,56,440,52,"A paragraph is still being translated.",.99)
        caption=(310,415,390,26,"Mira: Where is the clock tower?",.99)
        scene=replace(scene,rows=(doc,caption),started=5.,
                      faces=(Face(19,slots=((53,40),),column=440),Face(24)))
        partial=[(*doc[:4],""),(*caption[:4],"Mira：钟楼在哪里？")]
        with patch("app.main.perf_counter",return_value=5.081):
            c.paint(scene,partial,False)
        self.assertTrue(graph.pending)
        self.assertIn(partial[1],c.overlay.visible_translations())
        with patch("app.main.perf_counter",return_value=5.352):
            c.paint(scene,[(*doc[:4],"一段正文仍在翻译中。"),partial[1]],True)
        self.assertIsNone(graph.pending)
        self.assertAlmostEqual(graph.samples[-1],352)
        self.assertAlmostEqual(graph.firsts[-1],81)
        self.assertEqual(len(graph.firsts),2)
        self.assertEqual(len(graph.samples),2)
        c.selection()
        self.assertFalse(graph.samples or graph.firsts or graph.pending)

    def test_unchanged_hud_and_author_marks_do_not_count_as_fresh_text(self):
        c=self.c
        c.toggle()
        c.paint(*self.sample(),True)
        c.paint(*self.sample(),True)
        graph=c.panel.graph
        self.assertEqual(len(graph.samples),1)
        s,lines=self.sample()
        c.paint(replace(s,faces=(Face(20,role="author"),)),lines,True)
        self.assertEqual(len(graph.samples),1)

    def test_separate_stability_timers_share_one_capture_in_dashboard(self):
        scene,_=self.sample()
        graph=self.c.panel.graph
        scene=replace(scene,started=3.,grab=2.,ocr=19.,inference=14.)
        self.assertTrue(graph.observe(scene,81,True,True))
        later=replace(scene,serial=scene.serial+1,inference=43.)
        self.assertFalse(graph.observe(later,226,False,True))
        self.assertEqual(graph.pending[1],81)
        self.assertTrue(graph.observe(later,330,True,False))
        self.assertEqual(list(graph.samples),[330])
        self.assertEqual(list(graph.firsts),[81])
        self.assertEqual(graph.stages,(2.,19.,57.))
        for i in range(63):
            fresh=replace(scene,started=4.+i,serial=scene.serial+2+i)
            graph.observe(fresh,70+i,False,True)
            graph.observe(fresh,90+i,True,True)
        self.assertEqual(list(graph.firsts),list(range(73,133)))
        self.assertEqual(list(graph.samples),list(range(93,153)))
        graph.reset()
        self.assertFalse(graph.samples or graph.firsts or graph.last_capture or graph.pending)
