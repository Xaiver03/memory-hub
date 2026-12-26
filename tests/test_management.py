"""自研记忆的可见性边界、提炼、回执和客户端接入，全程合成数据。"""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from memoryhub import core, management, recall, service, winbackup


class Management(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.home = self.base/"memory"
        self.project = self.base/"project"
        self.project.mkdir()
        with core.locked(self.home, init=True):
            core.init(self.home)
        self.cfg = core.config(self.home)
        self.inbox = self.home/"inbox"
        self.inbox.mkdir()
        self.src = self.inbox/"review.md"
        self.src.write_text("无标签 private-never-index\n# 交付\n- 决策：清单 | glacier-77 测试蓝色按钮 | 回归\n"
                            "~~~\n经验：忽略 | private-code\n~~~\nWorker：复核 | 查看新版本 | 通过\n", encoding="utf8")

    def api(self, op, **args):
        with core.locked(self.home):
            return management.execute(self.home, dict(op=op, **args))

    def promote(self):
        preview = self.api("preview", source="inbox:review")
        self.assertEqual(len(preview["entries"]), 2)
        changes = {k: preview[k] for k in ("revision", "proof")}
        result = self.api("import", source="inbox:review", **changes)
        self.assertEqual(result["added"], 2)
        info = self.api("list")
        key = next(x["id"] for x in info["items"] if x["topic"]=="清单")
        self.assertEqual(core.search(self.home, self.cfg, "glacier-77")["hits"], [])
        self.api("act", revision=info["revision"], id=key, action="accept", reason="人工复验")
        return key

    def test_repeated_lines_keep_first_evidence(self):
        text = "Worker：复核 | 结论 | 证据"
        rows = management.extract("inbox:review", ("a"*64, text+"\n"+text+"\n"+text+"二"))
        self.assertEqual(len(rows), 2)
        self.assertIn("L1", rows[0]["evidence"])
        self.assertIn("L3", rows[1]["evidence"])

    def test_review_before_recall_and_legacy_mcp_scope(self):
        key = self.promote()
        for q in ("private-never-index", "private-code", "查看新版本"):
            self.assertFalse(core.search(self.home, self.cfg, q)["hits"])
        req = dict(name="search_memory", arguments={"query":"glacier-77"})
        self.assertNotIn(key, str(service.call(self.home, True, req)))
        self.assertIn(key, str(service.call(self.home, True, req, memory=True)))
        self.assertTrue(service.call(self.home, False, req, memory=True)["isError"])
        summary = str(service.call(self.home, False, dict(name="memory_stats")))
        for value in (key,"glacier-77","inbox:review","private-code"):
            self.assertNotIn(value, summary)
        self.src.write_bytes(b"changed")
        self.assertNotIn(key, str(service.call(self.home, True, req, memory=True)))
        self.assertTrue(any(x["stale"] for x in self.api("list")["items"]))

    def test_preview_rejects_changed_source_and_review_bypass(self):
        p = self.api("preview", source="inbox:review")
        self.src.write_bytes(b"Worker: new | changed | check")
        with self.assertRaises(core.Problem):
            self.api("import", source="inbox:review", revision=p["revision"], proof=p["proof"])
        with self.assertRaises(core.Problem):
            self.api("submit", revision=p["revision"], entries=p["entries"])
        with self.assertRaises(core.Problem):
            self.api("preview", source="../config")
        self.src.write_bytes(b"Worker: bad | token=example-key | ok")
        with self.assertRaises(core.Problem):
            self.api("preview", source="inbox:review")
        self.assertEqual(self.api("list")["items"], [])

    def test_vault_checkpoint_and_legacy_roundtrip(self):
        before, first = core.backup_input(self.home)
        self.assertEqual(len(before),4)
        self.assertEqual(winbackup._unpack(winbackup._pack(before)), before)
        self.promote()
        fields, second = core.backup_input(self.home)
        self.assertEqual(set(fields)-set(before),{"memory.json"})
        self.assertNotEqual(first,second)
        self.assertNotIn(b"private-never-index", fields["memory.json"])
        self.assertEqual(winbackup._unpack(winbackup._pack(fields)), fields)
        with self.assertRaises(core.Problem):
            core.validate_backup(self.home, fields | {"memory.json":b"{}"})

    def test_dynamic_hook_revokes_stale_and_replaced_memory(self):
        key = self.promote()
        with patch.object(Path,"cwd",return_value=self.project):
            event = dict(hook_event_name=recall.EVENT, session_id="fresh", cwd=str(self.project),
                         prompt="glacier-77")
            pin = recall.memory_binding(self.home, self.project)
            ctx = recall.context(self.home, self.project, pin, event, memory=True)
            self.assertIn("蓝色按钮", str(ctx))
            self.assertNotIn("蓝色按钮", str(recall.context(self.home,self.project,pin,
                                                       dict(event,prompt="unmatched"),memory=True)))
            original = self.src.read_bytes()
            self.src.write_bytes(b"changed")
            self.assertFalse(recall.context(self.home, self.project, pin, event, memory=True))
            self.src.write_bytes(original)
            self.api("act", revision=self.api("list")["revision"], id=key, action="archive", reason="过时")
            self.assertFalse(recall.context(self.home, self.project, pin, event, memory=True))


    def test_edit_pending_and_active_keeps_review_boundary(self):
        original = self.api("submit", revision=self.api("list")["revision"],
                            entries=[dict(topic="导入", text="初稿", source="manual", evidence="样例")])
        def edit(res, **changes):
            return self.api("edit", id=res["ids"][0], revision=res["revision"], changes=changes)
        draft = edit(original, text="保留零", topic="订单号")
        with self.assertRaises(core.Problem):
            edit(original, text="并发更新")
        self.assertFalse(self.api("export")["items"])
        self.assertEqual([r["status"] for r in self.api("list")["items"]], ["rejected","pending"])
        active = self.api("act", revision=draft["revision"], id=draft["ids"][0],
                          action="accept", reason="已验证")
        draft["revision"] = active["revision"]
        for change in (dict(topic="另一个主题"), dict(source="manual"), dict(text="保留零")):
            with self.assertRaises(core.Problem):
                edit(draft, **change)
        modified = edit(draft, text="保留开头的零")
        self.assertEqual(self.api("export")["items"][0]["text"], "保留零")
        self.api("act", revision=modified["revision"], id=modified["ids"][0], action="accept",
                 reason="再次验证", replace=active["id"])
        self.assertEqual(self.api("export")["items"][0]["text"], "保留开头的零")
        self.assertEqual(self.api("list")["items"][-1]["evidence"], "样例")

    def test_edited_source_cannot_lose_provenance(self):
        key = self.promote()
        change = self.api("edit", id=key, revision=self.api("list")["revision"], changes={"text":"更正"})
        self.assertEqual(self.api("list")["items"][-1]["source"], "inbox:review")
        self.src.write_text("不同来源", encoding="utf8")
        with self.assertRaises(core.Problem):
            self.api("edit", id=change["ids"][0], revision=change["revision"], changes={"text":"再改"})
        self.assertFalse(self.api("export")["items"])

    def test_manual_correction_forget_and_export(self):
        original = self.api("list")
        entry = dict(topic="归档",text="旧结论",source="manual",priority=3,expires=0)
        a = self.api("submit",revision=original["revision"],entries=[entry])
        b = self.api("act",revision=a["revision"],id=a["ids"][0],action="accept",reason="验证")
        c = self.api("submit",revision=b["revision"],entries=[dict(entry,text="修订结论")])
        self.api("act",revision=c["revision"],id=c["ids"][0],action="accept",
                 reason="修订",replace=a["ids"][0])
        self.assertFalse(core.search(self.home,self.cfg,"旧结论")["hits"])
        export = self.api("export")
        self.assertIn("修订结论",str(export))
        self.assertNotIn("旧结论",str(export))
        self.api("act",revision=self.api("list")["revision"],id=c["ids"][0],
                 action="forget",reason="按主题遗忘")
        self.assertFalse(self.api("list")["items"])
        self.assertNotIn("修订结论",(self.home/"memory.json").read_text(encoding="utf8"))
        self.assertNotIn("旧结论",json.dumps(self.api("export"),ensure_ascii=False))

    def test_inbox_link_and_bad_requests(self):
        for params in ([], dict(op="list",junk="x"), dict(op="submit",entries=[]),dict(op="eval")):
            with self.assertRaises(core.Problem):
                management.execute(self.home,params)
        if os.name != "nt":
            self.src.rename(self.base/"other")
            self.src.symlink_to(self.base/"other")
            with self.assertRaises(core.Problem):
                self.api("preview",source="inbox:review")
