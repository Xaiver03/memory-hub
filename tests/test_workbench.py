"""真实回环 HTTP 检查。临时监听，不接入外部客户端。"""
import http.client
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest

from memoryhub import core
from memoryhub.workbench import Workbench


class LocalHTTP(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()/"state"
        with core.locked(self.home, init=True):
            core.init(self.home)
        self.app = Workbench(self.home)
        self.assertEqual(self.app.server_address[0],"127.0.0.1")
        thread = threading.Thread(target=self.app.serve_forever,args=(.05,), daemon=True)
        thread.start()
        self.addCleanup(self.app.server_close)
        self.addCleanup(thread.join, 3)
        self.addCleanup(self.app.shutdown)

    def http(self,payload=None,**override):
        headers = {"Origin":self.app.origin, "X-Hub-Token":self.app.token,
                   "Content-Type":"application/json", "Host":self.app.host}
        headers.update(override)
        c = http.client.HTTPConnection("127.0.0.1",self.app.server_port,timeout=6)
        try:
            if payload is None:
                c.request("GET","/")
            else:
                data=payload if isinstance(payload,bytes) else core.encode(payload)
                c.request("POST","/api",body=data,headers=headers)
            response = c.getresponse()
            self.assertEqual(response.getheader("Cache-Control"),"no-store")
            raw = response.read()
            self.assertNotIn(self.app.token.encode(),raw)
            if payload is None:
                self.assertIn("frame-ancestors 'none'",response.getheader("Content-Security-Policy"))
                self.assertIn(b'<script nonce="',raw)
                return response.status,raw
            return response.status,json.loads(raw)
        finally:
            c.close()

    def test_origin_token_expiry_and_no_private_html(self):
        for bad in (dict(Origin="null"), dict(Host="other"), {"X-Hub-Token":"wrong"}):
            self.assertEqual(self.http(dict(op="list"),**bad)[0],403)
        self.assertEqual(self.http(b'{"op":"list","op":"list"}')[0],400)
        self.assertEqual(self.http(dict(op="list"),**{"Content-Type":"text/plain"})[0],400)
        revision = self.http(dict(op="list"))[1]["revision"]
        row = dict(topic="test",text="hidden-marker",source="manual")
        op = dict(op="submit",revision=revision,entries=[row])
        self.assertEqual(self.http(op)[0],200)
        self.assertEqual(self.http(op)[0],409)
        self.assertNotIn(b"hidden-marker",self.http()[1])
        self.app.deadline = time.monotonic()-2
        self.assertEqual(self.http(dict(op="list"))[0],403)

    def test_rejected_post_delivers_response_without_processing_body(self):
        from unittest.mock import patch
        before = self.app.deadline
        with patch("memoryhub.workbench.management.execute") as execute:
            for size in (128, 32768, core.LIMIT):
                body = b"!" * size
                self.assertEqual(self.http(body, Origin="null")[0],403)
                self.assertEqual(self.http(body, **{"Content-Type":"text/plain"})[0],400)
            execute.assert_not_called()
        self.assertEqual(self.app.deadline, before)

    def test_live_http_review_export_forget(self):
        def api(op,**kw):
            code,result = self.http(dict(op=op,**kw))
            self.assertEqual(code,200,result)
            return result
        first = api("list")
        row = dict(topic="合成",text="仅供演示",source="manual")
        a = api("submit",revision=first["revision"],entries=[row])
        self.assertEqual(api("export")["items"],[])
        b = api("act",revision=a["revision"],id=a["ids"][0],action="accept",reason="已验证", replace=None)
        self.assertEqual(api("export")["items"][0]["text"],row["text"])
        api("act",revision=b["revision"],id=a["ids"][0],action="forget",reason="已确认", replace=None)
        self.assertEqual(api("list")["items"],[])
