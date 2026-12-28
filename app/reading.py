"""Measure real text ink, join prose and preserve emphasis without a second OCR pass."""
from __future__ import annotations

from dataclasses import dataclass, replace
from statistics import median
import re
from typing import NamedTuple

import cv2
import numpy as np

from .capture import Layers
from .language import TERMS, ROLES, clean, english_span, meaningful, split_speaker, wordlike
from .chinese import clean_chinese, meaningful_chinese, label as chinese_label, HAN
from .emphasis import measure
from .social import SpeakerColors, detect, identity_of, tone
from .tracking import Row

RGB = tuple[int,int,int]
IVORY = (248,246,238)
TEAL = (58,210,182)


@dataclass(frozen=True, slots=True)
class Face:
    size: int = 0
    color: RGB = IVORY
    accent: RGB | None = None
    bold: bool = False
    incomplete: bool = False
    # Slots contain the free bands below source lines relative to block top.
    slots: tuple[tuple[int,int], ...] = ()
    links: tuple[tuple[str,RGB], ...] = ()
    paper: RGB | None = None
    column: int = 0
    underline: bool = False
    role: str = ""
    byline: str = ""
    typeface: str = "pixel"
    owner: str = ""
    emphasis: tuple = ()
    obscured: bool = False
    avoid: tuple = ()
    typing: bool = False
    # The occupied ink of each physical line relative to its paragraph.
    # The shorter last line often leaves a useful margin for a callout.
    source_boxes: tuple = ()
    continuation: bool = False


class Reading(NamedTuple):
    row: Row
    face: Face = Face()


@dataclass(slots=True)
class Ink:
    row: Row
    left: int
    top: int
    right: int
    bottom: int
    color: RGB
    accent: RGB | None
    paper: RGB | None
    density: float
    cut: bool
    links: tuple
    underline: bool
    emphasis: tuple = ()
    obscured: bool = False

    @property
    def height(self):
        return self.bottom-self.top


def _mode(bgr):
    if len(bgr)==0:
        return IVORY
    # Bright strokes use the lightest dense color bin. Median values preserve
    # the original hue even when a game moves behind antialiased text.
    bins=bgr.astype(np.int32)//16
    codes=(bins[:,0]<<8)+(bins[:,1]<<4)+bins[:,2]
    rank=np.bincount(codes).argmax()
    return tuple(int(v) for v in np.median(bgr[codes==rank],axis=0)[::-1])


def _ranges(on):
    edges=np.flatnonzero(np.diff(np.r_[False,on,False].astype(np.int8)))
    return list(zip(edges[::2].tolist(),edges[1::2].tolist()))


def _contrast_ends(gray, dark, paper, active):
    """Detect a browser's gradual fade into its close button."""
    if gray.shape[1] < 95:
        return False
    response=(int(paper) - gray.astype(np.int16)) if dark else (gray.astype(np.int16)-int(paper))
    stripe=response.max(axis=0)
    runs=_ranges(np.convolve((stripe>17).astype(np.uint8),np.ones(5,dtype=np.uint8),"same")>0)
    if not runs:
        return False
    x0,x1=runs[-1]
    if len(runs)>1 and x1-x0 < 1.25*gray.shape[0] and x0-runs[-2][1]>.32*gray.shape[0]:
        x0,x1=runs[-2]
    if x1-x0 < 14 or x1<gray.shape[1]*.69:
        return False
    peak=max(24,int(stripe.max()))
    span=min(x1-x0,2*gray.shape[0])
    a,b,c=np.array_split(stripe[x1-span:x1],3)
    start,mid,end=(float(np.max(s)) for s in (a,b,c))
    return start>.57*peak and mid<.92*start and end<.72*mid and end<.52*peak


def _sample(image,row,edges,reading=False):
    x,y,w,h,s,p=row
    fh,fw=image.shape[:2]
    # Add a small margin because the detector occasionally clips descenders.
    d=min(5,max(1,h//9))
    a,b=max(0,x),max(0,y-d)
    tile=image[b:min(fh,y+h+d),a:min(fw,x+w),:3]
    if tile.size==0 or min(tile.shape[:2])<3:
        return Ink(row,x,y,x+w,y+h,IVORY,None,None,.2,True,(),False)
    gray=cv2.cvtColor(tile,cv2.COLOR_BGR2GRAY)
    hist=np.bincount(gray.ravel(),minlength=256)
    bg=int(hist.argmax())
    flat=hist[max(0,bg-8):min(256,bg+9)].sum()/gray.size>.53
    dark=bg>142
    if flat:
        if 65<bg<198:
            dark=hist[:max(0,bg-35)].sum()>hist[min(255,bg+36):].sum()
        mask=(gray < bg-36 if dark else gray>bg+36)
    else:
        k=min(21,max(5,(h//3)|1))
        kernel=cv2.getStructuringElement(cv2.MORPH_RECT,(k,k))
        bright=cv2.morphologyEx(gray,cv2.MORPH_TOPHAT,kernel)
        deep=cv2.morphologyEx(gray,cv2.MORPH_BLACKHAT,kernel)
        dark=(int(np.count_nonzero(deep>70))>2*int(np.count_nonzero(bright>70)) and bg>100)
        magnitude=deep if dark else bright
        mask=(magnitude>=max(27,int(magnitude.max())*.32)) & ((gray<112) if dark else (gray>127))
    if mask.sum()<8:
        return Ink(row,x,y,x+w,y+h,IVORY,None,None,.15,False,(),False)
    ys=np.flatnonzero(mask.sum(axis=1)>=max(1,min(9,w//55)))
    if not len(ys):
        ys=np.flatnonzero(mask.any(axis=1))
    active=np.flatnonzero(mask.any(axis=1))
    bands=np.split(active,np.flatnonzero(np.diff(active)>max(2,h*.13))+1)
    if len(bands)>1:
        # Detector margins can include a sliver of the previous heading.
        # Isolate the stroke band nearest the centre before estimating size.
        mid=y+h/2-b
        band=max(bands,key=lambda g:len(g)-.75*abs((g[0]+g[-1])/2-mid))
        if len(band)>=max(4,len(ys)*.52):
            ys=ys[(ys>=band[0]) & (ys<=band[-1])]
            if not len(ys):
                ys=band
            mask[:int(ys[0])]=False
            mask[int(ys[-1])+1:]=False
    xs=np.flatnonzero(mask.any(axis=0))
    left,right=a+int(xs[0]),a+int(xs[-1])+1
    top,bottom=b+int(ys[0]),b+int(ys[-1])+1
    height=max(1,bottom-top)
    density=round(float(mask.sum())/max(1,height*(right-left)),3)
    paper=_mode(tile[::3,::4][np.abs(gray[::3,::4].astype(np.int16)-bg)<9]) if flat else None
    def primary(start,end):
        region=tile[:,start:end]
        fg=mask[:,start:end]
        colors=region[fg]
        if not len(colors):
            return IVORY
        z=gray[:,start:end][fg]
        cutoff=(z.min()*.76+bg*.24) if dark else max(127,z.max()*.86)
        core=colors[z<=cutoff] if dark else colors[z>=cutoff]
        return _mode(core if len(core)>=4 else colors)
    color=primary(0,w)
    accent=None
    head,role,_=split_speaker(s)
    if head or role:
        split=round(w*min(.8,max(.08,(len(s.split(':',1)[0])+1)/len(s))))
        first,last=primary(0,max(1,int(.87*split))),primary(split+2,w)
        if max(abs(v-u) for v,u in zip(first,last))>32:
            accent=first
        color=last
    links=[]
    underline=False
    if paper and len(s)>=4:
        vivid=(tile.max(axis=2)-tile.min(axis=2)>65) & mask
        if np.count_nonzero(vivid)>15:
            for m in re.finditer(r"[a-zA-Z0-9]+(?:-[a-zA-Z0-9]+){1,}|[a-z]+[A-Z]{2,}|[A-Za-z]{4,}",s):
                l=int(w*m.start()/len(s))
                r=max(l+1,int(w*m.end()/len(s)))
                if vivid[:,l:r].sum()>max(8,mask[:,l:r].sum()*.57):
                    links.append((m[0],_mode(tile[:,l:r][vivid[:,l:r]])))
        underline=bool(mask[max(0,int(ys[-1])-1):].sum(axis=1).max()>(right-left)*.72)
    cut = ((x<=2 and left<=2) or (x+w>=fw-2 and right>=fw-2) or
           (y<=2 and top<=2) or (y+h>=fh-2 and bottom>=fh-2) or
           s.endswith(("...", "…")) and len(s)>13 and flat and not (head or role))
    if flat and len(s)>9 and _contrast_ends(gray,dark,bg,mask):
        cut=True
    obscured=False
    for l,t,r,bt in edges:
        # An exposed fragment adjacent to a window boundary.
        side=(min(bottom,bt)-max(top,t)>.36*height and
              min(abs(right-l),abs(left-r),abs(x+w-l),abs(x-r))<=max(5,h*.39))
        across=(min(right,r)-max(left,l)>.3*(right-left) and
                min(abs(bottom-t),abs(top-bt))<max(2,h*.10))
        if side or across:
            cut=obscured=True
    if cut and flat and len(s)>16:
        # Browser icons sometimes read as a detached single capital letter.
        s=re.sub(r"^[B-HJ-Z] (?=[A-Z][a-z]{2,} .+ )","",s)
        row=x,y,w,h,s,p
    emphasis=measure(s,tile,mask,top-b,bottom-b,reading=reading) if flat and not cut and not accent else ()
    return Ink(row,left,top,right,bottom,color,accent,paper,density,bool(cut),tuple(links),underline,
               emphasis,obscured)


def _stitch(rows, reverse=False):
    """Color changes often split a name from the role and spoken sentence."""
    merged=[]
    for row in sorted(rows,key=lambda v:v[0]):
        x,y,w,h,s,p=row
        s=clean_chinese(s) if reverse else english_span(clean(s))
        if not s:
            continue
        for i in range(len(merged)-1,-1,-1):
            a,b,c,d,prior,q=merged[i]
            if not (-d*.45<=x-a-c<=max(d,h)*1.85 and abs((2*b+d)-(2*y+h))<min(h,d)*.9):
                continue
            name,role,body=split_speaker(s)
            if ((reverse and prior.endswith((':','：','|')) and len(prior)<15 and HAN.search(s)) or
                (role and not name and len(prior)<25 and prior.strip("| ").istitle()) or
                (prior.endswith((':','|')) and len(prior)<35) or
                (not reverse and len(prior)<28 and s.lower().strip(":") in ROLES and not wordlike(prior.lower()))):
                top=min(b,y)
                merged[i]=(a,top,max(a+c,x+w)-a,max(b+d,y+h)-top,prior+" "+s,min(p,q))
                break
        else:
            merged.append((x,y,w,h,s,p))
    return sorted(merged,key=lambda r:(r[1],r[0]))


def _join(parts):
    s=""
    for part in parts:
        if s and part and (HAN.search(s[-1]) or HAN.search(part[0])) and not s[-1].isascii():
            s+=part
        elif s.endswith("-") and part[0].islower() and s[-2:].islower():
            s=s[:-1]+part
        else:
            s+=(" " if s else "")+part
    s=re.sub(r'(?<=[a-zA-Z])"(?=[a-z])','" ',s)
    return re.sub(r" +([.,?!])", r"\1",s)


def _font(h,display_height):
    # Broad buckets and per-track locking prevent +/-1 px detector drift.
    desired=min(max(16,round(h*.96)),max(22,min(46,round(display_height/43))))
    return min((16,18,21,24,28,32,36,42,48),key=lambda z:abs(z-desired))


def _page_size(typ,bold=False):
    # 'typ' is the height of printed ink, normally smaller than the English
    # font's em. Keep CJK ink close to that height in both typefaces.
    px=min((18,20,22,24,26,28),key=lambda n:(abs(n-typ*1.04),-n))
    return min(34,px+max(4,round(px*.2))) if bold else px


def _paragraph_pitch(lines,typ):
    """Use repeated baselines and larger paragraph gaps as separate evidence."""
    steps=[b.top-a.top for a,b in zip(lines,lines[1:]) if
           .9*typ<=b.top-a.top<=3.0*typ]
    if len(steps)<5:
        return None
    pitch=median(steps)
    regular=sum(abs(step-pitch)<=max(2,pitch*.12) for step in steps)
    if regular>=max(3,len(steps)*.55) and any(step>pitch*1.30 for step in steps):
        return pitch
    return None


def _free_band(line, left, span, following, rows, H):
    # Prefer measured pixels over the extra margin around an OCR box.
    above=line.bottom+1
    lower=min((other.top for other in following if other.top>=above
               and other.left<left+span and other.right>left),default=H)
    for r in rows:
        if r[1]>above and r[0]<left+span and r[0]+r[2]>left:
            lower=min(lower,r[1])
    return above, max(0,lower-above-1)


def _margin_ink(image,left,right,typ):
    """Protect toolbar buttons, images and rules absent from OCR in a page margin."""
    height,width=image.shape[:2]
    step=max(2,min(5,typ//6))
    occupied=[]
    kernel=cv2.getStructuringElement(cv2.MORPH_RECT,(3,3))
    # A few thousand samples per side. This is only called for a recognised
    # text column on a new observation, never on each pan or paint event.
    for l,r in ((max(0,left-typ*34),left-4),(right+4,min(width,right+typ*34))):
        if r-l<40 or height<step*3:
            continue
        small=cv2.resize(image[:,l:r],((r-l)//step,height//step),interpolation=cv2.INTER_NEAREST)
        gray=cv2.cvtColor(small,cv2.COLOR_BGR2GRAY)
        edges=cv2.morphologyEx(gray,cv2.MORPH_GRADIENT,kernel)
        mask=cv2.dilate(cv2.threshold(edges,48,255,cv2.THRESH_BINARY)[1],kernel)
        contours,_=cv2.findContours(mask,cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_SIMPLE)
        if len(contours)>80:
            # Numerous contours normally mean artwork covering the margin.
            occupied.append((l,0,r,height))
            continue
        for contour in contours:
            x,y,w,h=cv2.boundingRect(contour)
            if w*h<22:
                continue
            occupied.append((l+x*step,y*step,min(r,l+(x+w+1)*step),min(height,(y+h+1)*step)))
    return tuple(occupied)


def _protect_margins(image,items,edges):
    obstacles={}
    for i,item in enumerate(items):
        f=item.face
        if not f.slots or not f.paper:
            continue
        x,_,width,_=item.row[:4]
        key=x,x+width
        if key not in obstacles:
            obstacles[key]=_margin_ink(image,*key,max(14,f.size))
        if obstacles[key] or edges:
            items[i]=Reading(item.row,replace(f,avoid=tuple(edges)+f.avoid+obstacles[key]))
    return items


def _thread(rows, measured, roles, W, H, speakers, accept=meaningful):
    """Keep each post independent even when several use the same text size."""
    output=[]
    body=[measured[r] for r,part in roles.items() if part.role not in ("author","action","meta")]
    if not body:
        return []
    typ=max(10,int(median(a.height for a in body)))
    entries=[(measured[r],roles[r]) for r in rows if r in roles and roles[r].role!="meta"]
    authors={part.group:identity_of(part.name) for _,part in entries if part.name}
    translated={part.group for _,part in entries if part.body}
    columns=[]
    for item,part in entries:
        if part.role in ("author","action"):
            continue
        for col in columns:
            if abs(col[0].left-item.left)<=max(10,typ*.48):
                col.append(item)
                break
        else:
            columns.append([item])
    used=set()
    for i,(item,part) in enumerate(entries):
        if i in used:
            continue
        role=part.role
        owner=authors.get(part.group,"")
        x,y,w,h,s,p=item.row
        if role=="author":
            if part.group not in translated:
                continue
            # Keep the exact Latin display name in its native font. A small
            # gold underline identifies it without duplicating or translating it.
            name=part.name
            end=max(1,s.find(name)+len(name))
            ratio=min(1,end/len(s))
            length=min(item.right-item.left,max(10,round((item.right-item.left)*ratio)))
            row=(item.left,item.top,length,item.height,name,p)
            output.append(Reading(row,Face(typ,tone(role,item.paper),paper=item.paper,role=role,owner=owner)))
            continue
        if role=="action":
            if accept(s):
                output.append(Reading(item.row,Face(max(12,round(typ*.70)),tone(role,item.paper),
                                                   paper=item.paper,role=role)))
            continue
        col=next(c for c in columns if item in c)
        left=int(median(a.left for a in col))
        span=min(W-left,max(a.right for a in col)-left)
        group=[(item,part)]
        for j in range(i+1,len(entries)):
            other,following=entries[j]
            if (following.group!=part.group or following.role!=role
                    or other not in col or following.name or
                    not .68*typ<other.top-group[-1][0].top<2.63*typ or
                    group[-1][0].row[4].endswith((".","!","?","。","！","？")) and
                    group[-1][0].right-left<.75*span or
                    sum(len(meta.body) for _,meta in group)+len(following.body)>1250):
                break
            group.append((other,following))
            used.add(j)
        slots=[]
        for n,(line,_) in enumerate(group):
            if n+1<len(group):
                above=line.bottom+1
                gap=group[n+1][0].top-above-1
            else:
                above,gap=_free_band(line,left,span,measured.values(),rows,H)
            slots.append((above-item.top,min(typ*3,max(0,gap))))
        text=_join([meta.body for _,meta in group])
        row=(left,item.top,span,group[-1][0].bottom-item.top,text,min(a.row[5] for a,_ in group))
        face=Face(_page_size(typ),speakers.for_person(owner,role,item.paper),
                  tone("author",item.paper) if part.name else None,False,
                  any(a.cut for a,_ in group),tuple(slots),(),item.paper,span,False,role,part.name,owner=owner,
                  emphasis=tuple(e for a,_ in group for e in a.emphasis),
                  obscured=any(a.obscured for a,_ in group),
                  source_boxes=tuple((a.left-left,a.top-item.top,a.right-a.left,a.height) for a,_ in group))
        output.append(Reading(row,face))
    return output


def prepare(image,rows,*,reading=False,edges=(),speakers=None,measurements=None,reverse=False):
    """Produce whole translation units and physical placement hints."""
    if isinstance(edges,Layers):
        # Never stitch a title in one window onto text in another. Only
        # higher windows are potential blockers for this group.
        by_window={}
        for row in rows:
            by_window.setdefault(edges.owner(row),[]).append(row)
        result=[]
        speakers=speakers or SpeakerColors()
        for zone,group in by_window.items():
            blockers=edges.boxes[:zone]
            items=prepare(image,group,reading=reading,edges=blockers,speakers=speakers,
                          measurements=measurements,reverse=reverse)
            outer=()
            if zone<len(edges.boxes):
                width,height=image.shape[1],image.shape[0]
                l,t,r,b=edges.boxes[zone]
                outer=tuple((a,c,d,e) for a,c,d,e in ((0,0,l,height),(r,0,width,height),
                           (0,0,width,t),(0,b,width,height)) if d>a and e>c)
            for item in items:
                x,y,w,h=item.row[:4]
                # Only retain nearby geometry; unrelated distant windows
                # should not invalidate a stable label or glyph cache.
                close=outer if item.face.slots else outer+tuple(
                    box for box in blockers if box[0]<x+w+2*h and box[2]>x-2*h and
                    box[1]<y+4*h and box[3]>y-2*h)
                result.append(Reading(item.row,replace(item.face,avoid=close+item.face.avoid)) if close else item)
        return sorted(result,key=lambda i:(i.row[1],i.row[0]))
    H,W=image.shape[:2]
    all_rows=_stitch(rows,reverse)
    accept=meaningful_chinese if reverse else meaningful
    def sample(row):
        if measurements is None:
            return _sample(image,row,edges,reading)
        if row not in measurements:
            measurements[row]=_sample(image,row,edges,reading)
        return measurements[row]
    measured={r:sample(r) for r in all_rows if accept(r[4]) and
              (r[5]>=.78 or (bool(chinese_label(r[4])) if reverse else r[4].lower() in TERMS)
               or len(r[4])>(7 if reverse else 14) and r[5]>=.72)}
    roles=detect(all_rows,measured,accept)
    result=[]
    if roles:
        for r in roles:
            if r not in measured:
                measured[r]=sample(r)
        result=_thread(all_rows,measured,roles,W,H,speakers or SpeakerColors(),accept)
    # Existing Chinese copy, contact headers, timestamps and other skipped
    # lines still take up space. Keep their geometry only.
    reserved=tuple((x,y,x+w,y+h) for x,y,w,h,s,p in all_rows if (x,y,w,h,s,p) not in measured
                   and p>=.70 and w>=6 and h>=5)
    if reserved:
        result=[Reading(r.row,replace(r.face,avoid=reserved)) for r in result]
    inks=[m for r,m in measured.items() if r not in roles]
    if not inks:
        return _protect_margins(image,result,edges)
    # Discover prose columns independently. A heading may share a column with
    # a paragraph even when intervening Chinese headings have been filtered.
    columns=[]
    for item in inks:
        if not item.paper or len(item.row[4])<(9 if reverse else 19) or item.right-item.left<item.height*10:
            continue
        for col in columns:
            if abs(col[0].left-item.left)<=max(12,item.height*.82):
                col.append(item)
                break
        else:
            columns.append([item])
    cols=[]
    for col in columns:
        if len(col)<2 or not any(0.88*max(a.height,b.height)<b.top-a.top<2.75*max(a.height,b.height)
                                 for a,b in zip(col,col[1:])):
            continue
        left=int(median(i.left for i in col))
        typical=int(median(i.height for i in col))
        width=max(i.right for i in col)-left
        # Ink per horizontal pixel stays fairly constant when only a few
        # descenders extend the bounding box. Raw box height alone promoted
        # ordinary sentences with a 'y' or 'g' into bold headings.
        density=median(i.density*i.height for i in col)
        cols.append((left,typical,width,density,col[0].top,col[-1].bottom,
                     _paragraph_pitch(col,typical)))
    def column(item):
        for c in cols:
            left,typ,span,density,top,bottom,_=c
            if (item.paper and abs(item.left-left)<max(15,typ*1.12)
                and top-typ*7<=item.top<=bottom+typ*4):
                return c
    pairs=[(i,column(i)) for i in inks]
    used=set()
    for index,(item,c) in enumerate(pairs):
        if index in used:
            continue
        x,y,w,h,s,p=item.row
        if c:
            left,typ,span,density,_,_,pitch=c
            def heading(line):
                weight=line.density*line.height
                big=line.height>=typ*1.45 or (line.height>=typ*1.18 and weight>density*1.12)
                return (big or weight>density*1.33) and (len(line.row[4])<52 or big)
            bold=heading(item)
            group=[item]
            for j in range(index+1,len(pairs)):
                other,other_c=pairs[j]
                prev=group[-1]
                if other_c!=c or j in used:
                    continue
                gap=other.top-prev.top
                height=max(prev.height,other.height) if bold else typ
                # A 1 px height variation must not merge two paragraphs
                # separated by a repeated blank band, or split the same
                # paragraph on a slightly shorter middle line.
                regular=pitch and abs(gap-pitch)<=max(2,pitch*.12)
                short=.70 if regular else .80
                if (reverse and (chinese_label(other.row[4]) or chinese_label(prev.row[4])) or
                    reverse and not reading and gap>2*height and prev.row[4].endswith(("。","！","？")) or
                    heading(other)!=bold or gap>(1.7 if bold else 2.59)*height or
                    (not bold and pitch and gap>pitch*1.30) or
                    gap<.8*height or prev.right-left<span*.55 or
                    (prev.right-left<span*short and prev.row[4].endswith(('.', '!', '?', '。', '！', '？'))) or
                    (bold and (prev.row[4].endswith(('.', '!', '?', '。', '！', '？')) or len(group)>=3)) or
                    any(t>=prev.bottom and b<=other.top and l<left+span and r>left for l,t,r,b in reserved) or
                    sum(len(k.row[4]) for k in group)+len(other.row[4])>1250):
                    break
                group.append(other)
                used.add(j)
            slots=[]
            for k,line in enumerate(group):
                above=line.bottom+1
                limit=group[k+1].top if k+1<len(group) else min(
                    [H]+[measured[r].top if r in measured else r[1] for r in all_rows
                         if r[1]>line.bottom+1 and r[0]<left+span and r[0]+r[2]>left])
                slots.append((above-item.top,min(3*typ,max(0,limit-above-1))))
            source=_join([g.row[4] for g in group])
            # A cropped final clause should not imply that the entire visible
            # paragraph is unreliable. Only its trailing ellipsis is tinted.
            more=bool(len(group)>1 and group[-1].bottom>=H-typ*3 and
                      re.search(r"(?i)\b(?:is|are|was|were|a|an|the|and|or|of|to|on|for|with|by)$",source))
            row=(left,item.top,min(span,W-left),group[-1].bottom-item.top,source,min(g.row[5] for g in group))
            px=_page_size(typ,bold)
            hint=Face(px,item.color,None,bold,any(g.cut for g in group),tuple(slots),
                      tuple(link for g in group for link in g.links),item.paper,span,item.underline,
                      emphasis=tuple(e for g in group for e in g.emphasis),
                      obscured=any(g.obscured for g in group),avoid=reserved,continuation=more,
                      source_boxes=tuple((g.left-left,g.top-item.top,g.right-g.left,g.height) for g in group))
            result.append(Reading(row,hint))
            continue
        # A subtitle wrapping over two lines keeps the original sentence order.
        if len(s)>=(9 if reverse else 20) and w>=W*.18 and y>=H*.45 and s[-1] not in '.!?:"。！？：”':
            for j in range(index+1,min(index+5,len(pairs))):
                other,other_c=pairs[j]
                a,b,cw,d,t,q=other.row
                if (j not in used and not other_c and (reverse or t[0].islower()) and -.28*h<b-y-h<h*.85 and
                    .63<d/h<1.5 and (abs(a-x)<1.5*h or abs(2*a+cw-2*x-w)<3*h)):
                    w=max(x+w,a+cw)-min(x,a)
                    x,y,h,s,p=min(x,a),b,d,_join([s,t]),min(p,q)
                    used.add(j)
                    break
        if item.paper:
            # Ascenders alone fill about three quarters of the Latin em.
            # Ignore detector padding on flat menus with visible ink.
            scale=1.03 if reverse or re.search("[gjpqy]",s) else 1.26
            px=_font(item.height*scale,H)
        else:
            px=_font(max(item.height,min(h*.92,item.height*1.25)),H)
        bold=bool(item.paper and item.density>.37 and item.height>=18)
        result.append(Reading((x,y,w,h,s,p),Face(px,item.color,item.accent,bold,item.cut,
                                                (),item.links,item.paper,0,item.underline,
                                                emphasis=item.emphasis,obscured=item.obscured)))
    # Normalise vertical menus by baseline pitch and height. Words with
    # descenders (Settings) should not be larger than those without (Exit).
    menus=[]
    for i,r in enumerate(result):
        x,y,w,h,s,p=r.row
        if r.face.slots or r.face.role or w>W*.35 or len(s)>48:
            continue
        for group in menus:
            a,b,c,d,_,_=result[group[-1]].row
            if (abs(x-a)<max(12,h*.69) and .62<h/d<1.53 and
                    .75*min(h,d)<y-b<4.2*max(h,d)):
                group.append(i)
                break
        else:
            menus.append([i])
    grouped=set()
    for group in menus:
        if len(group)<3:
            continue
        typical=median(result[i].face.size for i in group)
        px=min((16,18,21,24,28,32,36,42,48),key=lambda z:abs(z-typical))
        weight=sum(result[i].face.bold for i in group)>len(group)/2
        for i in group:
            r=result[i]
            grouped.add(i)
            result[i]=Reading(r.row,replace(r.face,size=px,bold=weight))
    # Similar point sizes in one UI share a bucket.
    for i,r in enumerate(result):
        if i in grouped or r.face.slots or r.face.role:
            continue
        nearby=[z.face.size for z in result if not z.face.slots and not z.face.role and abs(z.face.size-r.face.size)<=2]
        if len(nearby)>1:
            px=max(set(nearby),key=lambda v:(nearby.count(v),-v))
            result[i]=Reading(r.row,replace(r.face,size=px))
    return _protect_margins(image,sorted(result,key=lambda r:(r.row[1],r.row[0])),edges)
