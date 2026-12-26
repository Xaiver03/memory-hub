"""用 macOS 的 DSH 宿主执行隔离诊断。仅返回固定字段，不回传插件日志或路径。"""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time

PLUGIN = "@memtensor/memos-local-plugin"
POLICY = r"""(version 1)
(allow default)
(deny network*)
(deny file-write*)
(deny file-read-data (subpath (param "PERSONAL")) (subpath "/Users")
 (subpath "/Volumes") (subpath "/private/tmp") (subpath "/private/var/folders"))
(deny mach-lookup (global-name "com.apple.securityd"))
(allow file-write* (subpath (param "WORK")) (literal "/dev/null"))
(allow file-read-data (subpath (param "WORK")) (subpath (param "MODULES"))
 (subpath (param "HOST")))
(deny file-read-data (regex #"\.(onnx|safetensors|gguf|pt|onnx_data)$"))
"""


def package_json(package):
    path = (package/"package.json").absolute()
    if path.resolve(strict=True) != path:
        raise ValueError()
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as f:
        info = os.fstat(f.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > 128 * 1024:
            raise ValueError()
        raw = f.read(128 * 1024 + 1)
    if len(raw) != info.st_size:
        raise ValueError()
    return json.loads(raw)


def manifest(package):
    data = package_json(package)
    if data.get("name") != PLUGIN:
        raise ValueError()
    version = data["version"]
    if not re.fullmatch(r"\d+\.\d+\.\d+(?:-[a-z0-9.]+)?", version):
        raise ValueError()
    peers = {key: value for key, value in data["peerDependencies"].items()
             if key.startswith("@deepseek-ai/")}
    if "@deepseek-ai/dsh-agent" not in peers:
        raise ValueError()
    return {"version": version, "peers": peers}


def inspect(args):
    if sys.platform != "darwin":
        return {"probe": "unsupported", "live_client": "unverified"}, 2
    stage = "host"
    try:
        app = next(p for parent in (Path("/Applications"), Path.home()/"Applications")
                   if (p := parent/"DeepSeek Harness.app").is_dir()).resolve(strict=True)
        exe = app/"Contents/MacOS/DeepSeek Harness"
        stage = "plugin"
        profile = Path.home()/".dsh/profiles/desktop"
        modules = profile/"node_modules"
        if modules.resolve(strict=True) != modules:
            raise ValueError()
        installed = modules/PLUGIN
        if installed.resolve(strict=True) != installed:
            raise ValueError()
        versions = [manifest(installed)]
        bundles = package_json(profile).get("dsh", {}).get("profile", {}).get("bundles", [])
        if not isinstance(bundles, list):
            raise ValueError()
        if args.inspect:
            stage = "candidate"
            versions.append(manifest(args.inspect))
        stage = "sandbox"
        with tempfile.TemporaryDirectory(prefix="mh-memos-") as folder:
            work = Path(folder).resolve()
            home = work/"home"
            home.mkdir(mode=0o700)
            shutil.copyfile(Path(__file__).with_suffix(".mjs"), work/"probe.mjs")
            (work/"versions.json").write_text(json.dumps(versions), encoding="utf-8")
            (work/"blocked.onnx").write_bytes(b"synthetic")
            env = dict(HOME=str(home), MEMOS_HOME=str(home/"memos"), TMPDIR=str(home),
                       PATH="/usr/bin:/bin", ELECTRON_RUN_AS_NODE="1",
                       HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1")
            cmd = ["/usr/bin/sandbox-exec", "-D", f"WORK={work}", "-D", f"MODULES={modules}",
                   "-D", f"HOST={app}", "-D", f"PERSONAL={Path.home().resolve()}",
                   "-p", POLICY, exe, work/"probe.mjs", modules, app]
            child = subprocess.run(cmd, cwd=work, env=env, capture_output=True, timeout=40)
            if child.returncode != 0:
                raise ValueError()
            stage = "probe"
            summary = json.loads(child.stdout.splitlines()[-1])
            if summary["stage"] != "done":
                raise ValueError()
            checks = ("sandbox", "same_space", "cross_space", "unrelated", "tool",
                      "plugin_message", "rejected", "aborted", "disabled", "deduplicated",
                      "rewritten", "bridge_ownership", "control_registered", "control_isolation")
            log_checks = ("log_events", "log_ownership", "control_log_events", "control_log_ownership")
            result = {k: summary[k] is True for k in checks + log_checks}
            for k in ("calls", "log_rows", "misattributed", "owner_missing", "owner_mismatch",
                      "owner_defaults", "owner_unmatched", "control_rows", "control_owner_missing",
                      "control_owner_mismatch"):
                if type(summary[k]) is not int or not 0 <= summary[k] <= 100:
                    raise ValueError()
                result[k] = summary[k]
            host = summary["agent_version"]
            if not re.fullmatch(r"\d+\.\d+\.\d+(?:-[a-z0-9.]+)?", host):
                raise ValueError()
            result["agent_version"] = host
            result["plugin_version"] = versions[0]["version"]
            result["peers_match"] = summary["peer_checks"][0] is True
            if args.inspect:
                result["candidate_version"] = versions[1]["version"]
                result["candidate_peers_match"] = summary["peer_checks"][1] is True
            result["bundle_listed"] = PLUGIN in bundles
            result["live_client"] = "unverified"
            if not all(result[k] for k in checks):
                return dict(result, probe="failed"), 1
            clean = (all(result[k] for k in log_checks + ("peers_match", "bundle_listed"))
                     and result.get("candidate_peers_match", True))
            return dict(result, probe="ok" if clean else "warning"), int(args.strict and not clean)
    except (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError,
            StopIteration, RecursionError, subprocess.SubprocessError):
        return dict(probe="unavailable", stage=stage, live_client="unverified"), 2


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--strict", action="store_true", help="日志或宿主接线异常也返回失败")
    parser.add_argument("--inspect", type=Path, help="只检查额外插件目录的版本及宿主依赖声明")
    report, status = inspect(parser.parse_args())
    report["observed_at"] = int(time.time())
    print(json.dumps(report, sort_keys=True))
    sys.exit(status)
