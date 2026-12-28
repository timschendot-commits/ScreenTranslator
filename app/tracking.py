"""Choose what to recognize and retain only text outside a changed region."""
from __future__ import annotations
from time import perf_counter
import re

import cv2
import numpy as np

from .duplicates import detections

Row = tuple[int, int, int, int, str, float]
_STROKE_KERNEL=np.ones((3,3),dtype=np.uint8)
REVIEW_INTERVAL=.19


def _stroke_map(image,row):
    """Ternary edges tolerate background changes in antialiased pixels."""
    x,y,w,h=row[:4]
    gray=cv2.cvtColor(image[y:y+h,x:x+w],cv2.COLOR_BGR2GRAY)
    edges=cv2.morphologyEx(gray,cv2.MORPH_GRADIENT,_STROKE_KERNEL)
    strong=cv2.threshold(edges,86,128,cv2.THRESH_BINARY)[1]
    weak=cv2.threshold(edges,39,127,cv2.THRESH_BINARY)[1]
    return cv2.add(strong,weak)


def _same_strokes(old,new):
    if old.shape!=new.shape:
        return False
    changed=cv2.threshold(cv2.absdiff(old,new),195,255,cv2.THRESH_BINARY)[1]
    count=cv2.countNonZero(changed)
    if not count:
        return True
    if count>max(3,old.size//250):
        return False
    # Do not average a single changed character into a long sentence.
    cols=cv2.reduce(changed,0,cv2.REDUCE_SUM,dtype=cv2.CV_32S).ravel()
    n=max(4,min(old.shape[1],round(old.shape[0]*.47)))
    sums=np.cumsum(np.r_[0,cols],dtype=np.int32)
    return bool((sums[n:]-sums[:-n]).max()<=255*max(1,old.shape[0]//8))


def intersects(box, row):
    x, y, r, b = box
    a, c, w, h = row[:4]
    return a < r and a+w > x and c < b and c+h > y


def similar(first, second):
    return len(first) == len(second) and all(
        a[4] == b[4] and max(abs(v-w) for v, w in zip(a[:4], b[:4])) <= max(3, a[3]//5)
        for a, b in zip(first, second))


def join_dialogue(rows, width, height):
    # Two lines of the same sentence share one translation below the last line.
    result = []
    joined_last = False
    for line in rows:
        x, y, w, h, s, p = line
        if result and not joined_last and y >= height * .6:
            a, b, c, d, t, q = result[-1]
            if (len(t) >= 26 and len(t) < 230 and len(s) >= 3 and
                c > width * 0.19 and -0.35*d < y-b-d < 0.78*d and 0.70 < h/d < 1.36 and
                (abs(x-a) < 1.4*d or abs((a+c/2)-(x+w/2)) < 1.6*d) and
                t[-1] not in '.!?:"' and s[0].islower()):
                left = min(x, a)
                result[-1] = (left, y, max(x+w, a+c)-left, h, t+' '+s, min(p,q))
                joined_last = True
                continue
        joined_last = False
        result.append(line)
    return result


class Tracker:
    """The reference is the last *recognized* image so gradual changes add up."""
    def __init__(self, *, raw=False, detailed=False):
        self.raw = raw
        self.detailed = detailed
        self.ref = None
        self.lines: list[Row] = []
        self.last_full = 0.0
        self.partial_count = 0
        self.region = None
        self.strokes={}
        self.fine_rows=()
        self.reused=0
        self.review_at=None
        self.motion_filtered=False

    def changed(self, image, now):
        self.motion_filtered=False
        h, w = image.shape[:2]
        scale = max(2, round(w/680))
        small = cv2.resize(image, (max(1, w//scale), max(1, h//scale)), interpolation=cv2.INTER_LINEAR)
        small = cv2.cvtColor(small, cv2.COLOR_BGRA2GRAY)
        full = (0, 0, w, h)
        if (self.ref is None or self.ref.shape != small.shape or
                self.review_at is not None and now>=self.review_at):
            self.ref = small
            return full
        diff = cv2.absdiff(small, self.ref)
        mask = cv2.threshold(diff, 16, 255, cv2.THRESH_BINARY)[1]
        count = cv2.countNonZero(mask)
        sx, sy = w/small.shape[1], h/small.shape[0]
        if count<5 and scale>=4 and self.fine_rows:
            # A downscaled reference may entirely miss a changed digit on
            # a wide desktop. Recheck just the small counters and shortcuts,
            # using the high-contrast masks retained for OCR reuse.
            for row in self.fine_rows:
                if row not in self.strokes:
                    continue
                a,c,rw,rh=row[:4]
                if rh<=scale*7 and not _same_strokes(self.strokes[row][1],_stroke_map(image,row)):
                    mask[int(c/sy):int((c+rh)/sy)+1,int(a/sx):int((a+rw)/sx)+1]=255
                    count=cv2.countNonZero(mask)
                    # A same-text re-read should establish a new reference.
                    del self.strokes[row]
        if not count:
            if cv2.countNonZero(diff) < 16:
                return None
            mask = cv2.threshold(diff, 5, 255, cv2.THRESH_BINARY)[1]
            count = cv2.countNonZero(mask)
            if count < 16:
                return None
        # A single digit changing at 4K can leave only two changed samples.
        # Retain these sparse changes when they touch known text.
        if count < 5 and not any(
            intersects((x*sx, y*sy, (x+1)*sx, (y+1)*sy), row)
            for x,y in cv2.findNonZero(mask).reshape(-1,2) for row in self.lines
        ):
            return None
        # During a moving shot compare stroke contrast, not just brightness.
        # A pan across textured terrain still falls back to the detector. A
        # smooth background pan behind an unchanged HUD usually costs <1 ms.
        # Revisit even the last static frame so faint new text cannot be lost.
        if (self.raw and not self.detailed and self.strokes and
                count>mask.size*.065 and now-self.last_full<REVIEW_INTERVAL):
            old=cv2.morphologyEx(self.ref,cv2.MORPH_GRADIENT,_STROKE_KERNEL)
            new=cv2.morphologyEx(small,cv2.MORPH_GRADIENT,_STROKE_KERNEL)
            contrast=cv2.threshold(cv2.absdiff(old,new),62,255,cv2.THRESH_BINARY)[1]
            if cv2.countNonZero(contrast)<contrast.size*.08:
                for row,(_,ink) in self.strokes.items():
                    if not _same_strokes(ink,_stroke_map(image,row)):
                        a,c,rw,rh=row[:4]
                        contrast[int(c/sy):int((c+rh)/sy)+1,int(a/sx):int((a+rw)/sx)+1]=255
                self.motion_filtered=True
                self.review_at=self.last_full+REVIEW_INTERVAL
                mask=contrast
                count=cv2.countNonZero(mask)
                if count==0:
                    self.ref=small
                    return None
        self.ref = small
        if count > mask.size * .55 or (self.partial_count >= 12 and now - self.last_full > 2.4):
            return full
        x, y, dx, dy = cv2.boundingRect(mask)
        padx, pady = max(36, w//24), max(18, h//44)
        l, t = int(x*sx)-padx, int(y*sy)-pady
        r, b = int((x+dx)*sx)+padx, int((y+dy)*sy)+pady
        # Never crop through an already recognized label.
        for _ in range(len(self.lines)+1):
            before = l, t, r, b
            for row in self.lines:
                if intersects((l,t,r,b), row):
                    a, c, rw, rh = row[:4]
                    l, t = min(l, a-12), min(t, c-8)
                    r, b = max(r, a+rw+12), max(b, c+rh+8)
            if before == (l, t, r, b):
                break
        l, t, r, b = max(0,l), max(0,t), min(w,r), min(h,b)
        return full if (r-l)*(b-t) > w*h*0.60 else (l,t,r,b)

    def scan(self, image, engine, now=None, *, current=None):
        now = perf_counter() if now is None else now
        box = self.changed(image, now)
        self.region = box
        self.reused=0
        if box is None:
            return None
        x, y, r, b = box
        if (x,y,r,b) == (0,0,image.shape[1],image.shape[0]):
            self.last_full = now
            self.review_at=None
            self.motion_filtered=False
            self.partial_count = 0
        else:
            self.partial_count += 1
        area=image[y:b,x:r]
        def cached(a,c,w,h):
            for row,(recorded,edges) in self.strokes.items():
                u,v,rw,rh,s,p=row
                if (now-recorded>1.2 or u<x or v<y or u+rw>r or v+rh>b or
                   max(abs(u-x-a),abs(v-y-c),abs(u+rw-x-a-w),abs(v+rh-y-c-h))>max(3,rh*.22)):
                    continue
                if _same_strokes(edges,_stroke_map(image,row)):
                    self.reused+=1
                    return (u-x,v-y,rw,rh,s,p)
            return None
        if current is not None:
            observed=engine.read(area,reuse=cached if self.strokes else None,
                                 detailed=self.detailed,current=current)
            if not current():
                return None
        elif self.detailed or self.strokes:
            observed=engine.read(area,reuse=cached if self.strokes else None,detailed=self.detailed)
        else:
            observed=engine.read(area)
        new = [(a+x,c+y,w,h,s,p) for a,c,w,h,s,p in observed
               if s.strip() and w and h]
        new += [row for row in self.lines if not intersects(box, row)]
        new.sort(key=lambda row: (row[1]+row[3]//2, row[0]))
        new=detections(new)
        same=similar(self.lines,new)
        if self.raw and getattr(engine,"boundaries",False):
            # Refresh from a model read at least every 1.2s of changing
            # frames, never store a full-resolution screen or crop here.
            anchors={}
            for row in (self.lines if same else new):
                if row[5]<.90 or row[2]<9 or row[3]<9:
                    continue
                saved=self.strokes.get(row)
                if saved is not None and now-saved[0]<=1.2:
                    anchors[row]=saved
                    continue
                strokes=_stroke_map(image,row)
                if cv2.countNonZero(cv2.compare(strokes,255,cv2.CMP_EQ))>=max(25,strokes.size//28):
                    anchors[row]=(now,strokes)
            self.strokes=anchors
            self.fine_rows=tuple(r for r in anchors if re.search(r"\d|\[\w+\]",r[4])
                                 and re.search(r"(?i)[a-z]{3,}|[\u3400-\u9fff]{2}",r[4]))
        if same:
            return None
        self.lines = new
        return new if self.raw else join_dialogue(new, image.shape[1], image.shape[0])


class DisplayTrackers:
    """Physical monitors share one OCR engine, but never a downsampled reference."""
    def __init__(self,displays,detailed=False):
        self.views=[(box,Tracker(raw=True,detailed=detailed)) for box in displays]
        self.lines=[]
        self.region=None

    @property
    def review_at(self):
        return min((t.review_at for _,t in self.views if t.review_at is not None),default=None)

    def scan(self,image,engine,now,*,current=None):
        dirty=[]
        changed=False
        for (l,t,r,b),track in self.views:
            if current and not current():
                return None
            result=track.scan(image[t:b,l:r],engine,now,current=current)
            if result is not None:
                changed=True
            if track.region:
                x,y,u,v=track.region
                dirty.append((x+l,y+t,u+l,v+t))
        self.region=None
        if dirty:
            self.region=(min(d[0] for d in dirty),min(d[1] for d in dirty),
                         max(d[2] for d in dirty),max(d[3] for d in dirty))
        if not changed:
            return None
        rows=[(x+l,y+t,w,h,s,p) for (l,t,_,_),track in self.views
              for x,y,w,h,s,p in track.lines]
        self.lines=sorted(rows,key=lambda row:(row[1]+row[3]//2,row[0]))
        return self.lines
