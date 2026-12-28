"""Run via runtime/python.exe -m unittest tests.test_ocr on Windows."""
import os
from pathlib import Path
import unittest

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from app.ocr import OCR


_FONTS = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
_ROWS = (
    (55, 34, "LEVEL 17", 28, "arialbd", "gold"),
    (55, 86, "Find the abandoned mine", 22, "segoeui", "white"),
    (55, 126, "Collect 3 crystals (1/3)", 20, "segoeui", "white"),
    (1580, 46, "Inventory", 25, "georgia", "white"),
    (1750, 46, "Map", 25, "georgia", "white"),
    (80, 360, "Resume Game", 30, "arial", "white"),
    (80, 425, "Settings", 30, "arial", "white"),
    (80, 490, "Save and Exit", 30, "arial", "white"),
    (665, 518, "Press E to interact", 28, "segoeuib", "white"),
    (300, 864, "Evelyn", 28, "georgiab", "orange"),
    (300, 910, "It's getting late. We should get back to town before dark.", 32, "georgia", "white"),
    (300, 962, "Do you remember how to open the gate?", 32, "georgia", "white"),
)


def interface(width, level=17):
    """Original test frame with an English menu, mixed counters and two subtitles."""
    scale = width / 1920
    rng = np.random.default_rng(43)
    palette = rng.integers(12, 148, (16, 24, 3), dtype=np.uint8)
    background = cv2.resize(palette, (width, round(width * 9 / 16)), interpolation=cv2.INTER_CUBIC)
    picture = Image.fromarray(background)
    draw = ImageDraw.Draw(picture)
    for x, y, text, size, family, color in (*_ROWS, (1750, 115, "735912", 22, "segoeui", "white")):
        font = ImageFont.truetype(str(_FONTS / (family + ".ttf")), round(size * scale))
        if text == "LEVEL 17":
            text = f"LEVEL {level}"
        draw.text((round(x * scale), round(y * scale)), text, font=font, fill=color,
                  stroke_width=1, stroke_fill=(0, 0, 0))
    return cv2.cvtColor(np.asarray(picture), cv2.COLOR_RGB2BGRA)


class TestOCR(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ocr = OCR()

    def test_interface(self):
        for width in (1280, 1920, 2560, 3840):
            with self.subTest(width=width):
                frame = interface(width)
                lines = self.ocr.read(frame)
                self.assertCountEqual([row[4] for row in lines], [row[2] for row in _ROWS])
                for x, y, w, h, text, confidence in lines:
                    px, py, _, size, *_ = next(row for row in _ROWS if row[2] == text)
                    scale = width / 1920
                    self.assertLess(abs(x - scale * px), size * scale)
                    self.assertLess(abs(y - scale * py), size * scale)
                    self.assertTrue(0 <= x < x + w <= width)
                    self.assertTrue(0 <= y < y + h <= frame.shape[0])
                    self.assertTrue(.67 <= confidence <= 1)

    def test_strided_crop(self):
        crop = interface(1920)[810:, 150:1450]
        self.assertFalse(crop.flags.c_contiguous)
        for frame in (crop, crop[:, :, :3]):
            result = self.ocr.read(frame)
            self.assertEqual([line[4] for line in result], [row[2] for row in _ROWS[-3:]])
            for x, y, w, h, *_ in result:
                self.assertLess(abs(x - 150), 25)
                self.assertLessEqual(y + h, crop.shape[0])

    def test_changing_digit(self):
        for level in (17, 18, 17):
            frame = interface(1920, level)
            self.assertIn(f"LEVEL {level}", [row[4] for row in self.ocr.read(frame)])

    def test_empty(self):
        self.assertEqual(self.ocr.read(np.zeros((0, 10, 3), np.uint8)), [])
        self.assertEqual(self.ocr.read(np.zeros((99, 256, 4), np.uint8)), [])
        with self.assertRaises(ValueError):
            self.ocr.read(np.zeros((128, 64), np.uint8))


if __name__ == "__main__":
    unittest.main()
