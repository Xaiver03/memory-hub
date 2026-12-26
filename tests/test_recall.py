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
