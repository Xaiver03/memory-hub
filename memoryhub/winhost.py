"""Windows 本地目录的访问范围和互斥。仅依赖系统 DLL 与 Python 标准库。"""
from contextlib import contextmanager
import ctypes as ct
from ctypes import wintypes as wt
import hashlib
import os
from pathlib import Path
import re
import stat

_PTR = ct.c_void_p
_DWORD = wt.DWORD
_BOOL = wt.BOOL
_NAME = wt.LPCWSTR
_SID_SYSTEM = "S-1-5-18"
_SID_ADMINS = "S-1-5-32-544"
_ALREADY_EXISTS = 183
_REPARSE = 0x400


class _Attributes(ct.Structure):
    _fields_ = [("length", _DWORD), ("descriptor", _PTR), ("inherit", _BOOL)]


class _Acl(ct.Structure):
    _fields_ = [("revision", ct.c_ubyte), ("reserved", ct.c_ubyte),
                ("size", wt.WORD), ("count", wt.WORD), ("reserved2", wt.WORD)]


class _Access(ct.Structure):
    _fields_ = [("kind", ct.c_ubyte), ("flags", ct.c_ubyte), ("size", wt.WORD),
                ("mask", _DWORD), ("sid_start", _DWORD)]


def _bind(dll, name, result, *arguments):
    fn = getattr(dll, name)
    fn.argtypes = arguments
    fn.restype = result
    return fn


if os.name == "nt":
    # 只从系统目录加载，避免当前目录或 PATH 下同名文件。
    _kernel = ct.WinDLL("kernel32.dll", use_last_error=True, winmode=0x800)
    _adv = ct.WinDLL("advapi32.dll", use_last_error=True, winmode=0x800)
    _process = _bind(_kernel, "GetCurrentProcess", _PTR)
    _close = _bind(_kernel, "CloseHandle", _BOOL, _PTR)
    _free = _bind(_kernel, "LocalFree", _PTR, _PTR)
    _attributes = _bind(_kernel, "GetFileAttributesW", _DWORD, _NAME)
    _drive = _bind(_kernel, "GetDriveTypeW", wt.UINT, _NAME)
    _create_dir = _bind(_kernel, "CreateDirectoryW", _BOOL, _NAME, _PTR)
    _mutex = _bind(_kernel, "CreateMutexW", _PTR, _PTR, _BOOL, _NAME)
    _open_token = _bind(_adv, "OpenProcessToken", _BOOL, _PTR, _DWORD, _PTR)
    _token_info = _bind(_adv, "GetTokenInformation", _BOOL, _PTR, _DWORD, _PTR, _DWORD, _PTR)
    _sid_str = _bind(_adv, "ConvertSidToStringSidW", _BOOL, _PTR, _PTR)
    _decode = _bind(_adv, "ConvertStringSecurityDescriptorToSecurityDescriptorW",
                    _BOOL, _NAME, _DWORD, _PTR, _PTR)
    _security = _bind(_adv, "GetNamedSecurityInfoW", _DWORD, _NAME, _DWORD, _DWORD,
                      _PTR, _PTR, _PTR, _PTR, _PTR)
    _valid_acl = _bind(_adv, "IsValidAcl", _BOOL, _PTR)
    _get_ace = _bind(_adv, "GetAce", _BOOL, _PTR, _DWORD, _PTR)


def _ok(success):
    if not success:
        raise ct.WinError(ct.get_last_error())


def _sid(ptr):
    buf = _PTR()
    _ok(_sid_str(ptr, ct.byref(buf)))
    try:
        return ct.wstring_at(buf)
    finally:
        _free(buf)


def _current_sid():
    token, length = _PTR(), _DWORD()
    _ok(_open_token(_process(), 8, ct.byref(token)))  # TOKEN_QUERY
    try:
        # TokenUser 的首个成员是 SID_AND_ATTRIBUTES，其首个字段为 PSID。
        _token_info(token, 1, None, 0, ct.byref(length))
        if not ct.sizeof(_PTR) <= length.value <= 65536:
            raise PermissionError("无法确认账户身份")
        data = ct.create_string_buffer(length.value)
        _ok(_token_info(token, 1, data, len(data), ct.byref(length)))
        return _sid(_PTR.from_buffer(data).value)
    finally:
        _close(token)


def _verify(path, user, directory):
    owner, dacl, block = _PTR(), _PTR(), _PTR()
    # SE_FILE_OBJECT，OWNER_SECURITY_INFORMATION | DACL_SECURITY_INFORMATION
    status = _security(str(path), 1, 5, ct.byref(owner), None, ct.byref(dacl), None,
                       ct.byref(block))
    if status:
        raise ct.WinError(status)
    try:
        if (not owner.value or _sid(owner) not in ((user,) if directory else (user, _SID_ADMINS)) or not dacl.value
                or not _valid_acl(dacl)):
            raise PermissionError("所有者或受限访问列表不符合要求")
        usable = False
        for i in range(_Acl.from_address(dacl.value).count):
            pointer = _PTR()
            _ok(_get_ace(dacl, i, ct.byref(pointer)))
            ace = _Access.from_address(pointer.value)
            if ace.kind != 0 or ace.size < _Access.sid_start.offset + 8:
                raise PermissionError("存在不支持的访问规则")
            target = _sid(pointer.value + _Access.sid_start.offset)
            if target not in (user, _SID_SYSTEM, _SID_ADMINS):
                raise PermissionError("其他账户可访问此位置，请另选私有目录")
            # 拒绝仅继承、仅对子文件生效、仅对当前目录生效的本人授权。
            applicable = not (ace.flags & 8)
            inherited_by_children = ace.flags & 7 == 3
            if (target == user and applicable and ace.mask & 3 == 3
                    and (not directory or inherited_by_children)):
                usable = True
        if not usable:
            raise PermissionError("当前账户缺少必要的读写或继承授权")
    finally:
        _free(block)


def _attributes_or_missing(path):
    value = _attributes(str(path))
    if value == 0xFFFFFFFF:
        code = ct.get_last_error()
        if code in (2, 3):
            return None
        raise ct.WinError(code)
    if value & _REPARSE:
        raise ValueError("拒绝重解析点、联接及符号链接")
    return value


def check_path(path: Path) -> None:
    """只接受本地、规范的绝对路径，缺失的后缀可供后续创建。"""
    if os.name != "nt":
        raise OSError("此检查仅支持 Windows")
    path = Path(path)
    if (not path.is_absolute() or not re.fullmatch("[a-zA-Z]:", path.drive)
            or _drive(path.anchor) not in (2, 3)):
        raise ValueError("请使用本地盘符绝对路径")
    for item in path.parts[1:]:
        if (item.endswith((" ", ".")) or re.search(r'[<>:"|?*\x00-\x1f]', item)
                or re.fullmatch(r"(?i)(?:con|prn|aux|nul|conin\$|conout\$|(?:com|lpt)[1-9¹²³])",
                                item.partition(".")[0].rstrip())):
            raise ValueError("路径含保留名称、数据流或特殊字符")
    for parent in (*reversed(path.parents), path):
        if _attributes_or_missing(parent) is None:
            break


def _mkdir(root, user):
    descriptor = _PTR()
    spec = f"O:{user}D:P(A;OICI;FA;;;{user})(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)"
    _ok(_decode(spec, 1, ct.byref(descriptor), None))
    try:
        security = _Attributes(ct.sizeof(_Attributes), descriptor, False)
        if not _create_dir(str(root), ct.byref(security)):
            code = ct.get_last_error()
            if code != _ALREADY_EXISTS:
                raise ct.WinError(code)
    finally:
        _free(descriptor)


def ensure_private(root: Path, create: bool) -> None:
    """缺失时在创建当下指定受保护的 ACL；已有目录只校验，不重设权限。"""
    root = Path(root)
    check_path(root)
    if not root.name:
        raise PermissionError("不能使用卷根目录")
    user = _current_sid()
    if create:
        for folder in (*reversed(root.parents), root):
            if folder.name and _attributes_or_missing(folder) is None:
                _mkdir(folder, user)
                check_path(folder)
                _verify(folder, user, True)
    if not root.is_dir():
        raise FileNotFoundError("没有找到私有目录")
    check_path(root)
    _verify(root, user, True)


def check_private_file(path: Path) -> None:
    path = Path(path)
    check_path(path)
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise PermissionError("仅允许独立常规文件")
    _verify(path, _current_sid(), False)


@contextmanager
def locked(root: Path):
    """以目录的卷号和文件标识互斥，同目录别名不能重复进入。"""
    root = Path(root)
    check_path(root)
    info = root.stat()
    if not stat.S_ISDIR(info.st_mode) or not info.st_ino:
        raise ValueError("无法确认锁定目标")
    key = hashlib.sha256(f"{info.st_dev}/{info.st_ino}".encode()).hexdigest()
    # 名称对象存在本身表示占用。同线程嵌套也拒绝，最后一个句柄关闭即释放。
    ct.set_last_error(0)
    handle = _mutex(None, False, "Global\\MemoryHub-" + key)
    _ok(handle)
    try:
        if ct.get_last_error() == _ALREADY_EXISTS:
            raise BlockingIOError("目录正在使用")
        yield
    finally:
        _close(handle)
