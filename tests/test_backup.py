"""真实 age 加解密，仅模拟外置 APFS 挂载，全部数据来自临时夹具。"""
import base64
import os
import json
import hashlib
from pathlib import Path
import plistlib
import shutil
import tempfile
import unittest
from unittest.mock import patch
import uuid

if os.name != "nt":
    from memoryhub import backup as b, core
    from memoryhub.__main__ import dispatch, parser


@unittest.skipIf(os.name == "nt", "外置卷限 macOS / Linux")
class BackupBoundary(unittest.TestCase):
    def test_backup_allows_readers_but_excludes_other_publishers(self):
        from memoryhub import service
        with core.locked(self.state, init=True):
            core.init(self.state)
        with core.operation(self.state,"backup"):
            self.assertFalse(service.call(self.state, False, dict(name="memory_stats"))["isError"])
            with core.operation(self.state,"search"):
                self.assertEqual(core.config(self.state),core.DEFAULT)
            for competing in ("backup","manage","sync"):
                with self.assertRaises(BlockingIOError),core.operation(self.state,competing):
                    pass
        with core.operation(self.state,"manage"):
            self.assertTrue(service.call(self.state,False,dict(name="memory_stats"))["isError"])

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.state = self.root / "local"
        self.volume = self.root / "external"
        self.uid = str(uuid.uuid4())
        self.files = {"rules.md": b"synthetic-only-marker", "experience.json": b"[]",
                      "config.json": core.encode(core.DEFAULT), "public.md": b""}
        self.dest = self.root / "restored"

    def save(self):
        return b.backup(self.state, self.volume, self.uid, self.files)

    def test_names_content_bounds_and_conflicts(self):
        generic = {"rules.md": b"ok", "knowledge/experience.json": b"[]"}
        self.assertEqual(b._unpack(b._pack(generic)), generic)
        for name in ("", "/abs", "../secret", "a//b", "a/./b", "a/../b", "a:b", "a\\b",
                     "rules.md/child", "RULES.md", "knowledge", "bad\x00"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                b._pack({**generic, name: b"1"})
        for invalid in ({}, {"a": "bad"}, {"a": b"0" * (b.MAX_BYTES + 1)}):
            with self.assertRaises(ValueError):
                b._pack(invalid)

    def test_invalid_config_and_missing_tools(self):
        with self.assertRaises(ValueError):
            b.backup(self.state, self.volume, "invalid", self.files)
        with self.assertRaises(ValueError):
            b.backup(self.volume / "sub", self.volume, self.uid, self.files)
        with patch.object(shutil, "which", return_value=None), self.assertRaises(OSError):
            self.save()
        self.assertFalse(self.volume.exists())
        self.assertFalse((self.state / "backup" / b.LATEST).exists())

    @patch("sys.platform", "darwin")
    def test_probe_checks_all_required_fields(self):
        self.volume.mkdir()
        info = dict(MountPoint=str(self.volume), FilesystemType="apfs", Internal=False,
                    VolumeUUID=self.uid.upper(), WritableVolume=True)
        with patch.object(Path, "is_mount", return_value=True), patch.object(
                b.subprocess, "check_output") as run:
            run.return_value = plistlib.dumps(info)
            self.assertEqual(b._probe(self.volume, self.uid), "verified")
            for field, value in (("MountPoint", "/"), ("Internal", True), ("WritableVolume", False),
                                 ("FilesystemType", "unknown"), ("VolumeUUID", str(uuid.uuid4()))):
                run.return_value = plistlib.dumps({**info, field: value})
                self.assertEqual(b._probe(self.volume, self.uid), "rejected")
            run.side_effect = OSError()
            self.assertEqual(b._probe(self.volume, self.uid), "unknown")


    @patch("sys.platform", "linux")
    def test_linux_volume_identity(self):
        self.volume.mkdir()
        dev = self.volume.stat().st_dev
        row = {"uuid": self.uid, "type": "part", "ro": False, "hotplug": True,
               "fstype": "ext4", "maj:min": f"{os.major(dev)}:{os.minor(dev)}",
               "mountpoints": [str(self.volume)]}
        with patch.object(Path, "is_mount", return_value=True), patch.object(
                b.subprocess, "check_output") as probe:
            def check(rows, expected):
                probe.return_value = json.dumps({"blockdevices": rows}).encode()
                self.assertEqual(b._probe(self.volume, self.uid), expected)
            check([row], "verified")
            check([row, row], "rejected")
            for key, value in (("type","loop"), ("ro",True), ("hotplug",False),
                               ("fstype","tmpfs"), ("maj:min","x"), ("mountpoints",["/"]),
                               ("uuid",str(uuid.uuid4()))):
                check([{**row,key:value}], "rejected")
            probe.return_value = b"{}"
            self.assertEqual(b._probe(self.volume, self.uid), "unknown")


@unittest.skipIf(os.name == "nt", "外置卷限 macOS / Linux")
@unittest.skipUnless(shutil.which("age") and shutil.which("age-keygen"), "选配 age 未安装")
class BackupRoundTrip(unittest.TestCase):
    setUp = BackupBoundary.setUp
    save = BackupBoundary.save

    def publish(self):
        self.volume.mkdir(exist_ok=True)
        with patch.object(b, "_probe", return_value="verified"):
            outcome = self.save()
        self.assertTrue(outcome["verified"])
        self.assertEqual(outcome["pending"], 0)
        return self.volume / b.TARGET / outcome["archive"]

    def test_checkpoint_does_not_touch_queue_or_regenerate_missing_key(self):
        self.save()
        folder = self.state/"backup"
        queued = (folder/b.LATEST).read_bytes()
        self.files["rules.md"] = b"revised"
        archive = Path(b.checkpoint(self.state, self.files)["archive"])
        self.assertEqual((folder/b.LATEST).read_bytes(), queued)
        b.restore(self.state, archive, self.dest)
        self.assertEqual((self.dest/"rules.md").read_bytes(), b"revised")
        (folder/b.KEY).rename(self.root/"saved")
        with self.assertRaises((OSError, ValueError)):
            b.checkpoint(self.state, self.files)
        self.assertFalse((folder/b.KEY).exists())

    def test_latest_only_replay_readback_and_restore(self):
        first = self.save()
        self.assertEqual(first["status"], "queued")
        self.assertFalse(self.volume.exists())
        self.assertEqual(self.save(), first)
        self.files["rules.md"] += b" updated"
        newest = self.save()
        self.assertNotEqual(newest["archive"], first["archive"])
        self.assertEqual(newest["pending"], 1)
        self.assertFalse(newest["verified"])
        local = self.state / "backup"
        self.assertEqual((local / b.KEY).stat().st_mode & 0o777, 0o600)
        for path in local.iterdir():
            self.assertNotIn(b"synthetic-only-marker", path.read_bytes())
        archive = self.publish()
        self.assertEqual(archive.name, newest["archive"])
        self.assertEqual(archive.read_bytes(), (local / b.LATEST).read_bytes())
        self.assertEqual(archive, self.publish())
        self.assertEqual(list(archive.parent.iterdir()), [archive])
        offline = self.save()
        self.assertEqual(offline["status"], "offline")
        self.assertFalse(offline["verified"])
        self.assertEqual(offline["pending"], 0)
        self.assertEqual(b.restore(self.state, archive, self.dest)["files"], 4)
        for name, expected in self.files.items():
            self.assertEqual((self.dest / name).read_bytes(), expected)
            self.assertEqual((self.dest / name).stat().st_mode & 0o777, 0o600)
        with self.assertRaises(FileExistsError):
            b.restore(self.state, archive, self.dest)

    def test_invalid_state_preserves_healthy_queue_and_receipt(self):
        with core.locked(self.state, init=True):
            core.init(self.state)
            cfg = core.config(self.state)
            cfg["backup"] = {"volume": str(self.volume), "uuid": self.uid}
            core.atomic(self.state/"config.json", core.encode(cfg))
            cmd = parser().parse_args(["backup"])
            self.assertEqual(dispatch(self.state, cmd)["status"], "queued")
            queue, receipt = self.state/"backup"/b.LATEST, self.state/"last-backup.json"
            healthy = (queue.read_bytes(), receipt.read_bytes())
            core.atomic(self.state/"experience.json", b"[")
            with self.assertRaisesRegex(core.Problem, "experience.json"):
                dispatch(self.state, cmd)
            self.assertEqual((queue.read_bytes(), receipt.read_bytes()), healthy)
            self.assertFalse(self.volume.exists())

    def test_old_authenticated_but_unusable_archive_creates_no_destination(self):
        self.save()
        for files in (self.files | {"experience.json": b"["},
                      self.files | {"public.md": b"\xff"},
                      self.files | {"extra": b""}):
            with self.subTest(names=sorted(files)):
                with b._directory(self.state/"backup") as local:
                    cipher = b._crypt(local, b._pack(files), "-e")
                archive = self.root/(hashlib.sha256(cipher).hexdigest()+".age")
                archive.write_bytes(cipher)
                with self.assertRaises(core.Problem):
                    b.restore(self.state, archive, self.dest)
                self.assertFalse(self.dest.exists())

    def test_wrong_volume_and_symlink_do_not_write(self):
        self.volume.mkdir()
        with patch.object(b, "_probe", return_value="rejected"):
            self.assertEqual(self.save()["volume"], "rejected")
        self.assertEqual(list(self.volume.iterdir()), [])
        (self.volume / b.TARGET).symlink_to(self.root)
        with self.assertRaises(OSError):
            self.publish()
        self.assertEqual(list(self.root.glob("*.age")), [])
        self.assertEqual(self.save()["pending"], 1)

    def test_disconnect_after_publish_retries_without_overwrite(self):
        self.volume.mkdir()
        with patch.object(b, "_probe", side_effect=["verified", "verified", "absent"]):
            with self.assertRaises(OSError):
                self.save()
        archive, = (self.volume / b.TARGET).iterdir()
        self.assertEqual(self.save()["pending"], 1)
        self.assertEqual(self.publish(), archive)
        self.assertEqual(list(archive.parent.iterdir()), [archive])

    def test_cipher_tamper_rename_and_queue_corruption(self):
        archive = self.publish()
        damaged = archive.read_bytes()[:-1] + bytes([archive.read_bytes()[-1] ^ 1])
        archive.write_bytes(damaged)
        with self.assertRaises(ValueError):
            b.restore(self.state, archive, self.dest)
        with self.assertRaises(OSError):
            self.publish()
        self.assertEqual(archive.read_bytes(), damaged)
        renamed = archive.with_name(hashlib.sha256(damaged).hexdigest() + ".age")
        renamed.write_bytes(damaged)
        with self.assertRaises(OSError):
            b.restore(self.state, renamed, self.dest)
        self.assertFalse(self.dest.exists())
        queue = self.state / "backup" / b.LATEST
        queue.write_bytes(damaged)
        with self.assertRaises(OSError):
            self.save()
        self.assertEqual(queue.read_bytes(), damaged)

    def test_reject_authenticated_escape_before_writing(self):
        self.save()
        forged = {"v": 1, "files": {"../escaped": base64.b64encode(b"escape").decode()}}
        with b._directory(self.state / "backup") as local:
            cipher = b._crypt(local, json.dumps(forged, sort_keys=True).encode(), "-e")
        file = self.root / (hashlib.sha256(cipher).hexdigest() + ".age")
        file.write_bytes(cipher)
        with self.assertRaises(ValueError):
            b.restore(self.state, file, self.dest)
        self.assertFalse(self.dest.exists())
        self.assertFalse((self.root / "escaped").exists())

    def test_identity_permissions_and_parent_symlink(self):
        archive = self.publish()
        alias = self.root / "alias"
        alias.symlink_to(self.root)
        with self.assertRaises(OSError):
            b.restore(self.state, archive, alias / "restored")
        self.assertFalse(self.dest.exists())
        (self.state / "backup" / b.KEY).chmod(0o644)
        with self.assertRaises(PermissionError):
            self.save()
        with self.assertRaises(PermissionError):
            b.restore(self.state, archive, self.dest)
