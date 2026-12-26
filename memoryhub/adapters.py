"""只读、按需、仅元数据。统计结果不含正文、标题、标识符或路径。"""
from contextlib import closing, contextmanager
import os
from pathlib import Path
import re
import sqlite3
import time

_ERRORS = (OSError, sqlite3.Error, ValueError, TypeError, OverflowError, RuntimeError)
_UUID = re.compile(r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}", re.I)


def _check(path):
    if os.name == "nt":
        from .winhost import check_path
        check_path(path)
    if not path.is_absolute() or path.resolve() != path:
        raise ValueError("需要无符号链接的绝对路径")
    return path.stat()


def _identity(path):
    st = _check(path)
    return st.st_dev, st.st_ino, st.st_mtime_ns, st.st_size


@contextmanager
def _database(path, *tables):
    """有 WAL 时只使用已有的共享索引。单文件库如有并发变化则作废结果。"""
    before = _identity(path)
    wal, shm, journal = (Path(str(path) + s) for s in ("-wal", "-shm", "-journal"))
    if not path.is_file() or journal.exists() or journal.is_symlink():
        raise ValueError()
    for item in (wal, shm):
        if item.is_symlink() or (item.exists() and not item.is_file()):
            raise ValueError()
    live = wal.exists()
    if live != shm.exists():
        raise ValueError()
    suffix = "?mode=ro" if live else "?mode=ro&immutable=1"
    with closing(sqlite3.connect(path.as_uri() + suffix, uri=True, timeout=0.25)) as db:
        deadline = time.monotonic() + 4
        db.set_progress_handler(lambda: int(time.monotonic() > deadline), 10000)
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA temp_store=MEMORY")
        db.execute("BEGIN")
        # 拒绝用同名视图或虚拟表从不相关的表中投影数据。
        actual = {row[1] for row in db.execute("PRAGMA main.table_list") if row[2] == "table"}
        if not actual.issuperset(tables):
            raise ValueError()
        yield db
    after = _identity(path)
    if (after[:2] != before[:2] or wal.exists() != live or journal.exists()
            or (not live and before != after)):
        raise ValueError()


def _files(root, depth, pattern):
    """仅在固定深度列目录，不打开会话文件。"""
    _check(root)
    if os.name == "nt":
        def walk_windows(folder, remaining):
            before = _identity(folder)
            with os.scandir(folder) as entries:
                for item in entries:
                    if item.name.startswith("."):
                        continue
                    meta = item.stat(follow_symlinks=False)
                    if meta.st_file_attributes & 0x400:
                        continue
                    p = folder/item.name
                    if remaining and item.is_dir(follow_symlinks=False):
                        yield from walk_windows(p, remaining - 1)
                    elif not remaining and pattern.fullmatch(item.name) and item.is_file(follow_symlinks=False):
                        yield p, meta.st_mtime
            if _identity(folder) != before:
                raise ValueError()
        yield from walk_windows(root, depth)
        return

    def walk(parent_fd, folder, remaining):
        # 通过已打开的父目录定位下一层，防止检查后被替换为跨目录链接。
        flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
        fd = os.open(folder if parent_fd is None else folder.name, flags, dir_fd=parent_fd)
        try:
            with os.scandir(fd) as entries:
                for entry in entries:
                    if entry.name.startswith(".") or entry.is_symlink():
                        continue
                    if remaining:
                        if entry.is_dir(follow_symlinks=False):
                            yield from walk(fd, folder / entry.name, remaining - 1)
                    elif pattern.fullmatch(entry.name) and entry.is_file(follow_symlinks=False):
                        yield folder / entry.name, entry.stat(follow_symlinks=False).st_mtime
        finally:
            os.close(fd)

    if os.scandir not in os.supports_fd or os.open not in os.supports_dir_fd:
        raise ValueError()
    yield from walk(None, root, depth)


def _stats(stamps, now):
    count = week = month = 0
    latest = None
    valid = True
    for stamp in stamps:
        count += 1
        if type(stamp) not in (int, float) or not 0 < stamp <= now + 60:
            valid = False
            continue
        week += stamp >= now - 7 * 86400
        month += stamp >= now - 30 * 86400
        latest = max(latest or 0, int(stamp))
    return dict(count=count, d7=week if valid else None, d30=month if valid else None,
                latest=latest if valid else None)


def _codex(root, now):
    files = [p for p, _ in _files(root, 0, re.compile(r"state_[0-9]+\.sqlite"))]
    if not files:
        raise FileNotFoundError()
    if len(files) != 1:
        raise ValueError()  # 多份迁移库时不猜测实际归属
    with _database(files[0], "threads", "thread_spawn_edges") as db:
        count, archived, invalid = db.execute("""
            SELECT count(*), count(CASE WHEN archived=1 THEN 1 END),
                   count(CASE WHEN archived IS NULL OR archived NOT IN (0,1) THEN 1 END)
            FROM threads
        """).fetchone()
        if invalid:
            raise ValueError()
        rows = db.execute("""
            SELECT updated_at FROM threads t WHERE archived=0 AND agent_path IS NULL
            AND attached_thread_parent_id IS NULL
            AND NOT (CASE WHEN json_valid(source)
                     THEN json_type(source,'$.subagent') IS NOT NULL OR source='"subagent"'
                     ELSE coalesce(source,'')='subagent' END)
            AND NOT EXISTS (SELECT 1 FROM thread_spawn_edges e WHERE e.child_thread_id=t.id)
        """)
        summary = _stats((stamp for stamp, in rows), now)
    return dict(summary, archived=archived, children=count - archived - summary["count"])


def _antigravity(root, now):
    local = {p.stem.lower() for p, _ in _files(root / "conversations", 0, re.compile(r".+\.db"))
             if _UUID.fullmatch(p.stem)}
    with _database(root / "conversation_summaries.db", "conversation_summaries") as db:
        rows = db.execute("""
            SELECT conversation_id, CAST(strftime('%s',last_user_input_time) AS INTEGER),
                   coalesce(parent_conversation_id,'')<>''
            FROM conversation_summaries
        """)
        timestamps = []
        seen = set()
        for cid, stamp, child in rows:
            if not isinstance(cid, str) or cid.lower() not in local:
                continue  # 共享索引中，只有本客户端保存的文件可计入
            if cid.lower() in seen:
                raise ValueError()
            seen.add(cid.lower())
            if not child:
                timestamps.append(stamp)
        if seen != local:
            raise ValueError()
    return dict(_stats(timestamps, now), children=len(local) - len(timestamps))


def _dsh(root, now):
    times = {}
    pattern = re.compile(r"session\.v[0-9]+\.jsonl\.zstd")
    for path, stamp in _files(root / "sessions", 2, pattern):
        times[path.parent] = max(times.get(path.parent, 0), stamp)
    return _stats(times.values(), now)


def _claude(root, now):
    files = _files(root / "projects", 1, re.compile(r".+\.jsonl"))
    return _stats((stamp for _, stamp in files), now)


def _wuno(root, now):
    folder = root / "sessions"
    _check(folder)
    if os.name == "nt":
        with os.scandir(folder) as children:
            count = sum(1 for e in children if e.name.startswith("session-")
                        and e.is_dir(follow_symlinks=False)
                        and not (e.stat(follow_symlinks=False).st_file_attributes & 0x400))
        return dict(workspaces=count, count=None, latest=None, d7=None, d30=None)
    fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        with os.scandir(fd) as children:
            local = sum(1 for item in children if item.name.startswith("session-")
                        and item.is_dir(follow_symlinks=False))
        return dict(workspaces=local, count=None, latest=None, d7=None, d30=None)
    finally:
        os.close(fd)


_CLIENTS = {
    "wuno": (_wuno, "仅统计本地执行目录，云端会话数未知"),
    "codex": (_codex, "未归档顶层线程，按更新时间"),
    "claude": (_claude, "项目顶层记录文件，按修改时间"),
    "dsh": (_dsh, "会话目录，含 Worker，按记录修改时间"),
    "antigravity": (_antigravity, "本地保存的顶层会话，按最后用户输入时间"),
}


def _status(exc):
    return "missing" if isinstance(exc, FileNotFoundError) else "unknown"


def sessions(clients: dict[str, Path]) -> dict:
    """传入各客户端自己的数据根，仅汇报已选择的支持项，各项不可相加。"""
    result = {}
    now = int(time.time())
    for name, (reader, unit) in _CLIENTS.items():
        if not isinstance(clients, dict) or name not in clients:
            continue
        try:
            details = reader(Path(clients[name]), now)
            result[name] = dict(details, status="ok", unit=unit)
        except _ERRORS as exc:
            result[name] = dict(status=_status(exc), unit=unit, count=None, d7=None,
                                d30=None, latest=None)
    return result


def _tokens(value):
    return type(value) is int and value >= 0


def compare(direct, main, worker) -> dict:
    """只比较同任务同验收口径的手工配对样本，包括重试和返工。"""
    if not all(_tokens(v) for v in (direct, main, worker)):
        return dict(main_savings=None, net_savings=None)
    return dict(main_savings=direct - main, net_savings=direct - main - worker)


def usage(ledger: Path) -> dict:
    """读取已按尝试去重的 Worker 台账。reported_total 只汇总有报告的行。"""
    result = dict(attempts=0, identified=0, retries=0, failed=0, missing=0,
                  inconsistent=0, total_unknown=0, input=0, output=0,
                  cache_read=0, cache_write=0, reported_total=0)
    try:
        with _database(Path(ledger), "usage") as db:
            n, unique, identified = db.execute("""
                SELECT count(*), count(DISTINCT id), count(DISTINCT nullif(session,''))
                FROM usage
            """).fetchone()
            if n != unique:
                raise ValueError()
            result.update(attempts=n, identified=identified)
            rows = db.execute("SELECT retry,failed,inp,out,cached,written,total FROM usage")
            for retry, failed, inp, out, cached, written, total in rows:
                if retry not in (0, 1) or failed not in (0, 1):
                    raise ValueError()
                result["retries"] += int(retry)
                result["failed"] += int(failed)
                values = (inp, out, cached, written)
                if not all(_tokens(v) for v in values):
                    result["missing"] += 1
                    continue
                for key, value in zip(("input", "output", "cache_read", "cache_write"), values):
                    result[key] += value
                if _tokens(total):
                    result["reported_total"] += total
                    result["inconsistent"] += int(total != sum(values))
                else:
                    result["total_unknown"] += 1
        if n == result["missing"]:
            for key in ("input", "output", "cache_read", "cache_write"):
                result[key] = None
        if n == result["missing"] + result["total_unknown"]:
            result["reported_total"] = None
        return dict(result, status="ok", net_savings=None)
    except _ERRORS as exc:
        return dict.fromkeys(result) | dict(status=_status(exc), net_savings=None)


def memos(root: Path) -> dict:
    """仅检查插件目录下的存量归属与外键。运行和真实召回须另行验证。"""
    try:
        with _database(Path(root) / "data" / "memos.db", "traces") as db:
            traces, unsafe = db.execute("""
                SELECT count(*), count(CASE WHEN share_scope IS NOT 'private'
                    OR lower(trim(coalesce(owner_agent_kind,''))) IN ('','unknown')
                    OR lower(trim(coalesce(owner_profile_id,''))) IN ('','unknown')
                    THEN 1 END)
                FROM traces
            """).fetchone()
            namespaces = db.execute("""
                SELECT count(*) FROM (SELECT 1 FROM traces
                    GROUP BY owner_agent_kind,owner_profile_id)
            """).fetchone()[0]
            broken = sum(1 for _ in db.execute("PRAGMA foreign_key_check"))
            # 旧插件的检索日志可能没有真实归属。只计结构化元数据，不读请求或响应。
            searches = unattributed = None
            if any(row[1:3] == ("api_logs", "table") for row in db.execute("PRAGMA main.table_list")):
                columns = {row[1] for row in db.execute("PRAGMA table_info(api_logs)")}
                if {"owner_agent_kind", "owner_profile_id", "tool_name"} <= columns:
                    searches, unattributed = db.execute("""
                        SELECT count(*), count(CASE WHEN
                            lower(trim(coalesce(owner_agent_kind,''))) IN ('','unknown')
                            OR lower(trim(coalesce(owner_profile_id,''))) IN ('','unknown')
                            THEN 1 END)
                        FROM api_logs WHERE tool_name='memos_search'
                    """).fetchone()
        return dict(status="error" if unsafe or broken else "ok", traces=traces,
                    namespaces=namespaces, unsafe_rows=unsafe, foreign_key_errors=broken,
                    searches=searches, unattributed_searches=unattributed,
                    runtime="unverified", auto_recall="unverified")
    except _ERRORS as exc:
        return dict(status=_status(exc), traces=None, namespaces=None, unsafe_rows=None,
                    foreign_key_errors=None, searches=None, unattributed_searches=None,
                    runtime="unverified", auto_recall="unverified")
