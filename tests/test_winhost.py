"""Windows 原生验证只在本地临时目录操作。"""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from memoryhub import winhost as w


@unittest.skipUnless(os.name == "nt", "需在 Windows 验证本机访问控制")
class WindowsHost(unittest.TestCase):
    def setUp(self):
        context = tempfile.TemporaryDirectory()
        self.addCleanup(context.cleanup)
        self.root = Path(context.name).resolve()
        self.state = self.root / "测试 空间" / "私有目录"

    def test_new_directory_child_acl_and_reopen(self):
        with self.assertRaises(FileNotFoundError):
            w.ensure_private(self.state, False)
        w.ensure_private(self.state, True)
        w.ensure_private(self.state, False)
        found = self.state / "test.txt"
        found.write_bytes(b"fixture")
        w.check_private_file(found)
        w.ensure_private(self.state.parent, False)
        with self.assertRaises(FileNotFoundError):
            w.check_private_file(self.state/"missing")

    def test_noncanonical_path_and_device(self):
        for value in (r"\\server\share\test", r"\\?\C:\test", "relative",
                      r"\local", "A:relative", self.root / "a" / ".." / "b",
                      self.root / "file:stream", self.root / "folder." / "x",
                      self.root / "NUL.log", self.root / "LPT2"):
            with self.subTest(path=str(value)), self.assertRaises(ValueError):
                w.check_path(Path(value))

    def test_mutex_nested_subprocess_and_release(self):
        w.ensure_private(self.state, True)
        with w.locked(self.state):
            with self.assertRaises(BlockingIOError), w.locked(self.state):
                pass
            program = """
from memoryhub import winhost
from pathlib import Path
import sys
try:
    with winhost.locked(Path(sys.argv[1])):
        raise AssertionError("unexpected shared access")
except BlockingIOError:
    pass
"""
            subprocess.run([sys.executable, "-B", "-c", program, str(self.state)],
                           cwd=Path(__file__).resolve().parents[1], timeout=30, check=True)
        with w.locked(self.state):
            self.assertEqual(list(self.state.iterdir()), [])

    def test_does_not_repair_loose_acl(self):
        w.ensure_private(self.state, True)
        icacls = Path(os.environ["SystemRoot"]) / "System32" / "icacls.exe"
        subprocess.run([icacls, self.state, "/grant", "*S-1-1-0:(OI)(CI)R"],
                       check=True, capture_output=True, timeout=15)
        with self.assertRaises(PermissionError):
            w.ensure_private(self.state, True)
        with self.assertRaises(PermissionError):
            w.ensure_private(self.state, False)

    def test_junction_and_hardlink(self):
        w.ensure_private(self.state, True)
        target = self.state / "fixture"
        target.write_bytes(b"sample")
        os.link(target, self.state / "alias")
        with self.assertRaises(PermissionError):
            w.check_private_file(target)
        link = self.root / "junction"
        cmd = Path(os.environ["SystemRoot"]) / "System32" / "cmd.exe"
        subprocess.run([cmd, "/d", "/c", "mklink", "/J", "junction", "测试 空间"],
                       cwd=self.root, timeout=15, capture_output=True, check=True)
        for path in (link, link / self.state.name, link / "new"):
            with self.subTest(path=str(path)), self.assertRaises(ValueError):
                w.check_path(path)
        with self.assertRaises(ValueError):
            w.ensure_private(link / "new", True)
        self.assertFalse((self.state.parent / "new").exists())
