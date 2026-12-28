"""Local capture, time-based recognition, scroll tracking and translation."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from threading import Condition, Thread
from time import perf_counter, sleep
import psutil
import sys

from PySide6.QtCore import QObject, Signal

from .language import split_speaker, useful_output
from .chinese import useful_english


class ComputeBudget:
    """Avoid long OpenMP barrier waits on a saturated gaming CPU."""
    def __init__(self):
        self.busy=False
        self.hot=self.cool=0

    def sample(self,usage):
        self.hot=self.hot+1 if usage>=85 else 0
        self.cool=self.cool+1 if usage<=65 else 0
        if not self.busy and (usage>=94 or self.hot>=2):
            self.busy=True
            return True
        if self.busy and self.cool>=8:
            self.busy=False
            return False
        return None


@dataclass(frozen=True, slots=True)
class Scene:
    session: int
    serial: int
    rect: tuple
    rows: tuple
    started: float
    grab: float
    ocr: float
    matched: int = 0
    inference: float = 0.0
    faces: tuple = ()
    reading: bool = False
    reverse: bool = False

    def captions(self):
        """Select dialogue without promoting page titles or dimmed fragments."""
        found=set()
        _,_,width,height=self.rect
        for (x,y,w,h,s,_),face in zip(self.rows,self.faces):
            if face.slots or face.role or face.incomplete or face.obscured:
                continue
            name,role,_=split_speaker(s)
            subtitle=(not self.reading and y+h/2>height*.51 and
                      abs(x+w/2-width/2)<width*.27 and
                      (len(s)>=6 if self.reverse else len(s)>12 and " " in s)
                      and s.endswith((".","!","?","。","！","？")))
            if face.typing or name or role or subtitle:
                found.add(s)
        return found

    def styled(self,translator):
        if not any(face.emphasis for face in self.faces):
            return self
        return replace(self,faces=tuple(translator.decorate(row[4],face)
                                       for row,face in zip(self.rows,self.faces)))

    def display(self,answers):
        lines=[]
        useful = useful_english if self.reverse else useful_output
        for i,(x,y,w,h,s,_) in enumerate(self.rows):
            if self.faces and self.faces[i].role=="author":
                value=s
            else:
                result=answers.get(s,"")
                value=result if useful(s,result) else ""
            lines.append((x,y,w,h,value))
        return lines


class Observation:
    """One sequential OCR state, used inline for games and off-thread for pages."""
    def __init__(self,ocr,reading,speakers=None,*,current=None,displays=(),reverse=False,lens=None):
        from .tracking import Tracker,DisplayTrackers
        self.track=(DisplayTrackers(displays,detailed=reading) if len(displays)>1
                    else Tracker(raw=True,detailed=reading))
        self.ocr=ocr
        self.reading=reading
        self.speakers=speakers
        self.reverse=reverse
        self.lens=lens
        self.edges=None
        self.first=True
        self.current=current
        self.cancelled=False
        self.measurements={}

    def active(self):
        return not self.cancelled and (self.current is None or self.current())

    def scan(self,frame,started,grabbed,edges,*,review=None):
        from .reading import prepare
        from .tracking import intersects
        raw=self.track.scan(frame,self.ocr,grabbed if review is None else review,
                            current=self.active if self.current else None)
        if not self.active():
            return None,(started,grabbed,perf_counter()),None
        if self.first:
            raw=self.track.lines
        if self.edges!=edges:
            raw=self.track.lines
            self.measurements.clear()
        elif self.measurements and self.track.region:
            # Geometry, colour and emphasis are unchanged outside the OCR
            # crop. The values contain scalar measurements only, never tiles.
            l,t,r,b=self.track.region
            region=l,t-5,r,b+5
            self.measurements={row:v for row,v in self.measurements.items()
                               if not intersects(region,row)}
        self.first=False
        self.edges=edges
        if raw and self.lens:
            raw=self.lens.nearby(raw)
        items=None if raw is None else prepare(frame,raw,reading=self.reading,edges=edges,
                                                speakers=self.speakers,measurements=self.measurements,
                                                reverse=self.reverse)
        done=perf_counter()
        return items,(started,grabbed,done),self.track.region


class Live(QObject):
    ready=Signal()
    error=Signal(int,str)
    result=Signal(object,object,bool)
    source=Signal(int,str)
    moved=Signal(int,object,object)

    def __init__(self):
        super().__init__()
        self.lock=Condition()
        self.session=0
        self.serial=0
        self.rect=None
        self.focus=None
        self.displays=()
        self.reading=False
        self.reverse=False
        self.lens=None
        self.pending=None
        self.budget=ComputeBudget()
        self.retune=None
        self.sampled_at=0.
        self.closed=False
        self.translator=None
        self.engines={}
        self.warm=None
        self.cool_at=None
        self.reader=Thread(target=self._reader,name="recognition")
        self.worker=Thread(target=self._translate,name="translation")

    def launch(self):
        # comtypes pairs its import-time COM initialization with an atexit
        # call on the main thread. Never let its first import be on a worker.
        if sys.platform=="win32":
            import comtypes
        self.reader.start()

    def select(self,rect,*,focus=None,reading=False,displays=(),reverse=False,lens=None):
        with self.lock:
            self.session+=1
            self.rect=rect
            self.focus=focus
            self.displays=displays if not focus else ()
            self.reading=reading
            self.reverse=reverse
            self.lens=lens
            if self.engines:
                if rect:
                    self.cool_at=None
                    self.warm=(self.session,reverse)
                else:
                    self.warm=None
                    self.cool_at=perf_counter()+15.
            self.pending=None
            self.lock.notify_all()
            return self.session

    def shutdown(self):
        with self.lock:
            self.closed=True
            self.select(None)
        if self.reader.ident is not None:
            self.reader.join()
        if self.worker.ident is not None:
            self.worker.join()

    def _reader(self):
        if sys.platform!="win32":
            return self._load()
        import comtypes
        comtypes.CoInitializeEx(comtypes.COINIT_MULTITHREADED)
        try:
            self._load()
        finally:
            comtypes.CoUninitialize()

    def _load(self):
        try:
            psutil.cpu_percent(None)
            import cv2
            from .ocr import OCR
            from .translation import Translator
            from .reverse import ReverseTranslator
            from .capture import Desktop
            from .language import _words
            cv2.setNumThreads(1)
            ocr=OCR(boundaries=True)
            _words()
            # No frame is acquired until the user explicitly starts.
            try:
                if sys.platform=="win32":
                    import dxcam
            except Exception:
                pass
            self.budget.sample(psutil.cpu_percent(None))
            self.sampled_at=perf_counter()
            self.engines={False:Translator(defer=True),True:ReverseTranslator(defer=True)}
            self.translator=self.engines[self.reverse]
            self.worker.start()
            self.ready.emit()
        except Exception as exc:
            self.error.emit(-1,f"离线组件加载失败 · {type(exc).__name__} · {str(exc)[:140]}")
            return
        # No extra thread is started until a page actually needs recognition.
        with ThreadPoolExecutor(max_workers=1,thread_name_prefix="page") as pages:
            while True:
                with self.lock:
                    self.lock.wait_for(lambda:self.closed or self.rect is not None)
                    if self.closed:
                        break
                    rect,epoch,focus,reading=self.rect,self.session,self.focus,self.reading
                    displays,reverse,lens=self.displays,self.reverse,self.lens
                capture=None
                try:
                    capture=Desktop(rect)
                    self._watch(epoch,rect,focus,reading,capture,ocr,pages,displays,reverse,lens)
                except PermissionError as exc:
                    self._fail(epoch,"permission:"+str(exc)[:100])
                except Exception as exc:
                    self._fail(epoch,f"读取画面失败 · {type(exc).__name__}，请切至无边框窗口后重试")
                finally:
                    if capture:
                        capture.close()
                    capture=None
                # If the foreground changed, let the Qt timer replace this
                # session before opening another backend for the same window.
                with self.lock:
                    if self.session==epoch and self.rect is not None:
                        self.lock.wait_for(lambda:self.closed or self.session!=epoch,.055)

    def _watch(self,epoch,rect,focus,reading,capture,ocr,pages,displays=(),reverse=False,near=None):
        from .capture import active_handle, mask_overlaps, occluders, visible_layers
        from .scroll import DisplayScroll
        from .social import SpeakerColors
        from .stability import Stabilizer,HOLD
        backend=None
        stable=Stabilizer()
        speakers=SpeakerColors()
        def current():
            return self.session==epoch and not self.closed
        scan=Observation(ocr,reading,speakers,current=current,displays=displays,reverse=reverse,lens=near)
        lens=DisplayScroll(displays) if reading and near is None else None
        future=job=pending=None
        resume=0.
        blank_at=0.
        next_scan=0.
        edges=()
        last_edges=-1.
        active_until=0.
        try:
            if hasattr(capture,"prime") and current():
                # Poll only a small GDI rectangle in hover mode. For other
                # Windows views overlap the first recognition with DXGI setup.
                if focus and active_handle()!=focus:
                    return
                try:
                    capture.prime()
                except Exception:
                    capture.close()
                if near is None:
                    started=perf_counter()
                    edges=occluders(focus,rect) if focus else visible_layers(rect)
                    last_edges=started
                    first=None
                    if capture.compat is not None:
                        try:
                            first=capture.read()
                        except Exception:
                            capture.close()
                    grabbed=perf_counter()
                    if not current() or (focus and active_handle()!=focus):
                        return
                    if first is not None and first.shape[1::-1]==rect[2:]:
                        if focus and edges:
                            first=mask_overlaps(first,edges)
                        job=scan
                        future=pages.submit(job.scan,first,started,grabbed,edges)
                    first=None
                    capture.promote()
                    if future is not None:
                        items,stamp,_=future.result()
                        future=job=None
                        if not current() or (focus and active_handle()!=focus):
                            return
                        # Maintain the same obscuration grace period on cold
                        # start. Only the normal OCR time counts towards it.
                        now=perf_counter()
                        stable.update(items,max(stamp[1],now-.045),stamp)
                        if not current():
                            return
            while self.session==epoch and self.rect is not None:
                started=perf_counter()
                if started-self.sampled_at>=1.:
                    self.sampled_at=started
                    change=self.budget.sample(psutil.cpu_percent(None))
                    if change is not None:
                        with self.lock:
                            self.retune=change
                            self.lock.notify_all()
                if focus and active_handle()!=focus:
                    # The UI timer will invalidate the session immediately.
                    return
                if started-last_edges>(.065 if focus else .14):
                    if focus:
                        edges=occluders(focus,rect)
                    else:
                        edges=visible_layers(rect)
                    last_edges=started
                frame=capture.read()
                grabbed=perf_counter()
                if self.session!=epoch or (focus and active_handle()!=focus):
                    return
                if backend!=capture.name:
                    backend=capture.name
                    self.source.emit(epoch,backend)
                delay=(.017 if reading else .026) if backend in ("DXGI","ScreenCaptureKit") else (.035 if reading or near else .067)
                items=None
                stamp=None
                if frame is not None:
                    active_until=grabbed+.35
                    if frame.shape[1::-1]!=rect[2:]:
                        raise RuntimeError("屏幕尺寸已更改")
                    if focus and edges:
                        frame=mask_overlaps(frame,edges)
                    if lens is not None and (motions:=lens.sample(frame,grabbed)):
                        # Discard any recognition/inference that belonged to
                        # the old position. Pan is not a translation sample.
                        with self.lock:
                            if self.session!=epoch:
                                return
                            self.serial+=1
                            self.pending=None
                        for motion in motions:
                            self.moved.emit(epoch,rect,motion)
                        if future is None and len(displays)>1:
                            # No worker owns this state. Force a new reading
                            # even if we scroll back to exactly the first frame.
                            # Keep ink measurements on the stationary displays.
                            scan.first=True
                        else:
                            scan.cancelled=True
                            scan=Observation(ocr,True,speakers,current=current,displays=displays,reverse=reverse,lens=near)
                        stable.clear()
                        resume=grabbed+.085
                        blank_at=0.
                    if reading:
                        pending=(frame,started,grabbed,edges)
                    else:
                        items,stamp,region=scan.scan(frame,started,grabbed,edges)
                        # Keep only a reference to the most recent capture
                        # until the short review deadline. No frame copy here.
                        pending=(frame,started,grabbed,edges) if scan.track.review_at else None
                        if region is not None:
                            x,y,r,b=region
                            delay=.098 if (r-x)*(b-y)>rect[2]*rect[3]*.55 else .042
                elif not reading and pending is not None and grabbed>=scan.track.review_at:
                    items,stamp,_=scan.scan(*pending,review=grabbed)
                    pending=None
                if reading:
                    if future is not None and future.done():
                        if job is scan:
                            items,stamp,region=future.result()
                            if items==[] and resume:
                                blank_at=perf_counter()+HOLD
                            elif items:
                                blank_at=0.
                            resume=0.
                        future=None
                    if pending is not None and future is None and grabbed>=max(resume,next_scan):
                        frame0,t,g,e=pending
                        pending=None
                        # Copy only one accepted frame. A DXGI buffer can be
                        # overwritten by the next grab while OCR is running.
                        job=scan
                        future=pages.submit(job.scan,frame0.copy(),t,g,e)
                        next_scan=grabbed+.055
                now=perf_counter()
                # OCR time already elapsed since this observation. Count up
                # to 45 ms of it towards confirmation, without letting one
                # expensive full-frame pass skip the incomplete-text hold.
                observed=max(stamp[1],now-.045) if stamp and items is not None else now
                updates=stable.update(items,observed,stamp)
                if stable.deadline<=now:
                    confirmed=stable.update(None,now,stamp)
                    if confirmed is not None:
                        updates=confirmed
                if blank_at and now>=blank_at:
                    updates=[]
                    blank_at=0.
                if updates is not None:
                    t,g,d=stable.stamp or stamp or (started,grabbed,now)
                    self._submit(epoch,rect,[r.row for r in updates],t,g,d,
                                 faces=tuple(r.face for r in updates))
                # A static desktop produces no new DXGI frames. Wake in time
                # to confirm/expire captions even if no other pixel changes.
                now=perf_counter()
                wait=max(.002,min(started+delay,stable.deadline)-now)
                # On Windows a 17 ms Condition wait can span two 15.6 ms
                # ticks. CPython's sleep uses a high-resolution waitable
                # timer. Keep longer/idle waits interruptible and recheck the
                # session before the next grab, without spinning or changing
                # system timer resolution.
                if wait<=.026 and (now<active_until or stable.deadline<=now+wait or future is not None):
                    if current():
                        sleep(wait)
                else:
                    with self.lock:
                        self.lock.wait_for(lambda:self.session!=epoch or self.rect is None,wait)
        finally:
            # OCR has one owner even during a quick switch from web to game.
            scan.cancelled=True
            if future is not None and not future.cancel():
                future.result()

    def _fail(self,epoch,message):
        with self.lock:
            if self.session==epoch:
                self.rect=self.pending=None
                self.error.emit(epoch,message)
                self.lock.notify_all()

    def _submit(self,epoch,rect,rows,started,grabbed,done,*,faces=()):
        sources=dict.fromkeys(r[4] for i,r in enumerate(rows) if not faces or faces[i].role!="author")
        with self.lock:
            if epoch!=self.session or self.rect is None:
                return
            reverse=self.reverse
            translator=self.engines.get(reverse,self.translator)
        same=getattr(translator,"reverse",False)==reverse
        hits={s:ans for s in sources if (ans:=translator.lookup(s)) is not None} if same else {}
        count=sum(r[4] in hits or bool(faces and faces[i].role=="author") for i,r in enumerate(rows))
        with self.lock:
            if epoch!=self.session or self.rect is None:
                return
            self.serial+=1
            scene=Scene(epoch,self.serial,rect,tuple(rows),started,(grabbed-started)*1000,
                        (done-grabbed)*1000,count,faces=faces,reading=self.reading,reverse=reverse)
            complete=count==len(rows)
            # Never replace a visible caption with a blank cache miss.
            if complete or hits:
                self.result.emit(scene.styled(translator),scene.display(hits),complete)
            self.pending=None if complete else (scene,hits)
            self.lock.notify_all()

    def _translate(self):
        while True:
            with self.lock:
                while not (self.closed or self.pending is not None or
                           self.retune is not None or self.warm is not None):
                    timeout=None if self.cool_at is None else self.cool_at-perf_counter()
                    if timeout is not None and timeout<=0.:
                        self.cool_at=None
                        self.translator.release_weights()
                    else:
                        self.lock.wait(timeout)
                if self.closed:
                    return
                warm=self.warm
                self.warm=None
                resize=self.retune
                self.retune=None
                if warm is None and resize is None:
                    scene,answers=self.pending
                    self.pending=None
            if warm is not None:
                epoch,reverse=warm
                try:
                    engine=self.engines[reverse]
                    if self.translator is not engine:
                        self.translator.release_weights()
                        self.translator=engine
                    engine.set_pressure(self.budget.busy)
                except Exception as exc:
                    self._fail(epoch,f"离线组件加载失败 · {type(exc).__name__}")
                continue
            if resize is not None:
                try:
                    self.translator.set_pressure(resize)
                except (OSError,RuntimeError,MemoryError):
                    pass
                continue
            try:
                if getattr(self.translator,"reverse",False)!=scene.reverse:
                    from .translation import Translator
                    from .reverse import ReverseTranslator
                    # The model belongs to this worker. A switch never blocks capture or Qt.
                    self.translator=(ReverseTranslator if scene.reverse else Translator)(busy=self.budget.busy)
                unknown=list(dict.fromkeys(r[4] for i,r in enumerate(scene.rows)
                           if r[4] not in answers and (not scene.faces or scene.faces[i].role!="author")))
                # Keep a short voiced line out of a much longer document
                # batch. Within a page preserve the original reading order.
                documents={r[4] for r,f in zip(scene.rows,scene.faces) if f.slots}
                captions=scene.captions()
                if documents:
                    unknown.sort(key=lambda s:(s not in captions,s not in documents))
                else:
                    unknown.sort(key=lambda s:(s not in captions,not (len(s)>20 and s[-1] in ".?!。？！")))
                def current():
                    return self.serial==scene.serial and self.session==scene.session
                cost=0.
                while unknown and current():
                    stop=1
                    chars=len(unknown[0])
                    while stop<min(5,len(unknown)) and chars+len(unknown[stop])<=360:
                        if unknown[0] in captions and unknown[stop] not in captions:
                            break
                        chars+=len(unknown[stop])
                        stop+=1
                    chunk,unknown=unknown[:stop],unknown[stop:]
                    before=perf_counter()
                    align=any(f.emphasis and row[4] in chunk for row,f in zip(scene.rows,scene.faces))
                    if hasattr(self.translator,"translate_live"):
                        values=self.translator.translate_live(chunk,align=align,current=current,
                                                              early=cost<30.)
                    else:
                        values=self.translator.translate(chunk)
                    if values is None or not current():
                        break
                    answers.update(zip(chunk,values,strict=True))
                    cost+=(perf_counter()-before)*1000
                    self.result.emit(replace(scene,inference=cost).styled(self.translator),
                                     scene.display(answers),not unknown)
            except Exception as exc:
                if self.serial==scene.serial and self.session==scene.session:
                    self._fail(scene.session,f"翻译未完成 · {type(exc).__name__}，请再试一次")
