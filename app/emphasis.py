"""Recover simple emphasis on English word runs from the existing OCR crop."""
from __future__ import annotations
from dataclasses import dataclass
import re

import cv2
import numpy as np

from .language import TERMS


@dataclass(frozen=True,slots=True)
class Emphasis:
    source: str
    bold: bool=False
    italic: bool=False
    underline: bool=False
    color: tuple | None=None
    target: str=""


def _shear_score(word):
    # Upright letter stems form long vertical runs. Deskewing real italic
    # letters increases the concentration of this projection.
    h,w=word.shape
    def energy(slope):
        offset=round(h*.32)
        transform=np.float32([[1,slope,offset-slope*h/2],[0,1,0]])
        upright=cv2.warpAffine(word,transform,(w+2*offset,h),flags=cv2.INTER_NEAREST)
        counts=cv2.reduce(upright,0,cv2.REDUCE_SUM,dtype=cv2.CV_32S).ravel()
        return float(counts@counts)
    return energy(.21)/max(1.,energy(0),energy(-.21))


def _runs(binary):
    active=binary.any(axis=0)
    edge=np.flatnonzero(np.diff(np.r_[False,active,False].astype(np.int8)))
    return list(zip(edge[::2].tolist(),edge[1::2].tolist()))


def _split(mask,n):
    letters=_runs(mask)
    if not letters:
        return []
    if n>len(letters):
        return []
    gaps=[(b[0]-a[1],(b[0]+a[1])//2) for a,b in zip(letters,letters[1:])]
    breaks=sorted(gaps,reverse=True)[:n-1]
    if breaks and breaks[-1][0]<max(2,mask.shape[0]*.095):
        return []
    cuts=[0,*sorted(mid for _,mid in breaks),mask.shape[1]]
    return list(zip(cuts,cuts[1:]))


def measure(text,tile,mask,top,bottom,*,reading=True):
    """Return confident style changes only. Ambiguous runs remain unstyled."""
    words=text.split()
    height=bottom-top
    if not (2<=len(words)<=55 and height>=11 and mask.shape[1]>=75):
        return ()
    ink=np.ascontiguousarray(mask[top:bottom],dtype=np.uint8)
    rgb=tile[top:bottom]
    edges=_split(ink,len(words))
    if not edges:
        return ()
    tokens=[]
    for raw,(a,b) in zip(words,edges):
        token=raw.strip(".,;:!?()[]{}<>'\"“”")
        glyphs=ink[:,a:b]
        cols=np.flatnonzero(glyphs.any(axis=0))
        if not len(cols):
            continue
        l,r=a+int(cols[0]),a+int(cols[-1])+1
        if r-l<3 or len(token)<2:
            continue
        region=ink[:,l:r]
        if len(token)>=3 and not .14<(r-l)/height/len(token)<1.46:
            # A misplaced gap can apply emphasis to its neighbour.
            return ()
        underline=bool(region[int(height*.78):].sum(axis=1).max()>=(r-l)*.87)
        core=region[:max(1,round(height*.8))] if underline else region
        area=cv2.countNonZero(core)
        if area<6:
            continue
        inside=cv2.countNonZero(cv2.erode(core,np.ones((3,3),np.uint8)))
        weight=area/max(1,area-inside)
        slant=_shear_score(core) if reading and len(token)>=3 and core.shape[1]>=height else 1.
        # Restrict hue measurement to vivid pixels. Ordinary anti-aliasing is
        # not evidence of a link or a highlighted word.
        colors=rgb[:,l:r][region!=0]
        vivid=colors.max(axis=1)-colors.min(axis=1)>63
        color=None
        if np.count_nonzero(vivid)>len(colors)*.58:
            color=tuple(int(v) for v in np.median(colors[vivid],axis=0)[::-1])
        tokens.append((token,weight,slant,underline,color))
    if len(tokens)<2:
        return ()
    normal=float(np.median([x[1] for x in tokens]))
    plain=float(np.median([x[2] for x in tokens]))
    different=sum(bool(x[4]) for x in tokens)<=len(tokens)*.55
    emphasis=[]
    for token,weight,slant,underline,color in tokens:
        if len(token)<3 or not re.search("[A-Za-z]",token):
            continue
        bold=weight>max(1.23,normal*1.22) and not underline
        italic=slant>max(1.17,1.12*plain)
        color=color if different else None
        if bold or italic or underline or color:
            emphasis.append(Emphasis(token,bold,italic,underline,color))
    return tuple(emphasis)


def translated_word(style,text):
    """Never select by relative character index after a language change."""
    for token in (style.source,TERMS.get(style.source.casefold()),style.target):
        if not token:
            continue
        idx=text.casefold().find(token.casefold())
        if idx>=0 and text.casefold().count(token.casefold())==1:
            return idx,idx+len(token)
    return None
