"""Regression cases for incremental screen recognition and stale work."""
from threading import Event
import unittest

import cv2
import numpy as np
from PySide6.QtCore import Qt
from app.tracking import Tracker, join_dialogue,REVIEW_INTERVAL
from app.engine import ComputeBudget,Live
from app.ocr import OCR
from tests.scene import scene
from PySide6.QtWidgets import QApplication


class TrackingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication(["test", "-platform", "offscreen"])
        cv2.setNumThreads(1)
        cls.ocr = OCR()

    def test_change_only_dialogue(self):
        track = Tracker()
        def frame(text):
            image = scene(1920, text)
            return np.frombuffer(image.constBits(), np.uint8).reshape(1080,1920,4).copy()
        one = frame("We need to leave before the sun rises.")
        two = frame("Can you open the gate for me?")
        first = track.scan(one, self.ocr, 0)
        self.assertEqual(len(first), 17)
        self.assertIsNone(track.scan(one, self.ocr, 1))
        self.assertIsNone(track.region)
        other = track.scan(two, self.ocr, 3)
        self.assertEqual(len(other), 17)
        self.assertGreater(track.region[1], 600)
        self.assertIn("Can you open the gate for me?", [r[4] for r in other])
        self.assertIn("Inventory", [r[4] for r in other])
        self.assertEqual(track.scan(np.zeros_like(two), self.ocr, 4), [])

    def test_sparse_digit_change(self):
        track = Tracker()
        dummy = np.zeros((2160,3840,4), np.uint8)
        track.changed(dummy, 0)
        track.lines = [(90,100,248,42,"Collect 15 coins",.99)]
        dummy[110:116,150:156] = 255
        l,t,r,b = track.changed(dummy,.1)
        self.assertLessEqual(l, 90)
        self.assertGreaterEqual(r,338)
        self.assertLessEqual(t,100)
        self.assertGreaterEqual(b,142)

    def test_entire_dense_menu_retained(self):
        track = Tracker()
        frame = np.zeros((1080,1920,4),np.uint8)
        track.changed(frame, 0)
        track.lines = [(40,100+24*i,192,20,f"Select Option {i}",1.) for i in range(20)]
        frame[560:571,160:175] = 255
        self.assertLess(track.changed(frame,.1)[1], 100)

    def test_last_faint_frame_is_reviewed_and_digits_never_skipped(self):
        class Reader:
            boundaries=True
            def read(self,frame,**kw):
                rows=[(14,60,211,41,"Collect 3 crystals",.99)]
                if frame[0,0,0]>45:
                    rows.append((342,159,84,25,"Settings",.96))
                return rows
        scene=np.full((300,620,4),25,np.uint8)
        cv2.putText(scene,"Collect 3 crystals",(14,91),cv2.FONT_HERSHEY_SIMPLEX,
                    .73,(217,217,217,255),2)
        tr=Tracker(raw=True)
        reader=Reader()
        self.assertEqual(len(tr.scan(scene,reader,0)),1)
        newer=scene+25
        cv2.putText(newer,"Settings",(342,180),cv2.FONT_HERSHEY_SIMPLEX,
                    .6,(85,85,85,255),1)
        self.assertIsNone(tr.scan(newer,reader,.06))
        self.assertEqual(tr.review_at,REVIEW_INTERVAL)
        self.assertIsNone(tr.scan(newer,reader,.11))
        got=tr.scan(newer,reader,REVIEW_INTERVAL+.001)
        self.assertEqual(got[-1][4],"Settings")
        self.assertIsNone(tr.review_at)
        other=newer.copy()
        other[:,:,:3]=np.maximum(0,other[:,:,:3].astype(int)-20)
        other[77:94,121:127]=213
        box=tr.changed(other,.25)
        self.assertIsNotNone(box)
        self.assertLessEqual(box[0],14)
        self.assertGreaterEqual(box[2],225)

    def test_avoid_merging_entries(self):
        rows = [(60,125+32*i,480,28,f"Uncover all of the ancient relics in cave {i}",1.) for i in range(20)]
        self.assertEqual(join_dialogue(rows,1920,1080),rows)
        rows = [(300,820,580,30,"The path over the old bridge",1.),
                (300,856,550,30,"will take you to the village.",.9)]
        self.assertEqual(len(join_dialogue(rows,1920,1080)),1)

    def test_latest_only(self):
        entered, allow, finished = Event(),Event(),Event()
        seen = []
        class Slow:
            def lookup(self, text):
                return None
            def translate(self, strings):
                entered.set()
                allow.wait(2)
                return ["译文"]*len(strings)
        live = Live()
        live.translator = Slow()
        rect = (0,0,1280,720)
        epoch = live.select(rect)
        def record(scene, lines, complete):
            if complete:
                seen.append(scene.rows[0][4])
                finished.set()
        live.result.connect(record, Qt.ConnectionType.DirectConnection)
        live.worker.start()
        try:
            for i, text in enumerate(["old", "obsolete","latest"]):
                live._submit(epoch,rect,[(0,0,100,30,text,1.)],0,0,0)
                if not i:
                    self.assertTrue(entered.wait(2))
            allow.set()
            self.assertTrue(finished.wait(2))
            self.assertEqual(seen, ["latest"])
        finally:
            allow.set()
            live.closed = True
            live.select(None)
            live.worker.join(2)
        self.assertFalse(live.worker.is_alive())

    def test_busy_cores_recover_only_after_quiet_period(self):
        policy=ComputeBudget()
        self.assertIsNone(policy.sample(86))
        self.assertIsNone(policy.sample(74))
        self.assertTrue(policy.sample(98))
        for load in (90,96,55,49,64,55,67,86,80):
            self.assertIsNone(policy.sample(load))
        self.assertTrue(policy.busy)
        for _ in range(7):
            self.assertIsNone(policy.sample(39))
        self.assertIs(policy.sample(60),False)
        self.assertIsNone(policy.sample(88))
        self.assertIs(policy.sample(87),True)


if __name__ == "__main__":
    unittest.main()
