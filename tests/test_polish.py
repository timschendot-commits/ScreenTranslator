"""Interactive regressions with physical pixel coordinates and an offline model."""
from dataclasses import replace
from threading import Event
from time import perf_counter
from unittest import TestCase
from unittest.mock import patch

import cv2
import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from app.engine import Live, Scene
from app.effects import exclude_surface
from app.language import clean, meaningful
from app.overlay import Overlay
from app.reading import Face, Reading
from app.scroll import Motion, ScrollLens
from app.stability import Stabilizer, HOLD
from app.translation import Translator, _plan
from app.typography import (_image_cache, _sprite, _document_lines, _raster,
                            _inline, blank, sprite, document_lines)
from tests.pages import frame, forum
from tools.bench_polish import PASSAGE, RECT, DOC, VOICE, DOCUMENT, CAPTION


def sample(value, x=55, w=345, face=CAPTION):
    return Reading((x, 218, w, 25, value, .98), face)


def settled(value):
    state=Stabilizer()
    state.update([sample(value)],0.)
    state.update(None,.30)
    return state


class ReadingTests(TestCase):
    def test_exclusion_rejects_silent_downgrade_to_black_rectangle(self):
        class Compositor:
            def SetWindowDisplayAffinity(self,hwnd,value):
                return True
            def GetWindowDisplayAffinity(self,hwnd,ptr):
                ptr._obj.value=self.actual
                return True
        user=Compositor()
        user.actual=1
        self.assertFalse(exclude_surface(user,123))
        user.actual=0x11
        self.assertTrue(exclude_surface(user,123))

    def test_semantic_changes_are_not_an_occlusion_or_new_typewriter(self):
        for old,new in (("Hold for 30 seconds.", "Hold for 3 seconds."),
                        ("Return in 1.5 hours.", "Return in 15 hours."),
                        ("I am not ready.", "I am ready."),
                        ("Do not open the gate.", "Open the gate."),
                        ("I cannot swim.", "I can swim."),
                        ("I can't swim.", "I can swim."),
                        ("Collect 10 crystals (9/10)", "Collect 9 crystals (9/9)"),
                        ("Return in 1:23", "Return in 12:3"),
                        ("Hold [F12] to skip.", "Hold [F1] to skip."),
                        ("Wait for 1", "Wait for 10")):
            with self.subTest(old=old,new=new):
                s=settled(old)
                self.assertIsNone(s.update([sample(new)],.32))
                s.update(None,.49)
                self.assertEqual(s.last,(sample(new),))
                self.assertIsNone(s.update(None,1.50))

    def test_not_covered_at_the_left_is_not_a_new_instruction(self):
        for cut in (sample("Open the gate.",x=167,w=233),
                    sample("Open the gate.",face=replace(CAPTION,incomplete=True,obscured=True))):
            s=settled("Do not open the gate.")
            self.assertIsNone(s.update([cut],.32))
            self.assertIsNone(s.update(None,.32+HOLD-.02))
            self.assertIsNone(s.update([sample("Do not open the gate.")],.32+HOLD-.01))
            self.assertEqual(s.last,(sample("Do not open the gate."),))

    def test_sustained_cover_cannot_turn_a_prohibition_into_an_instruction(self):
        for old,visible in (("Do not open the door.","Open the door."),
                            ("Don't use the key.","Use the key."),
                            ("I can’t swim.","I can swim.")):
            s=settled(old)
            cut=sample(visible,x=167,w=233,face=replace(CAPTION,incomplete=True,obscured=True))
            self.assertIsNone(s.update([cut],.32))
            dim,=s.update(None,.33+HOLD)
            self.assertEqual(dim.row,sample(old).row)
            self.assertTrue(dim.face.incomplete and dim.face.obscured)
            self.assertIsNone(s.update(None,2.))
            self.assertEqual(s.update([sample(old)],2.1),[sample(old)])

    def test_number_flicker_returns_to_previous_value(self):
        s=settled("Collect 10 crystals")
        self.assertIsNone(s.update([sample("Collect 1 crystals")],.31))
        self.assertIsNone(s.update([sample("Collect 10 crystals")],.36))
        self.assertIsNone(s.update(None,.7))
        self.assertEqual(s.last,(sample("Collect 10 crystals"),))

    def test_subject_and_separator_are_different(self):
        self.assertEqual(clean("Ada | Detective: Can | help you?"),"Ada | Detective: Can I help you?")
        self.assertEqual(clean("Mira: | have an idea."),"Mira: I have an idea.")
        self.assertEqual(clean("|'m here."),"I'm here.")
        for s in ("File | Edit", "Use [I] to open the bag.", "Ada | Detective: Hello."):
            self.assertEqual(clean(s),s)
        for s in ("HP: 12/30","Wo xiang yao yi bei shui","Xiao Ming","FPS 120/240","120 ms"):
            self.assertFalse(meaningful(s))


class QueueTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tr=Translator(busy=True)

    def test_new_objectives_do_not_require_inference(self):
        examples={
            "Hold for 30 seconds.":"按住30秒。",
            "Hold [E] for 2.5 seconds to skip the cutscene.":"按住 [E] 2.5秒以跳过过场动画。",
            "Reconnecting in 10s...":"10秒后重新连接...",
            "Respawn in 5 seconds.":"5秒后重生。",
            "Do not use the key.":"不要使用钥匙。",
            "Don't unlock the gate!":"不要解锁大门！",
            "Press [F] to skip the cutscene.":"按 [F] 跳过过场动画。",
            "Take the first door on your left.":"从左边第一扇门进去。",
            "Take the third exit on the right.":"从右边第三个出口出去。",
            "Collect 9 crystals (5/9)":"收集9颗水晶 (5/9)",
        }
        for src,expected in examples.items():
            self.assertEqual(self.tr.lookup(src),expected,src)
        for text in ("Use the API key.", "Hold the door for 3 seconds.", "Do not leave the key in the door."):
            self.assertIsNone(self.tr.lookup(text))

    def test_key_combos_labels_and_quantities_preserve_their_meaning(self):
        examples={
            "Press [Ctrl] + [S] to save.":"按 [Ctrl] + [S] 保存。",
            "Press [Ctrl]+[Shift]+[S] to save changes.":"按 [Ctrl]+[Shift]+[S] 保存更改。",
            "Hold [Ctrl] + [K] for 3 seconds.":"按住 [Ctrl] + [K] 3秒。",
            "Use the mouse wheel to zoom in and out.":"滚动鼠标滚轮缩放。",
            "Sign in to continue.":"登录后继续。",
            "The door is not locked.":"门没锁。",
            "The door is locked from the other side.":"门从另一侧锁上了。",
            "You need at least 2 more keys.":"你至少还需要2把钥匙。",
            "You still need 1 health potion.":"你还需要1瓶生命药水。",
            "You have 5 tries left.":"你还剩5次机会。",
            "You have 1 life remaining.":"你还剩1条命。",
            "You have 3 turns left.":"你还剩3个回合。",
            "3 new messages":"3条新消息",
            "Show all 1,234 comments":"查看全部1,234条评论",
            "View 7 more replies":"查看另外7条回复",
            "Time left: 34s":"剩余时间：34秒",
            "Damage reduced by 15%.":"伤害降低15%。",
            "Movement speed is increased by 2.5%.":"移动速度提高2.5%。",
        }
        with patch.object(self.tr,"_infer",side_effect=AssertionError):
            for src,expected in examples.items():
                self.assertTrue(meaningful(src),src)
                self.assertEqual(self.tr.lookup(src),expected,src)
        for src in ("You need 2 more API keys.", "You need 2 more keys to encrypt this file.",
                    "I saved him from a fall.", "Damage reduced by 15% only at night.",
                    "You have 4 live left.", "Show 2 more replies from Mira."):
            self.assertIsNone(self.tr.lookup(src),src)

    def test_cancel_between_calls_and_reuse_only_verified_phrases(self):
        finished=[]
        def infer(group):
            finished.extend(group)
            return dict.fromkeys(group,"译文。")
        with patch.object(self.tr,"_infer",side_effect=infer):
            self.assertIsNone(self.tr.translate_live([PASSAGE],current=lambda:not finished))
            self.assertLess(sum(map(len,finished)),300)
            first=finished[0]
            self.assertEqual(self.tr.lookup(first),"译文。")
            self.assertIsNone(self.tr.lookup(PASSAGE))
            completed=self.tr.translate_live([PASSAGE],current=lambda:True)
            self.assertEqual(completed[0].count("译文"),len(_plan(PASSAGE)))
            self.assertEqual(finished.count(first),1)

    def test_failed_number_check_cannot_become_a_cache_hit(self):
        phrase="The tour leaves the gallery at 11:34."
        called=[]
        def infer(group,**options):
            called.append(options)
            return dict.fromkeys(group,"")
        with patch.object(self.tr,"_infer",side_effect=infer):
            self.assertIsNone(self.tr.translate_live([phrase],current=lambda:not called))
        self.assertEqual(len(called),1)
        self.assertIsNone(self.tr.lookup(phrase))

    def test_caption_can_be_ready_before_a_busy_document(self):
        entered,allow,done=Event(),Event(),Event()
        seen=[]
        class Delayed:
            def lookup(self,text):
                return None
            def translate_live(self,chunk,**options):
                if PASSAGE in chunk:
                    entered.set()
                    allow.wait(2)
                return ["正文" if s==PASSAGE else "对白" for s in chunk]
        live=Live()
        live.translator=Delayed()
        def record(scene,lines,complete):
            seen.append(([l[4] for l in lines],complete))
            if complete:
                done.set()
        live.result.connect(record,Qt.ConnectionType.DirectConnection)
        epoch=live.select(RECT)
        live.worker.start()
        try:
            now=perf_counter()
            live._submit(epoch,RECT,(DOC,VOICE),now,now,now,faces=(DOCUMENT,CAPTION))
            self.assertTrue(entered.wait(2))
            self.assertEqual(seen,[(["","对白"],False)])
            allow.set()
            self.assertTrue(done.wait(2))
            self.assertEqual(seen[-1],(["正文","对白"],True))
        finally:
            allow.set()
            live.shutdown()

    def test_do_not_prioritize_half_text_or_footer_as_dialogue(self):
        bottom=(500,890,780,36,"The article ends at this point.",.98)
        scene=Scene(1,1,RECT,(bottom,VOICE),0,0,0,faces=(CAPTION,replace(CAPTION,incomplete=True)),reading=True)
        self.assertEqual(scene.captions(),set())
        scene=replace(scene,reading=False,faces=(DOCUMENT,CAPTION))
        self.assertEqual(scene.captions(),{VOICE[4]})


class MovementTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])
        cv2.setNumThreads(1)
        cls.page=np.tile(frame(forum(True)),(4,1,1))

    def test_fixed_header_and_other_animated_window(self):
        page=self.page
        width=page.shape[1]
        for variant in ("notification","footer","opposite","counter"):
            lens=ScrollLens()
            before=100
            for i,offset in enumerate((100,145,205,120,95)):
                img=np.hstack((page[:880],page[:880]))
                img[104:840,:width]=page[offset:offset+736]
                if variant=="notification":
                    img[5:63,2*width-180:2*width-18]=(i%2)*180
                elif variant=="footer":
                    img[850:878,18:350]=(i%2)*180
                elif variant=="counter":
                    cv2.putText(img,"FPS"+str(i*37),(2*width-220,83),0,1,(190,220,235,255),2)
                else:
                    img[154:354,width+100:width+600]=page[600-offset:800-offset,100:600]
                motion=lens.sample(img,i/30)
                if i:
                    self.assertIsNotNone(motion,variant)
                    self.assertEqual(motion.dy,before-offset)
                    self.assertLess(motion.box[2],width)
                    self.assertGreater(motion.box[1],66)
                    self.assertLess(motion.box[3],872)
                before=offset

    def test_switch_columns_without_drift_or_returning_hidden_rows(self):
        view=Overlay()
        self.addCleanup(view.close)
        area=(-18000,-9000,1280,720)
        lines=[(50,122,360,24,"左栏一"),(50,380,390,24,"左栏二"),(740,305,400,23,"另一栏")]
        view.set_lines(area,lines,reading=True)
        left=(25,91,580,720)
        right=(680,92,1240,720)
        view.pan(area,Motion(-100,left))
        self.assertEqual(len(view._placed),2)
        view.pan(area,Motion(-60,right))
        self.assertEqual(len(view._placed),2)
        self.assertEqual({k[4]:k[1] for k in view._memory},{"左栏一":22,"左栏二":280,"另一栏":245})
        view.pan(area,Motion(100,left))
        self.assertEqual(len(view._placed),3)
        view.pan(area,Motion(60,right))
        self.assertEqual({k[:5] for k in view._memory},set(lines))

    def test_after_menu_fades_the_backing_surface_shrinks_without_moving_ink(self):
        view=Overlay()
        self.addCleanup(view.close)
        area=(-14500,-11200,3840,2160)
        view.set_lines(area,[(50,50,400,28,"任务日志"),(3400,1910,400,28,"前往大门")])
        view.set_lines(area,[(1540,1920,400,28,"我们要出发了。")])
        before=view._area
        ink=[(r.translated(before.topLeft()),im.cacheKey()) for r,im in view._labels]
        self.assertGreater(before.width()*before.height(),4_000_000)
        view._start-=.7
        view._advance()
        self.assertLess(view._area.width()*view._area.height(),50_000)
        self.assertEqual(ink,[(r.translated(view._area.topLeft()),im.cacheKey()) for r,im in view._labels])

    def test_byte_lru_promotes_hits_and_ignores_oversized_images(self):
        @_image_cache(3,1)
        def image(n):
            return blank(1024,1024) if n==99 else blank(256,460)
        first=image(1)
        second=image(2)
        self.assertIs(image(1),first)
        image(3)
        image(99)
        self.assertIs(image(1),first)
        self.assertIsNot(image(2),second)
        self.assertLessEqual(image.cache_bytes(),image.max_bytes)
        image.cache_clear()
        self.assertEqual(image.cache_bytes(),0)

    def test_large_long_lived_images_are_bounded(self):
        face=Face(24, column=724,slots=((30,340),))
        for i in range(60):
            text=(f"第{i}页，从港口沿着海岸向北走，就能找到灯塔。" * 6)
            sprite(text,24,724,face)
            self.assertTrue(document_lines(text,face,724,24))
        for cache in (_raster,_sprite,_document_lines):
            self.assertGreater(cache.cache_bytes(),0)
            self.assertLessEqual(cache.cache_bytes(),cache.max_bytes)

    def test_three_sentences_fit_two_gaps_without_splitting_a_sentence(self):
        first="已经发货。请查收。"
        second="请在周五前领取。"
        face=Face(20,column=246,slots=((25,26),(77,26)))
        lines=document_lines(first+second,face,246,20)
        self.assertEqual(len(lines),2)
        for (pos,image),text,base in zip(lines,(first,second),(25,77)):
            self.assertGreaterEqual(pos,base)
            self.assertLessEqual(pos+image.height(),base+26)
            expected,=_raster(text,20,246,_inline(face),True)
            self.assertEqual(image,expected)
