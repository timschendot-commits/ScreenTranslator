"""X11 capture of composited source windows. The translator is never composited in."""
from __future__ import annotations

import os
import threading
from time import monotonic

import numpy as np

_local=threading.local()
_ours=set()


def exclude(wid):
    _ours.add(int(wid))


def _id(value):
    return getattr(value,"id",value or 0)


class Connection:
    def __init__(self):
        from Xlib.display import Display
        self.d=Display()
        self.root=self.d.screen().root
        self.net={name:self.d.intern_atom("_NET_"+name) for name in
                  ("WM_PID","ACTIVE_WINDOW","CLIENT_LIST_STACKING","WM_WINDOW_TYPE",
                   "WM_WINDOW_TYPE_DESKTOP","WM_WINDOW_TYPE_DOCK")}
        self.last_query=0.
        self.views=[]
        self.current=None

    def values(self,win,name):
        from Xlib import X
        entry=win.get_full_property(self.net[name],X.AnyPropertyType)
        return list(entry.value) if entry else []

    def active(self):
        from Xlib.error import XError
        try:
            active=self.values(self.root,"ACTIVE_WINDOW")
            xid=active[0] if active else _id(self.d.get_input_focus().focus)
            return xid if xid and xid!=self.root.id and xid not in _ours else None
        except XError:
            return None

    def top(self,client,children):
        # A reparenting manager wraps a client in one or more decoration windows.
        obj=self.d.create_resource_object("window",client)
        for _ in range(6):
            if obj.id in children:
                return obj.id
            obj=obj.query_tree().parent
            if not obj or obj.id==self.root.id:
                break
        return client

    def refresh(self):
        from Xlib import X
        from Xlib.error import XError
        now=monotonic()
        if now-self.last_query<.032:
            return
        self.last_query=now
        active=self.active()
        stack=self.root.query_tree().children
        roots={item.id for item in stack}
        clients={}
        ignored=set(_ours)
        for xid in self.values(self.root,"CLIENT_LIST_STACKING"):
            try:
                frame=self.top(xid,roots)
                clients[frame]=xid
                if xid in _ours:
                    ignored.add(frame)
            except XError:
                continue
        views=[]
        for obj in reversed(stack):
            if obj.id in ignored:
                continue
            xid=clients.get(obj.id,obj.id)
            client=self.d.create_resource_object("window",xid)
            try:
                a=obj.get_attributes()
                if a.map_state!=X.IsViewable or a.win_class!=X.InputOutput:
                    continue
                g=obj.get_geometry()
                if g.width<8 or g.height<8:
                    continue
                if os.getpid() in self.values(client,"WM_PID"):
                    continue
                kinds=self.values(client,"WM_WINDOW_TYPE")
                if xid==active and any(t in kinds for t in
                    (self.net["WM_WINDOW_TYPE_DESKTOP"],self.net["WM_WINDOW_TYPE_DOCK"])):
                    active=None
                # Window pixmaps include borders, in root coordinates.
                pad=g.border_width
                box=(g.x,g.y,g.width+2*pad,g.height+2*pad)
                views.append((xid,box,obj.id,g.depth))
            except XError:
                continue
        self.views=views
        self.current=active


def _connection():
    if not hasattr(_local,"x"):
        _local.x=Connection()
    return _local.x


def active_handle():
    return _connection().active()


def windows():
    conn=_connection()
    conn.refresh()
    return conn.current,[(id,area) for id,area,_,_ in conn.views]


def _ignore(error,request):
    # A mapped window can disappear while an in-flight pixmap is being freed.
    return True


class Desktop:
    name="X11"

    def __init__(self,rect):
        from Xlib import X
        from Xlib.display import Display
        from Xlib.ext import composite,damage
        self.rect=rect
        self.x=_connection()
        self.d=Display()
        self.signature=None
        self.last=0.
        self.damage={}
        self.d.set_error_handler(_ignore)
        cm=self.d.intern_atom("_NET_WM_CM_S"+str(self.d.get_default_screen()))
        if (not self.d.has_extension("Composite") or not self.d.get_selection_owner(cm)):
            self.d.close()
            raise PermissionError("x11")
        self.d.composite_query_version()
        self.events=self.d.has_extension("DAMAGE")
        if self.events:
            self.d.damage_query_version()

    def _dirty(self,signature):
        """Use per-source damage events. The meter, cursor and effects cannot trigger OCR."""
        if not self.events:
            return True
        d=self.d
        changed=signature!=self.signature or monotonic()-self.last>1.2
        while d.pending_events():
            event=d.next_event()
            if hasattr(event,"damage"):
                changed=True
                d.damage_subtract(event.damage)
        if signature!=self.signature:
            active={item[0] for item in signature}
            for xid in set(self.damage)-active:
                d.damage_destroy(self.damage.pop(xid))
            for xid in active-set(self.damage):
                self.damage[xid]=d.create_resource_object("window",xid).damage_create(3)
        d.flush()
        return changed

    def read(self):
        from Xlib import X
        from Xlib.error import XError
        from .capture import relative
        self.x.refresh()
        left,top,w,h=self.rect
        visible=[]
        for _,area,xid,depth in self.x.views:
            if xid in _ours or depth not in (24,32):
                continue
            l,t,r,b=relative(area,self.rect)
            if l>=r or t>=b:
                continue
            visible.append((xid,depth,l,t,r,b,left+l-area[0],top+t-area[1]))
            if depth==24 and (l,t,r,b)==(0,0,w,h):
                break
        signature=tuple(visible)
        if not self._dirty(signature):
            return None
        self.signature=signature
        self.last=monotonic()
        frame=np.zeros((h,w,4),np.uint8)
        succeeded=False
        for xid,depth,l,t,r,b,sx,sy in reversed(visible):
            obj=self.d.create_resource_object("window",xid)
            pic=None
            try:
                pic=obj.composite_name_window_pixmap(onerror=_ignore)
                image=pic.get_image(sx,sy,r-l,b-t,X.ZPixmap,0xffffffff)
                if len(image.data)!=(b-t)*(r-l)*4:
                    continue
                arr=np.frombuffer(image.data,dtype=np.uint8).reshape((b-t,r-l,4))
                target=frame[t:b,l:r]
                if depth==32 and arr[:,:,3].min()<255:
                    # XRender ARGB is premultiplied. Blend only translucent areas.
                    alpha=255-arr[:,:,3:4].astype(np.uint16)
                    target[:,:,:3]=np.minimum(255,arr[:,:,:3]+(target[:,:,:3]*alpha+127)//255)
                else:
                    target[:]=arr
                succeeded=True
            except XError:
                # Never expose a hidden lower window while an upper one is resizing.
                frame[t:b,l:r]=0
                self.signature=None
            finally:
                if pic:
                    pic.free(onerror=_ignore)
        if visible and not succeeded:
            self.signature=None
        return frame

    def close(self):
        self.d.close()


class Keys:
    def __init__(self,activate):
        from Xlib.display import Display
        from PySide6.QtCore import QSocketNotifier
        self.activate=activate
        self.d=Display()
        self.root=self.d.screen().root
        self.keys={}
        self.pressed={}
        self.notify=QSocketNotifier(self.d.fileno(),QSocketNotifier.Type.Read)
        self.notify.activated.connect(self._pump)

    def _pump(self,*_):
        from Xlib import X
        while self.d.pending_events():
            event=self.d.next_event()
            if event.type==X.KeyRelease:
                self.pressed[event.detail]=event.time
            elif event.type==X.KeyPress:
                # X11 autorepeat is a release/press pair at the same timestamp.
                if self.pressed.get(event.detail)==event.time:
                    continue
                state=event.state & (X.ControlMask|X.Mod1Mask|X.ShiftMask|X.Mod4Mask)
                for ident,(code,mods) in self.keys.items():
                    if (event.detail,state)==(code,mods):
                        self.activate(ident)
                        break

    def bind(self,identifier,spec):
        from Xlib import X,XK,error
        *mods,key=spec.split("+")
        name={"PageUp":"Page_Up","PageDown":"Page_Down","Space":"space"}.get(key,key)
        code=self.d.keysym_to_keycode(XK.string_to_keysym(name))
        if not code:
            return False
        flags={"Ctrl":X.ControlMask,"Alt":X.Mod1Mask,"Shift":X.ShiftMask,"Meta":X.Mod4Mask}
        flags=sum(flags[m] for m in mods)
        errors=[]
        for lock in (0,X.LockMask,X.Mod2Mask,X.LockMask|X.Mod2Mask):
            caught=error.CatchError()
            self.root.grab_key(code,flags|lock,False,X.GrabModeAsync,X.GrabModeAsync,onerror=caught)
            errors.append(caught)
        self.d.sync()
        self.keys[identifier]=(code,flags)
        if any(e.get_error() for e in errors):
            self.unbind(identifier)
            return False
        return True

    def unbind(self,identifier):
        from Xlib import X
        code,flags=self.keys.pop(identifier)
        for lock in (0,X.LockMask,X.Mod2Mask,X.LockMask|X.Mod2Mask):
            self.root.ungrab_key(code,flags|lock)
        self.d.flush()

    def close(self):
        self.notify.setEnabled(False)
        self.d.close()
