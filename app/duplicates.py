"""Suppress duplicate detections, never deduplicate a page by text alone."""
from __future__ import annotations


def same_place(a,b):
    x,y,w,h=a[:4]
    l,t,c,d=b[:4]
    return (min(y+h,t+d)-max(y,t) >= .62*min(h,d) and
            min(x+w,l+c)-max(x,l) >= .70*min(w,c))


def _contained(a,b):
    if a==b:
        return True
    if min(len(a),len(b))<3:
        return False
    return a in b or b in a


def detections(rows):
    """A detector may return both a word and the wider line around it."""
    if len(rows)<2:
        return rows
    kept=[]
    for r in rows:  # sorted by vertical centre
        x,y,w,h,word,p=r
        new=True
        for i in range(len(kept)-1,-1,-1):
            other=kept[i]
            if y-other[1]>max(96,h*3):
                break
            if not same_place(r,other):
                continue
            a="".join(word.casefold().split())
            b="".join(other[4].casefold().split())
            if not _contained(a,b):
                # A second pass can decode the very same strokes differently.
                # Require coverage of both boxes, not just of the smaller word.
                l,t,c,d=other[:4]
                if (min(x+w,l+c)-max(x,l)<.84*max(w,c) or
                        min(y+h,t+d)-max(y,t)<.74*max(h,d)):
                    continue
                prefer=(p,len(a))>(other[5],len(b))
            else:
                prefer=(len(a),p)>(len(b),other[5])
            if prefer:
                kept[i]=r
            new=False
            break
        if new:
            kept.append(r)
    return kept


def unique_lines(lines,faces):
    """Last line of defence for two cache keys for a single source box."""
    if len(lines)<2:
        return lines,faces
    seen={}
    remove=set()
    for i,row in enumerate(lines):
        if not row[4]:
            continue
        face=faces[i]
        key=(" ".join(row[4].split()),face.byline,face.owner,face.role=="author")
        prior=seen.setdefault(key,[])
        for j in prior:
            if j in remove or not same_place(row,lines[j]):
                continue
            old=faces[j]
            if (face.incomplete,face.obscured,-row[2])<(old.incomplete,old.obscured,-lines[j][2]):
                remove.add(j)
            else:
                remove.add(i)
                break
        prior.append(i)
    if not remove:
        return lines,faces
    return (tuple(v for i,v in enumerate(lines) if i not in remove),
            tuple(v for i,v in enumerate(faces) if i not in remove))
