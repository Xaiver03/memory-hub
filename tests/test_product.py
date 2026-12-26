"""只用合成数据进行安装、权限、检索和错误路径验收。"""
from contextlib import redirect_stderr
import io
import json
import os
from pathlib import Path
import plistlib
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import uuid
import zipfile

import build
from memoryhub import VERSION, core, semantic, service
from memoryhub.__main__ import dispatch, parser


class Product(unittest.TestCase):
    def setUp(self):
        box = tempfile.TemporaryDirectory()
        self.addCleanup(box.cleanup)
        self.root = Path(box.name).resolve()
        self.home = self.root / "测试 空间"
        with core.locked(self.home, init=True):
            core.init(self.home)
        self.doc = self.root / "source.md"
        self.doc.write_text("evidence-v1")
        self.cfg = core.config(self.home)
        self.cfg["sources"] = {"fixture": str(self.doc)}
        self.save()
        (self.home / "rules.md").write_text("canary-private\n允许离线重试")

    def save(self):
        core.atomic(self.home/"config.json", core.encode(self.cfg))

    def cli(self, *args):
        return dispatch(self.home, parser().parse_args(args))

    def test_source_bound_lesson(self):
        def propose():
            return self.cli("propose", "fixture", "独立检验", "--check", "重复读取")
        row = propose()
        self.assertEqual(row, propose())
        key = row["id"]
        def find():
            return self.cli("search", "独立检验")["hits"]
        def move(state):
            return self.cli("review", key, state, "--reason", "双样本回归")
        self.assertFalse(find())
        move("accepted")
        self.assertIn(key, find()[0]["source"])
        move("archived")
        self.assertFalse(find())
        move("pending")
        move("accepted")
        self.doc.write_text("evidence-v2")
        self.assertEqual(self.cli("doctor")["stale"], 1)
        self.assertFalse(find())
        move("archived")
        move("pending")
        with self.assertRaises(core.Problem):
            move("accepted")
        self.assertNotEqual(propose()["id"], key)

    def test_lost_evidence_and_activity(self):
        self.doc.unlink()
        self.assertIn("sources", self.cli("doctor")["attention"])
        self.assertEqual(self.cli("search", "重试")["hits"][0]["line"], 2)
        self.assertFalse(self.cli("search", "evidence")["hits"])
        self.assertEqual(self.cli("compare", "100", "80", "43")["net_savings"], -23)

    def test_no_implicit_external(self):
        self.cfg["semantic"] = "siliconflow-public"
        self.save()
        (self.home/"public.md").write_text("rain")
        with patch.object(semantic, "embeddings", return_value=[[1.], [1.]]) as send:
            self.cli("search", "no-hit")
            service.call(self.home, True, dict(name="search_memory", arguments={"query":"no-hit"}))
            send.assert_not_called()
            self.assertTrue(self.cli("search", "weather", "--cloud")["semantic"])
            send.assert_called_once_with(["weather", "rain"])
        with patch.object(semantic, "embeddings", side_effect=OSError("do-not-show")):
            out = self.cli("search", "重试", "--cloud")
            self.assertTrue(out["hits"])
            self.assertEqual(out["mode"], "local-fallback")
            self.assertNotIn("do-not-show", str(out))

    def test_reject_unknown_keys_secrets_and_abbreviations(self):
        with patch.object(semantic, "embeddings") as send:
            for text in ('{"api_key":"EXAMPLE_CREDENTIAL_123456"}', "Authorization: test", "token='synthetic'"):
                with self.assertRaises(core.Problem):
                    semantic.related("fine", text)
            send.assert_not_called()
        for args in (["mcp", "--f"], ["search", "find", "--c"]):
            with self.assertRaises(SystemExit), redirect_stderr(io.StringIO()):
                parser().parse_args(args)
        with self.assertRaises(core.Problem):
            self.cli("search", "x", "--cloud")
        self.cfg["send_all"] = True
        self.save()
        with self.assertRaises(core.Problem):
            self.cli("doctor")

    def test_mcp_overview_and_foreign_input(self):
        for args in ({"query": "canary-private"}, {"query": "x", "cloud": True}):
            self.assertTrue(service.call(self.home, False,
                                        dict(name="search_memory", arguments=args))["isError"])
        out = service.call(self.home, False, dict(name="memory_stats"))
        self.assertFalse(out["isError"])
        for value in (str(self.root), "canary-private", "evidence-v1", "fixture"):
            self.assertNotIn(value, str(out))
        self.assertNotIn("canary-private", Path(self.cli("dashboard")["snapshot"]).read_text())

    def test_files_and_lock(self):
        with core.locked(self.home), self.assertRaises(BlockingIOError), core.locked(self.home):
            pass
        (self.home/"rules.md").unlink()
        (self.home/"rules.md").symlink_to(self.doc)
        with self.assertRaises((ValueError, OSError)):
            self.cli("search", "evidence")
        if os.name == "nt":
            return  # DACL 另测
        (self.home/"config.json").chmod(0o644)
        with self.assertRaises(core.Problem):
            core.config(self.home)

    def test_receipt_is_bound_to_current_bytes(self):
        self.cfg["backup"] = {"volume": str(self.root/"absent"), "uuid": str(uuid.uuid4())}
        self.save()
        if os.name == "nt":
            with self.assertRaises(core.Problem):
                self.cli("backup")
            self.assertFalse((self.home/"last-backup.json").exists())
            return
        with patch("memoryhub.backup.backup", return_value=dict(verified=True, pending=0)):
            self.cli("backup")
        self.assertTrue(self.cli("doctor")["backup"]["verified"])
        (self.home/"rules.md").write_text("new version")
        self.assertFalse(self.cli("doctor")["backup"]["verified"])
        with patch("memoryhub.backup.backup", side_effect=OSError()), self.assertRaises(OSError):
            self.cli("backup")
        self.assertIn("backup", self.cli("doctor")["attention"])

    def test_scanner_and_bundle(self):
        self.assertEqual(build.bundle(), build.bundle())
        with zipfile.ZipFile(io.BytesIO(build.bundle())) as z:
            self.assertEqual(set(z.namelist()), {"__main__.py", "LICENSE"} |
                             {"memoryhub/" + name + ".py" for name in build.MODULES})
            self.assertEqual(z.read("LICENSE"), (build.ROOT/"LICENSE").read_bytes())
            self.assertTrue(all(build.DENY.search(z.read(k)) is None for k in z.namelist()))
        for example in ["/Use"+"rs/someone/private", "sk-"+"a"*28, str(uuid.uuid4())]:
            self.assertTrue(build.DENY.search(example.encode()))

    def test_clean_home_upgrade_rollback_uninstall(self):
        src = self.root / "package"
        src.mkdir()
        (src / "memoryhub").mkdir()
        for name in build.MODULES:
            shutil.copy(build.ROOT/"memoryhub"/(name+".py"), src/"memoryhub")
        shutil.copy(build.ROOT/"build.py", src)
        shutil.copy(build.ROOT/"LICENSE", src)
        prefix = self.root / "bin"
        env = {k:v for k,v in os.environ.items() if k.upper() in {"SYSTEMROOT","WINDIR","PATH","PATHEXT","TEMP","TMP"}}
        env.update(HOME=str(self.root), USERPROFILE=str(self.root))
        def run(*cmd, data="", ok=True):
            r = subprocess.run([sys.executable, "-I", *cmd], input=data.encode(), env=env,
                               cwd=self.root, capture_output=True, timeout=12)
            self.assertEqual(r.returncode == 0, ok, r.stderr)
            error = r.stderr.decode("utf-8")
            self.assertNotIn("Traceback", error)
            if not ok:
                self.assertTrue(error)
            return r.stdout.decode("utf-8").strip()
        def package(action, **kw):
            return run(src/"build.py", action, "--prefix", prefix, **kw)
        def hub(*cmd, **kw):
            return run(prefix/build.APP, "--home", self.home, *cmd, **kw)
        package("install")
        self.assertEqual(hub("--version"), VERSION)
        self.assertEqual(json.loads(hub("init"))["status"], "existing")
        agent = self.root / "demo"
        agent.mkdir()
        self.assertEqual(len(json.loads(hub("plan", agent))["changed"]), 2)
        hub("sync", agent)
        self.assertEqual((agent/"AGENTS.md").read_bytes(), (agent/"CLAUDE.md").read_bytes())
        hub("undo", agent)
        self.assertFalse(list(agent.iterdir()))
        hub("propose", "fixture", "sample", "--check", "test")
        lines = [dict(jsonrpc="2.0", id=n, **m) for n, m in enumerate([
            {}, dict(method="ping"), dict(method="initialize"), dict(method="tools/list"),
            dict(method="tools/call", params=dict(name="search_memory", arguments={"query":"重试"}))])]
        request = "\n".join(map(json.dumps, lines)) + "\n"
        for flags, count in [((), 1), (("--full",), 5)]:
            r = list(map(json.loads, hub("mcp", *flags, data=request).splitlines()))
            self.assertIn("error", r[0])
            self.assertEqual(r[1]["result"], {})
            self.assertEqual(len(r[3]["result"]["tools"]), count)
            self.assertEqual(r[4]["result"]["isError"], count == 1)
            self.assertEqual("rules.md" in str(r[4]), count == 5)
        self.cfg["backup"] = dict(volume=str(self.root/"unmounted"), uuid=str(uuid.uuid4()))
        self.save()
        if sys.platform == "darwin" and shutil.which("age") and shutil.which("age-keygen"):
            job = plistlib.loads(Path(json.loads(hub("backup-agent"))["file"]).read_bytes())
            self.assertTrue(job["StartOnMount"])
            self.assertEqual(job["ProgramArguments"][-1], "backup")
        before = {p.name: p.read_bytes() for p in self.home.iterdir() if p.is_file()}
        init = src/"memoryhub/__init__.py"
        init.write_text(init.read_text().replace(VERSION, "1.0.999"))
        package("install")
        self.assertEqual(hub("--version"), "1.0.999")
        self.assertEqual(json.loads(hub("lessons"))[0]["status"], "pending")
        package("rollback")
        self.assertEqual(hub("--version"), VERSION)
        package("uninstall")
        self.assertFalse(list(prefix.iterdir()))
        self.assertEqual(before, {p.name:p.read_bytes() for p in self.home.iterdir() if p.is_file()})
        (prefix/build.APP).write_text("other")
        package("install", ok=False)
        self.assertEqual((prefix/build.APP).read_text(), "other")

    def test_disk_full_during_install_and_update(self):
        dest = self.root / "prefix"
        if os.name == "nt":
            build.winhost.ensure_private(dest, True)
        else:
            dest.mkdir(mode=0o700)
        saved = build.save

        def full(file, *args):
            if file.name == "install.json":
                raise OSError("simulated disk full")
            saved(file, *args)

        with patch.object(build, "save", full), self.assertRaises(OSError):
            build.deploy(dest, "install")
        self.assertTrue((dest/".installing").exists())
        build.deploy(dest, "install")
        original = (dest/build.APP).read_bytes()
        with patch.object(build, "bundle", return_value=b"upgrade"), \
                patch.object(build, "save", full), self.assertRaises(OSError):
            build.deploy(dest, "install")
        build.recover(dest)
        self.assertEqual((dest/build.APP).read_bytes(), original)
        build.deploy(dest, "uninstall")
        self.assertFalse(list(dest.iterdir()))

    def test_install_recovery_respects_foreign_file(self):
        dest = self.root / "folder"
        if os.name == "nt":
            build.winhost.ensure_private(dest, True)
        else:
            dest.mkdir(mode=0o700)
        with patch.object(build, "write_change", side_effect=OSError()), self.assertRaises(OSError):
            build.deploy(dest, "install")
        (dest/build.APP).write_text("foreign")
        with self.assertRaises(ValueError):
            build.recover(dest)
        self.assertEqual((dest/build.APP).read_text(), "foreign")

    def test_experience_cannot_change_after_acceptance(self):
        row = self.cli("propose", "fixture", "已核对的结论", "--check", "回归")
        self.cli("review", row["id"], "accepted", "--reason", "通过")
        rows = core.experiences(self.home)
        rows[0]["lesson"] = "其他内容"
        core.atomic(self.home/"experience.json", core.encode(rows))
        with self.assertRaises(core.Problem):
            self.cli("search", "其他内容")
        self.assertTrue(service.call(self.home, True, dict(
            name="search_memory", arguments={"query":"其他内容"}))["isError"])

    def test_retry_interrupted_uninstall(self):
        dest = self.root / "program"
        if os.name == "nt":
            build.winhost.ensure_private(dest, True)
        else:
            dest.mkdir(mode=0o700)
        build.deploy(dest, "install")
        original = build.write_change

        def interrupt(file, before, after):
            if file.name == "install.json":
                raise OSError("interrupted")
            return original(file, before, after)

        with patch.object(build, "write_change", interrupt), self.assertRaises(OSError):
            build.deploy(dest, "uninstall")
        self.assertTrue((dest/".installing").exists())
        self.assertEqual(build.deploy(dest, "uninstall")["status"], "uninstalled")
        self.assertFalse(list(dest.iterdir()))
        self.assertTrue((self.home/"config.json").exists())

    def test_cloud_protocol_bad_responses_do_not_reveal_inputs(self):
        self.cfg["semantic"] = "siliconflow-public"
        self.save()
        (self.home/"public.md").write_bytes(b"synthetic public")
        rows = [{"index":i, "embedding":[1]*1024} for i in range(2)]
        with patch.dict(os.environ, {"SILICONFLOW_EMBEDDING_API_KEY":"sf-"+"z"*24}), \
                patch("http.client.HTTPSConnection") as connection:
            stub = connection.return_value
            reply = stub.getresponse.return_value
            reply.status = 200
            reply.read.return_value = json.dumps({"data": rows[::-1]}).encode()
            result = self.cli("search", "public", "--cloud")
            self.assertEqual(result["semantic"][0]["source"], "public.md")
            args = stub.request.call_args.args
            self.assertEqual(json.loads(args[2])["input"], ["public", "synthetic public"])
            for code, response in [(301, rows), (401, rows), (429, rows), (200, []),
                                   (200, [rows[0], rows[0]]), (200, rows[:1]),
                                   (200, [rows[0], dict(index=1, embedding=[0]*1024)]),
                                   (200, [rows[0], dict(index=1, embedding=[float("nan")]*1024)])]:
                reply.status = code
                reply.read.return_value = json.dumps(dict(data=response, message="private-error")).encode()
                out = self.cli("search", "public", "--cloud")
                self.assertEqual(out["mode"], "local-fallback")
                self.assertTrue(out["hits"])
                self.assertNotIn("private-error", str(out))

    def test_registered_control_and_missing_log_owners(self):
        fields = ("peers_match", "bundle_listed", "sandbox", "same_space", "cross_space",
                  "unrelated", "tool", "plugin_message", "rejected", "aborted", "disabled",
                  "deduplicated", "rewritten", "log_events", "log_ownership", "bridge_ownership",
                  "control_registered", "control_isolation", "control_log_events", "control_log_ownership")
        row = dict.fromkeys(fields, True)
        row.update(probe="ok", live_client="unverified", agent_version="1.0.0",
                   plugin_version="1.0.0", log_rows=4, calls=4, misattributed=0, owner_missing=0,
                   owner_mismatch=0, owner_defaults=0, owner_unmatched=0, control_rows=2,
                   control_owner_missing=0, control_owner_mismatch=0, observed_at=int(service.time.time()))
        def summary(**kw):
            core.atomic(self.home/"memos-probe.json", core.encode({**row, **kw}))
            details = {}
            return service.isolation_check(self.home, details), details.get("probe_logs")
        self.assertEqual(summary()[0], "isolated_only")
        for bad in (dict(agent_version=""), dict(plugin_version=None), dict(control_rows=True),
                    dict(control_isolation=False), dict(control_owner_missing=1), dict(owner_missing=False),
                    dict(live_client="verified"), dict(candidate_version="1.0.1")):
            self.assertEqual(summary(**bad)[0], "warning")
        status, info = summary(owner_missing=4, owner_defaults=4, misattributed=4, peers_match=False)
        self.assertEqual(status, "incompatible")
        self.assertEqual(info, dict(owner_missing=4, owner_mismatch=0, log_rows=4, owner_unmatched=0))
        self.assertIsNone(summary(owner_missing=4, owner_mismatch=2, misattributed=6)[1])

    def test_probe_stale_or_untrusted_cannot_assert_live_recall(self):
        evidence = self.home/"memos-probe.json"
        def check(expected, **kwargs):
            row = dict(live_client="verified", probe="ok", secret="never-reflect")
            core.atomic(evidence, core.encode({**row, **kwargs}))
            self.assertEqual(service.isolation_check(self.home), expected)
            with patch.object(service.adapters, "memos", return_value={"status":"ok"}):
                out = service.status(self.home, dict(self.cfg, memos=str(self.root)), overview=True)
            self.assertEqual(out["automatic_recall"], "unverified")
            self.assertNotIn("never-reflect", str(out))
            self.assertIn("memos_probe", out["attention"])
        with patch.object(service.time, "time", return_value=100000):
            check("stale", observed_at=0)
            check("stale", observed_at=100001)
            check("incompatible", observed_at=99990, peers_match=False)
            check("warning", observed_at=99990)
            check("disconnected", observed_at=99990, bundle_listed=False)
