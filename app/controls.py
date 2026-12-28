"""Keyboard-accessible compact controls with hand-drawn UI glyphs."""
from PySide6.QtCore import Qt,Signal,QTimer
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QPushButton,QComboBox,QWidget

from .hotkeys import label, from_event, DEFAULTS
from .meter import text,font,CENTER,INK,MUTED
from .pixel_art import slab,glyph,bevel,cube


class BlockIcon(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedSize(33,33)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def paintEvent(self,event):
        # Paint on the output pixel grid. QLabel can interpolate a low-DPI
        # pixmap a second time after the window moves to a Retina display.
        with QPainter(self) as p:
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform,False)
            p.drawImage(self.rect(),cube())


class Control(QPushButton):
    def __init__(self,kind,title=""):
        super().__init__(title)
        self.kind=kind
        self.running=False
        self.source=self.target=""
        self.setFont(font())
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        if kind=="option":
            self.setCheckable(True)

    def title(self,name,tip=None):
        self.setText(name)
        self.setAccessibleName(name)
        self.setToolTip(tip or "")

    def paintEvent(self,event):
        w,h=self.width(),self.height()
        hot=self.underMouse() and self.isEnabled()
        down=self.isDown()
        with QPainter(self) as p:
            focused=self.hasFocus() and self.testAttribute(Qt.WidgetAttribute.WA_KeyboardFocusChange)
            edge="#f9e88a" if focused else INK
            if self.kind=="option":
                chosen=self.isChecked()
                if chosen:
                    slab(p,0,0,w,h,"#475643","#2b392e","#5e7056",edge)
                    glyph(p,"check",16,h//2,"#acf17b",1)
                    text(p,(13,int(down),w-13,h),self.text(),12,"#fffdea",400,CENTER,True)
                else:
                    base="#c2c6b6" if hot else "#b6b5b3"
                    light,dark=("#f5f3e9","#7a7777") if not down else ("#7a7777","#f5f3e9")
                    slab(p,0,0,w,h,base,light,dark,edge)
                    text(p,(0,2*int(down),w,h),self.text(),12,INK,400,CENTER)
            elif self.kind=="action":
                if not self.isEnabled():
                    palette=("#9d9c9b","#bfbfbf","#69686a")
                elif self.running:
                    palette=("#895c38","#dda653","#603b2c")
                else:
                    palette=("#538b32" if not hot else "#5d9938","#a4de61","#315827")
                slab(p,0,0,w,h,*palette,edge,3)
                if down:
                    bevel(p,3,3,w-6,h-6,palette[0],palette[2],palette[1],3)
                p.setFont(font(24))
                tw=p.fontMetrics().horizontalAdvance(self.text())
                if self.isEnabled():
                    glyph(p,"pause" if self.running else "play",(w-tw)//2-10,h//2+2*int(down),"#fffde1")
                text(p,(24 if self.isEnabled() else 0,2*int(down),w-(24 if self.isEnabled() else 0),h),
                     self.text(),24,"#fffcec",400,CENTER,"#2b4726" if not self.running else "#513321")
            elif self.kind=="direction":
                mid=w//2
                slab(p,0,0,w,h,"#36353b","#1f2025","#686769",edge)
                text(p,(0,0,mid-24,h),self.source,16,"#faf7e7",400,CENTER,True)
                text(p,(mid+24,0,mid-24,h),self.target,16,"#faf7e7",400,CENTER,True)
                light,dark=("#ffec9e","#9f6830") if not down else ("#9f6830","#ffec9e")
                slab(p,mid-22,0,44,h,"#ffdc77" if hot else "#eebe59",light,dark,edge)
                glyph(p,"swap",mid,h//2+int(down),INK)
            else:
                bg="#bdc5b4" if hot else "#bbb9b6"
                if self.kind=="close" and hot:
                    bg="#df8b76"
                light,dark=("#f7f5ed","#827d7c") if not down else ("#827d7c","#f7f5ed")
                slab(p,0,0,w,h,bg,light,dark,edge)
                if self.kind=="locale":
                    glyph(p,"locale",17,h//2,INK)
                    text(p,(27,int(down),w-30,h),self.text(),12,INK,400,CENTER)
                else:
                    glyph(p,self.kind,w//2,h//2+int(down),INK)


class ShortcutButton(QPushButton):
    requested=Signal(int,str)
    def __init__(self,index):
        super().__init__()
        self.index=index
        self.spec=DEFAULTS[index]
        self.english=False
        self.recording=False
        self.failure=False
        self.setFont(font(12))
        self.clicked.connect(self.edit)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.timer=QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.cancel)

    def describe(self):
        self.failure=False
        value=label(self.spec)
        if self.recording:
            helptext=("Press a shortcut. Esc cancels. Backspace restores the default." if self.english else
                      "请按新快捷键。Esc 取消，退格键恢复默认。")
        else:
            helptext=("Click to change. Use modifiers or F1–F12. Backspace resets." if self.english else
                      "点击后按新组合键或 F1–F12。退格键恢复默认。")
        self.setToolTip((self.text()+"  "+value+"\n" if value and not self.recording else "")+helptext)
        self.setAccessibleName(self.text()+" "+value)
        self.update()

    def edit(self):
        if self.recording:
            self.cancel()
            return
        self.recording=True
        self.setFocus(Qt.FocusReason.OtherFocusReason)
        self.timer.start(12000)
        self.describe()

    def cancel(self):
        self.recording=False
        self.timer.stop()
        self.describe()

    def reject(self):
        self.recording=False
        self.failure=True
        self.timer.start(2700)
        self.update()

    def focusOutEvent(self,event):
        if self.recording:
            self.cancel()
        super().focusOutEvent(event)

    def keyPressEvent(self,event):
        if not self.recording:
            if event.key() in (Qt.Key.Key_Return,Qt.Key.Key_Enter):
                self.edit()
            else:
                super().keyPressEvent(event)
            return
        event.accept()
        if event.isAutoRepeat() or event.key() in (Qt.Key.Key_Control,Qt.Key.Key_Shift,Qt.Key.Key_Alt,Qt.Key.Key_Meta,Qt.Key.Key_AltGr):
            return
        if event.key()==Qt.Key.Key_Escape:
            self.cancel()
            return
        spec=DEFAULTS[self.index] if event.key()==Qt.Key.Key_Backspace else from_event(event)
        self.cancel()
        if spec:
            self.requested.emit(self.index,spec)
        else:
            self.reject()

    def paintEvent(self,event):
        w,h=self.width(),self.height()
        en=self.english
        with QPainter(self) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            if self.failure or self.recording:
                msg=(("Unavailable · try another" if en else "快捷键不可用，请换一个") if self.failure else
                     ("Press keys · Esc cancels" if en else "按新快捷键 · Esc 取消"))
                slab(p,2,2,w-4,h-4,"#ffd9bf" if self.failure else "#fff0ba","#807367","#fff5dd")
                text(p,(0,0,w,h),msg,12,INK,500,CENTER)
                return
            p.setFont(font(12,500))
            keys=label(self.spec) or ("Set shortcut" if en else "设置快捷键")
            measure=p.fontMetrics().horizontalAdvance
            title=self.text()
            if measure(keys)+measure(title)+25>w:
                keys=keys.replace("PageDown","PgDn").replace("PageUp","PgUp").replace("Insert","Ins")
                title=(("Toggle","Panel") if en else ("启停","看板"))[self.index]
            tw=measure(keys)+16
            if tw+measure(title)+9>w:
                title=""
            sw=measure(title)+9 if title else 0
            left=max(0,(w-tw-sw)//2)
            if title:
                text(p,(left,0,sw,h),title,12,MUTED,500)
            x=left+sw
            slab(p,x,(h-24)//2,min(w-x,tw),24,"#f9e496" if self.underMouse() else "#e6e3d8",
                 "#fffef4","#95918a","#5b5b54" if not self.hasFocus() else "#49824e",1)
            text(p,(x,-1,min(w-x,tw),h),keys,12,INK,500,CENTER)

class DisplayBox(QComboBox):
    def paintEvent(self,event):
        with QPainter(self) as p:
            w,h=self.width(),self.height()
            slab(p,0,0,w,h,"#ebe9dd","#85817b","#f5f5e7",INK)
            text(p,(12,0,w-38,h),self.currentText(),12,INK)
            glyph(p,"down",w-18,h//2,INK)
