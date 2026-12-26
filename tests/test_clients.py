import os
import sys
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from memoryhub import clients


class ClientsTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.root = self.base / "项目"
        self.root.mkdir()
        self.state = self.base / "state"
        self.a = self.root / "AGENTS.md"
        self.b = self.root / "CLAUDE.md"

    def sync(self, rules="共用规则"):
        return clients.sync(self.root, rules, self.state)

    def undo(self):
        return clients.undo(self.root, self.state)

    def test_preview_rejects_stale_rules_and_target(self):
        rev = clients.plan(self.root, "A", self.state)["revision"]
        with self.assertRaises(clients.StalePreview):
            clients.sync(self.root, "B", self.state, rev)
        self.a.write_bytes(b"manual")
        with self.assertRaises(clients.StalePreview):
            clients.sync(self.root, "A", self.state, rev)
        self.assertFalse(self.b.exists())
        self.assertEqual(self.a.read_bytes(), b"manual")
        fresh = clients.plan(self.root, "A", self.state)["revision"]
        self.assertEqual(clients.sync(self.root, "A", self.state, fresh)["status"], "synced")

    def test_preview_idempotent_restore(self):
        original = b"# local\r\nno newline"
        self.a.write_bytes(original)
        if os.name != "nt":
            self.a.chmod(0o640)
        result = clients.plan(self.root, "共用规则", self.state)
        self.assertEqual(result["changed"], ["AGENTS.md", "CLAUDE.md"])
        self.assertFalse(self.state.exists())
        self.assertEqual(self.a.read_bytes(), original)
        self.assertFalse(self.b.exists())
        self.assertEqual(self.sync()["status"], "synced")
        self.assertTrue(self.a.read_bytes().startswith(original + b"\n"))
        if os.name != "nt":
            self.assertEqual(self.a.stat().st_mode & 0o777, 0o640)
            self.assertEqual(self.b.stat().st_mode & 0o777, 0o600)
        self.assertEqual(set(self.root.iterdir()), {self.a, self.b})
        stamp = self.b.stat().st_ino
        self.assertEqual(self.sync()["status"], "unchanged")
        self.assertEqual(stamp, self.b.stat().st_ino)
        self.assertEqual(self.undo()["status"], "restored")
        self.assertEqual(self.a.read_bytes(), original)
        self.assertFalse(self.b.exists())
        with self.assertRaises(ValueError):
            self.undo()

    def test_preserves_suffix_and_one_step_undo(self):
        self.sync()
        older = self.b.read_bytes() + b"local notes\r\n"
        self.b.write_bytes(older)
        self.sync("修改后")
        self.assertIn("修改后", self.b.read_text())
        self.assertNotIn("共用规则", self.b.read_text())
        self.assertTrue(self.b.read_bytes().endswith(b"local notes\r\n"))
        self.undo()
        self.assertEqual(self.b.read_bytes(), older)

    def test_edited_block_and_conflicting_undo(self):
        self.sync()
        before = self.a.read_bytes()
        self.b.write_text(self.b.read_text().replace("共用规则", "手写改动"))
        with self.assertRaises(ValueError):
            self.sync("更新")
        with self.assertRaises(ValueError):
            self.undo()
        self.assertEqual(self.a.read_bytes(), before)
        self.assertIn("手写改动", self.b.read_text())

    def test_bad_rules_and_malformed_section(self):
        for rule in (" ", "a\x00b", "<!-- memory-hub:end -->", "x" * 1048576):
            with self.subTest(rule=rule[:30]), self.assertRaises(ValueError):
                self.sync(rule)
        self.b.write_text("<!-- memory-hub:begin -->")
        with self.assertRaises(ValueError):
            self.sync()
        self.assertFalse(self.a.exists())

    def test_reject_link_project_and_private_dir_in_project(self):
        alias = self.base / "alias"
        alias.symlink_to(self.root)
        with self.assertRaises(ValueError):
            clients.sync(alias, "rules", self.state)
        (self.root / "nested").mkdir()
        with self.assertRaises(ValueError):
            clients.sync(alias / "nested", "rules", self.state)
        with self.assertRaises(ValueError):
            clients.sync(self.root, "rules", self.root / ".private")
        self.b.symlink_to(self.base / "missing")
        with self.assertRaises((ValueError, OSError)):
            self.sync()
        self.assertFalse(self.a.exists())
        self.assertFalse((self.base / "missing").exists())

    def test_hardlink_and_lock_contention(self):
        self.a.write_text("existing")
        os.link(self.a, self.b)
        with self.assertRaises(ValueError):
            self.sync()
        with clients._project(self.root, self.state):
            with self.assertRaises(BlockingIOError):
                self.sync()

    def test_partial_write_rolls_back_and_preserves_concurrent_edit(self):
        self.b.write_text("before")
        apply = clients._apply

        def inject(directory, name, new, expected):
            if name == self.b.name:
                self.b.write_text("someone else")
            apply(directory, name, new, expected)

        with patch.object(clients, "_apply", inject), self.assertRaises(ValueError):
            self.sync()
        self.assertFalse(self.a.exists())
        self.assertEqual(self.b.read_text(), "someone else")
        self.assertEqual(self.sync()["status"], "synced")

    def test_crash_and_continue(self):
        apply = clients._apply

        def inject(directory, name, new, expected):
            if name == self.b.name:
                raise KeyboardInterrupt()
            apply(directory, name, new, expected)

        with patch.object(clients, "_apply", inject), self.assertRaises(KeyboardInterrupt):
            self.sync()
        self.assertTrue(self.a.exists())
        with self.assertRaises(ValueError):
            self.sync()
        self.assertEqual(self.undo(), {"status": "recovered", "changed": ["AGENTS.md"]})
        self.assertFalse(self.a.exists())
        self.sync()
        with patch.object(clients, "_apply", inject), self.assertRaises(KeyboardInterrupt):
            self.undo()
        self.assertEqual(self.undo(), {"status": "recovered", "changed": ["CLAUDE.md"]})
        self.assertFalse(self.b.exists())

    def test_backup_damage_and_ownership(self):
        self.sync()
        saved = next((self.state / "clients").glob("*.last"))
        if os.name == "nt":
            clients.winhost.check_private_file(saved)
        else:
            self.assertEqual(saved.stat().st_mode & 0o777, 0o600)
        saved.write_text("corrupt")
        with self.assertRaises(ValueError):
            self.undo()
        self.assertTrue(self.b.exists())
        other = self.base / "other"
        other.mkdir()
        with self.assertRaises(ValueError):
            clients.undo(other, self.state)

    @unittest.skipUnless(sys.platform == "darwin", "仅 macOS")
    def test_refuse_losing_access_control_or_metadata(self):
        import subprocess
        for operation in (["/bin/chmod", "+a", "user:nobody deny read"],
                          ["/usr/bin/xattr", "-w", "test.example", "sample"]):
            self.a.write_text("local")
            before = self.a.stat().st_ino
            subprocess.run([*operation, self.a], check=True)
            with self.assertRaises(ValueError):
                self.sync()
            self.assertEqual(before, self.a.stat().st_ino)
            self.assertFalse(self.b.exists())
            self.a.unlink()
