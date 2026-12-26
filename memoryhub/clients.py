"""同步显式选择的项目。POSIX 目录锁串行化中枢操作，撤回前核对两份文件。"""
from contextlib import contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import secrets
import stat
import subprocess
import sys

_NAMES = ("AGENTS.md", "CLAUDE.md")
_TAG = "<!-- memory-hub:"
_END = _TAG + "end -->"
_BLOCK = re.compile(r"^<!-- memory-hub:begin ([a-f0-9]{64}) -->\n(.*?)^<!-- memory-hub:end -->(?=\r?$)",
                    re.MULTILINE | re.DOTALL)
_MAX = 1024 * 1024
WINDOWS = os.name == "nt"
if WINDOWS:
    from . import winhost
else:
    import fcntl
    _DIR = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
_MISSING = (None, None)


def _digest(text):
    return sha256(text.encode("utf-8")).hexdigest()


def _render(original, rules):
    body = rules.replace("\r\n", "\n").rstrip("\n") + "\n"
    if not body.strip() or _TAG in body or "\0" in body:
        raise ValueError("规则为空或包含保留标记")
    section = f"{_TAG}begin {_digest(body)} -->\n{body}{_END}"
    if _TAG not in original:
        separator = "\n" if original and not original.endswith("\n") else ""
        return original + separator + section + "\n"
    match = _BLOCK.search(original)
    if not match or original.count(_TAG) != 2 or _digest(match[2]) != match[1]:
        raise ValueError("托管段被手工修改或标记不完整，请先核对差异")
    return original[:match.start()] + section + original[match.end():]


def _safe_metadata(fd):
    """macOS 替换文件会丢失 ACL 和附加属性。无法保留时拒绝写入。"""
    if sys.platform != "darwin":
        if os.listxattr(fd):
            raise ValueError("文件带有附加属性")
        return
    path = fcntl.fcntl(fd, fcntl.F_GETPATH, bytes(1024)).split(b"\0", 1)[0]
    check = subprocess.run(["/bin/ls", "-ldne@", path], env={"LC_ALL": "C"},
                           capture_output=True, timeout=5)
    rows = check.stdout.splitlines()
    if (check.returncode or check.stderr or not rows or not os.path.samestat(
            os.stat(path, follow_symlinks=False), os.fstat(fd)) or
            any(not re.fullmatch(rb"\s*com\.apple\.provenance\s+\d+\s*", row)
                for row in rows[1:])):
        raise ValueError("该文件带有特殊权限或附加属性，停止同步")


def _read(directory, name, limit=_MAX):
    if WINDOWS:
        path = directory / name
        winhost.check_path(path)
        try:
            meta = path.lstat()
        except FileNotFoundError:
            return _MISSING
        if name not in _NAMES:
            winhost.check_private_file(path)
        if not stat.S_ISREG(meta.st_mode) or meta.st_nlink != 1 or not meta.st_mode & stat.S_IWRITE:
            raise ValueError("拒绝链接、只读文件或特殊文件")
        with path.open("rb") as f:
            if not os.path.samestat(meta, os.fstat(f.fileno())):
                raise ValueError("读取期间发生变更")
            data = f.read(limit+1)
        if len(data) > limit or b"\0" in data:
            raise ValueError("文件过大或包含二进制数据")
        # Windows 访问控制由 ACL 验证和保留，不使用 POSIX mode。
        return data.decode(), 0o600
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
    except FileNotFoundError:
        return _MISSING
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                or info.st_uid != os.getuid() or info.st_mode & 0o7000):
            raise ValueError("拒绝链接、特殊文件或他人所有的文件")
        if name in _NAMES:
            _safe_metadata(fd)
        data = stream.read(limit + 1)
        if len(data) > limit or b"\0" in data:
            raise ValueError("文件过大或包含二进制数据")
        return data.decode("utf-8"), stat.S_IMODE(info.st_mode)


def _check(directory, name, expected):
    if _read(directory, name) != expected:
        raise ValueError("目标已变化，停止覆盖。请先核对两份规则和恢复记录")


def _windows_change(directory, name, text, expected):
    import ctypes as ct
    target = directory / name
    if text is None:
        _check(directory, name, expected)
        target.unlink()
        return
    staging = directory / (".memory-hub-" + secrets.token_hex(16))
    winhost.check_path(staging)
    with staging.open("xb") as f:
        try:
            f.write(text.encode())
            f.flush()
            os.fsync(f.fileno())
        except BaseException:
            f.close()
            staging.unlink(missing_ok=True)
            raise
    try:
        _check(directory, name, expected)
        if expected == _MISSING:
            # Windows rename 在目标已存在时失败。
            staging.rename(target)
        else:
            # 由系统保留原文件的 ACL 与附加流，不忽略合并错误。
            replace = ct.WinDLL("kernel32.dll", use_last_error=True, winmode=0x800).ReplaceFileW
            replace.argtypes = [ct.c_wchar_p]*3 + [ct.c_uint32, ct.c_void_p, ct.c_void_p]
            replace.restype = ct.c_int
            if not replace(str(target), str(staging), None, 0, None, None):
                raise ct.WinError(ct.get_last_error())
    finally:
        staging.unlink(missing_ok=True)


def _apply(directory, name, new, expected):
    """临时文件与目标同目录。新建用硬链接排除覆盖，更新在替换前再次比对。"""
    text, mode = new
    if WINDOWS:
        return _windows_change(directory, name, text, expected)
    if text is None:
        _check(directory, name, expected)
        os.unlink(name, dir_fd=directory)
        return
    tmp = ".memory-hub-" + secrets.token_hex(16)
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=directory)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(text.encode("utf-8"))
            stream.flush()
            if name in _NAMES:
                _safe_metadata(fd)
                if expected != _MISSING and os.fstat(fd).st_gid != os.stat(
                        name, dir_fd=directory, follow_symlinks=False).st_gid:
                    raise ValueError("替换会改变所属组")
            os.fchmod(fd, mode)
            os.fsync(fd)
        if expected == _MISSING:
            os.link(tmp, name, src_dir_fd=directory, dst_dir_fd=directory)
        else:
            _check(directory, name, expected)
            os.replace(tmp, name, src_dir_fd=directory, dst_dir_fd=directory)
            tmp = None
    finally:
        if tmp:
            os.unlink(tmp, dir_fd=directory)


@contextmanager
def _project(root, state, create=False):
    root, state = Path(root), Path(state)
    if WINDOWS:
        winhost.check_path(root)
        winhost.check_path(state)
    if root.absolute() != root.resolve() or state.absolute() != state.resolve():
        raise ValueError("项目和状态目录不能是软链接")
    root, state = root.resolve(strict=True), state.resolve()
    if state.is_relative_to(root) or root.is_relative_to(state):
        raise ValueError("请将私有状态目录放在项目之外")
    key = _digest(os.path.normcase(str(root)))
    if WINDOWS:
        with winhost.locked(root):
            folder = state / "clients"
            winhost.check_path(folder)
            if create or folder.exists():
                winhost.ensure_private(folder, create)
                yield root, folder, key
            else:
                yield root, None, key
        return
    project = os.open(root, _DIR)
    private = None
    try:
        fcntl.flock(project, fcntl.LOCK_EX | fcntl.LOCK_NB)
        folder = state / "clients"
        if create:
            folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        if folder.is_symlink() or folder.exists():
            private = os.open(folder, _DIR)
            info = os.fstat(private)
            if info.st_uid != os.getuid() or info.st_mode & 0o077:
                raise ValueError("恢复目录必须由本人独占")
        yield project, private, key
    finally:
        if private is not None:
            os.close(private)
        os.close(project)


def _changes(project, private, key, rules):
    if private is not None and _read(private, key + ".pending", 16 * _MAX) != _MISSING:
        raise ValueError("上次同步中断，请先撤回")
    steps = {}
    for name in _NAMES:
        before = _read(project, name)
        text = _render(before[0] or "", rules)
        if len(text.encode("utf-8")) > _MAX:
            raise ValueError("合并后的规则超过 1 MiB")
        if text != before[0]:
            steps[name] = (before, (text, 0o600 if before == _MISSING else before[1]))
    return steps


class StalePreview(ValueError):
    """只允许执行预览中确认的内容。"""


def _revision(project, key, rules, steps):
    info = project.stat() if WINDOWS else os.fstat(project)
    return _digest(json.dumps([key, info.st_dev, info.st_ino, rules, steps],
                              sort_keys=True, ensure_ascii=False))


def plan(root: Path, rules: str, state: Path) -> dict:
    """只读预览，不创建任何文件。"""
    with _project(root, state) as (project, private, key):
        steps = _changes(project, private, key, rules)
        revision = _revision(project, key, rules, steps)
    return {"status": "planned" if steps else "unchanged", "changed": list(steps),
            "revision": revision, "rules_sha256": _digest(rules)}


def _sync_dir(directory):
    if not WINDOWS:
        os.fsync(directory)


def _clear(private, name):
    if WINDOWS:
        winhost.check_private_file(private / name)
        (private / name).unlink()
    else:
        os.unlink(name, dir_fd=private)


def _move(private, old, new):
    if WINDOWS:
        winhost.check_private_file(private / old)
        winhost.check_path(private / new)
        if (private / new).exists():
            winhost.check_private_file(private / new)
        os.replace(private / old, private / new)
        return
    os.replace(old, new, src_dir_fd=private, dst_dir_fd=private)
    _sync_dir(private)


def _record(private, key, steps):
    entries = {name: [before, _digest(after[0])] for name, (before, after) in steps.items()}
    payload = json.dumps([key, entries], ensure_ascii=False)
    _apply(private, key + ".pending", (_digest(payload) + "\n" + payload, 0o600), _MISSING)
    _sync_dir(private)


def sync(root: Path, rules: str, state: Path, revision=None) -> dict:
    with _project(root, state, create=True) as (project, private, key):
        steps = _changes(project, private, key, rules)
        if revision is not None and revision != _revision(project, key, rules, steps):
            raise StalePreview("预览已变化，请重新执行 plan")
        if not steps:
            return {"status": "unchanged", "changed": []}
        pending = key + ".pending"
        _record(private, key, steps)
        written = []
        try:
            for name, (before, after) in steps.items():
                _apply(project, name, after, before)
                written.append(name)
            for name, (_, after) in steps.items():
                _check(project, name, after)
            _sync_dir(project)
        except Exception:
            # 只回滚已成功写入且仍与写入结果一致的文件。冲突时保留恢复记录。
            for name in reversed(written):
                _apply(project, name, *steps[name])
            _sync_dir(project)
            _clear(private, pending)
            raise
        _move(private, pending, key + ".last")
    return {"status": "synced", "changed": written}


def undo(root: Path, state: Path) -> dict:
    """撤回最近一次有效变更，或恢复中断操作。手工改动会阻止直接还原。"""
    with _project(root, state) as (project, private, key):
        pending, last = key + ".pending", key + ".last"
        if private is None:
            raise ValueError("没有可撤回的记录")
        data = _read(private, pending, 16 * _MAX)
        recovering = data != _MISSING
        if not recovering:
            data = _read(private, last, 16 * _MAX)
        if data == _MISSING:
            raise ValueError("没有可撤回的记录")
        checksum, _, payload = data[0].partition("\n")
        if _digest(payload) != checksum or data[1] != 0o600:
            raise ValueError("恢复记录损坏或权限不符")
        source, entries = json.loads(payload)
        if source != key or not entries or not set(entries).issubset(_NAMES):
            raise ValueError("恢复记录不属于本项目")
        changes = {}
        for name, (original, fingerprint) in entries.items():
            before, current = tuple(original), _read(project, name)
            if recovering and current == before:
                continue
            mode = 0o600 if before == _MISSING else before[1]
            if current[1] != mode or _digest(current[0]) != fingerprint:
                raise ValueError("同步后文件已变化，撤回会覆盖改动")
            changes[name] = before, current
        if not recovering:
            _move(private, last, pending)
        for name, pair in changes.items():
            _apply(project, name, *pair)
        _sync_dir(project)
        _clear(private, pending)
        _sync_dir(private)
    return {"status": "recovered" if recovering else "restored", "changed": list(changes)}
