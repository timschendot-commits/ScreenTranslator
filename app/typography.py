"""Shape and cache the actual ink of a label or a complete paragraph."""
from __future__ import annotations

from collections import OrderedDict
from dataclasses import replace
from functools import lru_cache, wraps
from math import ceil
import os
from pathlib import Path
import re
import sys

import numpy as np
from PySide6.QtCore import QPointF, QRect, Qt
from PySide6.QtGui import (QColor, QFont, QFontDatabase, QFontMetricsF, QGuiApplication, QImage,
                           QPainter, QTextCharFormat, QTextLayout, QTextOption)

from .reading import Face
from .emphasis import translated_word
from .social import dark_paper

GOLD=(255,218,62)


def _image_cache(entries,mebibytes):
    """GUI-thread LRU. An entry can be a label, a row tuple or a fitted paragraph.

    Measure the Qt allocation, including stride. Some layers share an image:
    counting it in each layer makes the limit conservative.
    """
    budget=mebibytes*1024*1024
    def decorate(render):
        items=OrderedDict()
        used=0
        @wraps(render)
        def cached(*args):
            nonlocal used
            if args in items:
                items.move_to_end(args)
                return items[args][0]
            result=render(*args)
            if isinstance(result,QImage):
                size=result.sizeInBytes()
            else:
                size=sum((row[1] if isinstance(row,tuple) else row).sizeInBytes() for row in result)
            if size<=budget:
                while items and (len(items)>=entries or used+size>budget):
                    used-=items.popitem(last=False)[1][1]
                items[args]=(result,size)
                used+=size
            return result
        def clear():
            nonlocal used
            items.clear()
            used=0
        cached.cache_clear=clear
        cached.cache_bytes=lambda:used
        cached.max_bytes=budget
        return cached
    return decorate


@lru_cache(maxsize=1)
def pixel_family() -> str:
    """Register Fusion Pixel for this process only, after QApplication exists."""
    path = Path(__file__).resolve().parents[1] / "assets" / "fonts" / "fusion-pixel-12px-proportional-zh_hans.ttf"
    index = QFontDatabase.addApplicationFont(str(path))
    if index < 0 and path.is_file():
        index = QFontDatabase.addApplicationFontFromData(path.read_bytes())
    names = QFontDatabase.applicationFontFamilies(index) if index >= 0 else []
    return names[0] if names else ""


@lru_cache(maxsize=1)
def _family():
    families = QFontDatabase.families()
    if sys.platform == "win32" and QGuiApplication.platformName() == "offscreen" and "Noto Sans SC" not in families:
        fonts = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
        for name in ("NotoSansSC-VF.ttf", "msyh.ttc"):
            if QFontDatabase.addApplicationFont(os.path.join(fonts, name)) >= 0:
                families = QFontDatabase.families()
                break
    for family in ("Noto Sans SC", "Microsoft YaHei UI", "Microsoft YaHei", "PingFang SC", "Noto Sans CJK SC", "WenQuanYi Micro Hei"):
        if family in families:
            return family
    return pixel_family() or QFont().family()


def blank(w, h):
    image=QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    return image


def _trim(image):
    alpha=np.frombuffer(image.constBits(),np.uint8).reshape(image.height(),-1)[:,3::4]
    xs=np.flatnonzero(alpha.any(axis=0))
    ys=np.flatnonzero(alpha.any(axis=1))
    if not len(xs) or not len(ys):
        return blank(1,1),0
    return image.copy(int(xs[0]),int(ys[0]),int(xs[-1]-xs[0]+1),int(ys[-1]-ys[0]+1)),int(xs[0])


def visible_text(text,face):
    value=(face.byline+"：" if face.byline else "")+text
    if face.incomplete or face.continuation:
        value=value.rstrip("。. \t…，,、:：")+"…"
    return value


def ink_for(face):
    if face.incomplete:
        return (71,228,196) if dark_paper(face.paper) else (0,111,97)
    return face.color


def _format(text,face):
    spans=[]
    def add(start,end,color,underline=False,strong=False,italic=False):
        fmt=QTextCharFormat()
        fmt.setForeground(QColor(*color))
        if underline:
            fmt.setFontUnderline(True)
        if strong:
            fmt.setFontWeight(QFont.Weight.Bold)
        if italic:
            fmt.setFontItalic(True)
        block=QTextLayout.FormatRange()
        block.start=len(text[:start].encode("utf-16-le"))//2
        block.length=len(text[start:end].encode("utf-16-le"))//2
        block.format=fmt
        spans.append(block)
    if face.incomplete:
        return spans
    if face.accent and "：" in text:
        add(0,text.index("：")+1,face.accent,strong=True)
    for emphasis in face.emphasis:
        span=translated_word(emphasis,text)
        if span:
            add(*span,emphasis.color or face.color,emphasis.underline,emphasis.bold,emphasis.italic)
    for word,rgb in face.links:
        for match in re.finditer(re.escape(word),text,re.I):
            add(match.start(),match.end(),rgb,True)
    if face.continuation and text.endswith("…") and face.color!=GOLD:
        add(len(text)-1,len(text),(71,228,196) if dark_paper(face.paper) else (0,111,97))
    return spans


def _outline(ink,px,face,compact):
    color=ink_for(face)
    light=.213*color[0]+.715*color[1]+.072*color[2]>138
    # A keyed light or dark outline remains legible when the game moves
    # behind it. In a narrow interline slot use the original paper as halo.
    r=0 if compact else max(1,round(px/18))
    pad=r+(1 if r else 0)
    out=blank(ink.width()+2*pad,ink.height()+2*pad)
    with QPainter(out) as p:
        if r:
            mask=ink.copy()
            with QPainter(mask) as m:
                m.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
                m.fillRect(mask.rect(),QColor(49,37,12) if color==GOLD else
                           QColor(11,18,28) if light else QColor(253,254,255))
            for opacity,points in ((.34,((-r,r+1),(0,r+1),(r,r+1))),
                                   (.65,((-r,-r),(r,-r),(-r,r),(r,r))),
                                   (.95,((-r,0),(r,0),(0,-r),(0,r)))):
                p.setOpacity(opacity if not face.paper else opacity*.65)
                for dx,dy in points:
                    p.drawImage(pad+dx,pad+dy,mask)
            p.setOpacity(1)
        p.drawImage(pad,pad,ink)
    if face.incomplete:
        # Attenuate the finished label including the outline once. Stacking
        # translucent draws would make multi-stroke characters opaque again.
        with QPainter(out) as p:
            p.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
            p.fillRect(out.rect(),QColor(0,0,0,109 if face.obscured else 144))
    return out


@lru_cache(maxsize=112)
def _font(px,typeface,bold,underline,quote):
    pixel=pixel_family() if typeface=="pixel" else ""
    font=QFont(pixel or _family())
    font.setPixelSize(px)
    if pixel:
        # The original 12-pixel grid scales exactly at integer multiples.
        # Other sizes keep the pixel contours with grayscale edge coverage.
        font.setStyleStrategy(QFont.StyleStrategy.NoAntialias if px%12==0
                              else QFont.StyleStrategy.NoSubpixelAntialias)
        font.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
    else:
        font.setStyleStrategy(QFont.StyleStrategy.NoSubpixelAntialias)
        font.setWeight(QFont.Weight.Medium)
    if bold:
        font.setWeight(QFont.Weight.Bold)
    font.setUnderline(underline)
    font.setItalic(quote)
    return font


def _font_for(px,face):
    return _font(px,face.typeface,face.bold and not face.incomplete,face.underline,face.role=="quote")


@lru_cache(maxsize=250)
def advance(value,px,face):
    """Cheap preflight for tight spaces, without creating a single raster."""
    return QFontMetricsF(_font_for(px,face)).horizontalAdvance(value)


@_image_cache(320,12)
def _raster(text,px,limit,face,compact):
    if not text:
        return ()
    font=_font_for(px,face)
    option=QTextOption()
    option.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
    layout=QTextLayout(text,font)
    layout.setFormats(_format(text,face))
    layout.setTextOption(option)
    pad=ceil(px*.5)+4
    border=0 if compact else 2*(1+max(1,round(px/18)))
    layout.beginLayout()
    lines=[]
    while (row:=layout.createLine()).isValid():
        row.setLineWidth(max(1,limit-border-2))
        lines.append(row)
    layout.endLayout()
    shaped=[]
    for row in lines:
        image=blank(ceil(row.naturalTextWidth())+pad*2,ceil(row.height())+pad*2)
        with QPainter(image) as p:
            p.setPen(QColor(*ink_for(face)))
            row.draw(p,QPointF(pad,pad))
        ink,trim_x=_trim(image)
        tile=_outline(ink,px,face,compact)
        # Retain the actual advances on the cached Qt image. A reveal should
        # not slice through mixed-width Latin names, punctuation or Han glyphs.
        dx=pad-trim_x+border//2
        starts=sorted({round(pos.x())+dx for run in row.glyphRuns() for pos in run.positions()})
        ends=tuple(x for x in starts[1:] if 0<x<tile.width())+(tile.width(),)
        tile.glyph_rows=((0,0,tile.height(),ends),)
        tile.ink=None if face.incomplete else face.color
        shaped.append(tile)
    return tuple(shaped)


def _inline(face):
    # Slot geometry is not part of the glyph cache key, especially on scroll.
    return replace(face,slots=(),column=0,byline="",owner="",avoid=(),typing=False,source_boxes=())


def sprite(text,px,limit,face=Face()):
    return _sprite(visible_text(text,face),px,limit,_inline(face),bool(face.column))


@_image_cache(148,8)
def _sprite(value,px,limit,attr,left_aligned):
    lines=_raster(value,px,limit,attr,False)
    if not lines:
        return blank(1,1)
    if len(lines)==1:
        return lines[0]
    if 2<=len(lines)<=6:
        # Break a two-sentence note at a full stop, not at the last one or
        # two Han characters. Fall back to a balanced width for a long clause.
        chunks=re.split(r'(?<=[。？！；])(?=[^”」』])|(?<=[!?\.] )(?=[A-Z])',value)
        if len(chunks)==len(lines):
            natural=tuple(im for chunk in chunks for im in _raster(chunk,px,limit,attr,False))
            if len(natural)==len(lines):
                lines=natural
        if lines[-1].width()<max(a.width() for a in lines)*.48:
            target=min(limit,ceil(sum(a.width() for a in lines)*1.10/len(lines))+4)
            balanced=_raster(value,px,target,attr,False)
            if len(balanced)==len(lines):
                lines=balanced
    gap=max(1,round(px*(.15 if attr.color==GOLD else .07)))
    image=blank(max(a.width() for a in lines),sum(a.height()+gap for a in lines)-gap)
    rows=[]
    with QPainter(image) as painter:
        y=0
        for a in lines:
            x=0 if left_aligned else (image.width()-a.width())//2
            painter.drawImage(x,y,a)
            rows.append((x,y,a.height(),a.glyph_rows[0][-1]))
            y+=a.height()+gap
    image.glyph_rows=tuple(rows)
    image.ink=lines[0].ink
    return image


def _flow(images,slots,px):
    """Fit all lines before distributing leading. Keep a whole run or none."""
    n=len(images)
    gap=max(1,round(px*.12))
    if sum(im.height() for im in images)>sum(s for _,s in slots):
        return ()
    # Each state maps a number of fully allocated lines to its best assignment.
    # All contiguous rows in one slot share its unused vertical padding.
    states={0:(0,())}
    for i,(off,space) in enumerate(slots):
        if space<=0:
            continue
        next_states=dict(states)
        for start,(cost,groups) in states.items():
            height=0
            penalty=cost
            for end in range(start+1,n+1):
                height+=images[end-1].height()+(gap if end>start+1 else 0)
                if height>space:
                    break
                target=round(end*len(slots)/n)-1
                penalty+=abs(target-i)*3+(end-start-1)
                if end not in next_states or penalty<next_states[end][0]:
                    top=off+min(2,(space-height)//2)
                    next_states[end]=(penalty,groups+((start,end,top),))
        states=next_states
    if n not in states:
        return ()
    lines=[]
    for start,end,top in states[n][1]:
        for im in images[start:end]:
            lines.append((top,im))
            top+=im.height()+gap
    return tuple(lines)


def document_lines(text,face,width,px):
    """Use one layout per paragraph. Do not translate or align OCR rows separately."""
    return _document_lines(visible_text(text,face),_inline(face),face.slots,width,px)


def _sentences(parts,width,px,attr):
    """Pack complete sentences before allowing Qt to split a word or clause."""
    rows=[]
    run=""
    for part in parts:
        if run and advance(run+part,px,attr)>width-3:
            rows.append(run)
            run=""
        run+=part
    if run:
        rows.append(run)
    return rows


@_image_cache(180,6)
def _document_lines(value,attr,slots,width,px):
    if len(value)>=8:
        # A full row of Han glyphs occupies most of its em. Reject impossible
        # gaps before drawing every possible size of a long paragraph.
        capacity=sum(int(space/(px*.83)) for _,space in slots)
        if not capacity or advance(value,px,attr)>capacity*width*1.02:
            return ()
    parts=re.split(r'(?<=[。！？])(?=[^”」』])|(?<=[!?\.] )(?=[A-Z])',value)
    usable=sum(space>=round(px*.92) for _,space in slots)
    groups=[parts] if 1<len(parts)<=usable else []
    if len(parts)>usable>=2:
        packed=_sentences(parts,width,px,attr)
        if 1<len(packed)<=usable:
            groups.append(packed)
    groups.append([value])
    for parts in groups:
        images=tuple(image for part in parts for image in _raster(part,px,width,attr,True))
        if not images or any(a.width()>width for a in images):
            continue
        fitted=_flow(images,slots,px)
        if fitted:
            if len(parts)==1 and len(images)==2 and images[1].width()<images[0].width()*.45:
                # Avoid a tiny orphan line at the end of a wide paragraph.
                balanced=_raster(value,px,ceil(sum(a.width() for a in images)*.56),attr,True)
                if len(balanced)==2 and all(a.width()<=width for a in balanced):
                    fitted=_flow(balanced,slots,px) or fitted
            return fitted
    return ()


def marker(source,face):
    w=max(2,source.width())
    h=max(2,min(4,round(face.size/9)))
    img=blank(w,h)
    with QPainter(img) as p:
        p.fillRect(img.rect(),QColor(*face.color,224))
    return QRect(source.left(),source.bottom()+2,w,h),img
