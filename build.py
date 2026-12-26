"""离线构建与本地安装。只操作专用目录内可验证的程序，不接触用户数据。"""
import argparse
import base64
import hashlib
import io
import json
import os
from pathlib import Path
import re
import stat
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parent
WINDOWS = os.name == "nt"
if WINDOWS:
    import importlib.util
    spec = importlib.util.spec_from_file_location("winhost", ROOT/"memoryhub"/"winhost.py")
    winhost = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(winhost)
else:
    import fcntl
MODULES = ("__init__", "__main__", "adapters", "automatic", "backup", "clients", "connect", "core",
           "dashboard", "desktop", "management", "console", "workbench", "ranking", "vault",
           "recall", "semantic", "service", "worker", "winhost", "winbackup")
APP = "memory-hub.pyz"
ENTRY = b"from memoryhub.__main__ import main\nraise SystemExit(main())\n"
DESKTOP = b'''#!/bin/sh
set -eu
cd "$(dirname "$0")"
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
python3 -I ./memory-hub.pyz dashboard
/usr/bin/open "${MEMORY_HUB_HOME:-$HOME/.memory-hub}/status.html"
'''
DENY = re.compile(rb"(?i)(?:/[U]sers/[^/\s]+/|/[V]olumes/[^/\s]+/|\bsk-[a-z0-9_-]{18,}|"
                  rb"AGE-SECRET-KEY-1[A-Z0-9]{20,}|BEGIN [ A-Z]*PRIVATE KEY-----|"
                  rb"\b[\da-f]{8}-(?:[\da-f]{4}-){3}[\da-f]{12}\b|"
                  rb"(?<!\w)[\w.+-]+@[\w.-]+\.[a-z]{2,}\b)")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def checked(name):
    src = ROOT / name
    if src.resolve() != src or not src.is_file() or src.stat().st_nlink != 1:
        raise ValueError("非法构建来源")
    data = src.read_bytes()
    if DENY.search(data) or b"\0" in data:
        raise ValueError("需审核构建来源 " + name)
    if name.endswith(".py"):
        compile(data, name, "exec")
    return data


def member(name):
    item = zipfile.ZipInfo(name)
    item.create_system = 3
    item.external_attr = 0o100644 << 16
    return item


def bundle():
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as out:
        for name in MODULES:
            fn = "memoryhub/" + name + ".py"
            out.writestr(member(fn), checked(fn))
        out.writestr(member("LICENSE"), checked("LICENSE"))
        out.writestr(member("__main__.py"), ENTRY)
    return stream.getvalue()


def load(file):
    if not file.exists() and not file.is_symlink():
        return None
    if WINDOWS:
        winhost.check_private_file(file)
    info = file.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or
            (not WINDOWS and info.st_uid != os.getuid()) or info.st_size > 2_000_000):
        raise ValueError("文件类型、大小或所有者不符")
    return file.read_bytes()


def save(target, data, mode=0o600):
    fd, name = tempfile.mkstemp(dir=target.parent)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            if not WINDOWS:
                os.fchmod(fd, mode)
            f.flush()
            os.fsync(fd)
        os.replace(name, target)
    finally:
        Path(name).unlink(missing_ok=True)


NAMES = ("previous.pyz", "Memory Hub.command", APP, "install.json")


def sync_directory(dest):
    if WINDOWS:
        return
    fd = os.open(dest, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def recover(dest):
    pending = dest/".installing"
    raw = load(pending)
    if raw is None:
        return
    checksum, _, payload = raw.partition(b"\n")
    if sha(payload).encode() != checksum:
        raise ValueError("安装恢复记录损坏")
    plan = json.loads(payload)
    if set(plan) != set(NAMES):
        raise ValueError("安装恢复记录范围无效")
    changes = {}
    for name in NAMES:
        before, after = plan[name]
        before = base64.b64decode(before, validate=True) if before is not None else None
        current = load(dest/name)
        if current != before:
            if (sha(current) if current is not None else None) != after:
                raise ValueError("安装期间文件被其他程序修改")
            changes[name] = (current, before)
    for name, (current, before) in changes.items():
        write_change(dest/name, current, before)
    sync_directory(dest)
    pending.unlink()
    sync_directory(dest)


def write_change(file, before, after):
    if load(file) != before:
        raise ValueError("检测到并发变更")
    if after is None:
        file.unlink(missing_ok=True)
    else:
        save(file, after, 0o700 if file.name.endswith(".command") else 0o600)


def publish(dest, before, after):
    journal = {}
    for name, old, new in zip(NAMES, before, after, strict=True):
        journal[name] = [base64.b64encode(old).decode() if old is not None else None,
                         sha(new) if new is not None else None]
    payload = json.dumps(journal).encode()
    if len(payload) > 1_900_000:
        raise ValueError("安装恢复记录过大")
    pending = dest/".installing"
    save(pending, sha(payload).encode() + b"\n" + payload)
    sync_directory(dest)
    for name, old, new in zip(NAMES, before, after, strict=True):
        if old != new:
            write_change(dest/name, old, new)
    sync_directory(dest)
    pending.unlink()
    sync_directory(dest)


def deploy(dest, action):
    recover(dest)
    app, old = dest/APP, dest/"previous.pyz"
    mark, launcher = dest/"install.json", dest/"Memory Hub.command"
    receipt = load(mark)
    cur, prev, shortcut = load(app), load(old), load(launcher)
    before = (prev, shortcut, cur, receipt)
    if receipt is None:
        if any(v is not None for v in (cur, prev, shortcut)) or action not in ("install", "build"):
            raise ValueError("无本工具的安装记录，停止覆盖")
    else:
        expected = dict(app=sha(cur) if cur else None, previous=sha(prev) if prev is not None else None,
                        desktop=sha(shortcut) if shortcut is not None else None)
        if not cur or json.loads(receipt) != expected or shortcut not in (None, DESKTOP):
            raise ValueError("文件与安装记录不符，停止覆盖")
    if action == "uninstall":
        publish(dest, before, (None,) * 4)
        return {"status": "uninstalled"}
    if action == "rollback" and not prev:
        raise ValueError("当前没有可回退版本")
    new = prev if action == "rollback" else bundle()
    if cur and new != cur:
        prev = cur
    if action == "install" and shortcut is None and sys.platform == "darwin":
        shortcut = DESKTOP
    info = dict(app=sha(new), previous=sha(prev) if prev is not None else None,
                desktop=sha(shortcut) if shortcut is not None else None)
    publish(dest, before, (prev, shortcut, new, json.dumps(info, sort_keys=True).encode()))
    return dict(status=action, program=str(app), sha256=info["app"])


def main():
    if WINDOWS:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description="构建、安装或更新、回退、卸载")
    p.add_argument("action", choices=["build", "install", "rollback", "uninstall"])
    p.add_argument("--prefix", type=Path)
    args = p.parse_args()
    dest = (args.prefix or (ROOT/"dist" if args.action == "build"
                           else Path.home()/".local/opt/memory-hub")).expanduser().absolute()
    if WINDOWS:
        try:
            winhost.ensure_private(dest, create=args.action in ("install", "build"))
            with winhost.locked(dest):
                print(json.dumps(deploy(dest, args.action)))
        except (ValueError, OSError, TypeError, RuntimeError, KeyError):
            raise SystemExit("安装未完成，请核对 NTFS 私有目录、安装记录及并发占用") from None
        return
    if dest.resolve() != dest:
        raise SystemExit("请使用无软链接的专用目录")
    dest.mkdir(mode=0o700, parents=True, exist_ok=True)
    if dest.stat().st_uid != os.getuid() or dest.stat().st_mode & 0o077:
        raise SystemExit("请使用本人专属的 0700 目录")
    fd = os.open(dest, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        print(json.dumps(deploy(dest, args.action), ensure_ascii=False))
    except (ValueError, OSError, TypeError):
        raise SystemExit("操作已停止，请核对构建来源、安装记录、文件和并发占用") from None
    finally:
        os.close(fd)


if __name__ == "__main__":
    if sys.version_info < (3, 11):
        raise SystemExit("需要 Python 3.11 或以上版本")
    main()
