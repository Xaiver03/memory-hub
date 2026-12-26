"""共享记忆的候选和审核记录。调用者在整个读改写期间持有 core.locked。"""
from collections import Counter
import json
import re
import time
import unicodedata

from . import core

FILE = "memory.json"
_HASH = re.compile("[a-f0-9]{64}")
_ALIAS = re.compile(r"(?:inbox:)?[A-Za-z][\w-]{0,39}")
_FIELDS = {"topic", "text", "source", "sha256", "priority", "expires", "evidence"}
_INVALID = "记忆文件无效，请从可验证的备份恢复"
_STALE = "记忆版本已变化，请刷新后重新核对"
_MAX_TIME = 253402300799


def _require(valid, message=_INVALID):
    if not valid:
        raise core.Problem(message)


def _limit():
    return getattr(core, "VAULT_LIMIT", core.LIMIT)


def _line(value, size, *, optional=False):
    _require(isinstance(value, str) and value.isprintable() and len(value) <= size
             and (optional or value.strip()), "请核对单行内容、长度和必填字段")
    return core.clean(value.strip())


def _norm(value):
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def _hash(value):
    return core.digest(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                  allow_nan=False, separators=(",", ":")).encode())


def _fact(entry):
    return _hash([_norm(entry["topic"]), _norm(entry["text"])])


def _source_digest(source, docs):
    item = docs.get("manual" if source == "source:manual" else source)
    return item[0] if item else None


def _fields(entry, docs=None):
    _require(isinstance(entry, dict) and {"topic", "text", "source"} <= entry.keys() <= _FIELDS,
             "记忆字段缺失或存在未知字段")
    topic = _line(entry["topic"], 80)
    text = _line(entry["text"], 640)
    source = entry["source"]
    evidence = _line(entry.get("evidence", ""), 320, optional=True)
    _require(isinstance(source, str) and (source == "source:manual" or _ALIAS.fullmatch(source)),
             "来源名称无效")
    priority, expires = entry.get("priority", 3), entry.get("expires", 0)
    _require(type(priority) is int and 1 <= priority <= 5 and
             type(expires) is int and 0 <= expires <= _MAX_TIME, "请核对优先级和到期时间")
    if source == "manual":
        sha = _hash([topic, text, evidence])
    elif docs is not None:
        sha = _source_digest(source, docs)
    else:
        sha = entry.get("sha256")
    _require(isinstance(sha, str) and _HASH.fullmatch(sha) and entry.get("sha256", sha) == sha,
             "来源不可用或已变更，请重新核对")
    return dict(topic=topic, text=text, source=source, sha256=sha, priority=priority,
                expires=expires, evidence=evidence)


def _identity(fields):
    # 手工材料按规范化正文去重。外部文档有新版本时要求重新审核。
    signature = [_fact(fields), fields["source"], fields["priority"],
                 fields["expires"], fields["evidence"]]
    if fields["source"] != "manual":
        signature.append(fields["sha256"])
    return _hash(signature)[:24]


def _mark(row, status, at, reason):
    row.update(status=status, updated=at, reason=reason)
    row["history"].append(dict(status=status, at=at, reason=reason))


def _replay(data):
    """唯一的状态机。持久化原始提交和审核事件，生效状态每次从头推导。"""
    _require(isinstance(data, dict) and data.keys() == {"schema", "entries", "events", "forgotten"}
             and type(data["schema"]) is int and data["schema"] == 1)
    for field in ("entries", "events", "forgotten"):
        _require(isinstance(data[field], list))
    _require(all(isinstance(v, str) and _HASH.fullmatch(v) for v in data["forgotten"]))
    forgotten = set(data["forgotten"])
    _require(len(forgotten) == len(data["forgotten"]))
    rows, active, latest = {}, {}, Counter()
    versions = Counter()
    for entry in data["entries"]:
        _require(isinstance(entry, dict) and entry.keys() == _FIELDS | {"created", "id"})
        fields = {k: entry[k] for k in _FIELDS}
        _require(_fields(fields) == fields and _fact(fields) not in forgotten)
        key, created = entry["id"], entry["created"]
        _require(_identity(fields) == key and key not in rows and type(created) is int
                 and 0 <= created <= _MAX_TIME and (not entry["expires"] or entry["expires"] > created))
        topic = _norm(entry["topic"])
        versions[topic] += 1
        row = dict(entry, version=versions[topic], replaces=None, history=[])
        _mark(row, "pending", created, "")
        rows[key] = row

    for e in data["events"]:
        _require(isinstance(e, dict) and e.keys() == {"id", "action", "at", "reason", "replace"})
        row = rows.get(e["id"])
        at, reason, previous = e["at"], e["reason"], e["replace"]
        _require(row and type(at) is int and row["updated"] <= at <= _MAX_TIME
                 and _line(reason, 320) == reason)
        topic = _norm(row["topic"])
        if e["action"] == "accept":
            _require(row["status"] == "pending" and row["version"] > latest[topic]
                     and (not row["expires"] or at < row["expires"])
                     and previous == active.get(topic))
            if previous is not None:
                _require(at >= rows[previous]["updated"])
                _mark(rows[previous], "superseded", at, reason)
                row["replaces"] = previous
            active[topic] = row["id"]
            latest[topic] = row["version"]
            _mark(row, "accepted", at, reason)
        elif e["action"] == "reject":
            _require(previous is None and row["status"] == "pending")
            _mark(row, "rejected", at, reason)
        elif e["action"] == "archive":
            _require(previous is None and row["status"] == "accepted" and active.pop(topic) == row["id"])
            _mark(row, "archived", at, reason)
        else:
            raise core.Problem(_INVALID)
    return rows, active, latest


def _load(raw):
    try:
        _require(type(raw) is bytes and 0 < len(raw) <= _limit())
        data = json.loads(raw.decode(), object_pairs_hook=core.unique)
        _require(isinstance(data, dict))
        checksum = data.pop("checksum")
        _require(checksum == _hash(data))
        return data, _replay(data)
    except (ValueError, KeyError, TypeError, RuntimeError, OverflowError):
        raise core.Problem(_INVALID) from None


def validate(raw):
    """只接受结构、摘要及版本链一致的快照，不代替对来源正文的实时校验。"""
    return _load(raw)[0]


def _read(home):
    file = home / FILE
    try:
        file.lstat()
    except FileNotFoundError:
        empty = dict(schema=1, entries=[], events=[], forgotten=[])
        return empty, _replay(empty), core.digest(b"")
    raw = core.read(file, private=True)
    data, state = _load(raw)
    return data, state, core.digest(raw)


def _write(home, data, revision, *, reserve=0):
    raw = core.encode(dict(data, checksum=_hash(data)))
    _require(len(raw) + reserve <= _limit(), "记忆文件已接近容量上限，请先整理或另建空间")
    _replay(data)
    file = home / FILE
    try:
        file.lstat()
    except FileNotFoundError:
        current = core.digest(b"")
    else:
        current = core.digest(core.read(file, private=True))
    _require(revision == current, _STALE)
    core.atomic(file, raw)
    return core.digest(raw)


def _project(state, docs, now):
    rows, active, latest = state
    waiting = Counter(_norm(row["topic"]) for row in rows.values() if row["status"] == "pending")
    for row in rows.values():
        topic = _norm(row["topic"])
        stale = row["source"] != "manual" and _source_digest(row["source"], docs) != row["sha256"]
        expired = bool(row["expires"] and row["expires"] <= now)
        eligible = not (stale or expired)
        pending = row["status"] == "pending"
        row.update(active_id=active.get(topic), stale=stale, expired=expired,
                   conflict=pending and (topic in active or waiting[topic] > 1),
                   can_accept=pending and eligible and row["version"] > latest[topic],
                   published=row["status"] == "accepted" and eligible)
    return rows


def view(home, docs):
    data, state, revision = _read(home)
    rows = _project(state, docs, int(time.time()))
    return dict(revision=revision, items=list(rows.values()), forgotten=len(data["forgotten"]))


def submit(home, docs, entries, revision):
    """一个批次只提交一次。未知来源、过期或已遗忘的条目使整个批次失败。"""
    _require(isinstance(docs, dict) and isinstance(entries, list) and 1 <= len(entries) <= 100,
             "每次请提交 1 至 100 条记忆")
    data, state, current = _read(home)
    _require(current == revision, _STALE)
    now = int(time.time())
    forgotten = set(data["forgotten"])
    seen, ids = set(state[0]), []
    initial = len(seen)
    for entry in entries:
        fields = _fields(entry, docs)
        _require(not fields["expires"] or fields["expires"] > now, "到期时间须在未来")
        _require(_fact(fields) not in forgotten, "批次中存在已遗忘的记忆，未导入任何新条目")
        key = _identity(fields)
        if key not in ids:
            ids.append(key)
        if key not in seen:
            seen.add(key)
            data["entries"].append(dict(fields, id=key, created=now))
    added = len(seen) - initial
    if added:
        current = _write(home, data, current, reserve=4096)
    return dict(ids=ids, added=added, revision=current)


def act(home, docs, key, action, revision, reason, replace=None):
    """只允许显式审核。过期、被取代、已拒绝和已归档的版本均不回退生效。"""
    data, state, current = _read(home)
    _require(current == revision, _STALE)
    _require(isinstance(docs, dict) and isinstance(key, str) and key in state[0], "记忆不存在")
    reason = _line(reason, 320)
    now = int(time.time())
    row = _project(state, docs, now)[key]
    _require(action == "accept" or replace is None, "仅采纳时可指定取代版本")
    if action == "forget":
        topic = _norm(row["topic"])
        removed = {r["id"] for r in data["entries"] if _norm(r["topic"]) == topic}
        marks = {_fact(r) for r in data["entries"] if r["id"] in removed}
        data["forgotten"] = sorted(set(data["forgotten"]) | marks)
        for field in ("entries", "events"):
            data[field] = [r for r in data[field] if r["id"] not in removed]
        return dict(id=key, action=action, status="forgotten", removed=len(removed),
                    revision=_write(home, data, revision))

    if action == "accept":
        _require(row["can_accept"], "仅可采纳来源有效、未过期且版本可用的待审条目")
        _require(replace == row["active_id"], "同主题已有采纳记录，请核对后明确指定要取代的版本")
        status = "accepted"
    elif action == "reject" and row["status"] == "pending":
        status = "rejected"
    elif action == "archive" and row["status"] == "accepted":
        status = "archived"
    else:
        raise core.Problem("当前状态不允许此操作")
    data["events"].append(dict(id=key, action=action, at=now, reason=reason, replace=replace))
    return dict(id=key, action=action, status=status, revision=_write(home, data, revision))


def edit(home, docs, key, changes, revision):
    """保留来源和版本链。旧提案移入历史与新候选写入在同一次原子提交中完成。"""
    data, state, current = _read(home)
    _require(current == revision, _STALE)
    _require(isinstance(key, str) and key in state[0], "记忆不存在")
    _require(isinstance(changes, dict) and changes and
             changes.keys() <= {"topic", "text", "evidence", "priority", "expires"}, "编辑字段不合法")
    now = int(time.time())
    old = _project(state, docs, now)[key]
    _require(old["status"] in ("pending", "accepted"), "请编辑当前版本")
    _require(not old["stale"], "来源已变化，请从原文件重新提取")
    values = {k: old[k] for k in _FIELDS if k != "sha256"}
    values.update(changes)
    fields = _fields(values, docs)
    if old["status"] == "accepted" or old["active_id"]:
        _require(fields["topic"] == old["topic"], "修改已有记忆时须保留原主题")
    _require(not fields["expires"] or fields["expires"] > now, "到期时间须在未来")
    _require(_fact(fields) not in data["forgotten"], "该内容已遗忘")
    new_id = _identity(fields)
    _require(new_id != key, "内容没有变化")
    _require(new_id not in state[0], "已有相同版本，请核对历史记录")
    if old["status"] == "pending":
        data["events"].append(dict(id=key, action="reject", at=now,
                                   reason="已编辑，原提案移入历史", replace=None))
    data["entries"].append(dict(fields, id=new_id, created=now))
    return dict(ids=[new_id], added=1, revision=_write(home, data, current, reserve=4096))
