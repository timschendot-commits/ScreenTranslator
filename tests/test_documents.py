"""Regression tests for dense text, full sentences and unboxed margin notes."""
from dataclasses import replace
import unittest

import cv2
import numpy as np
from PySide6.QtCore import QRect
from PySide6.QtWidgets import QApplication

from app.capture import Layers
from app.engine import Scene
from app.language import CONTACT, clean, english_span, meaningful
from app.literals import exact_values, protect, restore
from app.ocr import OCR
from app.overlay import _layout
from app.reading import Face, Reading, _margin_ink, prepare
from app.stability import HOLD, Stabilizer
from app.translation import Translator, _plan, _polish
from app.typography import GOLD, _flow, blank, visible_text
from tests.pages import bulletin, frame


def dense(x,width,*,font="pixel",dark=False,count=3):
    text=("车站已经关闭了，改从东门进城。","旧桥正在维修，暂时关闭。沿路标前往东门，在书店处左转。",
          "末班车午夜出发。请提前十五分钟到达。")
    f=Face(18,(38,49,57),slots=((25,4),(55,4),(83,1)),column=width,typeface=font,
           paper=(20,24,28) if dark else (255,255,255),
           source_boxes=((0,0,width,25),(0,29,width,25),(0,58,width,25)))
    return [(x,10+i*85,width,83,text[i]) for i in range(count)],(f,)*count


class DocumentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])
        cv2.setNumThreads(1)

    def test_bilingual_heading_and_contact_in_prose(self):
        self.assertEqual(english_span(clean("Booking details for the harbor trip (2025年旅行详情)")),
                         "Booking details for the harbor trip")
        self.assertTrue(meaningful("Please send this report to hello@example.org."))
        self.assertTrue(meaningful("Read the instructions at https://example.org/start?v=2&v=5."))
        self.assertFalse(meaningful("Taylor West <hello@example.org>"))
        self.assertFalse(meaningful("hello@example.org"))
        self.assertFalse(meaningful("已经到了第 12 章"))
        self.assertEqual(CONTACT.findall("请联系abc+docs@example.org。"),["abc+docs@example.org"])
        self.assertEqual(clean("l used the APl.I checked the total."),"I used the API. I checked the total.")
        self.assertEqual(_polish("访问https://example.org/maps?id=8, please!"),
                         "访问https://example.org/maps?id=8，please！")

    def test_dates_times_and_numbers_are_values_not_positions(self):
        source="We paid US$13.50 on 4 March 2025 and 1,206 people joined at 07:45."
        correct="2025年3月4日我们支付了13.5美元，7:45有1206人加入。"
        self.assertEqual(exact_values(source,correct),"2025年3月4日我们支付了13.50美元，07:45有1,206人加入。")
        self.assertEqual(exact_values(source,correct.replace("13.5","31.5")),"")
        self.assertEqual(exact_values(source,correct.replace("1206","")),"")
        self.assertEqual(exact_values("We got 5% on May 2nd.","5月2日获得5%。"),"5月2日获得5%。")
        value,aliases=protect("Send report RGB-38-April to office@example.org by 21:45.",True)
        self.assertEqual(restore(value,aliases),"Send report RGB-38-April to office@example.org by 21:45.")
        self.assertFalse(restore("译文中缺少标记",aliases))

    def test_hold_a_link_and_keep_the_last_clause_whole(self):
        url="https://example.org/F8/ALT?"+"q=happy&"*45+"v=3"
        sentence="The complete guide is available at "+url+" for everyone."
        pieces=_plan(sentence)
        self.assertEqual("".join(raw for raw,_ in pieces),sentence)
        self.assertTrue(any(raw.strip()==url and literal.strip()==url for raw,literal in pieces))
        clause="The long road to the sea goes through a forest and across the fields "
        source=clause*3+"because the bridge was damaged by the heavy rain and the western road is still under repair today."
        plan=_plan(source)
        self.assertEqual("".join(v for v,_ in plan),source)
        self.assertGreater(len(plan),1)
        self.assertTrue(all(len(v)<=300 for v,_ in plan))
        self.assertTrue(plan[1][0].startswith(("and ","because ")))

    def test_uses_all_gap_before_padding_or_rejects_the_whole_run(self):
        images=(blank(100,17),blank(75,18))
        result=_flow(images,((25,4),(60,39)),18)
        self.assertEqual(len(result),2)
        self.assertGreaterEqual(result[1][0],result[0][0]+17)
        self.assertLessEqual(result[1][0]+18,99)
        self.assertFalse(_flow(images,((25,4),(60,34)),18))
        f=Face(continuation=True)
        self.assertEqual(visible_text("下一班车是。",f),"下一班车是…")
        self.assertEqual(visible_text("下一班车是……",f),"下一班车是…")

    def check_labels(self,width,height,labels,rows,faces):
        blocks=[QRect(row[0]+dx,row[1]+dy,w,h) for row,f in zip(rows,faces)
                for dx,dy,w,h in f.source_boxes]
        for box,img in labels:
            self.assertEqual(box.size(),img.size())
            self.assertTrue(QRect(0,0,width,height).contains(box))
            self.assertFalse(any(box.intersects(area) for area in blocks))
            blocks.append(box)

    def test_left_and_right_arrow_match_source_with_no_plate(self):
        for x,side in ((28,"right"),(400,"left")):
            for font,dark in (("pixel",False),("sans",True)):
                rows,faces=dense(x,555,font=font,dark=dark)
                labels=_layout(1000,280,rows,faces)
                self.assertEqual(len(labels),len(rows))
                self.check_labels(1000,280,labels,rows,faces)
                for row,(box,img) in zip(rows,labels):
                    self.assertEqual(img.callout,side)
                    self.assertEqual(img.ink,GOLD)
                    ax,ay=img.anchor
                    tip=box.x()+ax
                    self.assertLess(abs(tip-(x+555 if side=="right" else x)),10)
                    self.assertTrue(row[1]<=box.y()+ay<row[1]+row[3])
                    self.assertEqual(img.pixelColor(0,0).alpha(),0)
                    self.assertEqual(img.pixelColor(img.width()-1,img.height()-1).alpha(),0)
                    rgba=frame(img)
                    self.assertTrue(np.any((rgba[:,:,2]>220)&(rgba[:,:,1]>172)&
                                           (rgba[:,:,0]<96)&(rgba[:,:,3]>200)))
                    self.assertLess(np.count_nonzero(rgba[:,:,3]),.91*box.width()*box.height())

    def test_left_paragraphs_align_text_when_their_lengths_differ(self):
        for font in ("pixel","sans"):
            rows,faces=dense(680,560,font=font)
            text=("入场前请出示预约凭证。请从车站东侧的入口进入。",
                  "末班车午夜出发。请提前十五分钟到达。",
                  "老桥正在维修，请沿着河边的小路向北走。")
            rows=[(*r[:4],value) for r,value in zip(rows,text)]
            pins={}
            _layout(1260,280,rows[:1],faces[:1],placed=pins)
            labels=_layout(1260,280,rows,faces,pins=pins)
            self.check_labels(1260,280,labels,rows,faces)
            self.assertEqual([im.callout for _,im in labels],["left"]*3)
            self.assertEqual(len({r.x()+im.glyph_rows[0][0] for r,im in labels}),1)
            self.assertEqual(len({r.x()+im.anchor[0] for r,im in labels}),1)

    def test_pair_identifiers_survive_partial_updates(self):
        rows,faces=dense(26,680,count=2)
        faces=tuple(replace(f,avoid=((0,178,736,221),)) for f in faces)
        rows=[(*line[:4],line[4]*2) for line in rows]
        pins={}
        partial=[(*rows[0][:4],""),rows[1]]
        _layout(736,420,partial,faces,placed=pins)
        self.assertEqual(len(pins),1)
        placed={}
        labels=_layout(736,420,rows,faces,pins=pins,placed=placed)
        self.check_labels(736,420,labels,rows,faces)
        self.assertEqual(len(placed),2)
        refs=[]
        for key,group in placed.items():
            self.assertEqual(len(group),2)
            (_,badge),(_,note)=group
            self.assertTrue(badge.pointer)
            self.assertEqual(note.callout,"paired")
            self.assertEqual(note.reference,badge.reference)
            self.assertEqual(note.ink,GOLD)
            refs.append(note.reference)
        self.assertEqual(len(set(refs)),2)
        self.assertIs(placed[(*rows[1],faces[1])],pins[(*rows[1],faces[1])])

    def test_inset_never_borrows_lines_from_another_paragraph(self):
        rows,faces=dense(5,630)
        labels=_layout(660,280,rows,faces)
        self.assertEqual(len(labels),3)
        for (box,img),row in zip(labels,rows):
            self.assertEqual(img.callout,"inset")
            self.assertGreater(box.top(),row[1])
            self.assertLessEqual(box.bottom(),row[1]+row[3]+1)
            self.assertEqual(box.size(),img.size())
        blocked=tuple(replace(f,incomplete=True,obscured=True) for f in faces)
        self.assertEqual(_layout(660,280,rows,blocked),[])

    def test_sidebar_icons_block_notes_but_plain_margin_is_free(self):
        data=np.full((360,920,3),251,np.uint8)
        self.assertFalse(_margin_ink(data,90,640,22))
        cv2.circle(data,(693,125),17,(36,82,190),-1)
        boxes=_margin_ink(data,90,640,22)
        self.assertTrue(any(x<=693<r and y<=125<b for x,y,r,b in boxes))

    def test_window_over_margin_waits_then_moves_label_to_clear_side(self):
        rows,faces=dense(320,400,count=1)
        source=(*rows[0][:4],"The train arrives at the station tomorrow.",.99)
        normal=Reading(source,faces[0])
        covered=Reading(source,replace(faces[0],avoid=((721,0,1100,110),)))
        stable=Stabilizer()
        stable.update([normal],0.)
        self.assertEqual(stable.update(None,.2),[normal])
        self.assertIsNone(stable.update([covered],.3))
        self.assertIsNone(stable.update([normal],.4))
        self.assertIsNone(stable.update([covered],.5))
        self.assertIsNone(stable.update(None,.5+HOLD-.01))
        current=stable.update(None,.5+HOLD+.01)
        self.assertEqual(current,[covered])
        pins={}
        before=_layout(1100,110,rows,faces,placed=pins)
        after=_layout(1100,110,rows,(current[0].face,),pins=pins)
        self.assertEqual(before[0][1].callout,"right")
        self.assertEqual(after[0][1].callout,"left")
        self.assertEqual(normal.row,current[0].row)

    def test_ocr_to_translation_complete_without_orphans(self):
        data=frame(bulletin())
        h,w=data.shape[:2]
        boxes=OCR(boundaries=True).read(data,detailed=True)
        blocks=prepare(data,boxes,reading=True,edges=Layers(((0,0,w,h),)))
        self.assertEqual(len(blocks),5)
        rows=tuple(r.row for r in blocks)
        face=tuple(r.face for r in blocks)
        sources=[r[4] for r in rows]
        tr=Translator(busy=True)
        answers=tr.translate(sources,align=True)
        scene=Scene(1,1,(0,0,w,h),rows,0,0,0,faces=face).styled(tr)
        lines=scene.display(dict(zip(sources,answers)))
        self.assertTrue(all(s[4] for s in lines))
        self.assertGreaterEqual(face[1].size,20)
        self.assertGreater(face[0].size,face[1].size)
        self.assertIn("站",tr.translate(["The train is at the station."])[0])
        self.assertIn("hello@example.org",tr.translate(["My account email is hello@example.org."])[0])
        for font in ("pixel","sans"):
            styled=tuple(replace(f,typeface=font) for f in scene.faces)
            placed={}
            labels=_layout(w,h,lines,styled,placed=placed)
            self.check_labels(w,h,labels,lines,styled)
            self.assertEqual(len(placed),len(lines))
            notes=[im for _,im in labels if hasattr(im,"anchor")]
            self.assertGreaterEqual(len(notes),2)
            for im in notes:
                self.assertEqual(im.callout,"right")
                self.assertGreaterEqual(im.glyph_rows[0][2],21)
                if len(im.glyph_rows)>1:
                    self.assertGreaterEqual(len(im.glyph_rows[-1][-1]),4)
            self.assertEqual(len({r.x()+im.glyph_rows[0][0] for r,im in labels
                                  if hasattr(im,"anchor")}),1)
