"""Fit a complete translation into whitespace beside the source, with a leader."""
from __future__ import annotations
from dataclasses import replace
from math import ceil

from PySide6.QtCore import QPointF, QRect, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QFont, QPen, QPolygonF

from .typography import advance, blank, sprite, pixel_family, visible_text, GOLD

SHADOW=(47,36,16)


def readable_size(face):
    """Do not shrink a whole column to fit one crowded paragraph."""
    return min(face.size,max(18,round(face.size*.90)))


def _gold(face):
    """Displaced translations share one ink. Preserve weight and emphasis."""
    return replace(face,color=GOLD,accent=GOLD if face.accent else None,paper=None,
                   links=tuple((word,GOLD) for word,_ in face.links),
                   emphasis=tuple(replace(mark,color=GOLD) for mark in face.emphasis),
                   slots=(),source_boxes=(),avoid=(),column=1,typing=False)


def _pointed(ink,px,right,anchor,stem):
    """Only the outlined letters and a fine arrow have ink. No background."""
    w,h=ink.width()+stem,ink.height()
    image=blank(w,h)
    radius=min(h//2-1,max(4,round(px*.31)))
    y=max(radius+1,min(anchor,h-radius-1))
    head=radius+2
    end=stem-max(4,round(px*.26))
    tail=max(1.,round(px*.072,1))
    x=stem if right else 0
    with QPainter(image) as p:
        p.drawImage(x,0,ink)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen=QPen(QColor(*SHADOW),1.2)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.setBrush(QColor(*GOLD))
        if not right:
            p.translate(w,0)
            p.scale(-1,1)
        p.drawPolygon(QPolygonF([QPointF(a,y+b) for a,b in
                      ((1,0),(head,-radius),(head,-tail),(end,-tail),
                       (end,tail),(head,tail),(head,radius))]))
    image.callout="right" if right else "left"
    image.anchor=(1 if right else w-2,y)
    image.ink=GOLD
    image.guide=QRect(0 if right else w-stem,0,stem,h)
    image.glyph_rows=tuple((x+a,b,c,ends) for a,b,c,ends in ink.glyph_rows)
    return image


def _free_y(x,w,h,anchor,screen,obstacles,top=None):
    """Free vertical runs intersecting the source baseline. Never float away."""
    low,high=2,screen.height()-2
    for box in obstacles:
        if box.right()<x or box.left()>=x+w:
            continue
        if box.bottom()<anchor:
            low=max(low,box.bottom()+2)
        elif box.top()>anchor:
            high=min(high,box.top()-1)
        else:
            return None
    if low+h>high or low>anchor-4 or high<anchor+5:
        return None
    return max(low,min(high-h,anchor-h//2 if top is None else top))


def _units(text):
    """Conservative lower bound in ems for rejecting impossibly narrow runs."""
    return sum(.35 if ord(c)<128 else .84 for c in text)


def side_note(screen,source,text,face,px,occupied,free,preferred=None,ink_edge=None):
    """Prefer a consistent side and wrap to the largest available clear run."""
    if face.obscured or face.incomplete or face.role=="author":
        return None
    obstacles=occupied+[QRect(l,t,r-l,b-t) for l,t,r,b in face.avoid]
    # Start at the actual end of a printed line, including a short last line.
    anchors=[]
    if face.source_boxes:
        for dx,dy,w,h in face.source_boxes:
            anchors.append(QRect(source.x()+dx,source.y()+dy,w,h))
        anchors=sorted(anchors,key=lambda box:abs(box.center().y()-source.center().y()))
    else:
        anchors=[source]
    max_px=max(18,min(32,face.size or px))
    if face.typeface=="pixel" and 22<=max_px<24:
        max_px=24
    floor=min(max_px,max(18,round(max_px*.90)))
    options=[]
    for anchor in anchors[:10]:
        ay=anchor.center().y()
        for right in (True,False):
            end=anchor.right()+7 if right else anchor.left()-6
            bound=screen.width()-3 if right else 3
            for v in obstacles:
                if v.top()-4>ay or v.bottom()+4<ay:
                    continue
                if right and v.right()>=end:
                    bound=min(bound,v.left()-3)
                if not right and v.left()<end:
                    bound=max(bound,v.right()+4)
            room=(bound-end) if right else (end-bound)
            if room<floor*2+22:
                continue
            rank=abs(ay-source.center().y())*.3-min(room,px*18)
            if right and face.column:
                # Tiny changes in measured descenders must not move a note
                # onto the indented last line of an otherwise aligned column.
                rank+=min(px*4,max(0,source.right()-anchor.right())*.12)
            if preferred is not None and preferred==right:
                rank-=px*6
            options.append((rank,right,end,ay,room))
    if not options:
        return None
    style=_gold(face)
    units=_units(text)
    value=visible_text(text,style)
    tried=set()
    for size in dict.fromkeys((max_px,max(floor,max_px-2),floor)):
        base=max(18,round(size*1.27))
        length=advance(value,size,style)
        for _,right,end,anchor,room in sorted(options)[:10]:
            # Line ends rarely align. Extend the leader so the text in a
            # column of notes starts at a consistent x when the margin allows.
            extra=source.right()+7-end if right else end-(source.left()-6)
            stem=base+extra if 0<extra<8*size and room-extra>=base+size*7 else base
            limit=min(size*(44 if units>55 else 29),room-stem)
            if limit<size*2:
                continue
            # Left notes vary in width. Prefer a shared start for a column
            # of short paragraphs before widening a single note to 44 ems.
            prose=bool(face.slots and len(face.source_boxes)>1 and not face.role)
            aligned=ink_edge if prose and preferred==right else None
            choices=[]
            if not right and prose:
                if aligned is not None and end-aligned>=size*9:
                    choices.append(min(limit,end-aligned-base+2))
                if units<=68:
                    choices.append(min(limit,size*29))
            # A narrower note can avoid a nearby icon or a side column.
            for allowed in dict.fromkeys((*choices,limit,round(limit*.72))):
                key=(right,end,anchor,size,allowed)
                if key in tried or allowed<2*size or units>=35 and allowed<7*size:
                    continue
                tried.add(key)
                # Find a lower bound before rasterising dozens of tiny lines.
                # A toolbar or another paragraph usually limits the run before
                # the edge of the screen does.
                least=stem+min(round(size*units),max(size*2,allowed-size*3))
                x=end if right else end-least
                rows=max(1,ceil(length/allowed))
                h=rows*(round(size*.84)+4)+(rows-1)*max(1,round(size*.13))
                if _free_y(x,least,h,anchor,screen,obstacles) is None:
                    continue
                glyphs=sprite(text,size,allowed,style)
                width=glyphs.width()+stem
                h=glyphs.height()
                if width>room or h>screen.height()-4:
                    continue
                x=end if right else end-width
                if prose and len(glyphs.glyph_rows)>1:
                    top=source.center().y()-h//2
                else:
                    top=anchor-glyphs.glyph_rows[0][2]//2 if h<=source.height()+px else source.center().y()-h//2
                if aligned is not None:
                    shift=aligned-(end+stem) if right else x-aligned
                    if 0<shift<=7*size and width+shift<=room:
                        sx=x if right else aligned
                        sy=_free_y(sx,width+shift,h,anchor,screen,obstacles,top)
                        if sy is not None and free(rect:=QRect(sx,sy,width+shift,h)):
                            return rect,_pointed(glyphs,size,right,anchor-sy,stem+shift)
                y=_free_y(x,width,h,anchor,screen,obstacles,top)
                if y is None:
                    continue
                box=QRect(x,y,width,h)
                if free(box):
                    return box,_pointed(glyphs,size,right,anchor-y,stem)
    return None


def _badge(number,px):
    size=max(14,min(21,px))
    tile=blank(size+max(0,len(str(number))-1)*(size//3),size)
    with QPainter(tile) as p:
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(QColor(*SHADOW),1.15))
        p.setBrush(QColor(*GOLD))
        p.drawRoundedRect(QRectF(1,1,tile.width()-2,size-2),size*.5,size*.5)
        f=QFont(pixel_family())
        f.setPixelSize(min(16,max(11,round(size*.75))))
        p.setFont(f)
        p.drawText(tile.rect(),Qt.AlignmentFlag.AlignCenter,str(number))
    tile.pointer=True
    tile.reference=number
    return tile


def _numbered(ink,badge):
    shift=badge.width()+4
    image=blank(ink.width()+shift,max(ink.height(),badge.height()))
    with QPainter(image) as p:
        p.drawImage(0,max(0,(ink.glyph_rows[0][2]-badge.height())//2),badge)
        p.drawImage(shift,0,ink)
    image.callout="paired"
    image.ink=GOLD
    image.guide=QRect(0,0,shift,image.height())
    image.glyph_rows=tuple((x+shift,y,h,ends) for x,y,h,ends in ink.glyph_rows)
    image.reference=badge.reference
    return image


def _pockets(screen,source,obstacles,px):
    """Find clear rectangles between the real line ends, including a wide
    space between the end of a header and the start of the next paragraph.
    A note may be narrower than the column but wider than a menu item.
    """
    ordered=sorted(obstacles,key=lambda b:b.top())
    starts={2}
    starts.update(b.bottom()+3 for b in ordered if 0<=b.bottom()<screen.height()-px)
    minimum=px*5
    for y in sorted(starts,key=lambda v:abs(v-source.center().y()))[:52]:
        runs=[(2,screen.width()-2)]
        for rect in ordered:
            if rect.bottom()+1<y:
                continue
            if not runs:
                break
            next_runs=[]
            left,right=rect.left()-2,rect.right()+3
            height=rect.top()-2-y
            for a,b in runs:
                if a>=right or b<=left:
                    next_runs.append((a,b))
                    continue
                if height>=px:
                    yield a,y,b-a,height
                if left-a>=minimum:
                    next_runs.append((a,left))
                if b-right>=minimum:
                    next_runs.append((right,b))
            runs=next_runs
        for a,b in runs:
            yield a,y,b-a,screen.height()-2-y


def paired_note(screen,source,text,face,px,occupied,free,number):
    """When the line's two ends are crowded, use matching reference numbers."""
    if face.incomplete or face.obscured:
        return None
    badge=_badge(number,px)
    anchors=[QRect(source.x()+dx,source.y()+dy,w,h) for dx,dy,w,h in face.source_boxes] or [source]
    mark=None
    for r in anchors[:8]:
        y=r.center().y()-badge.height()//2
        for x in (r.left()-badge.width()-2,r.right()+3):
            slot=QRect(x,y,badge.width(),badge.height())
            if free(slot):
                mark=slot
                break
        if mark is not None:
            break
    if mark is None:
        return None
    obstacles=occupied+[QRect(l,t,r-l,b-t) for l,t,r,b in face.avoid]+[mark]
    style=_gold(face)
    units=_units(text)
    pockets=list(_pockets(screen,source,obstacles,max(14,px-4)))
    # Sans ink has taller ascenders and descenders than the pixel font.
    nominal=min(px,22 if units>75 and face.typeface=="sans" else 26)
    for size in dict.fromkeys((max(18,nominal),max(18,round(nominal*.9)),18)):
        options=[]
        for l,t,w,h in pockets:
            limit=w-badge.width()-4
            if limit<3*size or limit*h<units*size*(size-2):
                continue
            limit=min(limit,size*(72 if units>55 else 36))
            # Prefer the nearest gap. Within it, leave room for the next
            # paragraph by using a wide run rather than a tall narrow stack.
            dy=max(0,source.top()-t-h,t-source.bottom())
            dx=max(0,source.left()-l-w,l-source.right())
            need=max(1,units*size/limit)
            if need*(size-2)>h:
                continue
            score=dy+dx*.6+need*size-min(h,px*8)*.28
            options.append((score, -limit, l,t,w,h))
        tried=set()
        for _,neg_limit,l,t,w,h in sorted(options)[:32]:
            limit=-neg_limit
            if len(tried)>=7 and limit not in tried:
                continue
            tried.add(limit)
            ink=sprite(text,size,limit,style)
            height=max(ink.height(),badge.height())
            width=ink.width()+badge.width()+4
            if width>w or height>h:
                continue
            x=max(l,min(l+w-width,source.left()))
            y=max(t,min(t+h-height,source.center().y()-height//2))
            # When several notes have to share a header area, fill it from
            # the top in reading order instead of stacking the second above.
            if t+h<=source.top() and units>36 and h<=max(4*height,px*9):
                y=t
            box=QRect(x,y,width,height)
            if free(box) and not box.intersects(mark):
                return [(mark,badge),(box,_numbered(ink,badge))]
    return None


def on_paragraph(source,text,face,px,other_ink,unobstructed):
    """No clear margin on either side. Borrow whole lines of this paragraph only."""
    if len(face.source_boxes)<2 or face.incomplete or face.obscured or not face.paper:
        return None
    # Never mask an adjacent paragraph, a heading or another window. Keep
    # the start of the paragraph visible if the complete translation fits.
    style=_gold(face)
    left=source.left()+min(0,min(r[0] for r in face.source_boxes))
    width=max(source.right()+1,source.left()+max(a+w for a,_,w,_ in face.source_boxes))-left
    if width<6*px:
        return None
    for _,dy,_,_ in reversed(face.source_boxes):
        for size in dict.fromkeys((px,max(18,round(px*.90)),18)):
            ink=sprite(text,size,width-16,style)
            available=source.height()-dy+(face.slots[-1][1] if face.slots else 0)
            height=max(ink.height()+2,source.height()-dy)
            if height>available or width<ink.width()+10:
                continue
            box=QRect(left,source.top()+dy,width,height)
            if not unobstructed(box,face) or any(box.intersects(r) for r in other_ink):
                continue
            image=blank(width,box.height())
            with QPainter(image) as p:
                p.fillRect(image.rect(),QColor(*face.paper))
                p.drawImage(8,(image.height()-ink.height())//2,ink)
            image.callout="inset"
            image.ink=GOLD
            return box,image
    return None
