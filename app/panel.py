"""Bilingual desktop controls. All preferences are local to this user."""
from __future__ import annotations
import os
import sys
import psutil

from PySide6.QtCore import Qt, QTimer, QRectF, Signal, QLocale
from PySide6.QtGui import QColor,QGuiApplication,QIcon,QPainter,QPen
from PySide6.QtWidgets import (QButtonGroup,QComboBox,QHBoxLayout,QLabel,QVBoxLayout,
                               QWidget,QSizePolicy)

from .capture import desktop_bounds
from .controls import Control, ShortcutButton, DisplayBox
from .meter import CANVAS,INK,MUTED,MINT,GOLD,Performance,Resources,font
from .pixel_art import logo,bevel,rect

NAMES=("屏幕实时翻译器","Screen Translator")
WIDTH=470


def _failure(reason,en):
    if not reason:
        return ""
    if reason.startswith("permission:"):
        if "mac" in reason.lower():
            return ("Allow Screen Recording in System Settings → Privacy & Security, then reopen the app." if en else
                    "请在系统设置的「隐私与安全性」中允许屏幕录制，然后重新打开翻译器。")
        if "wayland" in reason.lower():
            return ("This build needs a desktop X11 session. Sign in with Xorg and try again." if en else
                    "当前版本需要 X11 桌面。请在登录时选择 Xorg 会话后重试。")
        return ("Enable desktop compositing and the X Composite extension." if en else
                "请启用桌面合成和 X Composite 扩展。")
    if en:
        for prefix,copy in (
                ("显示器配置","Display setup changed. Reopen the app."),
                ("离线组件","The offline files could not load. Check the extracted folder."),
                ("读取画面","Cannot capture this view. Try a borderless window."),
                ("翻译未完成","Could not translate this text. Please try again."),
                ("系统未能","Can't exclude the overlay from capture. Check your display settings."),
                ("无法更新","Could not position the overlay. Please restart translation."),
                ("显示翻译","Could not display the result. Please try again.")):
            if reason.startswith(prefix):
                return copy
    return reason


class Panel(QWidget):
    toggle=Signal()
    quit=Signal()
    options=Signal()
    typeface_changed=Signal(str)
    hotkey_requested=Signal(int,str)

    def __init__(self,displays,settings=None):
        super().__init__(None,Qt.WindowType.Window|Qt.WindowType.FramelessWindowHint|
                         Qt.WindowType.WindowMinimizeButtonHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setWindowIcon(QIcon(logo(256)))
        self.setStyleSheet("QLabel {background:transparent;color:#182524;} QToolTip {padding:5px;}")
        self.setFont(font())
        self.displays=displays
        self.settings=settings
        self._screen_linked=False
        def pref(key,default=False):
            return bool(settings.value(key,default,type=bool)) if settings is not None else default
        self.english=pref("english",QLocale.system().language()!=QLocale.Language.Chinese)
        self.reverse=pref("reverse")
        self.process=psutil.Process()
        self.process.cpu_percent()
        self.cpu_sample=0.
        self.total=psutil.virtual_memory().total
        self.ratio="--"
        self.running=False
        self.backend=""
        self.last_state=("load",None)
        root=QVBoxLayout(self)
        root.setContentsMargins(20,15,20,12)
        root.setSpacing(0)
        root.setSizeConstraint(QVBoxLayout.SizeConstraint.SetNoConstraint)
        def row():
            line=QHBoxLayout()
            line.setSpacing(0)
            root.addLayout(line)
            return line
        self.gaps=[]
        def gap(regular,small):
            root.addSpacing(regular)
            self.gaps.append((root.itemAt(root.count()-1).spacerItem(),regular,small))
        head=row()
        brand=QLabel()
        brand.setPixmap(logo(34))
        brand.setFixedSize(34,36)
        head.addWidget(brand)
        head.addSpacing(9)
        self.title=QLabel()
        self.title.setFont(font(24))
        head.addWidget(self.title,1)
        self.locale_button=Control("locale")
        self.locale_button.clicked.connect(self.change_language)
        self.mini=Control("min")
        self.mini.clicked.connect(self.showMinimized)
        self.end=Control("close")
        self.end.clicked.connect(self.quit)
        for button,width in ((self.locale_button,62),(self.mini,32),(self.end,32)):
            head.addSpacing(6)
            button.setFixedSize(width,30)
            head.addWidget(button)
        gap(14,8)
        self.graph=Performance()
        root.addWidget(self.graph)
        self.resources=Resources(self.graph)
        root.addWidget(self.resources)
        gap(19,10)
        self.labels=[]
        def setting():
            line=row()
            title=QLabel()
            title.setFont(font(14,500))
            title.setFixedWidth(82)
            self.labels.append(title)
            line.addWidget(title)
            return line
        self.direction=Control("direction")
        self.direction.clicked.connect(self.swap)
        setting().addWidget(self.direction,1)
        self.groups=[]
        def group(initial,count):
            gap(12,8)
            line=setting()
            group=QButtonGroup(self)
            for i in range(count):
                btn=Control("option")
                btn.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Fixed)
                group.addButton(btn,i)
                btn.setChecked(i==initial)
                if i:
                    line.addSpacing(3)
                line.addWidget(btn,1)
            self.groups.append(group)
            return group
        self.scope=group(2 if pref("hover") else int(pref("desktop")),3)
        self.screen_select=DisplayBox()
        self.screen_select.setFont(font(13))
        self.screen_select.setStyleSheet("""
            QComboBox QAbstractItemView {background:#fffefa; color:#192825; selection-background-color:#ffe794; selection-color:#192825;}
        """)
        for _ in range(len(displays)+1):
            self.screen_select.addItem("")
        self.screen_select.setVisible(False)
        display=row()
        self.display_row=display
        display.addSpacing(82)
        display.addWidget(self.screen_select,1)
        if settings is not None:
            saved=settings.value("monitor","",type=str)
            choices=[",".join(map(str,screen)) for screen in displays]
            if saved in choices:
                self.screen_select.setCurrentIndex(choices.index(saved)+1)
            elif saved and self.whole_screen:
                self.scope.button(0).setChecked(True)
        self.screen_select.currentIndexChanged.connect(self._remember_screen)
        self.mode=group(int(pref("reading")),2)
        self.type_choice=group(int(pref("sans")),2)
        self.scope.idToggled.connect(self._changed)
        self.mode.idToggled.connect(self._changed)
        self.type_choice.idToggled.connect(self._font_changed)
        gap(21,11)
        self.button=Control("action")
        self.button.clicked.connect(self.toggle)
        root.addWidget(self.button)
        gap(9,5)
        footer=row()
        self.keys=ShortcutButton(0)
        self.dashboard_key=ShortcutButton(1)
        for btn in (self.keys,self.dashboard_key):
            btn.requested.connect(self.hotkey_requested)
            btn.setFixedHeight(35)
            footer.addWidget(btn,1)
        self.localize()
        self.timer=QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self.sample)
        self.timer.start()

    @property
    def whole_screen(self):
        return self.scope.checkedId()==1

    @property
    def hover_mode(self):
        return self.scope.checkedId()==2

    @property
    def reading(self):
        return self.mode.checkedId()==1

    @property
    def recording(self):
        return self.keys.recording or self.dashboard_key.recording

    @property
    def typeface(self):
        return "sans" if self.type_choice.checkedId()==1 else "pixel"

    @property
    def screen_rect(self):
        index=self.screen_select.currentIndex()
        return self.displays[index-1] if index>0 else desktop_bounds(self.displays)

    def change_language(self):
        self.english=not self.english
        if self.settings is not None:
            self.settings.setValue("english",self.english)
        self.localize()

    def swap(self):
        self.reverse=not self.reverse
        if self.settings is not None:
            self.settings.setValue("reverse",self.reverse)
        self._direction()
        self.options.emit()

    def _direction(self):
        languages=("English","中文") if not self.english else ("English","Chinese")
        self.direction.source,self.direction.target=languages[::-1] if self.reverse else languages
        self.direction.title(self.direction.source+" → "+self.direction.target,
                             "Swap languages" if self.english else "切换翻译方向")
        self.direction.update()

    def localize(self):
        en=self.english
        self.setWindowTitle(NAMES[en])
        self.title.setText(NAMES[en])
        self.locale_button.title("中文" if en else "EN","切换到中文" if en else "Switch to English")
        self.mini.title("Minimize" if en else "最小化")
        self.end.title("Quit" if en else "退出")
        names=("Translate","Area","Mode","Font") if en else ("翻译方向","翻译范围","性能模式","译文字体")
        for widget,name in zip(self.labels,names):
            widget.setText(name)
        choices=(
            (("Window","Active window only."),("Screen","All visible windows on the chosen display."),
             ("Hover","Hold the pointer still to translate just the text nearby.")),
            (("Game","Lower CPU use. Keep dialogue stable when the camera moves."),
             ("Reading","Follow scrolling pages and reuse recent translations.")),
            (("Pixel","Fusion Pixel. Best for game menus."),("Sans","System sans serif for longer text."))
        ) if en else (
            (("当前窗口","仅翻译当前激活的窗口。"),("全部屏幕","翻译所有可见窗口，多屏时可选择显示器。"),
             ("鼠标聚焦","鼠标停稳后，只翻译指针附近的文字。")),
            (("游戏 · 轻量","减少后台计算，优先保持字幕和菜单稳定。"),
             ("阅读 · 高性能","跟随网页滚动，短时保留附近的译文。")),
            (("缝合像素","保留像素字轮廓，适合游戏和菜单。"),("清晰黑体","使用系统无衬线字体，适合长文。")))
        for group,items in zip(self.groups,choices):
            for i,(name,hint) in enumerate(items):
                group.button(i).title(name,hint)
        self._direction()
        self.screen_select.setItemText(0,"All displays" if en else "所有显示器")
        for i,(_,_,w,h) in enumerate(self.displays):
            name=(("Main display" if en else "主显示器") if not i else
                  (f"Display {i+1}" if en else f"显示器 {i+1}"))
            self.screen_select.setItemText(i+1,f"{name}   {w} × {h}")
        for btn in (self.keys,self.dashboard_key):
            btn.english=en
            btn.setText((("Toggle","Panel") if en else ("启停翻译","打开看板"))[btn.index])
            btn.describe()
        self.graph.english=en
        self.resources.setToolTip("App CPU, memory and share of results reused from cache." if en else
                                  "本程序的 CPU、内存占用，以及直接复用缓存的译文比例。")
        self.state(*self.last_state)
        self.update()

    def _font_changed(self,index,checked):
        if checked:
            if self.settings is not None:
                self.settings.setValue("sans",self.typeface=="sans")
            self.typeface_changed.emit(self.typeface)

    def _remember_screen(self,index):
        if self.settings is not None:
            if index>0:
                self.settings.setValue("monitor",",".join(map(str,self.displays[index-1])))
            else:
                self.settings.remove("monitor")

    def _changed(self,index,checked):
        if not checked:
            return
        if self.settings is not None:
            self.settings.setValue("desktop",self.whole_screen)
            self.settings.setValue("reading",self.reading)
            if self.hover_mode:
                self.settings.setValue("hover",True)
            else:
                self.settings.remove("hover")
            if self.whole_screen and self.sender() is self.scope:
                self._remember_screen(self.screen_select.currentIndex())
        self.state(*self.last_state)
        self.options.emit()

    def shortcuts(self,toggle,panel):
        for btn,binding in zip((self.keys,self.dashboard_key),(toggle,panel)):
            btn.spec=binding.replace(" ","") if binding else None
            btn.describe()

    def sample(self):
        self.cpu_sample=self.process.cpu_percent()/max(1,os.cpu_count() or 1)
        self.refresh()

    def refresh(self):
        if self.isMinimized() or not self.isVisible():
            return
        rss=self.process.memory_info().rss
        self.resources.values=(f"{self.cpu_sample:.1f}%",f"{rss/1048576:.0f} MiB",self.ratio)
        self.resources.update()

    def state(self,status,reason=None):
        self.last_state=(status,reason)
        self.running=status=="live"
        en=self.english
        waiting=("Hover over text" if en else "将鼠标停在文字附近") if self.hover_mode else (
                ("Waiting for screen content" if en else "正在读取屏幕") if self.whole_screen else
                ("Switch to a window" if en else "切换到要翻译的窗口"))
        live=("Translating" if en else "翻译中")+("  ·  "+self.backend if self.backend else "")
        title,button,color={
            "load":(("Loading offline files","正在加载离线组件"),("Loading…","正在准备…"),GOLD),
            "idle":(("Ready","就绪"),("Start translation","开始翻译"),MINT),
            "live":((live,live),("Pause translation","暂停翻译"),MINT),
            "pause":(("Paused","已暂停"),("Resume translation","继续翻译"),GOLD),
            "error":(("Capture stopped","翻译已停止"),("Try again","重新开始"),"#ff9982"),
            "fatal":(("App unavailable","暂时无法启动"),("Unavailable","暂不可用"),"#ff9982")
        }[status]
        self.graph.status=title[not en]
        self.graph.status_color=color
        self.graph.reason=_failure(reason,en)
        self.graph.subtitle=waiting if self.running else (
            ("Waiting for text" if en else "等待第一条译文") if not self.hover_mode else
            ("Hover over text" if en else "仅翻译鼠标停留处附近的文字"))
        self.button.title(button[not en],"The panel minimizes when you start." if en else "开始后看板自动最小化。")
        self.button.running=self.running
        self.button.setEnabled(status not in ("load","fatal"))
        self.screen_select.setEnabled(self.whole_screen)
        visible=self.whole_screen and len(self.displays)>1
        self.display_row.setContentsMargins(0,10 if visible else 0,0,0)
        self.screen_select.setVisible(visible)
        self.graph.active=self.running
        self.graph.describe()
        self.graph.update()
        self._fit_screen(self.screen())

    def _fit_screen(self,screen):
        self.fit_height(screen.availableGeometry().height() if screen and
                        QGuiApplication.platformName()!="offscreen" else 10000)

    def fit_height(self,height):
        layout=self.layout()
        def measure(small):
            layout.setContentsMargins(20,8 if small else 15,20,5 if small else 12)
            self.graph.setFixedHeight(84 if small else 134)
            self.resources.setFixedHeight(34 if small else 44)
            self.direction.setFixedHeight(36 if small else 45)
            for group in self.groups:
                for item in group.buttons():
                    item.setFixedHeight(30 if small else 36)
            self.button.setFixedHeight(42 if small else 50)
            self.screen_select.setFixedHeight(28 if small else 33)
            for gap,normal,compact in self.gaps:
                gap.changeSize(0,compact if small else normal)
            for i in range(layout.count()):
                child=layout.itemAt(i).layout()
                if child:
                    child.invalidate()
            layout.invalidate()
            return layout.sizeHint().height()
        h=measure(False)
        if h>height-6:
            h=measure(True)
        self.setFixedSize(WIDTH,h)
        layout.activate()

    def showEvent(self,event):
        super().showEvent(event)
        if not self._screen_linked and self.windowHandle():
            self.windowHandle().screenChanged.connect(self._fit_screen)
            self._screen_linked=True
            self._fit_screen(self.windowHandle().screen())

    def mousePressEvent(self,event):
        if event.button()==Qt.MouseButton.LeftButton and event.position().y()<58:
            self.windowHandle().startSystemMove()

    def closeEvent(self,event):
        self.quit.emit()
        event.accept()

    def paintEvent(self,event):
        with QPainter(self) as p:
            w,h=self.width(),self.height()
            rect(p,4,0,w-8,h,INK)
            rect(p,0,4,w,h-8,INK)
            bevel(p,4,4,w-8,h-8,CANVAS,"#fdfcf2","#777478",4)
            g=self.graph.geometry().united(self.resources.geometry()).adjusted(-3,-3,3,3)
            bevel(p,*g.getRect(),"#26252b","#736f70","#f7f6e9",3)
