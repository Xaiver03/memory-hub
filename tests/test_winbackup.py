"""恢复点格式在各平台测试；DPAPI、ACL 和联接需 Windows 真机。"""
import hashlib
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from memoryhub import core, winbackup as backup, winhost
from memoryhub.__main__ import dispatch, parser


def fixture():
    return {"config.json": core.encode(core.DEFAULT),
            "rules.md": "合成内容 synthetic-private-sentinel".encode(),
            "public.md": b"", "experience.json": b"[]\n"}


class RecoveryFormat(unittest.TestCase):
    def test_invalid_snapshot_rejected_before_creating_checkpoint(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp).resolve()/"state"
            with core.locked(state, init=True):
                core.init(state)
                files, _ = core.backup_input(state)
                self.assertEqual(set(files), set(core.BACKUP_FILES))
                cmd = parser().parse_args(["checkpoint"])
                for name, data in (("experience.json", b"["), ("experience.json", b"[{}]"),
                                   ("public.md", b"\xff"), ("rules.md", b"hidden\x00marker"),
                                   ("rules.md", b"password=synthetic-value")):
                    with self.subTest(name=name):
                        core.atomic(state/name, data)
                        with self.assertRaisesRegex(core.Problem, name) as err:
                            dispatch(state, cmd)
                        self.assertNotIn("synthetic-value", str(err.exception))
                        self.assertEqual(set(p.name for p in state.iterdir()), set(files))
                        core.atomic(state/name, files[name])
                for bad in (files | {"config.json": b'{"schema":1}'},
                            files | {"config.json": b'{"schema":1,"schema":2}'},
                            files | {"extra.md": b""}, files | {"rules.md": bytes(core.LIMIT+1)}):
                    with self.assertRaises(core.Problem):
                        core.validate_backup(state, bad)

    def test_order_empty_and_exact_names(self):
        files = fixture()
        raw = backup._pack(dict(reversed(list(files.items()))))
        self.assertEqual(backup._unpack(raw), files)
        for bad in ({}, files | {"../escape": b"anything"}, files | {"rules.md": "not bytes"},
                    files | {"rules.md": bytes(backup.core.LIMIT + 1)}):
            with self.assertRaises(ValueError):
                backup._pack(bad)

    def test_reject_noncanonical_even_after_rehash(self):
        raw = backup._pack(fixture())
        body = raw[:-32]
        for wrong in (body[:-1], body + b"\0", b"not-a-snapshot", backup._MAGIC + bytes(3),
                      backup._MAGIC + bytes.fromhex("ffffffff")):
            with self.assertRaises(ValueError):
                backup._unpack(wrong + hashlib.sha256(wrong).digest())
        with self.assertRaises(ValueError):
            backup._unpack(raw[:-1] + bytes([raw[-1] ^ 1]))


@unittest.skipUnless(os.name == "nt", "仅 Windows 当前用户 DPAPI")
class WindowsCheckpoints(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.state = self.base/"原空间"
        self.out = self.base/"已恢复"
        winhost.ensure_private(self.state, True)

    def make(self):
        report = backup.checkpoint(self.state, fixture())
        self.assertEqual((report["status"], report["verified"], report["files"]),
                         ("verified", True, 4))
        archive = Path(report["archive"])
        self.assertEqual(archive.parent, self.state/"checkpoints")
        self.assertNotIn(b"synthetic-private-sentinel", archive.read_bytes())
        return archive

    def test_dpapi_roundtrip_preserves_prior_versions(self):
        first = self.make()
        second = backup.checkpoint(self.state, fixture() | {"public.md": b"updated"})
        self.assertNotEqual(str(first), second["archive"])
        self.assertEqual(backup.restore(first, self.out)["status"], "restored")
        winhost.ensure_private(self.out, False)
        self.assertEqual({x.name: x.read_bytes() for x in self.out.iterdir()}, fixture())
        with self.assertRaises(ValueError):
            backup.restore(first, self.out)
        empty = self.base/"empty"
        empty.mkdir()
        with self.assertRaises(ValueError):
            backup.restore(first, empty)
        self.assertFalse(list(empty.iterdir()))

    def test_legacy_dpapi_payload_rejected_before_staging(self):
        files = fixture() | {"experience.json": b"["}
        with self.assertRaisesRegex(core.Problem, "experience.json"):
            backup.checkpoint(self.state, files)
        self.assertFalse((self.state/"checkpoints").exists())
        cipher = backup._dpapi(backup._pack(files), decrypt=False)
        path = self.state/(core.digest(cipher)+".dpapi")
        backup._save(path, cipher)
        with self.assertRaisesRegex(core.Problem, "experience.json"):
            backup.restore(path, self.out)
        self.assertFalse(self.out.exists())
        self.assertFalse(list(self.base.glob(".restore-*")))

    def test_tamper_and_renamed_tamper_both_fail(self):
        archive = self.make()
        data = bytearray(archive.read_bytes())
        data[len(data)//2] ^= 1
        archive.write_bytes(data)
        with self.assertRaises(ValueError):
            backup.restore(archive, self.out)
        moved = archive.with_name(hashlib.sha256(data).hexdigest() + ".dpapi")
        archive.rename(moved)
        with self.assertRaises((ValueError, OSError)):
            backup.restore(moved, self.out)
        self.assertFalse(self.out.exists())

    def test_refuse_junction_and_hardlinks(self):
        archive = self.make()
        cmd = Path(os.environ["SystemRoot"]) / "System32" / "cmd.exe"
        subprocess.run([cmd, "/d", "/c", "mklink", "/J", "linked", "checkpoints"],
                       cwd=self.state, timeout=15, capture_output=True, check=True)
        with self.assertRaises(ValueError):
            backup.restore(self.state/"linked"/archive.name, self.out)
        with self.assertRaises(ValueError):
            backup.restore(archive, self.state/"linked"/"child")
        os.link(archive, self.state/"second-name")
        with self.assertRaises(PermissionError):
            backup.restore(archive, self.out)
        self.assertFalse(self.out.exists())

    def test_interruption_does_not_publish_partial_destination(self):
        archive = self.make()
        save = backup._save

        def interrupted(path, data):
            if path.name == "rules.md":
                raise OSError("simulated disk full")
            save(path, data)

        with patch.object(backup, "_save", interrupted), self.assertRaises(OSError):
            backup.restore(archive, self.out)
        self.assertFalse(self.out.exists())
        stage, = self.base.glob(".restore-*")
        winhost.ensure_private(stage, False)
        self.assertEqual(backup.restore(archive, self.out)["files"], 4)

    def test_destination_created_before_commit_is_preserved(self):
        archive = self.make()
        save = backup._save

        def concurrent(path, data):
            save(path, data)
            if path.name == "experience.json":
                self.out.mkdir()

        with patch.object(backup, "_save", concurrent), self.assertRaises(OSError):
            backup.restore(archive, self.out)
        self.assertTrue(self.out.is_dir())
        self.assertFalse(list(self.out.iterdir()))
