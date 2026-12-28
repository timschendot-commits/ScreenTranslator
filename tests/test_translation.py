"""Exercise the shipped offline model and the OCR thread's fast path."""

from concurrent.futures import ThreadPoolExecutor
import threading
import unittest
from unittest.mock import patch

from app.translation import TERMS, Translator


class TranslationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tr = Translator()

    def test_ui_fast_path(self):
        examples = {
            "NEW GAME+": "新游戏+",
            "Press [E] to interact.": "按 [E] 互动。",
            "[Space] Continue": "[Space] 继续",
            "Press Enter to continue.": "按 Enter 继续。",
            "Hold Shift to sprint!": "按住 Shift 冲刺！",
            "Hold [Space Bar] to jump.": "按住 [Space Bar] 跳跃。",
            "Shift Sprint": "Shift 冲刺",
            "Move with WASD": "使用 WASD 移动",
            "Press Ctrl + A to select all": "按 Ctrl + A 全选",
            "F5 Quick Save": "F5 快速保存",
            "Use [WASD] to move.": "使用 [WASD] 移动。",
            "E Interact": "E 互动",
            "Settings: ON": "设置：开",
            "Health: 30/100": "生命值：30/100",
            "You have received 1,000 XP": "获得1,000经验值",
            "New Game   Load Game   Quit": "新游戏   读取存档   退出",
            "Master Volume: 75%": "主音量：75%",
            "Loading...": "加载中...",
            "[Enter]": "[Enter]",
            "已有中文": "已有中文",
            "00:45": "00:45",
            "144 FPS": "144 FPS",
            "14 ms": "14 ms",
            "1920x1080": "1920x1080",
            "Hello. Thank you!": "你好。谢谢你！",
            "": "",
        }
        for text, expected in examples.items():
            with self.subTest(text=text):
                self.assertEqual(self.tr.lookup(text), expected)
        self.assertEqual(self.tr.translate(list(examples)), list(examples.values()))
        self.assertEqual(self.tr.translate([]), [])

    def test_all_terms_use_fast_path(self):
        for source, target in TERMS.items():
            self.assertEqual(self.tr.lookup(source.upper()), target, source)

    def test_game_actions_use_context_preserve_quantities_and_keys(self):
        drafts={
            "Press [E] to interact with the chest.":"按 [E] 与宝箱互动。",
            "Hold to confirm":"长按确认",
            "Hold to sprint.":"长按冲刺。",
            "Sell 3 items for 250 coins?":"确认卖出3件物品，获得250枚金币？",
            "Buy 2 potions for 1,400 gold.":"花费1,400枚金币购买2瓶药水。",
            "Enemies defeated: 5/10":"已击败敌人：5/10",
            "You can download this item from your purchase history after payment has been confirmed.":
                "付款确认后，可在「购买记录」下载商品。",
        }
        for source,translation in drafts.items():
            self.assertEqual(self.tr.lookup(source),translation,source)
        for phrase in ("He held the box against his chest.","The company will hold to its promise.",
                       "Sell 3 shares for 250 dollars?"):
            self.assertIsNone(self.tr.lookup(phrase))
        self.assertNotIn("宝箱",self.tr.translate(["He held the box against his chest."])[0])

    def test_landmark_and_destination_preserve_turn_order(self):
        self.assertEqual(self.tr.lookup("Follow the signs to the east gate and turn left at the bookstore."),
                         "沿路标前往东门，在书店处左转。")
        self.assertEqual(self.tr.lookup("Follow the signs to the castle, then turn right at the fountain."),
                         "沿路标前往城堡，在喷泉处右转。")
        self.assertEqual(self.tr.lookup("The old bridge is closed for repairs."),"老桥正在维修，暂时关闭。")
        self.assertIsNone(self.tr.lookup("Turn right at the house with a red roof."))

    def test_saturation_rebind_keeps_cache_and_failed_rebind_keeps_model(self):
        tr=Translator(busy=True)
        self.assertEqual(tr.threads,1)
        sentence="The wind has carried the letter away."
        answer=tr.translate([sentence])[0]
        initial=tr._model
        with patch("app.translation.os.cpu_count",return_value=16):
            with patch("app.translation.ctranslate2.Translator",side_effect=MemoryError):
                with self.assertRaises(MemoryError):
                    tr.set_pressure(False)
            self.assertIs(tr._model,initial)
            self.assertEqual(tr.threads,1)
            tr.set_pressure(False)
            self.assertEqual(tr.threads,4)
        with patch.object(tr,"_infer",side_effect=AssertionError):
            self.assertEqual(tr.lookup(sentence),answer)

    def test_real_model_order_cache_and_content(self):
        texts = [
            "Collect 20 crystals and return to the village.",
            "Resume",
            "Where is the merchant?",
            "This bridge will collapse in 01:27.",
            "Press [Tab] to inspect the old journal.",
            "Collect 20 crystals and return to the village.",
            "Talk to the merchant at the gate.",
            "I have never seen a place like this before.",
            "Go to the castle.",
        ]
        with patch.object(self.tr, "_infer", wraps=self.tr._infer) as wrapped:
            result = self.tr.translate(texts)
            self.assertEqual(wrapped.call_args_list[0].args[0].count(texts[0]), 1)
        self.assertEqual(result[0], result[5])
        self.assertIn("20", result[0])
        self.assertIn("村", result[0])
        self.assertEqual("继续游戏", result[1])
        self.assertIn("商人", result[2])
        self.assertTrue(result[2].endswith("？"))
        self.assertIn("01:27", result[3])
        self.assertIn("[Tab]", result[4])
        self.assertIn("商人", result[6])
        self.assertIn("地方", result[7])
        self.assertEqual(result[8].count("城堡"), 1)
        self.assertEqual(len(result), len(texts))
        for source, translated in zip(texts, result):
            self.assertNotIn("目标:", translated)
            self.assertNotIn("目标：", translated)
            self.assertEqual(self.tr.lookup(source), translated)
        with patch.object(self.tr, "_model", None):
            self.assertEqual(result, self.tr.translate(texts))

    def test_lookup_does_not_wait_for_inference(self):
        entered = threading.Event()
        release = threading.Event()
        source = "The old clock has finally stopped."
        original = self.tr._infer

        def pause(phrases):
            entered.set()
            release.wait(5)
            return original(phrases)

        with patch.object(self.tr, "_infer", side_effect=pause), ThreadPoolExecutor(2) as pool:
            work = pool.submit(self.tr.translate, [source])
            try:
                self.assertTrue(entered.wait(2))
                self.assertIsNone(pool.submit(self.tr.lookup, source).result(timeout=1))
                self.assertEqual(pool.submit(self.tr.lookup, "Map").result(timeout=1), "地图")
            finally:
                release.set()
            self.assertEqual(work.result(timeout=5)[0], self.tr.lookup(source))


if __name__ == "__main__":
    unittest.main()
