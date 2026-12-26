"""在持有写锁时合并专用收件箱。显式送审、人工决定和冲突不自动覆盖。"""
from collections import defaultdict
from contextlib import contextmanager
import threading
import time

from . import core, management, vault

_REASON = "自动采纳：来源唯一，未发现冲突"


def merge(home, docs, entries, *, revision=None, manual=False):
    data, state, current = vault._read(home)
    if revision is not None and revision != current:
        raise core.Problem("记忆版本已变化，请刷新后重新核对")
    now = int(time.time())
    old = vault._project(state, docs, now)
    previous = defaultdict(list)
    groups = defaultdict(dict)
    skipped = added = accepted = 0
    for row in old.values():
        previous[vault._norm(row["topic"])].append(row)
    forgotten = set(data["forgotten"])
    for entry in entries:
        try:
            fields = vault._fields(entry, docs)
            if fields["expires"] and fields["expires"] <= now:
                raise core.Problem("到期时间须在未来")
            if vault._fact(fields) in forgotten:
                raise core.Problem("该内容已遗忘")
        except core.Problem:
            if manual:
                raise
            skipped += 1
            continue
        groups[vault._norm(fields["topic"])][vault._identity(fields)] = fields

    for topic, group in groups.items():
        history = previous[topic]
        active = next((r for r in history if r["status"] == "accepted"), None)
        for key, fields in group.items():
            if key in old:
                continue
            # 同一来源只可续接系统自己采纳的版本。人手改过、拒绝或归档过的主题保留人工决定。
            follow = (active and not manual and active["source"] == fields["source"]
                      and active["updated"] <= now and all(
                          r["status"] in ("accepted", "superseded") and
                          r["reason"] == _REASON and r["source"] == fields["source"]
                          for r in history))
            data["entries"].append(dict(fields, id=key, created=now))
            added += 1
            if len(group) == 1 and (not history or follow):
                data["events"].append(dict(id=key, action="accept", at=now, reason=_REASON,
                                           replace=active["id"] if active else None))
                accepted += 1
    if added:
        current = vault._write(home, data, current, reserve=4096)
    return dict(added=added, accepted=accepted, pending=added-accepted,
                skipped=skipped, revision=current)


def scan(home):
    if not core.config(home).get("automatic"):
        return dict(enabled=False)
    docs = management.evidence(home)
    entries = []
    skipped = 0
    for alias, file in sorted(management.inbox(home).items()):
        # 外部派工桥接器使用 worker- 前缀明确送审。
        if alias.startswith("inbox:worker-"):
            continue
        try:
            rows = management.extract(alias, docs[alias])
            if core.digest(core.read(file)) != docs[alias][0]:
                raise core.Problem("来源已变化")
            entries.extend(rows)
        except (KeyError, OSError, ValueError):
            skipped += 1
    result = merge(home, docs, entries)
    result.update(enabled=True, skipped_files=skipped)
    return result


@contextmanager
def running(home):
    stop = threading.Event()

    def tick():
        try:
            with core.locked(home):
                scan(home)
        except (OSError, ValueError):
            # 并发占用或文件不合法时保留现有库，下轮再试。
            pass

    def loop():
        while not stop.wait(15):
            tick()

    tick()
    thread = threading.Thread(target=loop, daemon=True)
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join()
