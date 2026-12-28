"""Local reading order and roles for forums, comment threads and chat logs."""
from __future__ import annotations

from dataclasses import dataclass
from collections import OrderedDict
import re
from statistics import median

from .language import TERMS, ROLES, meaningful


# Each entry is (on light paper, on dark paper). The author marker is shared
# between posts. Neighbouring roots and replies have distinct pairs of inks.
PALETTE = {
    "author": ((164, 89, 9), (255, 199, 104)),
    "post":   ((29, 74, 149), (151, 201, 255)),
    "next":   ((18, 105, 68), (145, 227, 174)),
    "reply":  ((106, 54, 155), (211, 172, 255)),
    "nested": ((155, 49, 102), (255, 169, 204)),
    "indigo": ((68, 69, 157), (167, 175, 255)),
    "coral":  ((158, 61, 43), (255, 168, 136)),
    "lake":   ((17, 94, 123), (122, 214, 243)),
    "olive":  ((85, 102, 27), (197, 222, 133)),
    "quote":  ((74, 95, 117), (175, 197, 217)),
    "action": ((90, 96, 113), (190, 194, 209)),
}


def dark_paper(rgb):
    return rgb is None or .2126*rgb[0]+.7152*rgb[1]+.0722*rgb[2] < 140


def tone(role, paper):
    return PALETTE[role][dark_paper(paper)]


class SpeakerColors:
    """Stable within a capture session, including scrolls and dark mode changes."""
    choices=("post","next","reply","nested","lake","coral","indigo","olive")

    def __init__(self):
        self.assigned=OrderedDict()

    def for_person(self,identity,role,paper):
        if not identity or role not in self.choices:
            return tone(role,paper)
        if identity in self.assigned:
            pick=self.assigned.pop(identity)
        else:
            recent=list(self.assigned.values())[-7:]
            priority=(role,)+tuple(s for s in self.choices if s!=role)
            pick=next(s for s in priority if s not in recent)
        self.assigned[identity]=pick
        if len(self.assigned)>128:
            self.assigned.popitem(last=False)
        return tone(pick,paper)


def identity_of(name):
    token=name.rsplit(" @",1)[-1].casefold().strip()
    return re.sub(r"^(?:u/|@)","",token).strip()


_TIME = re.compile(
    r"(?ix)(?:\b(?:just\s*now|today|yesterday)(?:\s+at)?\s*)?"
    r"(?:\b\d{1,2}:\d{2}(?:\s*[ap]m)?|\b\d+\s*(?:seconds?|secs?|minutes?|mins?|"
    r"hours?|hrs?|days?|weeks?|months?|years?|[smhdwy])(?:\s*ago)?\b|"
    r"\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\s+\d{1,2}\b|"
    r"\b(?:yesterday|just\s*now)\b|\d+\s*(?:分钟|分鐘|小時|小时|天)前)")
_HANDLE = re.compile(r"(?i)(?:u/|@)[\w.-]{2,32}$")
_INLINE = re.compile(r"^((?:u/|@)?[A-Za-z][\w.-]{1,26}):\s*(.{4,})$")
_ACTION = re.compile(
    r"(?i)^(?:[·•|/ .\d:+-]*\b(?:like[sd]?|reply|replies|replying|share|report|award|"
    r"upvote|downvote|save|edit|comments?|follow|quote|views?|retweet|repost)\b[·•|/ .\d:+-]*)+$")
_REPLY = re.compile(r"(?i)^(?:reply(?:ing)? to|in reply to|responding to|回复)\s+@?([\w.-]+)")
_QUOTE = re.compile(r"^(?:[>|»❯]\s*|[“\"])(.+)")
_SEPARATORS = " \t|.•·-–—,:"
_KNOWN_HEADINGS = {"posted by", "last updated", "last seen", "last played", "time", "updated",
                   "last modified", "edited", "last reply", "expires in", "ends in", "expires",
                   "time left","time remaining","remaining time","cooldown","elapsed","duration","timer",
                   "剩余时间","剩餘時間","時間剩餘","时间剩余","倒计时","倒計時","时间","時間","剩余","计时","冷却"}


@dataclass(frozen=True, slots=True)
class Part:
    role: str
    group: int
    name: str = ""
    body: str = ""


def _author(value):
    s = value.strip(_SEPARATORS)
    s = re.sub(r"(?i)^(?:posted by|by)\s+", "", s)
    s = re.sub(r"(?i)[•·| ]+(?:op|author|moderator|mod|edited|pinned|verified)$", "", s)
    if len(s)>40 or s.casefold() in _KNOWN_HEADINGS or s.casefold() in ROLES:
        return ""
    if _HANDLE.fullmatch(s) or re.fullmatch(r"[\w@.-]+(?:\s+@[\w.-]+)?(?:#\d+)?",s) and not s.isdigit():
        return s
    if re.fullmatch(r"[\w.'-]+(?: [\w.'-]+){1,2}",s) and (
            s.istitle() or "_" in s or s[0].isupper() and len(s.split())==2):
        return s
    return ""


def detect(rows, inks, accept=meaningful):
    """Return per-row semantic partitions. Weak clues need repeated evidence.

    Work on the unfiltered OCR rows so a username or timestamp need never go
    through the translator. Compare x coordinates as well as reading order to
    keep independent sidebars and adjacent columns out of a thread.
    """
    if len(rows) < 2:
        return {}
    headers, actions, metadata, inline, weak = {}, set(), set(), {}, {}
    for i,r in enumerate(rows):
        x,y,w,h,s,p = r
        if p<.73:
            continue
        if _ACTION.fullmatch(s) or _REPLY.match(s) or re.fullmatch(r"(?:点赞|转发|收藏|分享|回复|举报|评论)(?:\s*\d+)?",s):
            actions.add(i)
            continue
        stamp = _TIME.search(s)
        if stamp:
            if s[:stamp.start()].strip(_SEPARATORS).casefold() in _KNOWN_HEADINGS:
                continue
            name = _author(s[:stamp.start()])
            if name:
                headers[i] = name
            elif not s[:stamp.start()].strip(_SEPARATORS):
                # A different colour often causes the timestamp to split off.
                prev = [j for j in range(max(0,i-6),min(len(rows),i+7)) if j!=i and
                        0 < x-rows[j][0] < 23*h and -.7*h < x-rows[j][0]-rows[j][2] < 4*h and
                        abs(rows[j][1]+rows[j][3]/2-y-h/2)<.65*h and _author(rows[j][4])]
                if prev:
                    j=max(prev,key=lambda a:rows[a][0])
                    headers[j]=_author(rows[j][4])
                    metadata.add(i)
            continue
        if _HANDLE.fullmatch(s) or re.fullmatch(r"\w{2,22}\s+@[\w.-]+",s):
            headers[i]=s
            continue
        m=_INLINE.fullmatch(s)
        if m and m[1].lower() not in TERMS and accept(m[2]):
            inline[i]=m[1]
            continue
        # A compact, visually distinct name followed by ordinary text. Never
        # identify a short answer as a name just from its length.
        if (_author(s) and s.lower() not in TERMS and s.lower() not in
                {"yes","no","ok","thanks","thank you","sure","great","nice","wow","cool","hello"}):
            weak[i]=s
    for i in tuple(weak):
        if i in headers:
            continue
        x,y,w,h,s,p=rows[i]
        j=next((k for k in range(i+1,min(i+7,len(rows))) if
                abs(rows[k][0]-x)<1.25*h and .75*h < rows[k][1]-y < 2.7*h),None)
        if j is None or j in headers or j in actions or not accept(rows[j][4]):
            del weak[i]
            continue
        a,b=inks.get(rows[i]),inks.get(rows[j])
        distinctive = (a and b and (a.density>b.density*1.32 or
                       max(abs(u-v) for u,v in zip(a.color,b.color))>42))
        if not (("_" in s or re.search(r"[a-z][A-Z]|\w\d",s)) or distinctive and len(s.split())==1):
            del weak[i]
    if len(inline)>=2 or headers or actions:
        headers.update(inline)
    if len(weak)>=2 and (headers or actions or sum(not accept(v) for v in weak.values())>=2):
        headers.update(weak)
    if not headers:
        return {}
    if (len(headers)==1 and not actions and not metadata and not any(
            _HANDLE.fullmatch(s) or re.search(r"(?i)(?:\d:\d{2}|ago\b|yesterday|just now)",rows[i][4])
            for i,s in headers.items())):
        return {}
    result={}
    typical=median(rows[j][3] for j in headers)
    tracks=[]
    # Build independent timelines from aligned author columns; indentation is
    # relative to the root in this column, not the left edge of the display.
    for i in sorted(headers, key=lambda j:rows[j][0]):
        for lane in tracks:
            if rows[i][0]-rows[lane[0]][0] <= max(72,typical*7.0):
                lane.append(i)
                break
        else:
            tracks.append([i])
    for lane in tracks:
        lane.sort()
        base=min(rows[i][0] for i in lane)
        root_index=0
        for k,i in enumerate(lane):
            x,y,w,h,s,p=rows[i]
            stop=lane[k+1] if k+1<len(lane) else len(rows)
            nested=x-base>max(13,typical*.85)
            role="nested" if x-base>3.6*typical else "reply" if nested else ("next" if root_index%2 else "post")
            if not nested:
                root_index+=1
            name=headers[i]
            if i in inline:
                result[rows[i]]=Part(role,i,name,_INLINE.fullmatch(s)[2])
            else:
                result[rows[i]]=Part("author",i,name)
            last_bottom=y+h
            ended=False
            for j in range(i+1,stop):
                a,b,c,d,t,q=rows[j]
                if b-last_bottom>max(48,typical*2.45):
                    break
                if (j in headers or j in metadata or b<y+.6*h or
                    a-x < -max(16,typical*1.2) or a-x > max(56,typical*2.8)):
                    continue
                if _REPLY.match(t):
                    role="reply" if role!="nested" else role
                    result[rows[j]]=Part("action",i)
                elif j in actions:
                    result[rows[j]]=Part("action",i)
                    ended=True
                elif not ended:
                    quote=_QUOTE.match(t)
                    body=t.lstrip(">»❯| ").strip()
                    kind="quote" if quote or a-x>1.05*typical else role
                    if accept(body):
                        result[rows[j]]=Part(kind,i,body=body)
                last_bottom=max(last_bottom,b+d)
    for i in metadata:
        result[rows[i]]=Part("meta",i)
    return result
