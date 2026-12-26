from pathlib import Path
import tempfile
import unittest

from memoryhub import automatic, core, management, service


class AutomaticTests(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.home = Path(root.name).resolve() / "state"
        with core.locked(self.home, init=True):
            core.init(self.home)
        self.folder = self.home / "inbox"
        self.folder.mkdir()
        self.file = self.folder / "team.md"

    def api(self, op, **kw):
        return management.execute(self.home, dict(op=op, **kw))

    def test_updates_without_review_and_is_idempotent(self):
        self.file.write_text("规则：导入 | 文本格式", encoding="utf8")
        self.assertEqual(automatic.scan(self.home)["accepted"], 1)
        self.assertEqual(automatic.scan(self.home)["added"], 0)
        self.assertTrue(service.status(self.home, core.config(self.home))["local_search"])
        self.file.write_text("规则：导入 | 保留前导零", encoding="utf8")
        self.assertFalse(self.api("export")["items"])
        self.assertEqual(automatic.scan(self.home)["accepted"], 1)
        self.assertEqual(self.api("export")["items"][0]["text"], "保留前导零")
        self.assertEqual(len(self.api("list")["items"]), 2)

    def test_conflicts_rejection_and_bad_input_do_not_block_others(self):
        self.file.write_text("规则：导入 | 文本\n规则：导入 | 数字\n经验：独立 | 测试",encoding="utf8")
        (self.folder / "invalid.md").write_bytes(b"\xff")
        result = automatic.scan(self.home)
        self.assertEqual((result["accepted"],result["pending"],result["skipped_files"]), (1,2,1))
        listing = self.api("list")
        self.api("act", id=listing["items"][0]["id"], action="reject", reason="不采用",
                 revision=listing["revision"])
        self.assertEqual(automatic.scan(self.home)["added"], 0)
        self.assertEqual(len(self.api("export")["items"]), 1)

    def test_new_manual_save_and_explicit_review(self):
        entry = dict(topic="导入", text="保留零", source="manual")
        revision = self.api("list")["revision"]
        first = self.api("save",entries=[entry],revision=revision)
        self.assertEqual(first["accepted"],1)
        second = self.api("save",entries=[dict(entry,text="删除零")],revision=first["revision"])
        self.assertEqual(second["pending"],1)
        self.api("submit",entries=[dict(entry,topic="独立")],revision=second["revision"])
        self.assertEqual(len(self.api("export")["items"]),1)

    def test_old_config_and_explicit_review_preserved(self):
        old = dict(core.DEFAULT)
        old.pop("automatic")
        core.atomic(self.home/"config.json",core.encode(old))
        self.file.write_text("规则：旧资料 | 不自动启用",encoding="utf8")
        self.assertFalse(automatic.scan(self.home)["enabled"])
        self.assertFalse(self.api("list")["items"])
        core.atomic(self.home/"config.json",core.encode(core.DEFAULT))
        preview = self.api("preview",source="inbox:team")
        self.api("import", **{k:preview[k] for k in ("source","revision","proof")})
        self.assertEqual(automatic.scan(self.home)["accepted"],0)
        self.assertFalse(self.api("export")["items"])
