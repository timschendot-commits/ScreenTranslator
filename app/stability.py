"""Per-line temporal filtering, independent of the screen's refresh rate."""
from __future__ import annotations
from dataclasses import dataclass, replace
from difflib import SequenceMatcher
from functools import lru_cache
import re

from .language import TERMS, split_speaker
from .reading import Reading
from .duplicates import same_place
from .chinese import HAN, label as chinese_label

END = ('.', '?', '!', '。', '？', '！')

HOLD = .68
MOVE = .32
TYPE_PAUSE = .28
INF = float("inf")

# Punctuation inside a quantity is part of the value, unlike a full stop or
# a stray separator next to a name. Keep this in sync with _prefix's offsets.
_SIGNIFICANT = re.compile(r"[a-z0-9+%\u3400-\u9fff-]|(?<=\d)[.,:/](?=\d)",re.I)
_VALUE = re.compile(r"[+-]?\d+(?:[.,:/]\d+)*%?|\[(?:[a-z]|f\d{1,2}|alt|shift|ctrl|space)\]",re.I)
_NEGATIVE = re.compile(r"\b(?:(?:do|does|did|can|will|should|must|would|could)\s+not|"
                       r"cannot|no|never|not|don't|doesn't|didn't|can't|won't|shouldn't|"
                       r"mustn't|wouldn't|couldn't)\b|不要|禁止|别|别再|不|没|未|無|无",re.I)


@lru_cache(maxsize=4096)
def key(text):
    # Narrow and full-width OCR crops can alternate between "|" and an
    # isolated I/l/1 before a known role. Compare the parsed speaker parts.
    if ":" in text or "：" in text:
        name,role,body=split_speaker(text)
        if role and name:
            text=name+" "+role+" "+body
    return "".join(_SIGNIFICANT.findall(text.casefold()))


@lru_cache(maxsize=4096)
def body_key(text):
    return key(split_speaker(text)[2])


def _box(item):
    return item.row[:4]


def _at(candidate,anchor):
    """Keep position, font and color while accepting the new content."""
    if candidate.face.slots or anchor.face.slots:
        return candidate
    x,y,w,h=_box(anchor)
    a,b,c,d=_box(candidate)
    # Do not move an established label on sub-glyph changes.
    center=abs((x+w/2)-(a+c/2))
    pos=(x,y,w,h) if center < max(8,h*.72) and abs(w-c)<max(2*h,w*.17) else (a,b,c,d)
    style=candidate.face
    if abs(h-d)<max(6,.28*h):
        style=replace(style,size=anchor.face.size)
    return Reading((*pos,*candidate.row[4:]),style)


def _overlap(left,right):
    if (left.face.role=="author")!=(right.face.role=="author"):
        return False
    a,b,w,h=left.row[:4]
    x,y,u,v=right.row[:4]
    if left.face.slots or right.face.slots:
        if not left.face.slots or not right.face.slots:
            return False
        return abs(b-y)<=max(10,min(h,v)*.38) and abs(x-a)<max(24,.1*w)
    if abs((b+h*.5)-(y+v*.5))>max(8,max(h,v)*.62):
        return False
    return min(a+w,x+u)-max(a,x)>min(w,u)*.34 or abs(a-x)<max(10,h*.7)


@lru_cache(maxsize=256)
def _matching_characters(a,b):
    """Measure only the uncertain middle of an OCR revision.

    SequenceMatcher on an entire 1200-character paragraph can spend more
    time matching repeated letters than we spend reading the next frame.
    """
    n=min(len(a),len(b))
    prefix=0
    while prefix<n and a[prefix]==b[prefix]:
        prefix+=1
    suffix=0
    while suffix<n-prefix and a[-1-suffix]==b[-1-suffix]:
        suffix+=1
    common=prefix+suffix
    if common==n:
        return n
    left,right=a[prefix:len(a)-suffix],b[prefix:len(b)-suffix]
    # A heavily edited document without intact outer text is a new reading.
    # Bound the fallback search on long runs of repeated characters.
    match=SequenceMatcher(None,left,right,autojunk=len(right)>=256)
    return common+sum(m.size for m in match.get_matching_blocks())


def _similar(a,b):
    if min(len(a),len(b))<5 or abs(len(a)-len(b))>max(2,len(a)//7):
        return False
    return 2*_matching_characters(a,b)>=(len(a)+len(b))*.86


@lru_cache(maxsize=2048)
def _meaning(text):
    body=split_speaker(text)[2].casefold().replace("’","'")
    values=tuple(_VALUE.findall(body))
    template=_VALUE.sub("#",body)
    # Retain a placeholder for each value. A whole missing value is weak
    # evidence (e.g. a tooltip covering the end of an objective).
    def positive(match):
        verb=match[0].split(" ")[0]
        return {"cannot":"can","can't":"can","won't":"will"}.get(verb,
               verb.removesuffix("n't") if verb.startswith(("can","will","would","must","could","should")) else "")
    pattern=re.sub(r"[^a-z#\u3400-\u9fff]","",_NEGATIVE.sub(positive,template))
    return pattern,values,tuple(_NEGATIVE.findall(template))


def _changed_value(old,new):
    if new.face.incomplete or new.face.obscured or new.row[5]<.84:
        return False
    pattern,values,negative=_meaning(old.row[4])
    other,numbers,negated=_meaning(new.row[4])
    if not pattern or pattern!=other or (values==numbers and negative==negated):
        return False
    # A surviving suffix can be "open the gate" after a window covers
    # "do not". Require a common left, right-aligned counter or centre.
    x,_,w,h=_box(old)
    l,_,width,_=_box(new)
    jitter=max(9,.7*h)
    return (abs(l-x)<jitter or abs(l+width/2-x-w/2)<jitter or
            (values!=numbers and abs(l+width-x-w)<jitter))


def _part(old,new):
    """A smaller/occluded read of the old text, including a broken middle."""
    a,b=key(old.row[4]),key(new.row[4])
    if a==b or len(b)>=len(a) or len(a)<(3 if HAN.search(a) else 5) or _changed_value(old,new):
        return False
    if b in a:
        return True
    if len(a)>8 and len(b)>3 and new.row[2] <= old.row[2]*1.04:
        hits=_matching_characters(a,b)
        return hits>=len(b)*.90 and hits>=5
    return False


def _prefix(old,candidate):
    """Use the previous spelling, never translate half of a severed word."""
    person,role,body=split_speaker(old)
    who,job,part=split_speaker(candidate)
    if person and role and person==who and job==role:
        return old[:-len(body)]+_prefix(body,part)
    n=len(key(candidate))
    chars=list(_SIGNIFICANT.finditer(old))
    if not n or n>len(chars):
        return ""
    end=chars[n-1].end()
    if end<len(old) and old[end].isalnum():
        # A partial word may completely change the meaning (e.g. 'ink' in
        # 'drink'). Reuse the confirmed caption and mark it as obscured.
        return old
    raw=old[:end].strip()
    body=split_speaker(raw)[2]
    if body.lower().endswith((" to"," of"," a"," for"," the"," and"," in"," at"," by"," with")):
        return old
    return raw


def _quality_time(item):
    text,score=item.row[4:]
    body=split_speaker(text)[2]
    if item.face.incomplete:
        return .23
    if item.face.slots or item.face.role:
        return .075
    if score<.84:
        return .26
    if body.strip(" .?!").lower() in TERMS:
        return .066 if len(body)>=4 else .10
    if body.endswith(END) and " " in body and score>=.91:
        return .067
    if HAN.search(body):
        if score>=.9 and (body.endswith(END) or chinese_label(body)):
            return .067
        return .13 if len(body)>4 else .17
    if len(body)<=5 or len(body.split())==1:
        return .18
    return .145


def _sentence_prefix(text):
    if HAN.search(text):
        end=max(text.rfind(mark) for mark in '。？！')
        if end>=3:
            return text[:end+1]
    matches=list(re.finditer(r"""(?:[.!?]+["']?)(?=\s+[A-Z]|$)""",text))
    for m in reversed(matches):
        prefix=text[:m.end()]
        if len(prefix)>8 and not re.search(r"\b(?:Dr|Mr|Mrs|Ms|St|Capt|etc|[A-Z])\.$",prefix):
            return prefix
    return ""


@dataclass
class Slot:
    # good survives a sustained occlusion even if a teal fragment is shown.
    sample: Reading
    since: float
    due: float
    good: Reading | None = None
    shown: Reading | None = None
    absent: float | None = None
    motion_since: float | None = None
    moving: Reading | None = None
    growing: bool = False
    obscured: bool = False
    stamp: tuple | None = None
    cut_since: float | None = None
    layout_since: float | None = None

    @property
    def ref(self):
        return self.good or self.sample

    def missing(self,now):
        if self.good is None:
            self.due=INF
            self.absent=now
            return
        if self.absent is None:
            self.absent=now
        self.motion_since=self.moving=None
        self.layout_since=None
        self.obscured=True
        self.due=self.absent+HOLD if self.shown is not None else self.absent+2.0
        if self.due<=now:
            self.shown=None
            self.due=self.absent+2.0

    def observe(self,cand,now,stamp):
        old=self.ref
        before=self.sample
        a,b=key(old.row[4]),key(cand.row[4])
        prev=key(before.row[4])
        # A different speaker can say the exact same line. Treat the shorter
        # read as a dropped prefix only if the surviving name is unchanged.
        old_name,old_role,_=split_speaker(old.row[4])
        name,role,_=split_speaker(cand.row[4])
        same_body=bool(old_role and body_key(old.row[4])==body_key(cand.row[4])
                       and (not name or name==old_name) and (not role or role==old_role))
        # An unchanged caption at a slightly different OCR origin is immutable.
        if (self.good and (a==b or (same_body and len(b)<=len(a))) and
                cand.face.byline==old.face.byline and cand.face.owner==old.face.owner):
            self.absent=None
            self.obscured=False
            self.growing=False
            self.shown=self.good
            self.sample=self.good
            self.due=INF
            if (self.good.face.incomplete!=cand.face.incomplete or
                self.good.face.obscured!=cand.face.obscured):
                if self.cut_since is None:
                    self.cut_since=now
                    self.stamp=stamp
                self.due=self.cut_since+(HOLD if cand.face.incomplete else .075)
                if now>=self.due:
                    self.good=self.sample=self.shown=Reading(self.good.row,
                        replace(self.good.face,incomplete=cand.face.incomplete,obscured=cand.face.obscured,
                                avoid=cand.face.avoid))
                    self.cut_since=None
                    self.due=INF
            else:
                self.cut_since=None
            # A new window can occupy the translated margin without changing
            # one character of the original. Preserve the label for a short
            # interruption, then reflow using the cached translation.
            if (self.good.face.slots and cand.face.slots and
                    self.good.face.avoid!=cand.face.avoid):
                if self.layout_since is None:
                    self.layout_since=now
                    self.stamp=stamp
                if now>=self.layout_since+HOLD:
                    self.good=self.shown=self.sample=Reading(self.good.row,
                        replace(self.good.face,avoid=cand.face.avoid))
                    self.layout_since=None
                else:
                    self.due=min(self.due,self.layout_since+HOLD)
            else:
                self.layout_since=None
            x,y,w,h=_box(self.good)
            l,t,c,d=_box(cand)
            stepped=(abs(t-y)>max(9,min(h,38)*.5) or
                     (abs(l-x)>max(14,h*.76) and abs(l+c/2-x-w/2)>max(14,h*.76)))
            if stepped and a==b:
                if self.moving is None or max(abs(j-k) for j,k in zip(_box(self.moving)[:2],(l,t)))>max(6,h*.32):
                    self.moving=cand
                    self.motion_since=now
                    self.stamp=stamp
                self.due=min(self.due,self.motion_since+MOVE)
                if now>=self.motion_since+MOVE:
                    face=cand.face if cand.face.slots else self.good.face
                    dims=(c,d) if face.slots else (w,h)
                    self.good=self.shown=self.sample=Reading((l,t,*dims,*self.good.row[4:]),face)
                    self.moving=self.motion_since=None
                    self.due=INF
            else:
                self.motion_since=self.moving=None
            return
        self.motion_since=self.moving=self.cut_since=self.layout_since=None
        part=bool(self.good and _part(old,cand))
        if part:
            if self.absent is None:
                self.absent=now
            if not self.obscured or b!=prev:
                self.since=now
                self.stamp=stamp
            self.sample=cand
            self.obscured=True
            self.growing=False
            if self.shown and self.shown.face.incomplete and b==prev:
                self.due=INF
                return
            self.due=max(self.absent+HOLD,self.since+.20)
            dim=replace(old.face,incomplete=True,obscured=True,avoid=cand.face.avoid)
            if now>=self.absent+HOLD and now<self.due and self.shown==old and a.startswith(b):
                self.shown=Reading(old.row,dim)
            if now>=self.due:
                body=split_speaker(cand.row[4])[2]
                # A window can hide "do not" and leave a perfectly valid,
                # opposite instruction. A genuine change at the same anchor
                # already took the _changed_value path above.
                old_negations=_meaning(old.row[4])[2]
                lost_negative=old_negations and len(_meaning(cand.row[4])[2])<len(old_negations)
                # Do not hallucinate a sentence from a trailing half-word.
                if (HAN.search(body) and (len(b)>=3 or lost_negative)) or (lost_negative and len(body.split())>=2 and len(b)>=6):
                    self.shown=Reading(old.row,dim)
                elif a.startswith(b) and len(body.split())>=3 and len(body)>=13:
                    prefix=_prefix(old.row[4],cand.row[4])
                    self.shown=Reading((*old.row[:4],prefix,old.row[5]),dim)
                elif body.strip(" .?!").lower() in TERMS and body.endswith(END):
                    self.shown=Reading((*old.row[:4],body,old.row[5]),dim)
                else:
                    self.shown=None
                self.due=INF
            return
        changed=(prev!=b or before.face.byline!=cand.face.byline or before.face.owner!=cand.face.owner
                 or self.absent is not None or self.obscured)
        self.absent=None
        self.obscured=False
        if changed:
            self.growing=bool(len(prev)>=2 and len(b)>len(prev) and
                              (b.startswith(prev) or (len(prev)>8 and b.startswith(prev[:-2]))))
            self.sample=cand
            self.since=now
            self.stamp=stamp
        elif cand.row[5]>self.sample.row[5] or cand.row[4].endswith(END):
            self.sample=cand
        wait=_quality_time(self.sample)
        if (self.good and not self.growing and not self.sample.face.incomplete and
            not self.sample.face.slots and self.sample.row[5]>=.91 and
            len(b)>9 and self.sample.row[4].endswith(END) and not
            (b.startswith(a) or a.startswith(b))):
            # Strong, complete dialogue can replace a different sentence
            # quickly. Growing, occluded and near-identical reads still wait.
            wait=.038
        value_change=self.good and _changed_value(old,cand)
        if value_change:
            self.growing=False
            wait=min(wait,.105)
        elif self.good and _similar(a,b):
            # Do not suppress real count changes, hotkeys or negation.
            near=_meaning(old.row[4])[1:]==_meaning(cand.row[4])[1:]
            if near: wait=max(.41,wait)
        if self.growing:
            full=_sentence_prefix(self.sample.row[4])
            if full and self.good and key(full)==key(self.good.row[4]):
                full=""
            if full and len(full)<len(self.sample.row[4]):
                # An entire earlier sentence is ready while the next types out.
                self.good=self.shown=Reading((*cand.row[:4],full,cand.row[5]),replace(cand.face,typing=True))
            if not self.sample.row[4].endswith(END):
                wait=max(TYPE_PAUSE,wait)
        if self.good and not self.growing and not self.good.face.slots:
            # A small foreign label covering the middle of a sentence is weak
            # evidence for a replacement. A complete new sentence is stronger.
            if (len(a)>12 and cand.row[2]<old.row[2]*.62 and len(b)<len(a)*.6
                    and not cand.row[4].endswith(END)):
                wait=max(HOLD,wait)
        self.due=self.since+wait
        if now>=self.due:
            new=_at(self.sample,self.good) if self.good else self.sample
            if self.growing and not new.face.slots and not new.face.incomplete:
                new=Reading(new.row,replace(new.face,typing=True))
            self.good=self.shown=self.sample=new
            self.growing=False
            self.due=INF


class Stabilizer:
    """Match whole lines geometrically, then confirm changes with monotonic time."""
    def __init__(self):
        self.slots=[]
        self.current=[]
        self.deadline=INF
        self.last=()
        self.stamp=None

    def clear(self):
        self.__init__()

    def update(self,readings,now,stamp=None):
        # A stationary DXGI desktop has no more frames. Timers must still
        # confirm its first caption and remove missing text after HOLD.
        if readings is None and now<self.deadline:
            return None
        if readings is not None:
            self.current=list(readings)
        rows=self.current
        matches={}
        taken=set()
        edges=[]
        for i,slot in enumerate(self.slots):
            ref=slot.ref
            a=key(ref.row[4])
            for j,item in enumerate(rows):
                b=key(item.row[4])
                same=a==b
                over=_overlap(ref,item) or _overlap(slot.sample,item)
                if not over and not same:
                    continue
                if not over and not slot.good:
                    continue
                x,y,w,h=_box(ref)
                l,t,c,d=_box(item)
                distance=abs(x-l)+abs(y-t)*2+abs(w-c)*.35
                score=(0 if same and over else 1 if same else
                       2 if key(slot.sample.row[4])==b else 3 if _part(ref,item)
                       else 4 if a.startswith(b) or b.startswith(a) else 5)
                # Prefer a longer surviving fragment to a single name.
                edges.append((score,distance-.25*c,i,j))
        for _,_,i,j in sorted(edges):
            if i not in matches and j not in taken:
                matches[i]=j
                taken.add(j)
        retained=[]
        changed_stamps=[]
        for i,slot in enumerate(self.slots):
            previous=slot.shown
            if i in matches:
                slot.observe(rows[matches[i]],now,stamp)
            else:
                slot.missing(now)
                if not slot.good or now-slot.absent>=2.:
                    continue
            if previous!=slot.shown and slot.shown and slot.stamp:
                changed_stamps.append(slot.stamp)
            retained.append(slot)
        for j,item in enumerate(rows):
            if j in taken:
                continue
            # Split OCR boxes cannot independently replace a known whole line.
            if any(slot.good and _overlap(slot.good,item) and
                   (_part(slot.good,item) or slot.obscured or key(slot.good.row[4])==key(item.row[4]))
                   for slot in retained):
                continue
            retained.append(Slot(item,now,now+_quality_time(item),stamp=stamp))
        self.slots=retained
        self.deadline=min((s.due for s in retained),default=INF)
        # OCR may change a paragraph into individual rows or vice versa.
        # Retire the superseded layout as one unit as soon as the new
        # text is confirmed. A real omission still gets its normal hold.
        confirmed=[s.shown for s in retained if s.shown and s.absent is None]
        visible=[]
        for slot in retained:
            item=slot.shown
            if not item:
                continue
            if slot.absent is not None and confirmed:
                a=key(item.row[4])
                if any(same_place(item.row,fresh.row) and
                       (a==key(fresh.row[4]) or
                        (min(len(a),len(key(fresh.row[4])))>=4 and
                         (a in key(fresh.row[4]) or key(fresh.row[4]) in a)))
                       for fresh in confirmed):
                    slot.shown=None
                    continue
            visible.append(item)
        visible=tuple(visible)
        if visible==self.last:
            return None
        self.last=visible
        self.stamp=min(changed_stamps,default=stamp)
        return list(visible)
