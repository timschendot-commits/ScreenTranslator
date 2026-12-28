"""Captured-time replays. No wall-clock sleeps are needed for these tests."""
from dataclasses import replace
import unittest

from app.language import meaningful, useful_output
from app.reading import Face, Reading
from app.stability import Stabilizer,HOLD
from app.translation import Translator


def line(s,x=40,y=90,w=490,h=25,face=None):
    return Reading((x,y,w,h,s,.98),face or Face(19,(223,215,207)))


class TemporalTests(unittest.TestCase):
    def setUp(self):
        self.s=Stabilizer()
        self.original=line("Go to the old bridge and look for the boat.")
        self.first=(.015,.017,.05)
        self.assertIsNone(self.s.update([self.original],.05,self.first))
        self.assertEqual(self.s.update(None,.15),[self.original])
        self.assertEqual(self.s.stamp,self.first)

    def test_jitter_does_not_repaint_or_change_font(self):
        for i in range(120):
            r=line(self.original.row[4],40+i%7,90-i%5,490-i%13,25+i%4,
                   Face(16+i%6,(200+i%15,204,195)))
            self.assertIsNone(self.s.update([r],.2+i*.06))
        self.assertEqual(self.s.last,(self.original,))

    def test_fragments_middle_cover_and_return(self):
        pieces=[line("Go to the old",w=140),line("look for the boat.",x=290,w=235)]
        for t,items in [(.21,pieces),(.34,[pieces[1]]),(.53,[]),(.69,pieces),(.78,[self.original])]:
            self.assertIsNone(self.s.update(items,t))
        self.assertEqual(self.s.last,(self.original,))
        self.assertIsNone(self.s.update(None,1.5))
        self.assertEqual(len(self.s.slots),1)

    def test_sustained_fragment_and_full_restore(self):
        prefix=line("Go to the old bridge",w=211)
        self.s.update([prefix],.18)
        self.assertIsNone(self.s.update(None,.18+HOLD-.01))
        visible=self.s.update(None,.18+HOLD+.01)
        self.assertTrue(visible[0].face.incomplete)
        self.assertEqual(visible[0].row[:4],self.original.row[:4])
        self.assertEqual(self.s.update([self.original],1.03),[self.original])

    def test_identical_read_with_visible_fading_edge(self):
        cut=Reading(self.original.row,replace(self.original.face,incomplete=True))
        self.s.update([cut],.20)
        self.assertIsNone(self.s.update([self.original],.55))
        self.assertIsNone(self.s.update([cut],.62))
        self.assertEqual(self.s.update(None,1.34),[cut])
        self.s.update([self.original],1.35)
        self.assertEqual(self.s.update(None,1.46),[self.original])

    def test_disappearance_timer_on_a_static_desktop(self):
        self.s.update([],.20)
        self.assertIsNone(self.s.update(None,.76))
        self.assertEqual(self.s.update(None,1.),[])
        self.assertIsNone(self.s.update(None,2.3))
        self.assertEqual(self.s.slots,[])

    def test_unusable_fragment_never_replaces_sentence(self):
        self.s.update([line("he boat.",x=415,w=90)],.23)
        self.assertEqual(self.s.update(None,1.02),[])
        self.assertEqual(self.s.update([self.original],1.20),[self.original])

    def test_moving_nameplate_requires_a_stable_new_position(self):
        s=self.s
        for i in range(10):
            self.assertIsNone(s.update([line(self.original.row[4],y=120+i*20)],.2+i*.1))
        moved=line(self.original.row[4],y=300)
        self.assertEqual(s.update(None,1.5),[moved])

    def test_new_speaker_same_phrase(self):
        s=Stabilizer()
        old=line("Evergreen | Guard: Can you hear me?")
        new=line("Ash | Guard: Can you hear me?")
        s.update([old],0)
        s.update(None,.2)
        s.update([new],.3)
        s.update(None,1.1)
        self.assertEqual(s.last,(new,))

    def test_typewriter_only_publishes_complete_sentences(self):
        s=Stabilizer()
        full="The tower is on the other side. Do you remember the way?"
        printed=[]
        for i in range(1,len(full)+1):
            value=full[:i]
            read=[line(value,w=i*12)] if meaningful(value) else []
            out=s.update(read,i*.048)
            if out is not None:
                printed.append(out[0].row[4] if out else "")
        result=s.update(None,5.)
        if result:
            printed.append(result[0].row[4])
        self.assertEqual(printed,[full.split(".")[0]+".",full])

    def test_value_changes_not_ocr_noise(self):
        s=Stabilizer()
        for t,n in enumerate((3,4,5)):
            s.update([line(f"Collect {n} crystals")],t)
            self.assertEqual(s.update(None,t+.20)[0].row[4],f"Collect {n} crystals")


class ContentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tr=Translator()

    def test_skip_numbers_names_units_and_pinyin(self):
        for text in ("1934","1O0","01:03:45","FPS: 180","300px","100%","Lv 17","HP 82/100",
                     "+50 XP","10 ms","[W]","Alt+F4","WASD","[Ctrl]","xP_vivid92","@BrightFox",
                     "Zhang San","ni hao","wo xiang he shui","zhongguo","NiHaoMa","nǐ hǎo",
                     "ni3 hao3","wǒ ài nǐ","wo ai ni","xie xie","nihaoshijie","中文标题","ZZZZ",
                     "ABC-2.5 Silver Edition"):
            self.assertFalse(meaningful(text),text)
        for text in ("No","OK","Map","Hi","Can you","Open","Press [E] to interact.",
                     "Can I help you?","Collect 3 crystals (1/3)","Level 17","You can do it.",
                     "Update ABC-2.5 to continue."):
            self.assertTrue(meaningful(text),text)
        for text in ("124","123 HP","XX","Raleona"):
            self.assertFalse(useful_output(text,text))

    def test_speaker_preserved_role_translated(self):
        for source in ("Ada | Detective: Something to drink please.",
                       "Ada Detective: Something to drink please."):
            self.assertEqual(self.tr.lookup(source),"Ada｜侦探：麻烦给我来杯喝的。")
        self.assertEqual(self.tr.lookup("Could I have a cup of tea, please?"),"能给我来杯茶吗？")

    def test_shipping_forums_and_counts(self):
        cases={"Collect 3 crystals.":"收集3颗水晶。","Ships within 5 business days":"5个工作日内发货",
               "Like Reply Share":"点赞 回复 分享","Thanks for sharing!":"谢谢分享！",
               "These products are packed and shipped from the seller.":"商品由卖家打包发货。",
               "Items shipped by Forest-Express-Pack will be delivered anonymously.":
               "通过Forest-Express-Pack寄送的商品将匿名配送。"}
        self.assertEqual(self.tr.translate(list(cases)),list(cases.values()))
