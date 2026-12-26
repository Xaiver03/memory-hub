"""独立空间的候选、显式取代、证据变化和彻底遗忘。"""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from memoryhub import core, vault


class VaultTest(unittest.TestCase):
    def setUp(self):
        box = tempfile.TemporaryDirectory()
        self.addCleanup(box.cleanup)
        self.home = Path(box.name).resolve()/"state"
        with core.locked(self.home, init=True):
            core.init(self.home)
        self.file = self.home/"memory.json"
        self.docs = {"brief": (core.digest(b"source"), "source")}
        clock = patch.object(vault.time, "time", return_value=1800000000)
        self.clock = clock.start()
        self.addCleanup(clock.stop)

    def view(self):
        return vault.view(self.home, self.docs)

    def entry(self, text="内容甲", source="manual", topic="主题", **kw):
        return dict(topic=topic, text=text, source=source, **kw)

    def submit(self, *entries):
        return vault.submit(self.home, self.docs, list(entries), self.view()["revision"])

    def act(self, key, action="accept", replace=None, reason="已核对原文"):
        return vault.act(self.home, self.docs, key, action, self.view()["revision"], reason, replace)

    def test_atomic_batch_and_stale_revision(self):
        initial = self.view()["revision"]
        self.assertFalse(self.file.exists())
        first = self.entry()
        with self.assertRaises(core.Problem):
            self.submit(first, self.entry(source="missing"))
        self.assertFalse(self.file.exists())
        result = self.submit(first, self.entry(" 内容甲 "), first)
        self.assertEqual(result["added"], 1)
        self.assertEqual(len(result["ids"]), 1)
        before = self.file.read_bytes()
        self.assertEqual(result["revision"], core.digest(before))
        self.assertEqual(self.submit(first)["added"], 0)
        with self.assertRaises(core.Problem):
            vault.submit(self.home, self.docs, [self.entry("later")], initial)
        with self.assertRaises(core.Problem):
            vault.act(self.home, self.docs, result["ids"][0], "accept", initial, "outdated")
        with patch.object(core, "atomic", side_effect=OSError()):
            with self.assertRaises(OSError):
                self.submit(self.entry("later"))
        self.assertEqual(before, self.file.read_bytes())

    def test_conflict_requires_explicit_replacement(self):
        a = self.submit(self.entry("One", topic="Snow  Storm"))["ids"][0]
        self.act(a)
        b = self.submit(self.entry("Two", topic="snow storm"))["ids"][0]
        old, new = self.view()["items"]
        self.assertEqual((new["active_id"], new["conflict"], new["published"]), (a, True, False))
        self.assertTrue(old["published"])
        for wrong in (None, b, "invalid"):
            with self.assertRaises(core.Problem):
                self.act(b, replace=wrong)
        self.act(b, replace=a)
        old, new = self.view()["items"]
        self.assertEqual((old["status"], old["published"]), ("superseded", False))
        self.assertEqual((new["version"], new["replaces"], new["published"]), (2, a, True))
        self.assertEqual([e["status"] for e in old["history"]],
                         ["pending", "accepted", "superseded"])
        self.act(b, "archive")
        for key in (a, b):
            with self.assertRaises(core.Problem):
                self.act(key)
        self.assertFalse(any(r["published"] for r in self.view()["items"]))

    def test_earlier_pending_version_cannot_undo_a_newer_decision(self):
        a, b = self.submit(self.entry("earlier"), self.entry("later"))["ids"]
        self.assertTrue(all(r["conflict"] for r in self.view()["items"]))
        self.act(b)
        self.assertFalse(self.view()["items"][0]["can_accept"])
        with self.assertRaises(core.Problem):
            self.act(a, replace=b)
        self.act(a, "reject")
        self.assertEqual(self.submit(self.entry("earlier"))["added"], 0)
        self.assertEqual(self.view()["items"][0]["status"], "rejected")

    def test_evidence_aliases_and_expiry(self):
        self.docs["inbox:Worker"] = self.docs["manual"] = self.docs["brief"]
        deadline = int(self.clock()) + 2
        ids = self.submit(*[self.entry(topic=s, source=s, expires=deadline, priority=5)
                            for s in ["manual", "source:manual", "inbox:Worker", "brief"]])["ids"]
        for key in ids[:3]:
            self.act(key)
        self.docs["manual"] = (core.digest(b"new"), "new")
        del self.docs["inbox:Worker"], self.docs["brief"]
        self.assertEqual([r["stale"] for r in self.view()["items"]], [False, True, True, True])
        self.assertEqual([r["published"] for r in self.view()["items"]], [True, False, False, False])
        with self.assertRaises(core.Problem):
            self.act(ids[3])
        self.clock.return_value = deadline
        self.assertTrue(all(r["expired"] and not r["published"] for r in self.view()["items"]))
        with self.assertRaises(core.Problem):
            self.submit(self.entry(expires=deadline))
        with self.assertRaises(core.Problem):
            self.submit(self.entry(source="source:manual", sha256="0"*64))

    def test_forget_removes_history_and_blocks_reimport(self):
        one, two, other = self.submit(self.entry("marker-one"), self.entry("marker-two"),
                                      self.entry("unrelated", topic="other"))["ids"]
        self.act(one, reason="marker-reason")
        self.act(two, replace=one)
        self.act(other)
        self.assertEqual(self.act(one, "forget", reason="marker-forget")["removed"], 2)
        self.assertNotIn(b"marker", self.file.read_bytes())
        self.assertNotIn(one.encode(), self.file.read_bytes())
        self.assertEqual([r["id"] for r in self.view()["items"]], [other])
        self.assertTrue(self.view()["items"][0]["published"])
        for text in ("marker-one", " MARKER-two "):
            with self.assertRaises(core.Problem):
                self.submit(self.entry(text, source="brief", priority=1))
        self.assertEqual(self.submit(self.entry("distinct"))["added"], 1)

    def test_invalid_input_and_corruption_fail_closed(self):
        for invalid in (dict(priority=True), dict(expires=False), dict(status="accepted"),
                        dict(priority=6), dict(text=" "), dict(topic="bad\nline"),
                        dict(text="password=synthetic-marker"), dict(evidence="a"*321),
                        dict(source=[]), dict(sha256="invalid")):
            with self.subTest(invalid=invalid), self.assertRaises(core.Problem):
                self.submit(self.entry() | invalid)
        for entries in ([], [self.entry()]*101):
            with self.assertRaises(core.Problem):
                self.submit(*entries)
        key = self.submit(self.entry())["ids"][0]
        for action in ("archive", "approve", "", None):
            with self.assertRaises(core.Problem):
                self.act(key, action)
        with self.assertRaises(core.Problem):
            self.act(key, reason=" ")
        raw = self.file.read_bytes()
        vault.validate(raw)
        for broken in (raw.replace("内容甲".encode(), b"other"), b"[]", b'{"schema":1,"schema":1}',
                       b"{", b"\xff", b" "* (core.LIMIT+1)):
            with self.assertRaises(core.Problem):
                vault.validate(broken)
        parsed = json.loads(raw)
        self.assertEqual(parsed["schema"], 1)
        if os.name != "nt":
            self.file.chmod(0o644)
            with self.assertRaises(core.Problem):
                self.view()

    def test_replay_rejects_invalid_history_even_with_updated_checksum(self):
        a = self.submit(self.entry("original"))["ids"][0]
        self.act(a)
        b = self.submit(self.entry("updated"))["ids"][0]
        self.act(b, replace=a)
        state = vault.validate(self.file.read_bytes())
        for mutation in (dict(replace=None), dict(action="reject"), dict(id=a),
                         dict(at=True), dict(reason="")):
            event = state["events"][-1] | mutation
            bad = state | {"events": [state["events"][0], event]}
            raw = core.encode(bad | {"checksum": vault._hash(bad)})
            with self.subTest(mutation=mutation), self.assertRaises(core.Problem):
                vault.validate(raw)

    def test_expiration_blocks_pending_and_never_restores_previous_memory(self):
        first = self.submit(self.entry("old"))["ids"][0]
        self.act(first)
        deadline = int(self.clock()) + 30
        b, c = self.submit(self.entry("new", expires=deadline),
                           self.entry("also new", expires=deadline))["ids"]
        self.act(b, replace=first)
        self.clock.return_value = deadline
        with self.assertRaises(core.Problem):
            self.act(c, replace=b)
        self.assertFalse(any(r["published"] for r in self.view()["items"]))
        self.act(b, "archive")
        self.assertFalse(any(r["published"] for r in self.view()["items"]))

    def test_capacity_guard_keeps_prior_revision_and_rejects_links(self):
        self.submit(self.entry())
        before = self.file.read_bytes()
        with patch.object(vault, "_limit", return_value=len(before) + 128):
            with self.assertRaises(core.Problem):
                self.submit(self.entry("longer"))
        self.assertEqual(before, self.file.read_bytes())
        if os.name != "nt":
            self.file.rename(self.home/"original")
            self.file.symlink_to(self.home/"missing")
            with self.assertRaises(core.Problem):
                self.view()
            self.assertFalse((self.home/"missing").exists())
