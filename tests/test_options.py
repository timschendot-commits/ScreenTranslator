from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

from app.engine import Live
from app.overlay import Overlay, pixel_family
from app.panel import Panel
from app.reading import Face
from app.typography import sprite


class OptionsTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])

    def test_controls_persist_but_font_switch_does_not_restart_capture(self):
        displays=[(0,0,2560,1600),(-1920,0,1920,1080)]
        with TemporaryDirectory() as temp:
            name=str(Path(temp)/"preferences.ini")
            ini=QSettings(name,QSettings.Format.IniFormat)
            p=Panel(displays,ini)
            self.addCleanup(p.close)
            p.state("idle")
            self.assertEqual(p.typeface,"pixel")
            self.assertFalse(p.reading or p.whole_screen or p.screen_select.isEnabled())
            self.assertEqual(p.screen_rect,(-1920,0,4480,1600))
            self.assertLessEqual(p.height(),680)
            options=[]
            fonts=[]
            p.options.connect(lambda:options.append((p.whole_screen,p.reading)))
            p.typeface_changed.connect(fonts.append)
            p.scope.button(1).click()
            self.assertTrue(p.screen_select.isEnabled())
            p.screen_select.setCurrentIndex(2)
            self.assertEqual(p.screen_rect,displays[1])
            p.mode.button(1).click()
            p.type_choice.button(1).click()
            self.assertEqual(options,[(True,False),(True,True)])
            self.assertEqual(fonts,["sans"])
            ini.sync()
            restored=Panel(displays,QSettings(name,QSettings.Format.IniFormat))
            self.addCleanup(restored.close)
            self.assertTrue(restored.reading and restored.whole_screen)
            self.assertEqual(restored.typeface,"sans")
            self.assertEqual(restored.screen_rect,displays[1])
            self.assertEqual(set(ini.allKeys()),{"desktop","reading","sans","monitor"})

    def test_display_follows_bounds_and_never_broadens_to_all_on_disconnect(self):
        screens=[(0,0,2560,1600),(-1920,0,1920,1080),(2560,0,1920,1080)]
        with TemporaryDirectory() as temp:
            settings=QSettings(str(Path(temp)/"reader.ini"),QSettings.Format.IniFormat)
            p=Panel(screens,settings)
            self.addCleanup(p.close)
            p.scope.button(1).click()
            p.screen_select.setCurrentIndex(2)
            other=Panel([screens[0],screens[2],screens[1]],settings)
            self.addCleanup(other.close)
            self.assertEqual(other.screen_select.currentIndex(),3)
            self.assertEqual(other.screen_rect,screens[1])
            missing=Panel([screens[0],screens[2]],settings)
            self.addCleanup(missing.close)
            self.assertFalse(missing.whole_screen or missing.screen_select.isEnabled())
            missing.scope.button(1).click()
            self.assertFalse(settings.contains("monitor"))
            self.assertTrue(missing.whole_screen)

    def test_compact_panel_keeps_metrics_button_and_hotkeys_in_work_area(self):
        p=Panel([(0,0,1920,1080),(-1920,0,1920,1080)])
        self.addCleanup(p.close)
        p.state("idle")
        p.show()
        full=p.height()
        p.fit_height(492)
        self.app.processEvents()
        self.assertLessEqual(p.height(),492)
        for a,b in zip((p.graph,p.resources,p.button),(p.resources,p.scope.button(0),p.keys)):
            self.assertTrue(a.isVisible() and b.isVisible())
            self.assertLess(a.geometry().bottom(),b.geometry().top())
        self.assertLess(p.keys.geometry().bottom(),p.height())
        p.fit_height(800)
        self.app.processEvents()
        self.assertEqual(p.height(),full)

    def test_toggle_repaints_without_translation_or_recognition(self):
        overlay=Overlay()
        self.addCleanup(overlay.close)
        p=Panel([(0,0,1280,720)])
        self.addCleanup(p.close)
        p.typeface_changed.connect(overlay.set_typeface)
        self.assertTrue(pixel_family())
        rect=(30,30,1080,420)
        text="请先打开地图。"
        line=(90,40,350,30,text)
        face=Face(21,(240,238,231))
        overlay.set_lines(rect,[line],(face,),reading=True)
        old=overlay._labels[0][1]
        self.assertEqual(old,sprite(text,21,392,face))
        with patch("app.ocr.OCR.read",side_effect=AssertionError), \
             patch("app.translation.Translator.translate",side_effect=AssertionError), \
             patch("app.engine.Live.select",side_effect=AssertionError):
            p.type_choice.button(1).click()
            self.assertEqual(overlay.typeface,"sans")
            self.assertNotEqual(old,overlay._labels[0][1])
            self.assertEqual(overlay._last[1],(line,))
            p.type_choice.button(0).click()
            self.assertEqual(old,overlay._labels[0][1])
            self.assertEqual(overlay._last[1],(line,))
        overlay.clear()
        p.type_choice.button(1).click()
        self.assertFalse(overlay.isVisible())
