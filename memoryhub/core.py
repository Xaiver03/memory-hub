"""可迁移的单用户配置、事实源和按证据审核的经验。"""
from collections import Counter
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import tempfile
import time

WINDOWS = os.name == "nt"
if WINDOWS:
    from . import winhost
else:
    import fcntl

DEFAULT = dict(schema=1, sources={}, clients={}, ledger=None, memos=None,
               backup=None, semantic="off", automatic=True)
LIMIT = 512 * 1024
VAULT_LIMIT = 4 * 1024 * 1024
SOURCE_LIMIT = 2 * 1024 * 1024
BACKUP_FILES = ("config.json", "rules.md", "public.md", "experience.json")
CREDENTIAL = re.compile(
    r"(?i)(?:\b(?:sk|sf|ghp|xoxb)[-_][a-z0-9_-]{12,}|-----BEGIN [\w ]*PRIVATE KEY|"
    r"\bBearer\s+\S+|\b(?:api[_-]?key|password|access_token|token|authorization|secret)[\"']?\s*[:=]\s*\S+)")


class Problem(ValueError):
    """仅使用固定且可公开的错误说明。"""


def encode(value):
    return (json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise Problem("配置中出现重复字段")
    return result


def path(value):
    if not isinstance(value, str) or not value or "\0" in value:
        raise Problem("请使用绝对路径或 ~/ 开头的路径")
    p = Path(value).expanduser()
    if WINDOWS:
        winhost.check_path(p)
    if not p.is_absolute() or p.resolve() != p:
        raise Problem("路径需为真实绝对路径，不能穿过符号链接")
    return p


def file_limit(name):
    return {"memory.json": VAULT_LIMIT, "sources.json": SOURCE_LIMIT}.get(name, LIMIT)


def read(file, *, private=False):
    if WINDOWS:
        winhost.check_path(file)
        if private:
            winhost.check_private_file(file)
    if file.resolve() != file:
        raise Problem("拒绝读取符号链接")
    flags = os.O_BINARY if WINDOWS else os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(file, os.O_RDONLY | flags), "rb") as f:
        s = os.fstat(f.fileno())
        if not stat.S_ISREG(s.st_mode) or s.st_nlink != 1:
            raise Problem("仅允许独立普通文件")
        if private and not WINDOWS and (s.st_uid != os.getuid() or s.st_mode & 0o077):
            raise Problem("请检查配置属主和权限，文件仅允许本人读写")
        limit = file_limit(file.name) if private else LIMIT
        data = f.read(limit+1)
        if len(data) > limit:
            raise Problem("文件超限，记忆库最多 4 MiB，来源快照最多 2 MiB，其他单文件最多 512 KiB")
        return data


def atomic(file, data):
    if WINDOWS:
        winhost.check_path(file)
        if file.exists():
            winhost.check_private_file(file)
    if len(data) > file_limit(file.name) or file.is_symlink():
        raise Problem("目标不可写或数据超限")
    fd, name = tempfile.mkstemp(dir=file.parent)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(name, file)
    finally:
        Path(name).unlink(missing_ok=True)


@contextmanager
def locked(home, init=False, *, shared=False):
    if WINDOWS:
        winhost.ensure_private(home, create=init)
        with winhost.locked(home):
            yield
        return
    if init:
        home.mkdir(mode=0o700, parents=True, exist_ok=True)
    if not home.is_dir() or home.resolve() != home:
        raise Problem("找不到独立数据目录，请先执行 init")
    s = home.stat()
    if s.st_uid != os.getuid() or s.st_mode & 0o077:
        raise Problem("请使用本人拥有、权限为 0700 的独立目录")
    fd = os.open(home, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, (fcntl.LOCK_SH if shared else fcntl.LOCK_EX) | fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)


@contextmanager
def operation(home, command):
    """只读查询可与备份并行。目录共享锁阻止换配置，配置文件锁串行化备份回执。"""
    with locked(home, init=command=="init", shared=command in ("backup","doctor","search")):
        if command != "backup" or WINDOWS:
            yield
            return
        fd = os.open(home/"config.json", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.getuid():
                raise Problem("备份需要本人拥有的独立配置文件")
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            yield
        finally:
            os.close(fd)


def init(home):
    if (home / "config.json").exists():
        config(home)
        return dict(status="existing")
    if any(home.iterdir()):
        raise Problem("初始化仅接受空目录")
    for name, data in [("rules.md", b""), ("public.md", b""),
                       ("experience.json", encode([])), ("config.json", encode(DEFAULT))]:
        atomic(home / name, data)
    return dict(status="created", home=str(home))


def config(home):
    return _parse_config(home, read(home/"config.json", private=True))


def _parse_config(home, raw):
    c = json.loads(raw, object_pairs_hook=unique)
    if isinstance(c, dict):
        c.setdefault("automatic", False)
        if type(c["automatic"]) is not bool:
            raise Problem("automatic 仅接受布尔值")
    if (not isinstance(c, dict) or c.keys() - {"catalog", "archive_sources"} != DEFAULT.keys() or type(c["schema"]) is not int
            or c["schema"] != 1 or c["semantic"] not in ("off", "siliconflow-public")):
        raise Problem("配置字段或版本不受支持，请对照 init 生成的配置")
    sources, clients = c["sources"], c["clients"]
    if (not isinstance(sources, dict) or len(sources) > 128 or not isinstance(clients, dict)
            or clients.keys() - {"codex", "claude", "dsh", "antigravity", "wuno"}):
        raise Problem("请检查数据源数量、类型和客户端名")
    if type(c.get("archive_sources", False)) is not bool:
        raise Problem("archive_sources 仅接受布尔值")
    frozen = 0
    for alias, value in sources.items():
        if not re.fullmatch(r"[A-Za-z][\w-]{0,39}", alias):
            raise Problem("来源别名须以英文字母开头")
        if isinstance(value, str) and re.fullmatch("snapshot:[0-9a-f]{64}", value):
            frozen += 1
            continue
        p = path(value)
        if p.suffix.lower() != ".md" or p.is_relative_to(home):
            raise Problem("来源须为独立 Markdown 文件，别名以英文字母开头")
    if frozen and (not c.get("archive_sources") or frozen != len(sources)):
        raise Problem("快照来源和实时来源须分空间使用")
    for key in ("ledger", "memos"):
        if c[key] is not None:
            path(c[key])
    for value in clients.values():
        path(value)
    if "catalog" in c:
        validate_catalog(c["catalog"])
    b = c["backup"]
    if b is not None:
        if (not isinstance(b, dict) or b.keys() != {"volume", "uuid"} or
                not isinstance(b["uuid"], str) or not re.fullmatch(
                    r"[a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12}", b["uuid"])):
            raise Problem("备份需要挂载点和完整卷 UUID")
        path(b["volume"])
    return c


def clean(text):
    if CREDENTIAL.search(text) or any(ord(c) < 32 and c not in "\n\t\r" for c in text):
        raise Problem("内容疑似含凭据或控制字符，请先移除")
    return text


def validate_catalog(data):
    widths = {"entities": 4, "facts": 5, "relations": 5}
    if not isinstance(data, dict) or data.keys() != widths.keys():
        raise Problem("事实目录格式错误")
    names = set()
    for table, width in widths.items():
        rows = data[table]
        ids = set()
        if not isinstance(rows, list):
            raise Problem("事实目录缺少记录")
        for row in rows:
            if (not isinstance(row, list) or len(row) != width or type(row[0]) != int
                    or row[0] in ids or any(not isinstance(v, str) or not v.strip()
                                           for v in row[1:-1])
                    or row[-1] is not None and not isinstance(row[-1], str)):
                raise Problem("事实记录无效")
            ids.add(row[0])
            for value in row[1:]:
                clean(value or "")
            if table == "entities":
                if row[2] in names:
                    raise Problem("实体名称重复")
                names.add(row[2])
            elif row[1] not in names or table == "relations" and row[2] not in names:
                raise Problem("事实或关系指向未知实体")


def _frozen(c):
    return any(v.startswith("snapshot:") for v in c["sources"].values())


def _read_sources(c, raw):
    if type(raw) is not bytes or len(raw) > SOURCE_LIMIT:
        raise Problem("来源快照缺失或超过 2 MiB")
    texts = json.loads(raw.decode(), object_pairs_hook=unique)
    if not isinstance(texts, dict) or texts.keys() != c["sources"].keys():
        raise Problem("来源快照清单不匹配")
    docs = {}
    for alias, text in texts.items():
        if not isinstance(text, str) or len(text.encode()) > LIMIT:
            raise Problem("快照中的单份来源无效")
        sha = digest(text.encode())
        if c["sources"][alias] != "snapshot:" + sha:
            raise Problem("快照正文与来源摘要不符")
        docs[alias] = (sha, clean(text))
    return docs


def _portable(home, c):
    # 只保存同一轮检索允许的文本。还原副本不能沿原路径读取其他空间或自动外发。
    docs, failed = snapshot(home, c)
    if failed:
        raise Problem("部分来源不可用，已保留原有备份")
    texts = {alias: text for alias, (_, text) in docs.items()}
    raw = encode(texts)
    if len(raw) > SOURCE_LIMIT:
        raise Problem("来源快照超过 2 MiB，请分空间备份")
    config_copy = dict(c, clients={}, ledger=None, memos=None, backup=None, semantic="off",
                       sources={k: "snapshot:" + pair[0] for k, pair in docs.items()})
    return {"config.json": encode(config_copy), "sources.json": raw}


def validate_backup(home, files):
    """在加密或恢复前验证同一批字节，不将可解密等同于空间可用。"""
    if not isinstance(files, dict) or set(files) - {"memory.json","sources.json"} != set(BACKUP_FILES):
        raise Problem("快照文件清单无效")
    if "memory.json" in files:
        from .vault import validate
        validate(files["memory.json"])
    for name in BACKUP_FILES:
        raw = files[name]
        if type(raw) is not bytes or len(raw) > LIMIT:
            raise Problem(f"快照中的 {name} 类型错误或超过 512 KiB")
        try:
            if name == "config.json":
                cfg = _parse_config(home, raw)
                if cfg.get("archive_sources"):
                    if cfg["sources"] and not _frozen(cfg):
                        raise Problem("来源快照不可包含实时路径")
                    if any(cfg[key] for key in ("clients","ledger","memos","backup")) or cfg["semantic"]!="off":
                        raise Problem("来源快照不可自动接入其他空间")
                    _read_sources(cfg, files.get("sources.json"))
                elif "sources.json" in files:
                    raise Problem("未授权备份来源")
            elif name == "experience.json":
                _parse_experiences(raw)
            else:
                clean(raw.decode("utf-8"))
        except (ValueError, OSError, RuntimeError, TypeError, OverflowError):
            # 文件名来自固定清单。不要将原文、配置路径和解析异常写入输出。
            raise Problem(f"快照中的 {name} 不可用，请核对原文件或选择其他恢复点") from None


def backup_input(home):
    files = {k: read(home/k, private=k in ("config.json", "experience.json"))
             for k in BACKUP_FILES}
    try:
        files["memory.json"] = read(home/"memory.json", private=True)
    except FileNotFoundError:
        pass  # 旧版和未写入过的新空间没有这个文件。
    original = files["config.json"]
    c = _parse_config(home, original)
    if c.get("archive_sources"):
        files.update(_portable(home, c))
        if read(home/"config.json", private=True) != original:
            raise Problem("备份期间配置变化，请重试")
    validate_backup(home, files)
    fingerprint = digest(encode({k: digest(data) for k, data in files.items()}))
    return files, fingerprint


def snapshot(home, c):
    if _frozen(c):
        try:
            return _read_sources(c, read(home/"sources.json", private=True)), []
        except (OSError, ValueError, UnicodeError, RecursionError):
            return {}, list(c["sources"])
    docs, failed = {}, []
    for alias, value in c["sources"].items():
        try:
            raw = read(path(value))
            docs[alias] = (digest(raw), clean(raw.decode()))
        except (ValueError, OSError):
            failed.append(alias)
    return docs, failed


def experiences(home):
    return _parse_experiences(read(home/"experience.json", private=True))


def _parse_experiences(raw):
    rows = json.loads(raw, object_pairs_hook=unique)
    if not isinstance(rows, list):
        raise Problem("经验存储格式无效")
    ids = set()
    for row in rows:
        if (not isinstance(row, dict) or row.keys() != {"id", "source", "sha256", "lesson",
                "check", "status", "updated", "review"} or
                row["status"] not in ("pending", "accepted", "archived", "rejected") or
                not all(isinstance(row[k], str) for k in row if k != "updated") or
                not re.fullmatch("[0-9a-f]{24}", row["id"]) or row["id"] in ids or
                type(row["updated"]) is not int or
                row["status"] == "accepted" and not row["review"].strip()):
            raise Problem("经验记录不完整或重复")
        clean(row["lesson"] + "\n" + row["check"] + "\n" + row["review"])
        fields = {k:row[k] for k in ("source", "sha256", "lesson", "check")}
        if (not re.fullmatch("[0-9a-f]{64}", row["sha256"]) or
                digest(encode(fields))[:24] != row["id"]):
            raise Problem("经验内容与提交时不一致，请核对原始证据")
        ids.add(row["id"])
    return rows


def current(row, docs):
    return row["source"] in docs and docs[row["source"]][0] == row["sha256"]


def line(text):
    if not isinstance(text, str) or not 1 <= len(text.strip()) <= 320 or len(text.strip().splitlines()) != 1:
        raise Problem("请输入一条 1 到 320 字的脱敏结论或验证说明")
    return clean(text.strip())


def propose(home, docs, source, lesson, check):
    if source not in docs:
        raise Problem("来源未配置或当前不可读")
    fields = dict(source=source, sha256=docs[source][0], lesson=line(lesson), check=line(check))
    key = digest(encode(fields))[:24]
    rows = experiences(home)
    for r in rows:
        if r["id"] == key:
            return dict(id=key, status=r["status"])
    rows.append(dict(fields, id=key, updated=int(time.time()), status="pending", review=""))
    atomic(home/"experience.json", encode(rows))
    return dict(id=key, status="pending")


def review(home, docs, key, action, reason):
    rows = experiences(home)
    allowed = {"accepted": ("pending",), "rejected": ("pending",),
               "archived": ("accepted",), "pending": ("archived", "rejected")}
    for row in rows:
        if row["id"] == key and row["status"] in allowed[action]:
            if action == "accepted" and not current(row, docs):
                raise Problem("证据已过期，请基于当前来源重新提交")
            row.update(status=action, updated=int(time.time()), review=line(reason))
            atomic(home/"experience.json", encode(rows))
            return dict(id=key, status=action)
    raise Problem("未找到记录或状态不允许本次操作")


def corpus(home, c):
    docs, failed = snapshot(home, c)
    rows = experiences(home)
    blocks = [("rules.md", clean(read(home/"rules.md").decode())),
              ("public.md", clean(read(home/"public.md").decode()))]
    blocks.extend((alias, data[1]) for alias, data in docs.items())
    stale = 0
    for row in rows:
        if row["status"] in ("pending", "accepted") and not current(row, docs):
            stale += 1
        elif row["status"] == "accepted":
            blocks.append(("experience/" + row["id"] + "@" + row["source"], row["lesson"]))
    return blocks, dict(unavailable=failed, sources=len(docs),
                        lessons=dict(Counter(r["status"] for r in rows)), stale=stale)


def search(home, c, query, cloud=False, *, memory=True, budget=1800, limit=8, public_only=False):
    from .ranking import rank
    if not isinstance(query, str) or not query.strip() or len(query) > 512:
        raise Problem("请输入 1 到 512 字的查询")
    if type(budget) is not int or not 1 <= budget <= 8192 or type(limit) is not int or not 1 <= limit <= 20:
        raise Problem("正文预算应为 1 到 8192 字，返回条数应为 1 到 20")
    clean(query)
    if public_only:
        blocks = [("public.md", clean(read(home/"public.md").decode()))]
        health = {"unavailable": []}
        memory = False
    else:
        blocks, health = corpus(home, c)
    items = []
    if memory:
        from . import management, vault
        items = vault.view(home, management.evidence(home))["items"]
    mode, hints = "local", []
    if cloud:
        if c["semantic"] != "siliconflow-public":
            raise Problem("云端检索未开启")
        from .semantic import related
        try:
            hints = related(query, dict(blocks)["public.md"])
            mode = "siliconflow-public"
        except Exception:
            mode = "local-fallback"
    hits = rank(query, blocks, items, semantic=hints, budget=budget, limit=limit)
    result = dict(mode=mode, hits=hits, unavailable=health["unavailable"],
                  characters=sum(len(hit["text"]) for hit in hits), budget=budget)
    if mode == "siliconflow-public":
        result["semantic"] = [{k:v for k,v in h.items() if k!="text"} for h in hints]
    return result
