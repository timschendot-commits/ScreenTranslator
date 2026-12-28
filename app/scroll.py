"""Estimate vertical scrolling from thin projections, without storing page images."""
from __future__ import annotations
from dataclasses import dataclass

import cv2
import numpy as np


@dataclass(frozen=True,slots=True)
class Motion:
    dy:int
    # Local bounds of the scrolling pane, excluding stationary toolbars.
    box:tuple[int,int,int,int]


class DisplayScroll:
    """Compare within each physical monitor and return capture-local motion."""
    def __init__(self,displays):
        self.lenses=[(box,ScrollLens()) for box in displays] if len(displays)>1 else [(None,ScrollLens())]

    def sample(self,frame,now):
        result=[]
        for box,lens in self.lenses:
            if box is None:
                motion=lens.sample(frame,now)
                return [motion] if motion else []
            x,y,r,b=box
            motion=lens.sample(frame[y:b,x:r],now)
            if motion:
                l,t,u,v=motion.box
                result.append(Motion(motion.dy,(x+l,y+t,x+u,y+v)))
        return result


class ScrollLens:
    """Match several textured bands. Uniform motion must win an independent vote."""
    def __init__(self):
        self.prev=None
        self.bounds=None
        self.last_at=0.

    def sample(self,frame,now):
        h,w=frame.shape[:2]
        if h<160 or w<120:
            return None
        width=min(272,max(64,w//6))
        gray=cv2.cvtColor(cv2.resize(frame,(width,h)),cv2.COLOR_BGR2GRAY)
        prev,self.prev=self.prev,gray
        if prev is None or prev.shape!=gray.shape:
            return None
        change=cv2.threshold(cv2.absdiff(prev,gray),12,255,cv2.THRESH_BINARY)[1]
        if cv2.countNonZero(change)<max(72,change.size*.0018):
            return None
        row=cv2.reduce(change,1,cv2.REDUCE_SUM,dtype=cv2.CV_32S).ravel()//255
        col=cv2.reduce(change,0,cv2.REDUCE_SUM,dtype=cv2.CV_32S).ravel()//255
        ys=np.flatnonzero(row>=max(2,width//110))
        xs=np.flatnonzero(col>=max(4,min(h//36,len(ys)//12)))
        if len(ys)<max(20,h//24) or len(xs)<max(8,width//18):
            return None
        # Counters, ads and notifications can change in a second window
        # during a scroll. Start from the columns with distributed change,
        # rather than stretching the pane to every changed pixel.
        spread=cv2.resize(change,(width,20),interpolation=cv2.INTER_AREA)
        activity=np.count_nonzero(spread>4,axis=0)
        core=xs[activity[xs]>=max(3,int(activity.max()*.24))]
        if len(core)>=max(8,len(xs)*.20):
            cuts=np.flatnonzero(np.diff(core)>max(7,width//20))+1
            groups=np.split(core,cuts)
            strongest=max(groups,key=lambda group:activity[group].sum())
            if len(strongest)>=8:
                xs=strongest
        left,right=int(xs[0]),int(xs[-1])+1
        if left>0 or right<width:
            row=cv2.reduce(change[:,left:right],1,cv2.REDUCE_SUM,dtype=cv2.CV_32S).ravel()//255
            ys=np.flatnonzero(row>=max(2,(right-left)//110))
            if len(ys)<max(20,h//24):
                return None
        top,bottom=int(ys[0]),int(ys[-1])+1
        span=bottom-top
        if span<min(150,h*.24):
            return None
        # Preserve vertical resolution exactly. Horizontal gradients retain
        # the shape of text and suppress the effect of one static background.
        def signal(tile):
            dx=cv2.absdiff(tile[:,left:right-1],tile[:,left+1:right])
            return cv2.resize(dx,(min(12,dx.shape[1]),h),interpolation=cv2.INTER_AREA)
        old=signal(prev)
        new=signal(gray)
        band=max(22,min(65,span//8))
        if band*2>=span:
            return None
        votes=[]
        for part in np.array_split(ys,7):
            center=int(part[len(part)//2])
            start=max(top,min(bottom-band,center-band//2))
            ref=old[start:start+band]
            if cv2.meanStdDev(ref)[1][0,0]<2.4:
                continue
            scores=cv2.matchTemplate(new[top:bottom],ref,cv2.TM_CCOEFF_NORMED)
            _,score,_,(_,found)=cv2.minMaxLoc(scores)
            dy=int(found+top-start)
            if score>.76 and dy and abs(dy)<.85*span:
                votes.append((dy,score))
        if len(votes)<2:
            return None
        candidates={n:sum(s for d,s in votes if abs(d-n)<=1) for n,_ in votes}
        dy=max(candidates,key=lambda n:(candidates[n],-abs(n)))
        if candidates[dy]<max(1.65,len(votes)*.56):
            return None
        # Test the proposed offset on the actual projected pixels, independent
        # of the matchTemplate feature vector. Reject a random animation.
        a,b=max(top,top-dy),min(bottom,bottom-dy)
        if b-a<band*1.25:
            return None
        costs={}
        for delta in (dy,dy-1,dy+1,0):
            if a+delta<0 or b+delta>h:
                continue
            costs[delta]=cv2.norm(prev[a:b,left:right],gray[a+delta:b+delta,left:right],cv2.NORM_L1)
        dy=min(costs,key=costs.get)
        if dy==0 or costs[dy]>.48*costs[0]:
            return None
        # Bound the viewport by rows which actually travelled. An unrelated
        # blinking footer must not pull a stationary control into the page.
        def errors(delta):
            diff=cv2.absdiff(prev[a:b,left:right],gray[a+delta:b+delta,left:right])
            return cv2.reduce(diff,1,cv2.REDUCE_SUM,dtype=cv2.CV_32S).ravel()
        zero=errors(0)
        moved=errors(dy)
        # A solid rectangle turning off can also "match" a blank row next
        # to it. Verify horizontal detail before accepting the outer bounds.
        detail=old[a:b].max(axis=1)
        support=np.flatnonzero((zero>max(80,(right-left)*2)) & (moved<zero*.40)
                               & (detail>=6) & (new[a+dy:b+dy].max(axis=1)>=6))
        if len(support)>=max(12,band//3):
            top=max(top,a+int(support[0])+min(0,dy))
            bottom=min(bottom,a+int(support[-1])+max(0,dy)+1)
        # Pad blanks around the first and last glyphs; keep a stationary
        # toolbar from joining the moving region when the user scrolls back.
        pad=max(9,min(30,h//45))
        l=max(0,round(left*w/width)-2*pad)
        r=min(w,round(right*w/width)+2*pad)
        t=max(0,top-pad)
        b=min(h,bottom+pad)
        if now-self.last_at<.42 and self.bounds:
            x1,y1,x2,y2=self.bounds
            if min(r,x2)-max(l,x1)>min(r-l,x2-x1)*.55:
                l,t,r,b=min(x1,l),min(y1,t),max(x2,r),max(y2,b)
        self.last_at=now
        self.bounds=l,t,r,b
        return Motion(dy,self.bounds)
