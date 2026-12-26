"""从明确的源码清单重建，在空白目录执行完整验收并绑定程序与证据。"""
import argparse
import io
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import sys
import tempfile
import zipfile

import build
from memoryhub import VERSION

SUITES = ("adapters", "automatic", "backup", "clients", "desktop", "management", "ranking", "vault", "workbench", "product", "recall", "winbackup", "winhost", "worker", "takeover")
FILES = (".gitignore", "LICENSE", "README.md", "GUIDE.md", "SECURITY.md", "build.py", "verify.py",
         "demo.py", "start.py", "docs/icon.svg", "docs/workbench.png", "docs/start.svg", "docs/figures.py", "docs/flow.svg", "docs/modules.svg", "docs/access.svg",
         "probes/memos.py", "probes/memos.mjs", "probes/README.md", "tests/smoke.py",
         *("memoryhub/" + s + ".py" for s in build.MODULES),
         *("tests/test_" + s + ".py" for s in SUITES))
PRIVATE = re.compile(rb"(?i)(?:[A-Z]:[\\/]+Users[\\/]+[^\\/\s]+[\\/]|/[h]ome/[^/\s]+/|"
                     rb"sqlite format 3\x00|ghp_[a-z0-9]{24,}|AKIA[A-Z0-9]{16})")
REQUIRED = {"test_repeated_lines_keep_first_evidence", "test_conflict_requires_explicit_replacement",
            "test_forget_removes_history_and_blocks_reimport", "test_atomic_batch_and_stale_revision",
            "test_bilingual_retrieval_benchmark", "test_review_before_recall_and_legacy_mcp_scope",
            "test_live_http_review_export_forget", "test_origin_token_expiry_and_no_private_html",
            "test_dynamic_hook_revokes_stale_and_replaced_memory", "test_vault_checkpoint_and_legacy_roundtrip",
            "test_registered_control_and_missing_log_owners",
            "test_invalid_snapshot_rejected_before_creating_checkpoint",
            "test_ledger_includes_failed_attempts_and_same_session_continuations",
            "test_preview_rejects_stale_rules_and_target",
            "test_scoped_hook_only_returns_one_pinned_rule",
            "test_hook_fails_closed_on_replacement_and_invalid_input",
            "test_clean_home_upgrade_rollback_uninstall", "test_retry_interrupted_uninstall",
            "test_experience_cannot_change_after_acceptance", "test_cloud_protocol_bad_responses_do_not_reveal_inputs",
            "test_mcp_overview_and_foreign_input", "test_comparison_includes_retries_and_negative_result",
            "test_probe_stale_or_untrusted_cannot_assert_live_recall"}


def check(condition, reason):
    if not condition:
        raise ValueError(reason)


def sources():
    expected = {Path("tests")/("test_"+k+".py") for k in SUITES}
    found = {p.relative_to(build.ROOT) for p in (build.ROOT/"tests").glob("test*.py")}
    check(found == expected, "测试清单有变更")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as out:
        for name in sorted(FILES):
            src = build.ROOT/name
            check(src.resolve() == src and src.is_file() and src.stat().st_nlink == 1, name)
            data = src.read_bytes()
            if name == "docs/workbench.png":
                check(build.sha(data) == "4ccee8f4683e68ce892c4968001d5ea624250d787c4986b6a7aab6347a39bebb",
                      "仅允许已核对的合成工作台截图")
                out.writestr(build.member("memory-hub/"+name), data)
                continue
            check(len(data) < 512*1024 and b"\0" not in data and not PRIVATE.search(data), name)
            check(not build.DENY.search(data), name)
            if name.endswith(".py"):
                compile(data, name, "exec")
            if name.endswith(".md"):
                for link in re.findall(r"\]\(([^)]+)\)", data.decode()):
                    path, _, anchor = link.partition("#")
                    dst = (src.parent/path).resolve() if path else src
                    check(dst.relative_to(build.ROOT).as_posix() in FILES, "文档链接未入包")
                    if anchor:
                        check("## "+anchor+"\n" in dst.read_text(encoding="utf8"), "文档锚点不存在")
            out.writestr(build.member("memory-hub/"+name), data)
    return buf.getvalue()


def verify(archive):
    with tempfile.TemporaryDirectory() as temp:
        base = Path(temp).resolve()
        root = base/"memory-hub"
        with zipfile.ZipFile(io.BytesIO(archive)) as src:
            check(len(src.namelist()) == len(FILES) and src.testzip() is None, "源码包异常")
            src.extractall(base)
        env = {k:v for k,v in os.environ.items() if k.upper() in {
            "PATH", "SYSTEMROOT", "WINDIR", "PATHEXT", "COMSPEC", "LANG", "LC_ALL"}}
        for key in ("HOME","USERPROFILE","LOCALAPPDATA","APPDATA","TEMP","TMP","TMPDIR"):
            env[key] = str(base)
        env.update(PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1")

        def command(*args, code=0):
            p = subprocess.run([sys.executable, "-B", "-X", "utf8", *args],
                               cwd=root, env=env, capture_output=True, timeout=240)
            output = (p.stdout + p.stderr).decode("utf8")
            check(p.returncode == code and not any(t in output for t in (
                "Traceback (most recent call last)", "Exception in thread", "ResourceWarning:",
                "FAILED (", "ERROR: ")), "验证未通过，请单独复跑 "+str(args[0]))
            return output

        app = root/"dist"/build.APP
        command("-I", "build.py", "build")
        digest = build.sha(app.read_bytes())
        check(digest == build.sha(build.bundle()), "当前程序与干净重建结果不一致")
        test = command("-m","unittest","discover","-s","tests","-v")
        cases = re.findall(r"^(test_\w+) \(([^)]+)\) \.\.\. (ok|skipped)\b", test, re.M)
        total = re.search(r"Ran (\d+) tests?", test)
        check(total and int(total[1]) == len(cases) and len(cases) == len(set(cases)), "测试收集数量不符")
        check(re.search(r"^OK(?: \(skipped=\d+\))?\s*$", test, re.M), "测试未正常结束")
        passed = {name for name, _, status in cases if status == "ok"}
        check(REQUIRED <= passed, "关键用例缺失")
        check(all(any(case.startswith(f"test_{s}.") for _, case, _ in cases)
                  for s in SUITES), "有测试模块未运行")
        for name, case, status in cases:
            supported = True
            if case.startswith(("test_winhost.", "test_winbackup.WindowsCheckpoints.")):
                supported = os.name == "nt"
            if case.startswith("test_backup."):
                supported = os.name != "nt"
            if name == "test_refuse_losing_access_control_or_metadata":
                supported = sys.platform == "darwin"
            check(supported == (status == "ok"), "跳过范围异常或缺少验收依赖 "+name)
        smoke = json.loads(command("-I","tests/smoke.py",app))
        check(smoke["smoke"] == "passed" and smoke["cleaned"] and smoke["sha256"] == digest
              and smoke["version"] == VERSION, "安装包冒烟测试与版本不匹配")
    return dict(platform=platform.system(), arch=platform.machine(), python=platform.python_version(),
                version=VERSION, program_sha256=digest, source_sha256=build.sha(archive),
                files=len(FILES), collected=len(cases), passed=sum(k=="ok" for _,_,k in cases),
                skipped=[case for _,case,status in cases if status=="skipped"], smoke=smoke,
                native_recall="unverified", released=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, help="只在通过检查后创建新的本地源码包")
    args = parser.parse_args()
    archive = sources()
    report = verify(archive)
    if args.source:
        with args.source.open("xb") as f:
            f.write(archive)
    print(json.dumps(report, ensure_ascii=True, sort_keys=True))


if __name__ == "__main__":
    main()
