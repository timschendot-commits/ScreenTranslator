from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from time import monotonic
import unittest

import numpy as np
from PySide6.QtCore import Qt,QSettings,QEvent
from PySide6.QtGui import QPainter,QColor,QImage,QFont,QKeyEvent
from PySide6.QtWidgets import QApplication

from app.chinese import label,meaningful_chinese
from app.engine import Live,Scene
from app.hotkeys import Hotkeys,DEFAULTS,parse
from app.mac import _CODES
from app.ocr import OCR
from app.panel import Panel
from app.reading import Face,Reading,prepare
from app.reverse import ReverseTranslator
from app.stability import Stabilizer,key
from app.translation import Translator
from app.typography import pixel_family
from tests.pages import frame


def chinese_scene():
    page=QImage(920,430,QImage.Format.Format_ARGB32_Premultiplied)
    page.fill(QColor("#172134"))
    with QPainter(page) as p:
        p.setPen(QColor("#f2f5fa"))
        font=QFont(pixel_family())
        font.setPixelSize(36)
        p.setFont(font)
        for i,s in enumerate(("游戏设置","打开地图","剩余时间：02:45","别打开那扇门！","Press F8 to continue")):
            p.drawText(40,55+i*78,s)
    return frame(page)


class PipelineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])
        cls.tr=ReverseTranslator(busy=True)

    def test_ocr_in_both_directions_and_timer_not_author(self):
        data=chinese_scene()
        rows=OCR(boundaries=True).read(data,detailed=True)
        cn=prepare(data,rows,reverse=True)
        self.assertGreaterEqual(len(cn),3,[r[4] for r in rows])
        self.assertFalse(any(r.face.role=="author" for r in cn))
        strings=[r.row[4] for r in cn]
        results=self.tr.translate(strings)
        self.assertIn("Game settings",results,strings)
        self.assertIn("Open map",results,strings)
        self.assertTrue(any("02:45" in s for s in results),(strings,results))
        en=prepare(data,rows)
        self.assertEqual(len(en),1)
        self.assertIn("continue",en[0].row[4])

    def test_single_reading_uses_different_models(self):
        raw=("按下 Ctrl + S 保存文件。","剩余时间：02:45","請按 E 鍵打開寶箱。","任务进度：4/12")
        output=self.tr.translate(raw)
        self.assertIn("Ctrl + S",output[0])
        self.assertEqual(output[1],"Time left: 02:45")
        self.assertIn("E",output[2])
        self.assertEqual(output[3],"Quest progress: 4/12")
        self.assertEqual(label("新遊戲"),"New game")
        self.assertEqual(self.tr.lookup(raw[1]),output[1])

    def test_checked_inference_and_paragraphs(self):
        source=["这个故事才刚刚开始。我们在城堡见。","别打开那扇门！",
                "你需要 12 枚金币才能解锁下一关。","访问 https://example.org/read?id=7 查看详情。",
                "请在 18:30 之前返回，奖励为 350 金币。","你已经找到5把钥匙。"]
        out=self.tr.translate(source)
        self.assertTrue(all(out),out)
        self.assertIn("story",out[0].lower())
        self.assertIn("castle",out[0].lower())
        self.assertRegex(out[1].lower(),r"don['’]t|do not")
        self.assertIn("12",out[2])
        self.assertIn("https://example.org/read?id=7",out[3])
        self.assertIn("18:30",out[4])
        self.assertIn("350",out[4])
        self.assertIn("5",out[5])
        self.assertEqual(self.tr.translate(source),out)
        self.assertIsNone(self.tr.translate_live(["荒野深处的回声消失了。"],current=lambda:False))

    def test_source_filter_and_one_way_results(self):
        for text in ("90 FPS","123456","test@example.org","ni hao ma","Test all text","2026年8月10日","こんにちは世界"):
            self.assertFalse(meaningful_chinese(text),text)
        self.assertTrue(meaningful_chinese("打开背包"))
        row=(0,0,324,32,"打开背包",.99)
        scene=Scene(1,1,(0,0,480,240),(row,),0.,0.,0.,reverse=True)
        self.assertFalse(scene.display({"打开背包":"打开背包"})[0][4])
        self.assertEqual(scene.display({"打开背包":"Open inventory"})[0][4],"Open inventory")
        self.assertFalse(replace(scene,reverse=False).display({"打开背包":"Open inventory"})[0][4])

    def test_controls_and_counters_in_game_context(self):
        pairs={
            "按住 Shift 加速。":"Hold Shift to speed up.",
            "按 E 鍵與寶箱互動。":"Press E to interact with the chest.",
            "長按確認":"Hold to confirm",
            "存档成功。":"Game saved.",
            "击败敌人：5/10":"Enemies defeated: 5/10",
            "确认出售 3 件物品，获得 250 枚金币？":"Sell 3 items for 250 gold coins?",
            "购买1瓶药水，花费1枚金币？":"Buy 1 potion for 1 gold coin?",
        }
        for source,target in pairs.items():
            self.assertEqual(self.tr.lookup(source),target,source)
        self.assertIsNone(label("出售2件物品，消耗3枚金币？"))

    def test_chinese_is_not_reduced_to_empty_keys(self):
        self.assertNotEqual(key("开门"),key("不要开门"))
        self.assertNotEqual(key("返回营地"),key("返回城堡"))
        stable=Stabilizer()
        def r(s):
            return Reading((30,50,192,28,s,.99),Face(20))
        stable.update([r("任务进度：2/3")],0)
        self.assertEqual(stable.update(None,.18)[0].row[4],"任务进度：2/3")
        stable.update([r("任务进度：3/3")],.21)
        self.assertEqual(stable.update(None,.33)[0].row[4],"任务进度：3/3")
        stable.clear()
        for i,s in enumerate(("你终","你终于","你终于来","你终于来了！")):
            self.assertIsNone(stable.update([r(s)],i*.045))
        ready=stable.update(None,.28)
        self.assertTrue(ready[0].face.typing)
        self.assertEqual(ready[0].row[4],"你终于来了！")

    def test_direction_switch_invalidates_pending_results(self):
        live=Live()
        live.engines={False:Translator(defer=True),True:ReverseTranslator(defer=True)}
        live.translator=live.engines[False]
        live.budget.busy=True
        live.worker.start()
        seen=[]
        ready=Event()
        def record(scene,result,complete):
            if complete:
                seen.append((scene.reverse,result[0][-1]))
                ready.set()
        live.result.connect(record,Qt.ConnectionType.DirectConnection)
        try:
            area=(0,0,640,480)
            for reverse,source,answer in ((False,"Settings","设置"),(True,"设置","Settings"),
                                          (False,"Open map","打开地图")):
                ready.clear()
                epoch=live.select(area,reverse=reverse)
                now=monotonic()
                live._submit(epoch,area,[(18,32,140,27,source,.99)],now,now,now,faces=(Face(18),))
                self.assertTrue(ready.wait(12))
                self.assertEqual(seen[-1],(reverse,answer))
        finally:
            live.shutdown()
        self.assertEqual(len(seen),3)

    def test_switch_during_inference_and_idle_release(self):
        started,proceed,complete,idle=(Event() for _ in range(4))
        calls=[]
        class Engine:
            def __init__(self,reverse):
                self.reverse=reverse
            def set_pressure(self,busy):
                calls.append(("load",self.reverse))
            def release_weights(self):
                calls.append(("free",self.reverse))
                if self.reverse:
                    idle.set()
            def lookup(self,text):
                return None
            def translate(self,strings):
                if self.reverse:
                    return ["Open map"]
                started.set()
                proceed.wait(5)
                return ["旧结果"]
        live=Live()
        live.engines={v:Engine(v) for v in (False,True)}
        live.translator=live.engines[False]
        seen=[]
        def record(scene,rows,finished):
            if finished:
                seen.append(rows[0][-1])
                complete.set()
        live.result.connect(record,Qt.ConnectionType.DirectConnection)
        live.worker.start()
        def submit(reverse,text):
            box=(0,0,640,480)
            epoch=live.select(box,reverse=reverse)
            t=monotonic()
            live._submit(epoch,box,[(10,20,100,26,text,.98)],t,t,t,faces=(Face(20),))
        try:
            submit(False,"Old line")
            self.assertTrue(started.wait(3))
            submit(True,"打开地图")
            proceed.set()
            self.assertTrue(complete.wait(3))
            self.assertEqual(seen,["Open map"])
            with live.lock:
                live.select(None)
                live.cool_at=monotonic()-.1
                live.lock.notify_all()
            self.assertTrue(idle.wait(3))
            self.assertEqual(calls,[("load",False),("free",False),("load",True),("free",True)])
        finally:
            proceed.set()
            live.shutdown()


class ShortcutsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])

    def test_independent_settings_and_accelerators(self):
        with TemporaryDirectory() as temp:
            settings=QSettings(str(Path(temp)/"s.ini"),QSettings.Format.IniFormat)
            p=Panel([(0,0,1280,720)],settings)
            self.addCleanup(p.close)
            initial=p.english
            options=[]
            p.options.connect(lambda:options.append(p.reverse))
            p.locale_button.click()
            self.assertEqual(p.english,not initial)
            self.assertFalse(p.reverse)
            self.assertFalse(options)
            p.direction.click()
            self.assertTrue(p.reverse)
            self.assertEqual(options,[True])
            p.scope.button(2).click()
            self.assertTrue(p.hover_mode)
            self.assertFalse(p.whole_screen or p.screen_select.isEnabled())
            more=Panel(p.displays,settings)
            self.addCleanup(more.close)
            self.assertTrue(more.hover_mode and more.reverse)
            self.assertEqual(more.english,not initial)
            self.assertEqual(more.typeface,"pixel")

    def test_register_before_release_rejects_duplicates_and_os_conflict(self):
        class Backend:
            def __init__(self):
                self.calls=[]
            def bind(self,i,s):
                self.calls.append(("on",s))
                return s!="Alt+Z"
            def unbind(self,i):
                self.calls.append(("off",i))
            def close(self):
                pass
        class Control:
            toggle=lambda self:None
            show_panel=lambda self:None
        with TemporaryDirectory() as temp:
            settings=QSettings(str(Path(temp)/"s.ini"),QSettings.Format.IniFormat)
            c=Control()
            c.panel=Panel([(0,0,1920,1080)],settings)
            self.addCleanup(c.panel.close)
            b=Backend()
            k=Hotkeys(self.app,c,backend=b)
            self.addCleanup(k.close)
            self.assertFalse(k.change(0,DEFAULTS[1]))
            self.assertFalse(k.change(0,"Alt+Z"))
            self.assertFalse(k.change(0,"Q"))
            self.assertEqual(k.enabled,list(DEFAULTS))
            self.assertFalse(settings.contains("hotkey0"))
            self.assertTrue(k.change(0,"Ctrl+F5"))
            self.assertEqual(settings.value("hotkey0"),"Ctrl+F5")
            self.assertEqual(b.calls[-2][0],"on")
            self.assertEqual(b.calls[-1][0],"off")
            self.assertEqual(len(k.actions),2)
            self.assertEqual(parse("Alt+Ctrl+G"),"Ctrl+Alt+G")
            self.assertIsNone(parse("Ctrl+Ctrl+H"))
            self.assertIsNone(parse("Shift+1"))
            self.assertEqual(parse("F2"),"F2")
            self.assertIn("F12",_CODES)

    def test_record_cancel_and_reset(self):
        p=Panel([(0,0,1920,1080)])
        self.addCleanup(p.close)
        seen=[]
        p.hotkey_requested.connect(lambda *args:seen.append(args))
        for key in (Qt.Key.Key_Escape,Qt.Key.Key_F2,Qt.Key.Key_Backspace):
            p.keys.click()
            self.assertTrue(p.recording)
            p.keys.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress,key,Qt.KeyboardModifier.NoModifier))
            self.assertFalse(p.recording)
        self.assertEqual(seen,[(0,"F2"),(0,DEFAULTS[0])])
