"""本机密文暂存、macOS 外卷回写及隔离恢复。只接收调用者明确选择的字节。"""
from __future__ import annotations

import base64
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import plistlib
import re
import secrets
import shutil
import stat
import sys
import subprocess
import unicodedata
import uuid as uuidlib

from . import core

KEY = "identity.agekey"
LATEST = "latest.age"
RECEIPT = "verified"
TARGET = "MemoryHub"
MAX_BYTES = 8 * 1024 * 1024
MAX_ARCHIVE = 16 * 1024 * 1024
DIRECTORY = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
READ = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK


def _pack(files):
    """规范编码也用于恢复前校验，拒绝重复键、文件/目录冲突及大小写别名。"""
    if not isinstance(files, dict) or not 1 <= len(files) <= 2048:
        raise ValueError("快照文件数量须在 1 至 2048 之间")
    seen = set()
    folders = set()
    size = 0
    encoded = {}
    for name, data in files.items():
        if not isinstance(name, str) or not isinstance(data, bytes):
            raise ValueError("快照需要相对文件名及字节内容")
        parts = name.split("/")
        if (len(parts) > 24 or len(name.encode()) > 768 or not name.isprintable()
                or "\\" in name or ":" in name
                or any(p in ("", ".", "..") or len(p.encode()) > 255 for p in parts)):
            raise ValueError("快照文件名无效")
        key = unicodedata.normalize("NFD", name).casefold().split("/")
        parents = {"/".join(key[:i]) for i in range(1, len(key))}
        path = "/".join(key)
        if path in seen or path in folders or parents & seen:
            raise ValueError("快照路径冲突")
        seen.add(path)
        folders.update(parents)
        size += len(data)
        if size > MAX_BYTES:
            raise ValueError("快照超过 8 MiB")
        encoded[name] = base64.b64encode(data).decode("ascii")
    return json.dumps({"v": 1, "files": encoded}, ensure_ascii=False, sort_keys=True).encode()


def _unpack(body):
    try:
        payload = json.loads(body)
        files = {k: base64.b64decode(v, validate=True) for k, v in payload["files"].items()}
        if _pack(files) != body:
            raise ValueError()
        return files
    except (ValueError, KeyError, AttributeError, TypeError, RecursionError):
        raise ValueError("快照格式或路径校验失败") from None


@contextmanager
def _directory(path, *, parent=None, create=False):
    # 逐段打开，父目录和末段均不跟随链接。
    if path.is_absolute() != (parent is None) or ".." in path.parts:
        raise ValueError("需要规范路径")
    fd = os.open("/", DIRECTORY) if parent is None else os.dup(parent)
    try:
        for part in path.parts[1:] if parent is None else path.parts:
            if create:
                try:
                    os.mkdir(part, 0o700, dir_fd=fd)
                except FileExistsError:
                    pass
            child = os.open(part, DIRECTORY, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


def _read(fd, name, *, optional=False):
    try:
        src = os.open(name, READ, dir_fd=fd)
    except FileNotFoundError:
        if optional:
            return None
        raise
    with os.fdopen(src, "rb") as stream:
        info = os.fstat(src)
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_ARCHIVE:
            raise ValueError("备份文件类型或大小异常")
        data = stream.read(MAX_ARCHIVE + 1)
        if len(data) != info.st_size:
            raise OSError("读取期间文件发生变化")
        return data


def _save(fd, name, data, *, replace=False):
    """先同目录暂存，外卷只新增，同名不同内容绝不覆盖。"""
    tmp = ".writing-" + secrets.token_hex(16)
    out = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=fd)
    try:
        with os.fdopen(out, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(out)
        if _read(fd, tmp) != data:
            raise OSError("暂存文件读回校验失败")
        if replace:
            os.replace(tmp, name, src_dir_fd=fd, dst_dir_fd=fd)
            tmp = None
        else:
            os.link(tmp, name, src_dir_fd=fd, dst_dir_fd=fd, follow_symlinks=False)
        if _read(fd, name) != data:
            raise OSError("备份读回校验失败")
    finally:
        if tmp is not None:
            os.unlink(tmp, dir_fd=fd)
    os.fsync(fd)


def _run(program, data, args=(), fds=()):
    binary = shutil.which(program)
    if not binary or not os.path.isabs(binary):
        raise OSError("需要安装 age 与 age-keygen")
    try:
        return subprocess.run([binary, *args], input=data, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, check=True, timeout=45,
                              env={"PATH": "/usr/bin:/bin"}, pass_fds=fds).stdout
    except (OSError, subprocess.SubprocessError):
        raise OSError("age 执行失败，请核对密钥和密文") from None


def _crypt(fd, data, mode):
    with os.fdopen(os.open(KEY, READ, dir_fd=fd), "rb", buffering=0) as key:
        info = os.fstat(key.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or stat.S_IMODE(info.st_mode) != 0o600 or info.st_nlink != 1
                or not 0 < info.st_size <= 16384):
            raise PermissionError("备份密钥权限或类型异常")
        # 只接受本地原生身份，不执行插件。密钥内容不进入参数或环境变量。
        lines = [line for line in key.read(16385).splitlines() if line and not line.startswith(b"#")]
        if len(lines) != 1 or not lines[0].startswith(b"AGE-SECRET-KEY-"):
            raise ValueError("备份密钥格式异常")
        key.seek(0)
        return _run("age", data, (mode, "-i", f"/dev/fd/{key.fileno()}"), (key.fileno(),))


def _linux_probe(volume, uuid):
    """只接受唯一、已挂载的可热插拔 ext4 卷，校验真实设备编号。"""
    raw = subprocess.check_output(
        ["/usr/bin/lsblk", "--list", "--json", "--output",
         "TYPE,RO,HOTPLUG,UUID,FSTYPE,MAJ:MIN,MOUNTPOINTS"],
        stderr=subprocess.DEVNULL, timeout=8)
    rows = json.loads(raw)["blockdevices"]
    matches = [r for r in rows if str(r.get("uuid")).lower() == uuid]
    if len(matches) != 1:
        return "rejected"
    dev = volume.stat().st_dev
    row = matches[0]
    if (row.get("type") in ("part", "disk") and row.get("ro") is False
            and row.get("hotplug") is True and row.get("fstype") == "ext4"
            and row.get("maj:min") == f"{os.major(dev)}:{os.minor(dev)}"
            and row.get("mountpoints") == [str(volume)] and os.access(volume, os.W_OK)):
        return "verified"
    return "rejected"


def _probe(volume, uuid):
    try:
        if not volume.is_mount():
            return "absent"
        if volume.resolve(strict=True) != volume:
            return "rejected"
        if sys.platform.startswith("linux"):
            return _linux_probe(volume, uuid)
        if sys.platform != "darwin":
            return "unknown"
        raw = subprocess.check_output(["/usr/sbin/diskutil", "info", "-plist", str(volume)],
                                      stderr=subprocess.DEVNULL, timeout=8)
        info = plistlib.loads(raw)
        if (isinstance(info, dict) and info.get("MountPoint") == str(volume)
                and str(info.get("VolumeUUID")).lower() == uuid
                and info.get("Internal") is False and info.get("WritableVolume") is True
                and info.get("FilesystemType") == "apfs"):
            return "verified"
        return "rejected"
    except (OSError, ValueError, TypeError, KeyError, AttributeError, subprocess.SubprocessError, plistlib.InvalidFileException):
        return "unknown"


def _publish(volume, uuid, name, cipher):
    with _directory(volume) as root:
        def recheck():
            if (_probe(volume, uuid) != "verified"
                    or not os.path.samestat(os.fstat(root), volume.lstat())):
                raise OSError("备份卷挂载状态发生变化")
        recheck()
        with _directory(Path(TARGET), parent=root, create=True) as target:
            if os.fstat(target).st_dev != os.fstat(root).st_dev:
                raise OSError("拒绝跨卷写入")
            existing = _read(target, name, optional=True)
            if existing is None:
                _save(target, name, cipher)
            elif existing != cipher:
                raise OSError("已有备份已损坏，保留原件")
            recheck()


def _local_cipher(local, body, *, create):
    info = os.fstat(local)
    if info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise PermissionError("备份状态目录必须仅本人可访问")
    fcntl.flock(local, fcntl.LOCK_EX | fcntl.LOCK_NB)
    if create and _read(local, KEY, optional=True) is None:
        if os.listdir(local):
            raise ValueError("存在历史文件但密钥缺失，停止操作")
        _save(local, KEY, _run("age-keygen", b""))
    cipher = _crypt(local, body, "-e")
    if _crypt(local, cipher, "-d") != body:
        raise OSError("快照加密复核失败")
    return cipher


def checkpoint(state: Path, files: dict[str, bytes]) -> dict:
    """手动本机恢复点独立于外卷队列，使用同一身份及恢复格式。"""
    core.validate_backup(state, files)
    body = _pack(files)
    with _directory(state / "backup", create=True) as local:
        cipher = _local_cipher(local, body, create=True)
        name = hashlib.sha256(cipher).hexdigest() + ".age"
        _save(local, name, cipher)
    return dict(status="verified", archive=str(state / "backup" / name), verified=True,
                files=len(files))


def backup(state: Path, volume: Path, uuid: str, files: dict[str, bytes]) -> dict:
    """每次用当前文件重试。离线只保留最新密文，回写验证成功后更新回执。"""
    if (not isinstance(uuid, str) or not re.fullmatch(r"[0-9a-fA-F-]{36}", uuid)
            or str(uuidlib.UUID(uuid)) != uuid.lower() or not volume.is_absolute()
            or ".." in volume.parts or state.is_relative_to(volume) or volume.is_relative_to(state)):
        raise ValueError("请配置独立的卷挂载点和有效 UUID")
    uuid = uuid.lower()
    core.validate_backup(state, files)
    body = _pack(files)
    with _directory(state / "backup", create=True) as local:
        info = os.fstat(local)
        if info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise PermissionError("备份状态目录必须仅本人可访问")
        fcntl.flock(local, fcntl.LOCK_EX | fcntl.LOCK_NB)
        cipher = _read(local, LATEST, optional=True)
        receipt = _read(local, RECEIPT, optional=True)
        if cipher is None or _crypt(local, cipher, "-d") != body:
            cipher = _local_cipher(local, body, create=cipher is None and receipt is None)
            _save(local, LATEST, cipher, replace=True)
        name = hashlib.sha256(cipher).hexdigest() + ".age"
        expected = f"{uuid}/{name}".encode()
        mount = _probe(volume, uuid)
        pending = receipt != expected
        if mount == "verified":
            _publish(volume, uuid, name, cipher)
            if pending:
                _save(local, RECEIPT, expected, replace=True)
            pending = False
        status = "verified" if mount == "verified" else ("queued" if pending else "offline")
        return dict(status=status, pending=int(pending), verified=mount == "verified",
                    volume=mount, archive=name, files=len(files))


def restore(state: Path, archive: Path, destination: Path) -> dict:
    """仅在空白的新目录中还原字节。中途失败的目录不能作为新的恢复目标。"""
    if not destination.name or destination.name == "..":
        raise ValueError("恢复目标必须是新目录")
    with _directory(archive.parent) as root:
        cipher = _read(root, archive.name)
    if archive.name != hashlib.sha256(cipher).hexdigest() + ".age":
        raise ValueError("备份文件名与密文摘要不符")
    with _directory(state / "backup") as local:
        files = _unpack(_crypt(local, cipher, "-d"))
    core.validate_backup(destination, files)
    with _directory(destination.parent) as parent:
        os.mkdir(destination.name, 0o700, dir_fd=parent)
        with _directory(Path(destination.name), parent=parent) as dest:
            for name, data in files.items():
                path = Path(name)
                with _directory(path.parent, parent=dest, create=True) as folder:
                    _save(folder, path.name, data)
    return dict(status="restored", verified=True, archive=archive.name, files=len(files))
