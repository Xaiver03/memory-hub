"""复核 Worker 元数据、比较用量，并从指定脱敏报告提交待审经验。不打开原始会话。"""
from collections import Counter, defaultdict
import json
from pathlib import Path
import re
import stat
import time

from . import adapters, core

_HASH = re.compile("[0-9a-f]{64}")
_RECORD = re.compile(r"session\.v[0-9]+\.jsonl\.zstd")
_LABEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")


def collect(home: Path, source: str) -> dict:
    """调用者持有空间锁。只提炼指定报告，复用工作台的来源、去重、遗忘及审核规则。"""
    from . import management, vault

    if not isinstance(source, str) or source not in (files := management.inbox(home)):
        raise core.Problem("请指定收件箱中的 Worker 来源，如 inbox:workerA")
    file = files[source]
    try:
        raw = core.read(file)
        pair = core.digest(raw), core.clean(raw.decode())
        entries = management.extract(source, pair)
        if any(row["evidence"].partition(" · ")[0].casefold() != "worker" for row in entries):
            raise core.Problem("Worker 报告混入其他类型的候选，请拆分后提交")
        docs = {source: pair}
        revision = vault.view(home, docs)["revision"]
        if core.read(file) != raw:
            raise core.Problem("Worker 报告已变化，请重新提炼")
    except (OSError, UnicodeError):
        raise core.Problem("无法读取 Worker 报告，请核对文件权限和 UTF-8 编码") from None
    return vault.submit(home, docs, entries, revision)


def _tokens(n):
    return type(n) is int and 0 <= n < 10**12


def _ledger(ledger):
    """相同会话的续跑、重试不能被裁成多个独立成功样本。"""
    reasons = {}
    anonymous = 0
    with adapters._database(ledger, "usage") as db:
        n, distinct = db.execute("SELECT count(*), count(DISTINCT id) FROM usage").fetchone()
        if n != distinct:
            raise ValueError()
        rows = db.execute("SELECT id,session,retry,failed,inp,out,cached,written,total FROM usage")
        for key, sid, retry, failed, *values in rows:
            if not isinstance(sid, str) or not _HASH.fullmatch(sid):
                anonymous += 1
                continue
            if sid in reasons:
                reason = "multiple"
            elif not isinstance(key, str) or not _HASH.fullmatch(key):
                reason = "invalid"
            elif type(retry) is not int or type(failed) is not int or retry or failed:
                reason = "retry_or_failure"
            elif (not all(_tokens(v) for v in values) or not values[-1]
                  or sum(values[:-1]) != values[-1]):
                reason = "usage"
            else:
                reason = None
            reasons[sid] = reason
    return reasons, anonymous


def _inspect(entries, cutoff):
    """只检查目录项、文件类型、单链接、长度与最后写入时间。"""
    if not entries:
        return "not_found"
    folders = {path.parent for path, _ in entries}
    if len(folders) != 1:
        return "ambiguous"
    folder = folders.pop()
    try:
        identity = adapters._identity(folder)
        scanned = {p.name for p, _ in entries}
        names = {item.name for item in folder.iterdir() if item.name.startswith("session.")}
        # DSH 会保留 session.lock。它的存在不代表活跃，最近改写则不进入队列。
        if "session.lock" in names:
            names.remove("session.lock")
            lock = (folder/"session.lock").lstat()
            if lock.st_nlink != 1:
                return "shared"
            if not stat.S_ISREG(lock.st_mode) or lock.st_mtime <= 0:
                return "unverified"
            if lock.st_mtime > cutoff:
                return "recent" if lock.st_mtime <= time.time() else "unverified"
        if names != scanned:
            return "unverified"
        size = 0
        latest = 0
        for path, stamp in entries:
            info = path.lstat()
            if info.st_nlink != 1:
                return "shared"
            if (not stat.S_ISREG(info.st_mode) or info.st_size <= 0
                    or info.st_mtime != stamp or not 0 < stamp <= cutoff):
                return "recent" if cutoff < stamp <= time.time() else "unverified"
            size += info.st_size
            latest = max(latest, stamp)
        if adapters._identity(folder) != identity:
            return "unverified"
        return dict(last_write=int(latest), compressed_bytes=size)
    except adapters._ERRORS:
        return "unverified"


def candidates(ledger: Path, dsh: Path, days: int = 30) -> dict:
    """时间门槛只决定复核顺序。活跃状态、人工续聊和验收都需另查。"""
    if type(days) is not int or not 1 <= days <= 36500:
        raise core.Problem("复核天数须为 1 至 36500 的整数")
    cutoff = int(time.time()) - days * 86400
    try:
        reasons, anonymous = _ledger(ledger)
        references = Counter(sid[:16] for sid in reasons)
        matched = defaultdict(list)
        for path, stamp in adapters._files(dsh/"sessions", 2, _RECORD):
            sid = core.digest(path.parent.name.encode())
            if sid in reasons and reasons[sid] is None:
                matched[sid].append((path, stamp))
    except adapters._ERRORS:
        raise core.Problem("无法复核，请检查 Worker 台账、DSH 目录与读取权限") from None

    items, excluded = [], Counter()
    for sid, reason in reasons.items():
        if references[sid[:16]] != 1:
            reason = "ambiguous"
        record = reason or _inspect(matched.get(sid), cutoff)
        if isinstance(record, str):
            excluded[record] += 1
        else:
            items.append(dict(reference=sid[:16], **record, acceptance="unverified",
                              activity="unverified"))
    items.sort(key=lambda r: (r["last_write"], r["reference"]))
    return dict(status="review_only", days=days, identified=len(reasons),
                unidentified_attempts=anonymous, excluded=dict(excluded),
                review_only=len(items), review_bytes=sum(r["compressed_bytes"] for r in items),
                candidates=items)


def _fields(obj, *names):
    if not isinstance(obj, dict) or obj.keys() != set(names):
        raise ValueError()


def _label(value):
    if not isinstance(value, str) or not _LABEL.fullmatch(value):
        raise ValueError()
    return value


def _sample_rows(data, schema):
    _fields(data, "schema", "pairs")
    samples = data["pairs"]
    if (type(data["schema"]) is not int or data["schema"] != schema or
            not isinstance(samples, list) or not samples):
        raise ValueError()
    pairs, runs = set(), set()
    for row in samples:
        _fields(row, "id", "direct", "delegated")
        key = _label(row["id"])
        if key in pairs:
            raise ValueError()
        pairs.add(key)
        baseline, trial = row["direct"], row["delegated"]
        common = ("scope", "check", "unit", "run", "accepted")
        _fields(baseline, *common, "tokens")
        _fields(trial, *common, "main", "attempts", "complete")
        for side in (baseline, trial):
            run = _label(side["run"])
            if run in runs or side["unit"] != "total_tokens" or side["accepted"] is not True:
                raise ValueError()
            runs.add(run)
        for attr in ("scope", "check"):
            if _label(baseline[attr]) != _label(trial[attr]):
                raise ValueError()
        costs = trial["attempts"]
        if (trial["complete"] is not True or not isinstance(costs, list) or not costs
                or not _tokens(baseline["tokens"]) or not baseline["tokens"]
                or not _tokens(trial["main"]) or not trial["main"]):
            raise ValueError()
    return samples


def _compare(samples):
    direct = main = worker = attempts = 0
    for row in samples:
        baseline, trial = row["direct"], row["delegated"]
        costs = trial["attempts"]
        if not all(_tokens(n) for n in costs) or not sum(costs):
            raise ValueError()
        direct += baseline["tokens"]
        main += trial["main"]
        worker += sum(costs)
        attempts += len(costs)
    return dict(status="paired", pairs=len(samples), direct=direct, main=main,
                worker=worker, attempts=attempts, **adapters.compare(direct, main, worker))


def _read_pairs(path, schema):
    if path.suffix.lower() != ".json":
        raise ValueError()
    return _sample_rows(json.loads(core.read(path), object_pairs_hook=core.unique), schema)


def compare_file(path: Path) -> dict:
    """成对样本由使用者提供。不能凭账本推测直接执行基线，不能静默丢弃无效对照。"""
    try:
        return _compare(_read_pairs(path, 1))
    except (ValueError, TypeError, OSError, OverflowError, RuntimeError):
        raise core.Problem("对照文件不完整、重复或口径不一致，请核对样本和全部尝试") from None


def _selected_attempts(ledger, requested):
    """在同一个只读快照中核对尝试唯一性，按会话检查是否遗漏续跑或重试。"""
    selected = {}
    owners = {}
    with adapters._database(ledger, "usage") as db:
        n, distinct = db.execute("SELECT count(*), count(DISTINCT id) FROM usage").fetchone()
        if n != distinct:
            raise ValueError()
        rows = db.execute("SELECT id,session,retry,failed,inp,out,cached,written,total FROM usage")
        for key, sid, retry, failed, *values in rows:
            if key not in requested:
                continue
            if (not isinstance(sid, str) or not _HASH.fullmatch(sid)
                    or owners.setdefault(sid, requested[key]) != requested[key]
                    or type(retry) is not int or retry not in (0, 1)
                    or type(failed) is not int or failed not in (0, 1)
                    or not all(_tokens(v) for v in values) or not values[-1]
                    or sum(values[:-1]) != values[-1]):
                raise ValueError()
            selected[key] = retry, failed, values[-1]
        if selected.keys() != requested.keys():
            raise ValueError()
        for key, sid in db.execute("SELECT id,session FROM usage"):
            if sid in owners and key not in selected:
                raise ValueError()
    return selected, len(owners)


def compare_ledger(path: Path, ledger: Path) -> dict:
    """按每条派工先初次、再重试的顺序计入台账用量。不同会话的关联由样本提供。"""
    try:
        samples = _read_pairs(path, 2)
        requested = {}
        for row in samples:
            for key in row["delegated"]["attempts"]:
                if not isinstance(key, str) or not _HASH.fullmatch(key) or key in requested:
                    raise ValueError()
                requested[key] = row["id"]
        selected, sessions = _selected_attempts(ledger, requested)
        failures = retries = 0
        for row in samples:
            costs = []
            previous_failed = 0
            for key in row["delegated"]["attempts"]:
                retry, failed, total = selected[key]
                if retry != previous_failed:
                    raise ValueError()
                previous_failed = failed
                retries += retry
                failures += failed
                costs.append(total)
            if previous_failed:
                raise ValueError()
            row["delegated"]["attempts"] = costs
        return _compare(samples) | dict(status="ledger_paired", sessions=sessions,
                                        retries=retries, failed=failures, worker_source="ledger",
                                        baseline_source="provided", main_source="provided",
                                        retry_link_source="provided")
    except adapters._ERRORS:
        raise core.Problem("配对或台账不完整，请核对任务、口径、全部尝试编号、重试顺序和用量") from None
