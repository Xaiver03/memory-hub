"""可选的桌面托盘。只有打开工作台时才监听回环地址。"""
import threading
import time
import webbrowser

from . import core, service
from .dashboard import render
from .workbench import Workbench


class Session:
    def __init__(self, home):
        with core.locked(home):
            core.config(home)
        self.home = home
        self.server = None
        self.thread = None
        self.lock = threading.Lock()

    def _run(self, app):
        with app:
            while True:
                with self.lock:
                    if self.server is not app:
                        return
                    if time.monotonic() >= app.deadline:
                        self.server = None
                        return
                app.handle_request()

    def open(self):
        with self.lock:
            app = self.server
            if app is None or time.monotonic() >= app.deadline:
                app = Workbench(self.home)
                app.timeout = .25
                self.server = app
                self.thread = threading.Thread(target=self._run, args=(app,), daemon=True)
                self.thread.start()
            link = app.origin + "/#" + app.token
        try:
            opened = webbrowser.open(link)
        except (OSError, webbrowser.Error):
            opened = False
        if not opened:
            self.close()
            raise core.Problem("无法打开默认浏览器")

    def close(self):
        with self.lock:
            self.server = None
            thread = self.thread
        if thread:
            thread.join(timeout=2)

    def dashboard(self):
        with core.locked(self.home):
            report = service.status(self.home, core.config(self.home), overview=True)
            target = self.home / "status.html"
            core.atomic(target, render(report).encode())
        if not webbrowser.open(target.as_uri()):
            raise core.Problem("无法打开默认浏览器")


def make_icon(session):
    import pystray
    from PIL import Image, ImageDraw
    if not pystray.Icon.HAS_MENU:
        raise core.Problem("当前托盘不支持菜单，请直接使用 workbench --open")
    image = Image.new("RGBA", (128, 128))
    pen = ImageDraw.Draw(image)
    pen.rectangle((5, 5, 123, 123), fill="#e1efe7", outline="#225747", width=8)
    pen.line([(31, 91), (31, 39), (64, 73), (97, 39), (97, 91)], fill="#225747", width=12)

    def action(fn):
        def invoke(icon, item):
            try:
                fn()
                icon.title = "Memory Hub"
            except Exception:
                session.close()
                icon.title = "Memory Hub · 操作失败，请检查数据目录和浏览器"
                if icon.HAS_NOTIFICATION:
                    icon.notify("请检查数据目录和默认浏览器。", "Memory Hub")
        return invoke

    def quit_app(icon, item):
        session.close()
        icon.stop()

    item = pystray.MenuItem
    return pystray.Icon("MemoryHub", image, "Memory Hub", pystray.Menu(
        item("打开记忆工作台", action(session.open), default=True),
        item("刷新并打开看板", action(session.dashboard)),
        item("停止工作台", action(session.close)),
        pystray.Menu.SEPARATOR,
        item("退出 Memory Hub", quit_app)))


def run(home):
    session = Session(home)
    try:
        make_icon(session).run()
    except KeyboardInterrupt:
        pass
    except core.Problem:
        raise
    except Exception:
        raise core.Problem("无法启动托盘，请检查 pystray、Pillow 和桌面环境，或使用 workbench --open") from None
    finally:
        session.close()
    return 0
