"""Physical pixel layout and a single input-transparent Windows overlay."""
from __future__ import annotations
from .duplicates import same_place, unique_lines

from dataclasses import replace
from time import perf_counter

from PySide6.QtCore import QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QImage, QPainter, QRegion

from .effects import (BREAK_SECONDS,FADE_SECONDS,CaptureExclusionError,Surface,TypeRun,draw_shards,
                      draw_typing,fragment)
from .callouts import on_paragraph,paired_note,readable_size,side_note
from .reading import Face
from .social import dark_paper,tone
from .typography import blank as _blank, document_lines, marker, pixel_family, sprite as _sprite

Line = tuple[int,int,int,int,str]
Label = tuple[QRect,QImage]


def _menu_columns(sources, width, cap):
    """Stacked menu labels share one column, with a single font size."""
    groups=[]
    for i,(box,text,face) in enumerate(sources):
        if face.column or face.role or box.width()>width*.36 or len(text)>12:
            continue
        for group in reversed(groups):
            prev=sources[group[-1]][0]
            h=max(prev.height(),box.height())
            if (abs(box.x()-prev.x())<=max(6,h*.4) and box.y()>prev.center().y()
                    and box.y()-prev.bottom()<max(15,h*.86)):
                group.append(i)
                break
        else:
            groups.append([i])
    columns={}
    for group in groups:
        if len(group)<2:
            continue
        boxes=[sources[i][0] for i in group]
        pitch=min(b.center().y()-a.center().y() for a,b in zip(boxes,boxes[1:]))
        typical=sorted(r.height() for r in boxes)[len(boxes)//2]
        sizes=sorted(sources[i][2].size for i in group if sources[i][2].size)
        intended=sizes[len(sizes)//2] if sizes else typical*.9
        px=min(cap,max(16,int(min(pitch*.79,intended))))
        right=max(r.right() for r in boxes)+1+px//3
        left=min(r.left() for r in boxes)-px//3
        fits=right+(max(len(sources[i][1]) for i in group)+.3)*px<=width
        for i in group:
            columns[i]=px,right,left,fits
    return columns


def _column_floor(face):
    # A long, unevenly spaced paragraph may have room for two complete
    # sentences. Keep the entire column aligned when the ink is still legible.
    floor=readable_size(face)
    if face.source_boxes and len(face.slots)>=3 and not face.role and not face.bold:
        smallest=max(20 if face.typeface=="pixel" else 19,round(face.size*.80))
        if sum(h>=round(smallest*.92) for _,h in face.slots)>=2:
            floor=min(floor,smallest)
    return floor


def _doc_sizes(sources):
    """Choose one size per body column before placing even its first paragraph."""
    sizes={}
    for box,text,face in sources:
        if not face.slots or face.bold:
            continue
        key=box.left(),face.size
        start=sizes.get(key,face.size)
        # Ignore a paragraph with no available room. It will use the gutter.
        for px in range(start,min(start,_column_floor(face))-1,-1):
            if document_lines(text,face,box.width(),px):
                sizes[key]=px
                break
    return sizes


def _layout(width:int,height:int,lines:list[Line],faces=(),*,pins=None,placed=None) -> list[Label]:
    frame=QRect(0,0,width,height)
    sources=[]
    occupied=[]
    references=set()
    sides={}
    note_edges={}
    own_ink={}
    blocked=QRegion()
    for i,(x,y,w,h,text) in enumerate(lines):
        source=frame.intersected(QRect(x,y,w,h))
        if source.isEmpty():
            continue
        face=faces[i] if i<len(faces) else Face()
        ink=[QRect(x+dx,y+dy,iw,ih) for dx,dy,iw,ih in face.source_boxes] or [source]
        own_ink[source.getRect()]={id(r) for r in ink}
        for area in ink:
            blocked=blocked.united(area)
            occupied.append(area)
        text=" ".join(text.split())
        if text:
            sources.append((source,text,face))
    sources.sort(key=lambda item:(item[0].top(),item[0].left()))

    def unobstructed(box,style):
        return frame.contains(box) and not any(
            box.left()<r and box.right()>=l and box.top()<b and box.bottom()>=t
            for l,t,r,b in style.avoid)

    def free(box):
        return unobstructed(box,face) and not blocked.intersects(box)

    results={}
    def place(i,labels):
        nonlocal blocked
        results[i]=labels
        box,text,face=sources[i]
        if placed is not None:
            placed[(*box.getRect(),text,face)]=labels
        for area,image in labels:
            kind=getattr(image,"callout",None)
            if kind=="paired":
                references.add(image.reference)
            elif kind in ("left","right"):
                lane=box.left(),face.column
                sides[lane]=kind=="right"
                if face.slots and not face.role:
                    note_edges.setdefault((lane,kind=="right"),area.x()+image.glyph_rows[0][0])
            occupied.append(area)
            blocked=blocked.united(area)

    # First reserve unchanged labels, so a late translation or a changing
    # counter cannot dislodge its neighbours. Paragraph gaps belong to the
    # paragraph, not to a pending menu item in an adjacent column.
    if pins:
        for i,(source,text,face) in enumerate(sources):
            frozen=pins.get((*source.getRect(),text,face))
            if frozen and all(getattr(img,"reference",None) not in references and
                              unobstructed(b,face) and
                              (face.slots and not face.source_boxes or free(b)) for b,img in frozen):
                place(i,frozen)
            elif face.typing and not face.slots:
                for (x,y,w,h,prior,style),group in pins.items():
                    if (len(group)!=1 or not text.startswith(prior) or text==prior or
                        abs(y-source.y())>max(8,h*.58) or style.size!=face.size):
                        continue
                    if abs(x-source.x())>max(w,source.width())*.55:
                        continue
                    before=group[0][0]
                    img=_sprite(text,face.size,min(width,max(16*face.size,round(source.width()*1.12))),face)
                    box=QRect(before.topLeft(),img.size())
                    if free(box):
                        place(i,[(box,img)])
                    break
    sizes=_doc_sizes(sources)
    for i,(source,text,face) in enumerate(sources):
        if i in results:
            continue
        if face.role=="author":
            box,img=marker(source,face)
            if free(box):
                place(i,[(box,img)])
            else:
                # Very tight names still get a small gold mark in the margin.
                box=QRect(source.left()-7,source.top()+1,3,max(3,source.height()-2))
                if free(box):
                    place(i,[(box,img.scaled(box.size()))])
                else:
                    results[i]=[]
            continue
        if not face.slots:
            continue
        px=face.size if face.bold else sizes.get((source.left(),face.size),face.size)
        for size in range(px,min(px,_column_floor(face))-1,-1):
            spans=document_lines(text,face,source.width(),size)
            if spans:
                labels=[(QRect(source.left(),source.top()+off,img.width(),img.height()),img)
                        for off,img in spans]
                if all(unobstructed(b,face) and all(r==source or not r.intersects(b) for r in occupied)
                       for b,_ in labels):
                    place(i,labels)
                    break

    cap=max(21,min(48,round(height/43)))
    columns=_menu_columns(sources,width,cap)
    for i,(source,text,face) in enumerate(sources):
        if i in results:
            continue
        px=face.size or min(cap,max(12,round(source.height()*.77)))
        if i in columns:
            px,right_x,left_x,fits=columns[i]
            image=_sprite(text,px,width,face)
            xs=(right_x,left_x-image.width())
            y=max(0,min(height-image.height(),source.center().y()-image.height()//2))
            for x in (xs if fits else reversed(xs)):
                box=QRect(x,y,image.width(),image.height())
                if free(box):
                    place(i,[(box,image)])
                    break
            if i in results:
                continue
        top=source.bottom()+1
        mid=source.x()+source.width()//2
        limit=min(width,max(16*px,round(source.width()*1.12)))
        if face.column:
            limit=min(width-source.left(),max(face.column,14*px))
            px=min(px,sizes.get((source.left(),face.size),px))
        if face.obscured:
            # Keep clipped text faint and local; never displace another
            # translation or place a background fragment on the top window.
            lo,hi=0,width
            for l,t,r,b in face.avoid:
                if b<=source.top() or t>=top+px+5:
                    continue
                if l>source.left() and l<=source.right()+px:
                    hi=min(hi,l-2)
                elif r>=source.left()-px and r<=source.right():
                    lo=max(lo,r+2)
            if hi-lo<2*px:
                continue
            limit=min(limit,hi-lo)
            img=_sprite(text,min(px,20),limit,face)
            if img.height()>2*px+5:
                continue
            x=max(lo,min(hi-img.width(),source.left() if face.column else mid-img.width()//2))
            area=QRect(x,top,img.width(),img.height())
            if free(area):
                place(i,[(area,img)])
            continue
        image=_sprite(text,px,limit,face)
        def align(img):
            target=source.left() if face.column else mid-img.width()//2
            return max(0,min(width-img.width(),target))
        left=align(image)
        below=QRect(left,top,image.width(),image.height())
        available=min((r.top()-top for r in occupied if r.top()>=top
                       and r.left()<=below.right() and r.right()>=left),default=height-top)
        if not face.column and max(14,px)<=available<image.height() and image.height()<2*px:
            image=_sprite(text,max(16,round(px*.86),int(available/1.28)),limit,face)
            left=align(image)
            below=QRect(left,top,image.width(),image.height())
        box=below
        if not free(box):
            side=max(0,min(height-image.height(),source.center().y()-image.height()//2))
            above=below.translated(0,-source.height()-image.height())
            rows={r.bottom()+2 for r in occupied
                  if r.bottom()>=top and r.left()<=below.right() and r.right()>=left}
            rows.update(b+2 for l,t,r,b in face.avoid if b>=top and l<=below.right() and r>left)
            rows=sorted(rows)
            # Bilingual subjects often include another line of existing
            # Chinese. Use the blank strip just beneath that title as a unit.
            if face.bold and face.slots:
                direct=next((v for y in rows if y-top<=3*px
                             and free(v:=below.translated(0,y-top))),None)
                if direct is not None:
                    place(i,[(direct,image)])
                    continue
            lane=(source.left(),face.column)
            preferred=sides.get(lane)
            note=side_note(frame,source,text,face,px,occupied,free,preferred,
                           note_edges.get((lane,preferred)))
            if note:
                place(i,[note])
                continue
            candidates=[above]
            candidates.extend(below.translated(0,y-top) for y in rows if y-top<=px)
            box=next((b for b in candidates if free(b)),None)
            if box is None:
                ref=next(n for n in range(1,len(references)+2) if n not in references)
                pair=paired_note(frame,source,text,face,px,occupied,free,ref)
                if pair:
                    place(i,pair)
                    continue
            # Before consuming any original line, try a compact interlinear
            # rendering at the smallest readable size available.
            if box is None and face.slots:
                for size in range(readable_size(face)-1,max(16,round(face.size*.74)-1),-1):
                    spans=document_lines(text,face,source.width(),size)
                    if spans:
                        group=[(QRect(source.left(),source.top()+off,img.width(),img.height()),img)
                               for off,img in spans]
                        if all(free(area) for area,_ in group):
                            place(i,group)
                            break
                if i in results:
                    continue
                mine=own_ink[source.getRect()]
                inset=on_paragraph(source,text,face,px,[r for r in occupied if id(r) not in mine],
                                   unobstructed)
                if inset:
                    place(i,[inset])
                    continue
            if box is None:
                candidates=[below.translated(0,y-top) for y in rows if y-top>px]
                candidates.extend(below.translated(0,r.top()-image.height()-top)
                                  for r in reversed(occupied) if r.top()<top)
                box=next((b for b in candidates if free(b)),None)
            if box is None:
                for r in occupied:
                    for x in (r.right()+1,r.left()-image.width()):
                        b=QRect(x,side,image.width(),image.height())
                        if free(b):
                            box=b
                            break
                    if box is not None:
                        break
            if box is None:
                image=_sprite(text,max(16,min(px,int((height-top)*.76))),width,face)
                box=QRect(align(image),top,image.width(),image.height())
                if not free(box):
                    continue
        place(i,[(box,image)])
    return [entry for i in sorted(results) for entry in results[i]]


def render_overlay(width:int,height:int,lines:list[Line],faces=()) -> QImage:
    """Use exactly the same shaping and layout in offline tests and live use."""
    image=_blank(width,height)
    if not image.isNull():
        with QPainter(image) as painter:
            for box,sprite in _layout(width,height,lines,faces):
                painter.drawImage(box.topLeft(),sprite)
    return image


def _identity(label):
    box,img=label
    return (*box.getRect(),img.cacheKey())


def _continue_threads(previous,lines,faces):
    """Keep neighbouring roots alternating when a previous root scrolls out."""
    if not previous or not faces:
        return faces
    result=list(faces)
    old_roots=[v for v in previous if v[-1].role in ("post","next")]
    lanes=[]
    for i,(x,y,w,h,text) in enumerate(lines):
        if not text or faces[i].owner or faces[i].role not in ("post","next"):
            continue
        lane=next((row for row in lanes if abs(lines[row[0]][0]-x)<=18),None)
        if lane is None:
            lane=[]
            lanes.append(lane)
        lane.append(i)
    for lane in lanes:
        swaps=[]
        for i in lane:
            x,y,w,h,text=lines[i]
            for a,b,_,_,old,face in old_roots:
                if text==old and abs(x-a)<10 and abs(y-b)<10:
                    swaps.append(face.role!=faces[i].role)
                    break
        if swaps and sum(swaps)>len(swaps)/2:
            for i in lane:
                role="post" if faces[i].role=="next" else "next"
                result[i]=replace(faces[i],role=role,color=tone(role,faces[i].paper))
    return tuple(result)


class Overlay(Surface):
    """Click-through tool window. Only changing labels are cross-faded."""
    vanished=Signal()
    unavailable=Signal()

    def __init__(self):
        super().__init__()
        self._labels=[]
        self._last=None
        self._area=QRect()
        self._placed={}
        self._memory={}
        self._travel={}
        self._covers=()
        self._out=[]
        self._in=set()
        self._transition=QTimer(self)
        self._transition.setInterval(16)
        self._transition.setTimerType(Qt.TimerType.PreciseTimer)
        self._transition.timeout.connect(self._advance)
        self._start=0.
        self._blend=1.
        self._moving=False
        self.typeface="pixel"
        self._typing={}
        self._intro=False
        self._intro_end=0.
        self._shards=[]

    def clear(self):
        self._transition.stop()
        self.hide()
        self._labels=[]
        self._last=None
        self._placed={}
        self._memory={}
        self._travel={}
        self._covers=()
        self._out=[]
        self._in=set()
        self._area=QRect()
        self._moving=False
        self._typing={}
        self._intro=False
        self._intro_end=0.
        self._shards=[]

    def arm_intro(self):
        """Only an explicit activation arms the first batch, never an Alt-Tab."""
        self._intro=True
        self._intro_end=0.

    def finish_intro(self):
        # New HUD notices arriving after a completed batch get the short fade.
        self._intro_end=0.

    def _visible_ink(self):
        """Freeze the currently visible strokes if interrupted mid-keystroke."""
        now=perf_counter()
        ink=[]
        for i,(box,img) in enumerate(self._labels+self._out):
            opacity=1-self._blend if i>=len(self._labels) else self._blend if i in self._in else 1.
            if opacity<=0:
                continue
            if i in self._typing or opacity<1.:
                layer=_blank(img.width(),img.height())
                with QPainter(layer) as p:
                    if i in self._typing:
                        draw_typing(p,layer.rect(),img,self._typing[i],now)
                    else:
                        p.setOpacity(opacity)
                        p.drawImage(0,0,img)
                layer.ink=getattr(img,"ink",None) if opacity>.8 else None
                img=layer
            ink.append((box,img))
        return ink

    def fade_out(self):
        if not self._labels or self._shards:
            return
        self._out=self._visible_ink()
        self._labels=[]
        self._in.clear()
        self._typing.clear()
        self._placed={}
        self._memory={}
        self._travel.clear()
        self._moving=False
        self._last=(self._last[0],None,None)
        self._start=perf_counter()
        self._blend=0.
        self._transition.start(16)

    def shatter(self):
        if self._shards:
            return True
        if not self._last or not (self._labels or self._out) or not self.isVisible():
            self.clear()
            return False
        self._transition.stop()
        scale=max(.8,min(1.65,self.canvas_scale()*.8))
        room=self._area.adjusted(-round(53*scale),-round(13*scale),
                                 round(53*scale),round(277*scale))
        room=room.intersected(QRect(*self._last[0]))
        diff=self._area.topLeft()-room.topLeft()
        labels=[(box.translated(diff),img) for box,img in self._visible_ink()]
        self._shards=fragment(labels,scale)
        self._typing={}
        self._in.clear()
        self._out=[]
        self._area=room
        if not self._shards or not self.place(room):
            self.clear()
            return False
        self._start=perf_counter()
        self._transition.setInterval(22)
        self._transition.start()
        self.update()
        return True

    def _advance(self):
        now=perf_counter()
        if self._shards:
            if now-self._start>=BREAK_SECONDS:
                self.clear()
                self.vanished.emit()
                return
            self.update()
            return
        # The final tick must also invalidate the last caret or fading glyph.
        dirty=QRegion()
        dpr=self.canvas_scale()
        def mark(box):
            return QRectF(box.x()/dpr,box.y()/dpr,box.width()/dpr,box.height()/dpr).toAlignedRect()
        for box,_ in self._out:
            dirty=dirty.united(mark(box))
        for i in self._in.union(self._typing):
            dirty=dirty.united(mark(self._labels[i][0]))
        self._typing={i:run for i,run in self._typing.items() if run.end>now}
        t=min(1.,(now-self._start)/FADE_SECONDS)
        self._blend=t*t*(3-2*t)
        if t>=1:
            if not self._labels:
                self.clear()
                return
            self._in.clear()
            self._out=[]
            if not self._typing:
                self._transition.stop()
                if self._trim_surface():
                    return
        self.update(dirty)

    def _trim_surface(self):
        """Release a large desktop-sized backing store once old ink has faded.

        Keep some slack around captions. Reposition the surface and translate
        the local coordinates together, leaving physical baselines untouched.
        """
        old=self._area
        pixels=old.width()*old.height()
        if (pixels<524288 or not self._labels or self._moving or self._shards
                or self._transition.isActive() or not self.isVisible()):
            return False
        bounds=QRect()
        for box,_ in self._labels:
            bounds=bounds.united(box)
        bounds=bounds.adjusted(-64,-22,64,22).intersected(QRect(0,0,old.width(),old.height()))
        if bounds.width()*bounds.height()*4>pixels:
            return False
        self._labels=[(box.translated(-bounds.x(),-bounds.y()),img) for box,img in self._labels]
        self._area=bounds.translated(old.topLeft())
        try:
            if self.place(self._area):
                self.update()
                return True
        except OSError:
            pass
        self.clear()
        self.unavailable.emit()
        return True

    def set_typeface(self,kind):
        if self.typeface==kind:
            return
        self.typeface=kind
        if self._shards:
            return
        # Explicit typography changes only invalidate raster placement.
        # The recognizer, translations and stability deadlines remain intact.
        old=self._last
        self._memory={}
        self._travel={}
        if old and old[1]:
            self.set_lines(*old,restyle=True)
        elif self._moving:
            # During an active scroll keep current positions until its
            # settled pass, without showing old-font offscreen neighbours.
            self._memory=dict(self._placed)

    def cover(self,rect,edges):
        """An unrelated topmost window must never receive the active caption."""
        if self._covers==edges:
            return
        self._covers=edges
        self.update()

    def visible_translations(self):
        """Location and text of actually placed translations, excluding author marks."""
        return {k[:5] for k,group in self._placed.items() if group and k[-1].role!="author"}

    def pan(self,rect,motion):
        """Reposition already shaped text. Keep a bounded ring of neighbours."""
        if not self._memory or not self._last or self._last[0]!=rect:
            return
        _,_,w,h=rect
        l,t,r,b=motion.box
        dy=motion.dy
        memory={}
        travel={}
        visible=[]
        pinned={}
        for key,group in self._memory.items():
            x,y,width,height,value,face=key
            # Offscreen rows keep their own viewport. A subsequent scroll in
            # a different pane must neither move them nor expose their ink.
            pane=self._travel.get(key)
            if pane:
                a,u,c,v=pane
                follows=(min(c,r)-max(a,l)>.5*min(c-a,r-l) and
                         min(v,b)-max(u,t)>.5*min(v-u,b-t) and
                         min(x+width,r)-max(x,l)>.20*width)
            else:
                follows=t<=y+height*.5<b and min(x+width,r)-max(x,l)>.27*width
            if follows:
                y+=dy
                if y+height< -2*h or y>3*h:
                    continue
                key=(x,y,width,height,value,face)
                group=[(box.translated(0,dy),img) for box,img in group]
                pane=motion.box
            memory[key]=group
            if not pane:
                pinned[key]=group
                visible.extend(group)
                continue
            travel[key]=pane
            _,top,_,bottom=pane
            if y+height<top or y>=bottom:
                continue
            region=QRect(0,top,w,bottom-top)
            pinned[key]=group
            for box,img in group:
                cropped=box.intersected(region)
                if cropped.isEmpty():
                    continue
                if cropped!=box:
                    img=img.copy(cropped.translated(-box.x(),-box.y()))
                visible.append((cropped,img))
        self._placed=pinned
        self._memory=memory
        self._travel=travel
        self._moving=True
        self._draw(rect,visible)
        self._last=(rect,None,None)

    def set_lines(self,rect,lines,faces=(),*,reading=False,restyle=False):
        if not faces:
            faces=(Face(typeface=self.typeface),)*len(lines)
        elif any(face.typeface!=self.typeface for face in faces):
            faces=tuple(replace(face,typeface=self.typeface) for face in faces)
        lines,faces=unique_lines(lines,faces)
        if reading:
            faces=_continue_threads(self._placed,lines,faces)
        key=(rect,tuple(lines),tuple(faces))
        if key==self._last and self.isVisible():
            return False
        placed={}
        previous=self._placed if self._last and self._last[0]==rect else {}
        if reading and previous:
            # Snap the fresh OCR to the already shifted raster on sub-glyph
            # differences. Preserve thread colours even as the first post exits.
            previous=dict(previous)
            for i,(x,y,w,h,text) in enumerate(lines):
                if not text or i>=len(faces):
                    continue
                face=faces[i]
                for old,labels in self._placed.items():
                    a,b,c,d,word,style=old
                    if (text==word and abs(x-a)<9 and abs(y-b)<7 and abs(d-h)<9 and
                        face.incomplete==style.incomplete and face.continuation==style.continuation and
                        face.byline==style.byline and face.typeface==style.typeface and
                        face.owner==style.owner and
                        (face.role==style.role or {face.role,style.role}=={"post","next"})):
                        previous[(x,y,w,h,text,face)]=labels
                        break
        labels=_layout(*rect[2:],lines,faces,pins=previous,placed=placed)
        if not labels:
            self.clear()
            return True
        shared=any(k in previous for k in placed)
        if reading and self._travel and (self._moving or shared):
            # Bound both count and total raster bytes. Drop the farthest rows
            # first, leaving roughly two viewports above and below this one.
            outside=[k for k in self._travel if k in self._memory and k not in self._placed]
            nearby={}
            cost=0
            for k in sorted(outside,key=lambda it:abs(it[1]-rect[3]//2)):
                group=self._memory[k]
                cost+=sum(img.sizeInBytes() for _,img in group)
                if cost>10*1024*1024 or len(nearby)>=96:
                    break
                nearby[k]=group
            self._memory=nearby
            self._travel={k:self._travel[k] for k in nearby}
        else:
            self._memory={}
            self._travel={}
        now=perf_counter()
        if self._intro:
            self._intro=False
            self._intro_end=now+.52
        opening=now<self._intro_end
        reveal={}
        if not self._moving and not restyle:
            # A cold scene arrives in batches. Do not restart completed rows
            # when a slower neighbour is finally ready.
            candidates=[]
            for k,group in placed.items():
                face=k[-1]
                if (k in previous or face.incomplete or face.role=="author" or
                    not (opening or face.typing)):
                    continue
                for box,img in group:
                    if getattr(img,"pointer",False) or getattr(img,"callout",None)=="inset":
                        continue
                    skip=0
                    if face.typing:
                        for old,prior in previous.items():
                            if (len(prior)==1 and k[4].startswith(old[4]) and
                                prior[0][0].topLeft()==box.topLeft()):
                                skip=prior[0][0].width()
                                break
                    candidates.append((box,img,face,skip))
            candidates.sort(key=lambda it:(not it[2].typing,-it[0].width()))
            for i,(box,img,face,skip) in enumerate(candidates):
                size=face.size or max(12,min(30,img.height()-4))
                n=max(1,(img.width()-skip)/size)
                duration=(min(.43,.13+.013*n) if opening else min(.30,.074+.012*n))
                start=now+min(i*.008,.064) if opening else now
                reveal[_identity((box,img))]=TypeRun(start,duration,size,skip,
                    i<2 or face.typing,not dark_paper(face.paper) and not hasattr(img,"guide"))
        # Retiring and re-inserting a caption at a different anchor must
        # not cross-fade two copies. Keep fades for genuinely changed text.
        moved=set()
        moved_in=set()
        settled_ink=set()
        if previous and not self._moving:
            incoming={k[4] for k in placed if k not in self._placed}
            for prior,group in self._placed.items():
                replacement=placed.get(prior)
                if replacement is not None:
                    # A neighbour can occupy the gap below an unchanged
                    # source. Move its entire label and pointer together.
                    if replacement is not group and [v[0] for v in replacement]!=[v[0] for v in group]:
                        moved.update(_identity(v) for v in group)
                        settled_ink.update(_identity(v) for v in replacement)
                elif prior[4] in incoming:
                    moved.update(_identity(v) for v in group)
                    moved_in.add(prior[4])
            if moved_in:
                settled_ink.update(_identity(v) for k,g in placed.items()
                                   if k not in self._placed and k[4] in moved_in for v in g)
        if self._memory:
            for old in tuple(self._memory):
                if any(k[4]==old[4] and same_place(k,old) for k in placed):
                    self._memory.pop(old,None)
                    self._travel.pop(old,None)
        self._placed=placed
        self._memory.update(placed)
        self._draw(rect,labels,animate=not self._moving and not restyle,reveal=reveal,
                   moved=moved,settled_ink=settled_ink)
        settled=self._moving
        self._moving=False
        self._last=key
        if settled or restyle:
            self._trim_surface()
        return True

    def _draw(self,rect,labels,*,animate=False,reveal=None,moved=(),settled_ink=()):
        left,top,width,height=rect
        area=QRect()
        for box,_ in labels:
            area=area.united(box)
        if area.isEmpty():
            self._labels=[]
            self._typing={}
            self._transition.stop()
            self.hide()
            return
        area.translate(left,top)
        old=[]
        carry={}
        if self.isVisible() and self._last and self._last[0]==rect:
            old=[(box.translated(self._area.topLeft()),image) for box,image in self._labels]
            if animate:
                for i,run in self._typing.items():
                    box,img=old[i]
                    carry[_identity((box.translated(-left,-top),img))]=run
            if moved:
                old=[(b,img) for b,img in old if _identity((b.translated(-left,-top),img)) not in moved]
            area=area.united(self._area)
        offset=self._area!=area or not self.isVisible()
        self._transition.stop()
        self._area=area
        self._labels=[(box.translated(left-area.x(),top-area.y()),img) for box,img in labels]
        carry.update(reveal or {})
        self._typing={i:carry[_identity(v)] for i,v in enumerate(labels) if _identity(v) in carry and _identity(v) not in settled_ink}
        self._in=set()
        self._out=[]
        self._blend=1.
        if animate:
            old=[(b.translated(-area.x(),-area.y()),img) for b,img in old]
            new_keys={_identity(v) for v in self._labels}
            old_keys={_identity(v) for v in old}
            continued={(self._labels[i][0].x(),self._labels[i][0].y(),r.skip)
                       for i,r in self._typing.items() if r.skip}
            self._out=[(b,img) for b,img in old if _identity((b,img)) not in new_keys
                       and (b.x(),b.y(),b.width()) not in continued]
            self._in={i for i,v in enumerate(self._labels) if _identity(v) not in old_keys and i not in self._typing
                      and _identity(labels[i]) not in settled_ink}
            if self._out or self._in:
                self._blend=.08
        if self._out or self._in or self._typing:
            self._start=perf_counter()
            self._transition.setInterval(20 if self._typing else 16)
            self._transition.start()
        if offset:
            if not self.place(area):
                self.clear()
                raise CaptureExclusionError("无法排除屏幕覆盖层")
        self.update()

    def paintEvent(self,event):
        with QPainter(self) as p:
            dpr=self.canvas_scale()
            p.scale(1/dpr,1/dpr)
            if self._covers and self._last:
                visible=QRegion(0,0,self._area.width(),self._area.height())
                x,y=self._last[0][:2]
                for l,t,r,b in self._covers:
                    visible=visible.subtracted(QRect(l+x-self._area.x(),t+y-self._area.y(),r-l,b-t))
                p.setClipRegion(visible)
            now=perf_counter()
            if self._shards:
                draw_shards(p,self._shards,now-self._start)
                return
            if self._out:
                p.setOpacity(1-self._blend)
                for box,image in self._out:
                    p.drawImage(box.topLeft(),image)
            for i,(box,image) in enumerate(self._labels):
                p.setOpacity(self._blend if i in self._in else 1.)
                if i in self._typing:
                    draw_typing(p,box,image,self._typing[i],now)
                else:
                    p.drawImage(box.topLeft(),image)
