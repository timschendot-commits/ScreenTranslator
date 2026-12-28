"""Chinese and English game text, horizontal lines. CPU-only, with no network access."""
from __future__ import annotations

from collections import OrderedDict
from hashlib import blake2b
from math import sqrt
from pathlib import Path
import re
from typing import NamedTuple

import cv2
import numpy as np
import onnxruntime as ort


_MODELS = Path(__file__).resolve().parents[1] / "assets" / "ocr"
_Box = tuple[int, int, int, int]
Line = tuple[int, int, int, int, str, float]


def _session(filename: str, threads: int) -> ort.InferenceSession:
    options = ort.SessionOptions()
    # Full-screen detector activations may otherwise pin over 100 MiB after
    # the very first frame. Retain the small, hot recognition buffers only.
    options.enable_cpu_mem_arena = "rec" in filename
    options.intra_op_num_threads = threads
    options.inter_op_num_threads = 1
    options.add_session_config_entry("session.intra_op.allow_spinning", "0")
    options.add_session_config_entry("session.inter_op.allow_spinning", "0")
    return ort.InferenceSession(str(_MODELS / filename), options,
                                providers=["CPUExecutionProvider"])


def _join(boxes: list[_Box], gap=1.65) -> list[_Box]:
    """Merge fragments of a line, keeping distant menu columns separate."""
    lines = []
    for x, y, w, h in sorted(boxes):
        for i in range(len(lines) - 1, -1, -1):
            a, b, u, v = lines[i]
            if (x - a - u <= gap * min(v, h)
                    and max(v, h) <= 1.9 * min(v, h)
                    and abs((2*y + h) - (2*b + v)) <= 0.8 * min(v, h)):
                top = min(b, y)
                lines[i] = a, top, max(a + u, x + w) - a, max(b + v, y + h) - top
                break
        else:
            lines.append((x, y, w, h))
    return sorted(lines, key=lambda box: (box[1], box[0]))


class _Window(NamedTuple):
    left: int
    top: int
    right: int
    bottom: int


def _flat(strip):
    """Check every native pixel, even strokes missed between preview samples."""
    if not strip.size:
        return True
    colour=tuple(map(int,strip[0,0,:3]))
    lo=tuple(v-5 for v in colour)
    hi=tuple(v+5 for v in colour)
    if strip.shape[2]==4:
        lo+= (0,)
        hi+= (255,)
    return cv2.countNonZero(cv2.inRange(strip,lo,hi))==strip.shape[0]*strip.shape[1]


def _text_window(frame,mask):
    # Small type can disappear if a narrow article and a lot of empty paper
    # share a 4K frame. Only trim margins proven empty at native resolution.
    h,w=frame.shape[:2]
    if w*h<=2_500_000:
        return None
    dh,dw=mask.shape
    x,y,a,b=cv2.boundingRect(mask)
    l,t=max(0,round(x*w/(dw+1))-32),max(0,round(y*h/dh)-32)
    r,d=min(w,round((x+a+1)*w/(dw+1))+32),min(h,round((y+b)*h/dh)+32)
    if r-l<256 or d-t<80:
        return None
    # A wide document is still a page. Keep the detector's larger page
    # budget instead of switching to the single-subtitle-strip path.
    if 4*(d-t)<r-l<=4*h:
        wanted=(r-l+3)//4
        t=max(0,min(h-wanted,(t+d-wanted)//2))
        d=t+wanted
    if (r-l)*(d-t)>.58*w*h:
        return None
    if all(_flat(strip) for strip in (frame[:t],frame[d:],frame[t:d,:l],frame[t:d,r:])):
        return _Window(l,t,r,d)
    return None


def _compact(frame):
    """Pack sparse UI at a readable scale before running the neural detector.

    A whole dual-monitor desktop shrunk to 1280 can lose a 16 px label.
    Text-like islands are proposals only. Photographs, dense pages or any
    significant unaccounted detail go through the regular detector.
    """
    h,w=frame.shape[:2]
    if w<1440 or h<660 or w*h<1_500_000:
        return None
    step=max(2,min(4,round(sqrt(w*h/1_650_000))))
    dw,dh=w//step,h//step
    gray=cv2.cvtColor(cv2.resize(frame,(dw,dh)),cv2.COLOR_BGR2GRAY)
    mask=cv2.threshold(cv2.absdiff(gray[:,1:],gray[:,:-1]),22,255,cv2.THRESH_BINARY)[1]
    count=cv2.countNonZero(mask)
    if not 32<count<mask.size*.08:
        return None
    return _pack(frame,mask,count,step) or _text_window(frame,mask)


def _pack(frame,mask,count,step):
    h,w=frame.shape[:2]
    dh,dw=mask.shape[0],mask.shape[1]+1
    kernel=cv2.getStructuringElement(cv2.MORPH_RECT,(2*(12//step)+1,3))
    merged=cv2.dilate(mask,kernel)
    contours=cv2.findContours(merged,cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_SIMPLE)[0]
    if len(contours)>380:
        return None
    sx,sy=w/dw,h/dh
    proposals=[]
    covered=0
    for contour in contours:
        x,y,a,b=cv2.boundingRect(contour)
        if b>80 and a<=20:
            # A vertical monitor seam is not a missing column of characters.
            count-=cv2.countNonZero(mask[y:y+b,x:x+a])
            continue
        if not 5<=b<=80 or a<max(12,b):
            continue
        strength=cv2.countNonZero(mask[y:y+b,x:x+a])
        if strength<max(9,a*b*.043):
            continue
        covered+=strength
        pad=round(.28*b)
        l,t=max(0,round(x*sx)),max(0,round((y-pad)*sy))
        rw=min(w,round((x+a+1)*sx))-l
        rh=min(h,round((y+b+pad)*sy))-t
        scale=min(1.,35/rh)
        proposals.append((l,t,rw,rh,max(16,round(rw*scale)),round(rh*scale)))
    if not 1<=len(proposals)<=70 or covered<count*.92:
        return None
    margin=10
    width=max(280 if len(proposals)<4 else 720,max(k[4] for k in proposals)+2*margin)
    if width>1232:
        return None
    # Pack similar heights together. Each cell records both coordinate
    # systems so recognition still uses the original, full-resolution ink.
    u=v=margin
    height=0
    cells=[]
    for x,y,a,b,r,s in sorted(proposals,key=lambda k:(-k[5],-k[4])):
        if u+r+margin>width:
            u,v=margin,height+margin
        height=max(height,v+s)
        cells.append((x,y,a,b,r,s,u,v))
        u+=r+margin*2
    if width*(height+margin)>390_000:
        return None
    image=np.full((height+margin,width,frame.shape[2]),128,np.uint8)
    for x,y,a,b,r,s,u,v in cells:
        image[v:v+s,u:u+r]=cv2.resize(frame[y:y+b,x:x+a],(r,s))
    return image,cells


def _restore(boxes,cells):
    original=[]
    used=set()
    for left,top,w,h in boxes:
        for i,(x,y,a,b,r,s,u,v) in enumerate(cells):
            if u<=left+w//2<u+r and v<=top+h//2<v+s:
                if left<u-12 or left+w>u+r+12:
                    return None
                ax=x+round(max(0,left-u)*a/r)
                ay=y+round(max(0,top-v)*b/s)
                ex=x+round(min(r,left+w-u)*a/r)
                ey=y+round(min(s,top+h-v)*b/s)
                if ey-ay>=8 and ex-ax>=4:
                    original.append((ax,ay,ex-ax,ey-ay))
                    used.add(i)
                break
    if len(used)<len(cells)*.7:
        return None
    # Unlike the detector cores these boxes already include margins.
    return _join(original,gap=.40)


class OCR:
    """Create once per OCR worker. Coordinates are local to the supplied frame."""

    def __init__(self, threads: int = 3, *, boundaries=False):
        self.boundaries = boundaries
        ort.disable_telemetry_events()
        self._det = _session("PP-OCRv6_det_tiny.onnx", threads)
        self._rec = _session("PP-OCRv6_rec_tiny.onnx", threads)
        alphabet = self._rec.get_modelmeta().custom_metadata_map["character"]
        self._chars = ["", *alphabet.splitlines(), " "]
        self._cache = OrderedDict()

    def _detect(self, frame: np.ndarray, detailed=False) -> list[_Box]:
        packed=_compact(frame)
        if isinstance(packed,_Window):
            l,t,r,d=packed
            boxes=self._detect_cores(frame[t:d,l:r],detailed)
            return [(x+l,y+t,w,h) for x,y,w,h in boxes]
        if packed is not None:
            image,cells=packed
            boxes=_restore(self._detect_cores(image,False),cells)
            if boxes is not None:
                return boxes
        return self._detect_cores(frame,detailed)

    def _detect_cores(self, frame: np.ndarray, detailed=False) -> list[_Box]:
        h, w = frame.shape[:2]
        # A changed subtitle strip needs far fewer detector pixels than an
        # entire desktop. Keep its text at native resolution for recognition.
        budget, limit = (132_000, 992) if w > 4 * h else (896 * 504, 1280)
        if detailed:
            budget,limit=(294_912,1472) if w>4*h else (1280*800,1728)
        scale = min(1.25, limit / max(w, h), sqrt(budget / (w * h)))
        dw = max(32, round(w * scale / 32) * 32)
        dh = max(32, round(h * scale / 32) * 32)
        small = cv2.resize(frame, (dw, dh), interpolation=cv2.INTER_LINEAR)
        if small.shape[2] == 4:
            small = cv2.cvtColor(small, cv2.COLOR_BGRA2BGR)
        blob = cv2.dnn.blobFromImage(small, 1 / 255, mean=(123.675, 116.28, 103.53))
        blob[0] *= np.array((1 / .229, 1 / .224, 1 / .225), np.float32)[:, None, None]
        heat = self._det.run(None, {"x": blob})[0][0, 0]
        contours = cv2.findContours((heat > .30).astype(np.uint8),
                                    cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0]
        boxes = []
        for contour in contours:
            x, y, a, b = cv2.boundingRect(contour)
            if b < 3 or a < max(5, b * .85):
                continue
            if cv2.mean(heat[y:y+b, x:x+a])[0] < .46:
                continue
            boxes.append((x, y, a, b))
        # Bound worst-case work in visually noisy scenes.
        max_components=152 if detailed else 80
        if len(boxes) > max_components:
            boxes = sorted(boxes, key=lambda r: r[2] * r[3], reverse=True)[:max_components]
        result = []
        for x, y, a, b in _join(boxes):
            # The DB map marks text cores. Restore margins for ascenders,
            # descenders and punctuation before cropping at native resolution.
            dx, dy = b * .82, b * .45
            x1 = max(0, round((x - dx) * w / dw))
            x2 = min(w, round((x + a + dx) * w / dw))
            y1 = max(0, round((y - dy) * h / dh))
            y2 = min(h, round((y + b + dy) * h / dh))
            if y2 - y1 >= 8:
                result.append((x1, y1, x2 - x1, y2 - y1))
        return result

    def _recognize(self, tile: np.ndarray) -> tuple[str, float]:
        h, w = tile.shape[:2]
        width = min(1792, max(64, round(48 * w / h / 8) * 8))
        resized = cv2.resize(tile, (width, 48))
        if resized.shape[2] == 4:
            resized = cv2.cvtColor(resized, cv2.COLOR_BGRA2BGR)
        # No screenshot data is held between calls. A single changing counter
        # still invalidates its line, regardless of the total number of pixels.
        key = blake2b(resized, digest_size=16).digest()
        if key in self._cache:
            self._cache.move_to_end(key)
            return self._cache[key]
        blob = cv2.dnn.blobFromImage(resized, 1 / 127.5, mean=(127.5,) * 3)
        scores = self._rec.run(None, {"x": blob})[0][0]
        # Greedy CTC. Collapse repeated emissions before removing blank IDs.
        ids = scores.argmax(axis=1)
        keep = ids != 0
        keep[1:] &= ids[1:] != ids[:-1]
        text = "".join(self._chars[i] for i in ids[keep]).strip()
        confidence = float(scores[keep, ids[keep]].mean()) if text else 0.
        self._cache[key] = text, confidence
        if len(self._cache) > 256:
            self._cache.popitem(last=False)
        return text, confidence

    def read(self, frame: np.ndarray, *, reuse=None, detailed=False, current=None) -> list[Line]:
        """Return (left, top, width, height, recognized text, confidence) tuples."""
        if frame.ndim != 3 or frame.shape[2] not in (3, 4) or frame.dtype != np.uint8:
            raise ValueError("Expected uint8 BGR or BGRA frame")
        if min(frame.shape[:2]) < 8:
            return []
        if current is not None and not current():
            return []
        lines = []
        for x, y, w, h in self._detect(frame,detailed):
            # A scroll or focus switch invalidates the entire batch. Stop
            # before recognizing another line instead of finishing a page.
            if current is not None and not current():
                return []
            if reuse is not None:
                cached=reuse(x,y,w,h)
                if cached is not None:
                    lines.append(cached)
                    continue
            text, score = self._recognize(frame[y:y+h, x:x+w])
            if score >= .67 and ((self.boundaries and score>.94 and text in ("是","否","好")) or
                    len(text) >= 2 and (re.search("[A-Za-z]", text) or
                    (self.boundaries and re.search(r"[\u3040-\u30ff\u3400-\u9fff]|\b\d{1,2}:\d{2}",text)))):
                lines.append((x, y, w, h, text, min(score, 1.)))
        return lines
