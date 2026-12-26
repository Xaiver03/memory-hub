"""按需打开的管理工作台。仅本机回环，随机端口，空闲自动退出。"""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import secrets
import time
import webbrowser

from . import core, management
from .console import PAGE


class Handler(BaseHTTPRequestHandler):
    timeout = 6
    server_version = "MemoryHub"
    sys_version = ""

    def log_message(self, *_):
        pass

    def send_error(self, code, *args, **kwargs):
        self.reply(code, {"error": "无效请求"})

    def reply(self, code, data, nonce=None):
        body = data.encode() if nonce else core.encode(data)
        self.send_response(code)
        self.send_header("Content-Type", ("text/html" if nonce else "application/json")+"; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control","no-store")
        self.send_header("Connection","close")
        self.send_header("Referrer-Policy","no-referrer")
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("X-Frame-Options","DENY")
        csp = "default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
        if nonce:
            csp += f"; connect-src 'self'; style-src 'nonce-{nonce}'; script-src 'nonce-{nonce}'"
        self.send_header("Content-Security-Policy",csp)
        self.end_headers()
        self.close_connection = True
        if getattr(self,"command",None)!="HEAD":
            self.wfile.write(body)

    def own(self):
        return self.headers.get_all("Host")==[self.server.host]

    def do_GET(self):
        if not self.own() or self.path!="/":
            return self.send_error(404)
        nonce = secrets.token_hex(18)
        page = PAGE.replace("<style>",f'<style nonce="{nonce}">').replace(
            "<script>",f'<script nonce="{nonce}">')
        self.reply(200,page,nonce)

    def reject_post(self, code, size):
        # Windows 关闭仍有未读正文的连接时，客户端可能只收到连接重置。
        # 先回复，随后限时丢弃已知长度的正文，不解析、不进入管理接口。
        self.send_error(code)
        if not size or "Expect" in self.headers:
            return
        deadline = time.monotonic() + .25
        try:
            while size:
                left = deadline - time.monotonic()
                if left <= 0:
                    break
                self.connection.settimeout(left)
                part = self.rfile.read1(min(size, 16384))
                if not part:
                    break
                size -= len(part)
        except OSError:
            pass

    def do_POST(self):
        app = self.server
        token = self.headers.get_all("X-Hub-Token",[])
        lengths = self.headers.get_all("Content-Length",[])
        framed = ("Transfer-Encoding" not in self.headers and len(lengths)==1
                  and len(lengths[0])<=6 and lengths[0].isascii() and lengths[0].isdigit()
                  and 0<int(lengths[0])<=core.LIMIT)
        size = int(lengths[0]) if framed else 0
        if (not self.own() or self.path!="/api" or self.headers.get_all("Origin")!=[app.origin]
                or len(token)!=1 or not token[0].isascii() or not secrets.compare_digest(token[0],app.token)):
            return self.reject_post(403, size)
        if (not framed or "Content-Encoding" in self.headers or
                self.headers.get_content_type()!="application/json"):
            return self.reject_post(400, size)
        try:
            raw = self.rfile.read(size)
            if len(raw)!=size:
                return self.send_error(400)
            try:
                request = json.loads(raw.decode(),object_pairs_hook=core.unique)
            except (ValueError, RecursionError):
                return self.send_error(400)
            with core.locked(app.home):
                if time.monotonic() >= app.deadline:
                    return self.send_error(403)
                result = management.execute(app.home,request)
                app.deadline = time.monotonic()+app.idle
        except core.Problem as exc:
            return self.reply(409,dict(error=str(exc)))
        except (TypeError, ValueError, RuntimeError, OverflowError, OSError, KeyError):
            return self.reply(400,dict(error="操作未完成，请核对请求、文件权限和并发占用"))
        self.reply(200,result)


class Workbench(ThreadingHTTPServer):
    allow_reuse_address = False
    daemon_threads = False
    block_on_close = True

    def __init__(self,home,idle=900):
        if type(idle) is not int or not 30<=idle<=7200:
            raise core.Problem("工作台空闲超时须为 30 至 7200 秒")
        with core.locked(home):
            core.config(home)
        self.home, self.idle = home,idle
        self.token = secrets.token_urlsafe(32)
        self.deadline = time.monotonic()+idle
        super().__init__(("127.0.0.1",0),Handler)
        self.host = "127.0.0.1:"+str(self.server_port)
        self.origin = "http://"+self.host
        self.timeout = 1

    def handle_error(self,*_):
        # 不回显浏览器请求、断开时的异常或本机地址。
        pass


def serve(home,idle,open_page):
    with Workbench(home,idle) as app:
        link = app.origin+"/#"+app.token
        print("记忆中枢 · 仅本机访问，请勿转发链接。按 Ctrl+C 结束。",flush=True)
        launched = False
        if open_page:
            try:
                launched = webbrowser.open(link)
            except (OSError,webbrowser.Error):
                pass
        if not launched:
            print(link,flush=True)
        try:
            while time.monotonic()<app.deadline:
                app.handle_request()
        except KeyboardInterrupt:
            pass
    return 0
