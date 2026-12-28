"""Desktop entry point and session lifecycle."""
import ctypes as ct
from ctypes import wintypes
import os
import sys
from time import perf_counter

# Before NumPy/OpenMP are loaded, keep inference workers from spinning between jobs.
os.environ.update(KMP_BLOCKTIME="1", OPENBLAS_NUM_THREADS="1",
                  OMP_NUM_THREADS="2", MKL_NUM_THREADS="2", NUMEXPR_NUM_THREADS="1")
from PySide6.QtCore import QAbstractNativeEventFilter, QEvent, Qt, QTimer, Slot, QObject, QSettings
from PySide6.QtWidgets import QApplication

from .capture import dpi_aware, monitors, foreground, active_handle, occluders, relative
from .engine import Live
from .effects import CaptureExclusionError, Sweep
from .overlay import Overlay
from .panel import Panel, NAMES
from .hotkeys import Hotkeys
from .focus import Hover, pointer

NAME = "屏幕实时翻译器"
EXCLUSION_ERROR = "系统未能从采集中排除译文，已停止以防闪烁。请检查 Windows 版本和桌面合成设置。"
user = ct.windll.user32 if sys.platform == "win32" else None

class Controller(QObject):
    def __init__(self, app, settings=None):
        super().__init__()
        self.app = app
        self.live = Live()
        self.overlay = Overlay()
        self.sweep = Sweep()
        self.opening = False
        self.exiting = False
        self.partial = None
        self.overlay.vanished.connect(self._after_shatter)
        self.overlay.unavailable.connect(lambda:self.fail(self.epoch,"无法更新译文位置，请重新开始"))
        self.panel = Panel(monitors(),settings)
        self.live.reverse=self.panel.reverse
        self.hover=Hover()
        self.overlay.set_typeface(self.panel.typeface)
        self.panel.typeface_changed.connect(self.overlay.set_typeface)
        self.epoch = 0
        self.target = None
        self.focus_timer=QTimer(self)
        self.focus_timer.setInterval(45)
        self.focus_timer.timeout.connect(self.follow)
        self.panel.quit.connect(self.request_quit)
        self.panel.toggle.connect(self.toggle)
        self.panel.options.connect(self.selection)
        self.panel.screen_select.currentIndexChanged.connect(self.selection)
        self.live.ready.connect(self.ready)
        self.live.result.connect(self.paint)
        self.live.moved.connect(self.pan)
        self.live.error.connect(self.fail)
        self.live.source.connect(self.source)
        self.keys = Hotkeys(app, self)
        self.panel.shortcuts(*self.keys.enabled)
        self.panel.hotkey_requested.connect(self.bind_key)
        self.panel.show()
        self.panel.refresh()
        self.panel_excluded = user is None or bool(user.SetWindowDisplayAffinity(ct.c_void_p(int(self.panel.winId())), 0x11))
        if app.platformName()=="xcb":
            from .x11 import exclude
            exclude(self.panel.winId())
        self.panel.installEventFilter(self)
        for screen in app.screens():
            screen.geometryChanged.connect(self.reconfigure)
        app.screenAdded.connect(self.reconfigure)
        app.screenRemoved.connect(self.reconfigure)
        self.live.launch()

    @Slot(int,str)
    def bind_key(self,index,spec):
        if self.keys.change(index,spec):
            self.panel.shortcuts(*self.keys.enabled)
        else:
            (self.panel.keys,self.panel.dashboard_key)[index].reject()

    def eventFilter(self, obj, event):
        # In whole-screen mode the capture excludes our panel. Clip the
        # translated ink underneath it too so the controls remain readable.
        if (obj is self.panel and self.panel.running and self.panel.whole_screen and
                event.type() in (QEvent.Type.Move,QEvent.Type.Resize,QEvent.Type.Show,
                                 QEvent.Type.Hide,QEvent.Type.WindowStateChange)):
            self.mask_panel()
        return False

    def mask_panel(self):
        panel=self.panel
        rect=panel.screen_rect
        covers=()
        if panel.isVisible() and not panel.isMinimized():
            bounds=wintypes.RECT()
            if user is None:
                covers=(relative(panel.frameGeometry().getRect(),rect),)
            elif user.GetWindowRect(wintypes.HWND(int(panel.winId())),ct.byref(bounds)):
                area=(bounds.left,bounds.top,bounds.right-bounds.left,bounds.bottom-bounds.top)
                covers=(relative(area,rect),)
        self.overlay.cover(rect,covers)

    @Slot()
    def ready(self):
        if not self.exiting:
            self.panel.state("idle")

    @Slot()
    def reconfigure(self):
        if self.panel.running:
            self.toggle()
        if self.panel.displays != monitors():
            self.panel.state("fatal", "显示器配置已更改，请重启翻译器")

    @Slot()
    def selection(self):
        self.hover.reset()
        self.panel.graph.reset()
        self.panel.ratio = "--"
        self.panel.refresh()
        if self.panel.running:
            if self.target and self.target[2] == self.panel.reading:
                self.opening=True
            self.target=None
            self.follow()

    @Slot()
    def follow(self):
        panel=self.panel
        if not panel.running:
            self.focus_timer.stop()
            return
        near=None
        if panel.hover_mode:
            if not self.focus_timer.isActive():
                self.focus_timer.start()
            handle=None
            pos=pointer()
            if pos and panel.isVisible() and not panel.isMinimized():
                if user is None:
                    box=panel.frameGeometry()
                    if box.contains(*pos):
                        pos=None
                else:
                    box=wintypes.RECT()
                    if (user.GetWindowRect(wintypes.HWND(int(panel.winId())),ct.byref(box))
                            and box.left<=pos[0]<box.right and box.top<=pos[1]<box.bottom):
                        pos=None
            rect,near=self.hover.at(pos,panel.displays,perf_counter())
        elif panel.whole_screen:
            self.focus_timer.stop()
            handle,rect=None,panel.screen_rect
        else:
            if not self.focus_timer.isActive():
                self.focus_timer.start()
            handle,rect=foreground(panel.displays)
        target=(handle,rect,panel.reading,panel.reverse,near)
        if target!=self.target:
            self.target=target
            self.partial=None
            panel.graph.cancel()
            self.sweep.stop()
            self.overlay.clear()
            panel.backend=""
            # Use screen-local coordinates even when the desktop begins at a
            # negative X/Y. A spanning foreground window remains one surface.
            displays=()
            if panel.whole_screen and len(panel.displays)>1 and panel.screen_select.currentIndex()==0:
                displays=tuple(relative(screen,rect) for screen in panel.displays)
            self.epoch=self.live.select(rect,focus=handle,reading=panel.reading,displays=displays,
                                        reverse=panel.reverse,lens=near)
            panel.state("live")
            if rect and self.opening:
                self.opening=False
                self.overlay.arm_intro()
                self.sweep.start(rect)
            if panel.whole_screen:
                self.mask_panel()
        if handle and rect:
            self.overlay.cover(rect,occluders(handle,rect))

    @Slot(int,object,object)
    def pan(self,epoch,rect,motion):
        if self.epoch==epoch and self.panel.running and self.panel.reading:
            if self.live.focus and active_handle()!=self.live.focus:
                self.follow()
                return
            if self.panel.graph.pending:
                self.panel.graph.cancel()
            try:
                self.overlay.pan(rect,motion)
            except CaptureExclusionError:
                self.fail(epoch,EXCLUSION_ERROR)
            except OSError:
                self.fail(epoch,"无法更新滚动位置，请重新开始")

    @Slot(int,str)
    def source(self, epoch, name):
        if self.epoch == epoch and self.panel.running:
            self.panel.backend = name
            self.panel.state("live")

    @Slot(int,str)
    def fail(self, epoch, why):
        if self.exiting or (epoch != -1 and self.epoch != epoch):
            return
        self.epoch = self.live.select(None)
        self.focus_timer.stop()
        self.sweep.stop()
        self.opening=False
        self.target=None
        self.panel.graph.cancel()
        self.overlay.clear()
        self.panel.state("fatal" if epoch == -1 else "error", why)
        self.show_panel()

    @Slot()
    def toggle(self):
        panel = self.panel
        if self.exiting or not panel.button.isEnabled():
            return
        if panel.running:
            self._stop()
        else:
            if sys.platform=="darwin" and self.app.platformName()=="cocoa":
                from .mac import authorized
                if not authorized():
                    self.panel.state("error","permission:mac")
                    return
            if sys.platform.startswith("linux") and os.environ.get("XDG_SESSION_TYPE","").lower()=="wayland":
                self.panel.state("error","permission:wayland")
                return
            self.hover.reset()
            self.opening=True
            self.overlay.clear()
            panel.backend = ""
            panel.state("live")
            panel.showMinimized()
            self.follow()

    def _stop(self):
        # Invalidate queued results immediately. Only the existing glyphs
        # continue to animate, with no capture or inference during shutdown.
        self.focus_timer.stop()
        self.opening=False
        self.target=None
        self.epoch=self.live.select(None)
        self.panel.graph.cancel()
        self.sweep.stop()
        self.hover.reset()
        self.panel.state("pause")
        return self.overlay.shatter()

    @Slot()
    def request_quit(self):
        if not self.exiting:
            self.exiting=True
            self.panel.hide()
            if not self._stop():
                self.app.quit()

    @Slot()
    def _after_shatter(self):
        if self.exiting:
            self.app.quit()

    @Slot()
    def show_panel(self):
        if self.exiting:
            return
        self.panel.showNormal()
        self.panel.raise_()
        self.panel.activateWindow()
        self.panel.refresh()

    @Slot(object,object,bool)
    def paint(self, scene, lines, complete):
        if scene.session != self.epoch or scene.serial != self.live.serial or not self.panel.running:
            return
        if self.live.focus and active_handle()!=self.live.focus:
            self.follow()
            return
        # Preserve the last complete caption until its replacement is ready.
        # A cold screen can still show dictionary hits immediately.
        if not complete and self.overlay.isVisible() and scene.serial!=self.partial:
            # Replace a finished dialogue only when the next one is ready.
            # A page can independently display each completed paragraph.
            captions=scene.captions()
            if captions:
                if not any(row[4] in captions and line[4] for row,line in zip(scene.rows,lines)):
                    return
            elif not any(f.slots and line[4] and f.role!="author"
                         for f,line in zip(scene.faces,lines)):
                return
        try:
            previous=self.overlay.visible_translations()
            if any(row[-1] for row in lines):
                changed=self.overlay.set_lines(scene.rect,lines,scene.faces,reading=scene.reading)
                self.partial=None if complete else scene.serial
                if complete:
                    self.overlay.finish_intro()
                if not self.overlay.capture_excluded and self.overlay.isVisible():
                    self.fail(self.epoch,EXCLUSION_ERROR)
                    return
                if changed:
                    self.overlay.repaint()
            elif complete:
                self.overlay.fade_out()
        except CaptureExclusionError:
            self.fail(self.epoch,EXCLUSION_ERROR)
            return
        except Exception as exc:
            self.fail(self.epoch, f"显示翻译失败 · {type(exc).__name__}，请重试")
            return
        graph=self.panel.graph
        current=self.overlay.visible_translations()
        if scene.rows and self.overlay.isVisible() and current:
            elapsed = (perf_counter()-scene.started)*1000
            new_ink=bool(current-previous)
            if graph.observe(scene,elapsed,complete,new_ink):
                authors=sum(f.role=="author" for f in scene.faces)
                fraction=max(0,scene.matched-authors)/max(1,len(scene.rows)-authors)
                self.panel.ratio=f"{fraction:.0%}"
                self.panel.refresh()
        elif complete:
            graph.cancel()

    def close(self):
        self.panel.removeEventFilter(self)
        self.focus_timer.stop()
        self.sweep.stop()
        self.keys.close()
        self.overlay.clear()
        self.live.shutdown()



def _local_instance(app):
    """Use a user-only socket to bring back a minimized panel on macOS and Linux."""
    from PySide6.QtCore import QLockFile, QStandardPaths, QDir
    from PySide6.QtNetwork import QLocalServer, QLocalSocket
    base=QStandardPaths.writableLocation(QStandardPaths.StandardLocation.CacheLocation)
    QDir().mkpath(base)
    lock=QLockFile(base+"/instance.lock")
    lock.setStaleLockTime(0)
    name="ScreenTranslator-"+str(os.getuid())
    if not lock.tryLock(0):
        client=QLocalSocket()
        client.connectToServer(name)
        if client.waitForConnected(400):
            client.disconnectFromServer()
        return None
    server=QLocalServer(app)
    server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
    QLocalServer.removeServer(name)
    server.listen(name)
    return server,lock


def main():
    if sys.platform.startswith("linux"):
        # Window geometry and global keys must share the X server's coordinates.
        os.environ.setdefault("QT_QPA_PLATFORM","xcb")
        if os.environ["QT_QPA_PLATFORM"]=="xcb":
            os.environ.update(QT_ENABLE_HIGHDPI_SCALING="0",QT_SCALE_FACTOR="1")
    dpi_aware()
    mutex=instance=None
    if sys.platform=="win32":
        kernel = ct.WinDLL("kernel32", use_last_error=True)
        kernel.CreateMutexW.restype = wintypes.HANDLE
        mutex = kernel.CreateMutexW(None,False,r"Local\ScreenEnZhTranslator.v1")
        if mutex and ct.get_last_error()==183:
            user.FindWindowW.restype=wintypes.HWND
            for name in NAMES:
                hwnd=user.FindWindowW(None,name)
                if hwnd:
                    user.ShowWindow(ct.c_void_p(hwnd),9)
                    user.SetForegroundWindow(ct.c_void_p(hwnd))
                    break
            kernel.CloseHandle(ct.c_void_p(mutex))
            return 0
        ct.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Local.ScreenEnZhTranslator")
    app=QApplication(sys.argv[:1])
    app.setApplicationName("ScreenTranslator")
    app.setQuitOnLastWindowClosed(False)
    if sys.platform!="win32":
        instance=_local_instance(app)
        if not instance:
            return 0
    controller=Controller(app,QSettings("ScreenEnZh","Reader"))
    if instance:
        def restore():
            while instance[0].hasPendingConnections():
                instance[0].nextPendingConnection().deleteLater()
            controller.show_panel()
        instance[0].newConnection.connect(restore)
    try:
        return app.exec()
    finally:
        controller.close()
        if mutex:
            kernel.CloseHandle(ct.c_void_p(mutex))
        if instance:
            instance[0].close()
            instance[1].unlock()


if __name__=="__main__":
    raise SystemExit(main())
