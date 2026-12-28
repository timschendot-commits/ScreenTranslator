"""Original, deterministic game-like input for screenshot and OCR tests."""
from __future__ import annotations

import os
from random import Random
import sys

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (QColor, QFont, QFontDatabase, QFontMetricsF, QImage,
                           QLinearGradient, QPainter, QPolygonF, QRadialGradient)


def scene(width: int = 1280,
          dialogue: str = "The last ship left at dawn. Why are you still here?") -> QImage:
    """Draw a 16:9 English menu, quest and dialogue. Requires a Qt application."""
    # The Qt offscreen platform on Windows starts without a font database.
    if sys.platform == "win32" and "Segoe UI" not in QFontDatabase.families():
        fonts = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
        QFontDatabase.addApplicationFont(os.path.join(fonts, "segoeui.ttf"))
        QFontDatabase.addApplicationFont(os.path.join(fonts, "NotoSansSC-VF.ttf"))
    im = QImage(width, round(width * 9 / 16), QImage.Format.Format_ARGB32_Premultiplied)
    im.fill(QColor("#111c2a"))
    with QPainter(im) as p:
        p.scale(width / 1280, width / 1280)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)

        def polygon(color, *points):
            p.setBrush(QColor(color))
            p.drawPolygon(QPolygonF([QPointF(x, y) for x, y in points]))

        sky = QLinearGradient(0, 300, 1250, 700)
        sky.setColorAt(0, QColor("#111c2a"))
        sky.setColorAt(.65, QColor("#35495a"))
        sky.setColorAt(.98, QColor("#d5cbb3"))
        p.fillRect(QRectF(0, 0, 1280, 720), sky)
        glow = QRadialGradient(937, 219, 350)
        glow.setColorAt(0, QColor("#7ffae1b5"))
        glow.setColorAt(1, QColor("#00fae1b5"))
        p.fillRect(QRectF(0, 0, 1280, 720), glow)
        p.setBrush(QColor("#fef0c6"))
        p.drawEllipse(QPointF(937, 219), 85, 85)
        p.setBrush(QColor("#a5fef0c6"))
        stars = Random(32)
        for _ in range(55):
            r = stars.uniform(.3, 1.1)
            p.drawEllipse(QPointF(stars.uniform(290, 840), stars.uniform(152, 325)), r, r)
        polygon("#526675", (202, 550), (700, 278), (805, 362), (915, 245),
                (1050, 341), (1280, 265), (1280, 720), (202, 720))
        polygon("#81909a", (847, 318), (915, 245), (978, 290),
                (946, 276), (937, 283), (921, 271), (908, 286), (901, 281))
        polygon("#354a59", (0, 655), (522, 305), (712, 407), (1004, 332),
                (1257, 412), (1280, 720), (0, 720))
        polygon("#172837", (0, 720), (740, 368), (990, 501), (1280, 366), (1280, 720))
        for x, y, h in ((564, 455, 58), (592, 441, 45), (636, 424, 74),
                        (807, 411, 75), (839, 425, 92), (865, 445, 47)):
            for k in (0, .23, .46, .69):
                span = h * (.1 + k * .14)
                base = y - h * (.55 - k)
                polygon("#172837", (x, y - h * (1 - k)), (x + span, base), (x - span, base))
        p.fillRect(0, 520, 1280, 200, QColor("#bb0e1720"))
        p.fillRect(0, 520, 1280, 1, QColor("#5299aabb"))
        p.fillRect(52, 184, 2, 57, QColor("#dbc6a2"))
        p.fillRect(60, 184, 195, 57, QColor("#0bfef0c6"))

        def english(x, y, px, text, color="#eee7d6"):
            font = QFont("Segoe UI")
            font.setPixelSize(px)
            p.setFont(font)
            p.setPen(QColor(color))
            bounds = QFontMetricsF(font).tightBoundingRect(text)
            p.drawText(QPointF(x - bounds.x(), y - bounds.y()), text)

        english(70, 60, 42, "MOONLIGHT")
        for i, item in enumerate(("Continue", "New journey", "Settings", "Exit")):
            english(70, 190 + i * 74, 24, item)
        items = ("Map", "Journal", "Inventory", "Equipment", "Companions", "Crafting", "Mail")
        for i, item in enumerate(items):
            english(1080, 128 + i * 28, 18, item, "#101821")
        english(450, 60, 18, "Investigate the activity near the docks")
        english(432, 121, 15, "Travel to the inn before nightfall.")
        english(104, 548, 22, "Wayfarer", "#dbc6a2")
        english(104, 623, 28, dialogue)
        english(1150, 697, 15, "Press Enter")
    return im
