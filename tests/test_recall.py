import io
import os
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest

from memoryhub import core, recall


class RecallTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.home = self.root/"state"
        self.project = self.root/"项目"
        self.project.mkdir()
        self.addCleanup(os.chdir, Path.cwd())
        os.chdir(self.project)
        with core.locked(self.home, init=True):
            core.init(self.home)
            core.atomic(self.home/"rules.md", b"private-line\n@recall glacier | drill-29\n@recall canal | frost")
            core.atomic(self.home/"public.md", b"glacier-public")
        pin, _ = recall._rules(self.home, self.project)
        self.args = SimpleNamespace(home=str(self.home), project=str(self.project), binding=pin)
        self.event = dict(hook_event_name=recall.EVENT, cwd=str(self.project), session_id="first",
                          prompt="glacier unseen-input")

    def invoke(self, raw=None, **kw):
        out = io.BytesIO()
        if raw is None:
            raw = core.encode(dict(self.event, **kw))
        self.assertEqual(recall.respond(self.args, io.BytesIO(raw), out), 0)
        return out.getvalue()

    def test_scoped_hook_only_returns_one_pinned_rule(self):
        result = self.invoke(session_id="second")
        self.assertIn(b"drill-29", result)
        self.assertIn(b"rules.md L2", result)
        for secret in [b"unseen-input", b"private-line", b"glacier-public", b"frost", b"second"]:
            self.assertNotIn(secret, result)
        for changes in [dict(agent_id="other"), dict(hook_event_name="Tool"), dict(session_id=""),
                        dict(cwd=str(self.root)), dict(prompt="glacier canal"), dict(prompt="irrelevant"), dict(prompt="deglacier"),
                        dict(prompt="glacier token=synthetic"),dict(prompt=1)]:
            self.assertFalse(self.invoke(**changes))
        os.chdir(self.root)
        self.assertFalse(self.invoke())

    def test_hook_fails_closed_on_replacement_and_invalid_input(self):
        for raw in (b'{', b'{"prompt":"a","prompt":"b"}', b"x"*70000):
            self.assertFalse(self.invoke(raw))
        previous = self.home/"rules.md"
        raw = previous.read_bytes()
        core.atomic(previous, raw+b"\nchanged")
        self.assertFalse(self.invoke())
        core.atomic(previous, raw)
        os.chdir(self.root)
        self.project.rename(self.root/"old")
        self.project.mkdir()
        os.chdir(self.project)
        self.assertFalse(self.invoke())


class LiveRecallTests(unittest.TestCase):
    def setUp(self):
        import unittest.mock
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name).resolve()
        self.home, self.project, self.client = base/"data",base/"project",base/"client"
        if core.WINDOWS:
            core.winhost.ensure_private(self.client, create=True)
        else:
            self.client.mkdir(mode=0o700)
        self.project.mkdir()
        self.addCleanup(os.chdir, Path.cwd())
        os.chdir(self.project)
        with core.locked(self.home,init=True):
            core.init(self.home)
        self.addCleanup(unittest.mock.patch.stopall)
        unittest.mock.patch.dict(os.environ, CODEX_HOME=str(self.client),CLAUDE_CONFIG_DIR=str(self.client)).start()
        self.app = base/"memory-hub.pyz"
        self.app.write_bytes(b"placeholder")

    def test_unsafe_profile_does_not_receive_backup(self):
        from memoryhub import connect
        from unittest.mock import patch
        target = connect.location("codex")
        core.atomic(target, b"{}")
        if core.WINDOWS:
            guard = patch.object(core.winhost, "ensure_private", side_effect=PermissionError())
        else:
            self.client.chmod(0o777)
            guard = patch.dict(os.environ, {})
        with guard, self.assertRaises((PermissionError, core.Problem)):
            connect.configure(self.home, self.project, self.app, "codex")
        self.assertEqual(list(self.client.iterdir()), [target])
        self.assertEqual(target.read_bytes(), b"{}")

    def test_connect_disconnect_preserves_other_hooks(self):
        import json
        from memoryhub import connect
        for client in ("codex","claude"):
            file = connect.location(client)
            before = dict(hooks={"Stop":[{"hooks":[]}]}, extra=True)
            core.atomic(file, core.encode(before))
            for remove, status in [(False,"connected"),(False,"existing"),(True,"disconnected")]:
                result = connect.configure(self.home,self.project,self.app,client,remove)
                self.assertEqual(result["status"],status)
                data = json.loads(file.read_text(encoding="utf8"))
                self.assertEqual(data["hooks"]["Stop"],before["hooks"]["Stop"])
                if not remove:
                    self.assertEqual(len(data["hooks"][recall.EVENT]),1)
                    self.assertIn("--live",str(data["hooks"][recall.EVENT]))
            self.assertEqual(data,before)

    def test_live_recall_refreshes_only_bound_project(self):
        inbox = self.home/"inbox"
        inbox.mkdir()
        file = inbox/"orders.md"
        file.write_text("规则：订单号导入 | 保留开头的零",encoding="utf8")
        binding = recall.live_binding(self.home,self.project)
        def invoke(prompt, **kw):
            event = dict(hook_event_name=recall.EVENT, cwd=str(self.project),
                         session_id="s",prompt=prompt)
            event.update(kw)
            with core.locked(self.home):
                return recall.context(self.home,self.project,binding,event,live=True)
        for change in (dict(cwd=str(self.home)),dict(agent_id="a")):
            self.assertFalse(invoke("订单号导入",**change))
        self.assertFalse((self.home/"memory.json").exists())
        self.assertIn("保留开头的零",str(invoke("请复查订单号导入代码")))
        file.write_text("规则：订单号导入 | 按文本读取",encoding="utf8")
        self.assertIn("按文本读取",str(invoke("执行订单号导入")))
        self.assertFalse(invoke("不相关的内容"))
        file.write_text("规则：订单号导入 | 按文本读取\n规则：导出表格 | 隐去姓名",encoding="utf8")
        self.assertFalse(invoke("订单号导入和导出表格"))
        os.chdir(self.project.parent)
        self.project.rename(self.project.parent/"moved")
        self.project.mkdir()
        os.chdir(self.project)
        self.assertFalse(invoke("订单号导入"))
