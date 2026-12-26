"""Windows 用户级 DPAPI 手动恢复点，仅适合同机同账户恢复。"""
import ctypes as ct
from ctypes import wintypes as wt
import hashlib
import os
from pathlib import Path
import secrets

from . import core, winhost

_FILES = core.BACKUP_FILES
_MAGIC = b"MemoryHub\x00UserCheckpoint\x01"
_V2 = _MAGIC[:-1]+b"\x02"
_FORMATS = {
    _MAGIC: _FILES,
    _V2: _FILES + ("memory.json",),
    _MAGIC[:-1] + b"\x03": _FILES + ("sources.json",),
    _MAGIC[:-1] + b"\x04": _FILES + ("memory.json", "sources.json"),
}
_MAX = core.SOURCE_LIMIT + len(_FILES) * core.LIMIT + core.VAULT_LIMIT + 128 * 1024
_UI_FORBIDDEN = 1


class _Blob(ct.Structure):
    _fields_ = [("size", wt.DWORD), ("data", ct.c_void_p)]


def _dpapi(raw, *, decrypt):
    if os.name != "nt" or not 0 < len(raw) <= _MAX:
        raise ValueError("当前平台或数据大小不支持此恢复点")
    # 只从 Windows 系统目录载入。仅传 UI_FORBIDDEN，不授予整台机器解密权限。
    crypt = ct.WinDLL("crypt32.dll", use_last_error=True, winmode=0x800)
    kernel = ct.WinDLL("kernel32.dll", use_last_error=True, winmode=0x800)
    free = kernel.LocalFree
    free.argtypes = [ct.c_void_p]
    free.restype = ct.c_void_p
    operation = crypt.CryptUnprotectData if decrypt else crypt.CryptProtectData
    operation.argtypes = [ct.POINTER(_Blob), ct.c_void_p, ct.c_void_p,
                          ct.c_void_p, ct.c_void_p, wt.DWORD, ct.POINTER(_Blob)]
    operation.restype = wt.BOOL
    buf = ct.create_string_buffer(raw)
    incoming = _Blob(len(raw), ct.addressof(buf))
    out = _Blob()
    try:
        if not operation(ct.byref(incoming), None, None, None, None, _UI_FORBIDDEN, ct.byref(out)):
            raise OSError("恢复点不可用，请检查当前 Windows 账户和密文")
        if not out.data or not 0 < out.size <= _MAX:
            raise ValueError("恢复点输出无效")
        return ct.string_at(out.data, out.size)
    finally:
        ct.memset(ct.addressof(buf), 0, len(buf))
        if out.data:
            if decrypt and out.size <= _MAX:
                ct.memset(out.data, 0, out.size)
            free(out.data)


def _pack(files):
    # 固定顺序，不从输入解析文件名、绝对路径、权限或解压指令。
    for marker, names in _FORMATS.items():
        if isinstance(files, dict) and set(files) == set(names):
            break
    else:
        raise ValueError("恢复点的文件清单无效")
    body = bytearray(marker)
    for name in names:
        value = files[name]
        if type(value) is not bytes or len(value) > core.file_limit(name):
            raise ValueError("恢复文件类型或大小不符")
        body.extend(len(value).to_bytes(4, "big"))
        body.extend(value)
    return bytes(body) + hashlib.sha256(body).digest()


def _unpack(raw):
    body, checksum = raw[:-32], raw[-32:]
    if body[:len(_MAGIC)] not in _FORMATS or hashlib.sha256(body).digest() != checksum:
        raise ValueError("恢复点内容校验失败")
    files = {}
    pos = len(_MAGIC)
    names = _FORMATS[body[:pos]]
    for name in names:
        if pos+4 > len(body):
            raise ValueError("恢复点已截断")
        size = int.from_bytes(body[pos:pos + 4], "big")
        pos += 4
        if size > core.file_limit(name) or pos + size > len(body):
            raise ValueError("恢复点长度不符")
        files[name] = body[pos:pos + size]
        pos += size
    if pos != len(body):
        raise ValueError("恢复点存在额外内容")
    return files


def _read(path):
    winhost.check_private_file(path)
    with path.open("rb") as stream:
        info = os.fstat(stream.fileno())
        if info.st_nlink != 1 or info.st_size > _MAX:
            raise ValueError("恢复文件大小或链接异常")
        data = stream.read(_MAX + 1)
    winhost.check_private_file(path)
    if len(data) != info.st_size or not os.path.samestat(info, path.stat()):
        raise OSError("恢复文件在读取时发生变化")
    return data


def _save(path, data):
    winhost.check_path(path)
    with path.open("xb") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())
    if _read(path) != data:
        raise OSError("恢复文件回读失败")


def checkpoint(state: Path, files: dict[str, bytes]) -> dict:
    state = Path(state)
    winhost.ensure_private(state, False)
    core.validate_backup(state, files)
    payload = _pack(files)
    cipher = _dpapi(payload, decrypt=False)
    folder = state / "checkpoints"
    winhost.ensure_private(folder, True)
    archive = folder / (core.digest(cipher) + ".dpapi")
    with winhost.locked(folder):
        tmp = folder / (".pending-" + secrets.token_hex(12))
        _save(tmp, cipher)
        if _dpapi(_read(tmp), decrypt=True) != payload:
            raise OSError("恢复点加密校验失败")
        winhost.check_path(archive)
        # Windows 的 rename 在目标已存在时失败，不替换任何旧恢复点。
        tmp.rename(archive)
        if _read(archive) != cipher:
            raise OSError("恢复点发布校验失败")
    return dict(status="verified", archive=str(archive), verified=True, files=len(files))


def restore(archive: Path, destination: Path) -> dict:
    archive, destination = Path(archive), Path(destination)
    winhost.check_path(archive)
    winhost.check_path(destination)
    if (not destination.name or destination.exists() or not destination.parent.is_dir()
            or (archive.parent.name.casefold() == "checkpoints"
                and destination.is_relative_to(archive.parent))):
        raise ValueError("需要已存在父目录下的全新独立恢复目录")
    cipher = _read(archive)
    if archive.name != core.digest(cipher) + ".dpapi":
        raise ValueError("恢复点文件名或密文摘要不符")
    files = _unpack(_dpapi(cipher, decrypt=True))
    core.validate_backup(destination, files)
    # 全部读回后才暴露最终目录。中断时只保留本账户可读的暂存副本。
    stage = destination.parent / (".restore-" + secrets.token_hex(12))
    winhost.check_path(stage)
    if stage.exists():
        raise FileExistsError("暂存目录冲突")
    winhost.ensure_private(stage, True)
    with winhost.locked(stage):
        for name in files:
            _save(stage/name, files[name])
        winhost.ensure_private(stage, False)
        if {p.name for p in stage.iterdir()} != set(files):
            raise ValueError("暂存目录内容发生变化")
        winhost.check_path(destination)
        stage.rename(destination)
    return dict(status="restored", archive=str(archive), verified=True, files=len(files))
