"""Run with runtime/python.exe -m unittest tests.test_overlay."""
import ctypes
import sys
import unittest

from PySide6.QtCore import QRect, Qt
from PySide6.QtWidgets import QApplication

from app.overlay import Overlay, _layout, render_overlay
from tests.scene import scene


class OverlayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def assert_clear(self, width, height, lines):
        labels = _layout(width, height, lines)
        self.assertEqual(len(labels), sum(bool(row[4].strip()) for row in lines))
        occupied = [QRect(*r[:4]) for r in lines]
        for box, sprite in labels:
            self.assertTrue(QRect(0, 0, width, height).contains(box))
            self.assertEqual(box.size(), sprite.size())
            self.assertFalse(any(box.intersects(other) for other in occupied))
            occupied.append(box)
        return [box for box, _ in labels]

    def test_below_source_and_adaptive_size(self):
        rows = [(45, 50, 125, 16, "地图"), (380, 100, 205, 30, "地图"),
                (805, 330, 308, 96, "地图")]
        boxes = self.assert_clear(1920, 1080, rows)
        for b, (x, y, w, h, _) in zip(boxes, rows):
            self.assertEqual(b.top(), y + h)
            self.assertLessEqual(abs(b.center().x() - (x + w // 2)), 1)
        self.assertLess(boxes[0].height(), boxes[1].height())
        self.assertLess(boxes[-1].height(), 35)

    def test_long_dialogue_wrap_and_edges(self):
        rows = [(0, 0, 280, 22, "那艘船已经离港了，等到下个月潮水涨上来的时候才会回来。"),
                (305, 279, 95, 21, "继续游戏")]
        boxes = self.assert_clear(400, 300, rows)
        self.assertGreater(boxes[0].height(), 32)

    def test_dense_menu(self):
        rows = [(42, 70 + i * 28, w, 22, t) for i, (w, t) in enumerate(
            [(45, "地图"), (72, "日志"), (110, "物品栏"), (80, "装备")])]
        boxes = self.assert_clear(640, 360, rows)
        self.assertEqual(len({b.x() for b in boxes}), 1)
        self.assertGreater(boxes[0].x(), 150)

    def test_pending_translation_reserves_source(self):
        self.assert_clear(720, 420, [(40, 50, 120, 20, "设置"), (40, 76, 70, 21, "")])
        self.assertEqual([], _layout(160, 80, [(0, 0, 10, 20, "  "), (-200, 0, 90, 18, "无效")]))

    def test_transparent_render(self):
        rows = [(40, 55, 120, 20, "继续游戏")]
        image = render_overlay(320, 180, rows)
        self.assertEqual(image.pixelColor(0, 0).alpha(), 0)
        self.assertEqual(image.pixelColor(55, 65).alpha(), 0)
        crop = image.copy(30, 75, 160, 30)
        empty = render_overlay(80, 40, [])
        self.assertTrue(any(crop.constBits()))
        self.assertFalse(any(empty.constBits()))

    def test_scene(self):
        base = scene()
        self.assertEqual((base.width(), base.height()), (1280, 720))
        self.assertNotEqual(base, scene(dialogue="Welcome back."))
        self.assertEqual(scene(1920).height(), 1080)

    def test_window_styles_clear_and_repeat(self):
        window = Overlay()
        self.addCleanup(window.close)
        for flag in (Qt.WindowType.WindowTransparentForInput, Qt.WindowType.WindowDoesNotAcceptFocus,
                     Qt.WindowType.WindowStaysOnTopHint):
            self.assertTrue(window.windowFlags() & flag)
        self.assertTrue(window.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating))
        rect = (-16000, -8000, 800, 600)
        lines = [(140, 80, 160, 24, "地图")]
        window.set_lines(rect, lines)
        self.app.processEvents()
        self.assertTrue(window.isVisible())
        labels = window._labels
        window.set_lines(rect, lines)
        self.assertIs(labels, window._labels)
        if sys.platform == "win32" and self.app.platformName() == "windows":
            from ctypes import wintypes as wt
            hwnd = ctypes.c_void_p(int(window.winId()))
            user = ctypes.windll.user32
            pos = wt.RECT()
            self.assertTrue(user.GetWindowRect(hwnd, ctypes.byref(pos)))
            self.assertLessEqual(abs(pos.top - (rect[1] + 104)), 2)
            self.assertLessEqual(abs((pos.left + pos.right) // 2 - (rect[0] + 220)), 2)
            self.assertEqual(user.GetWindowLongW(hwnd, -20) & 0x08080028, 0x08080028)
            affinity = wt.DWORD()
            self.assertTrue(user.GetWindowDisplayAffinity(hwnd, ctypes.byref(affinity)))
            self.assertTrue(window.capture_excluded and affinity.value == 0x11)
        window.clear()
        self.assertFalse(window.isVisible())
        window.set_lines(rect, lines)
        window.set_lines(rect, [])
        self.assertFalse(window.isVisible())
