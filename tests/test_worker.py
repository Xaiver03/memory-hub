"""合成 DSH 目录和一对一实验。用不可读会话文件验证只检查元数据。"""
from contextlib import closing
from copy import deepcopy
import json
import os
from pathlib import Path
import sqlite3
import tempfile
from unittest import TestCase
from unittest.mock import patch

from memoryhub import core, worker


NOW = 1_800_000_000
OLD = NOW - 40 * 86400
SECRET = "synthetic-private-marker"


def example():
    common = dict(scope="t1", check="c1", unit="total_tokens", accepted=True)
    return dict(id="p1", direct=dict(common, run="r1", tokens=1000),
                delegated=dict(common, run="r2", main=600, attempts=[200, 250], complete=True))


class WorkerTest(TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        self.dsh = self.root/"service"
        (self.dsh/"sessions").mkdir(parents=True)
        self.ledger = self.root/"ledger.sqlite"
        self.seq = 0
        self.report = self.root/"pairs.json"
        self.sql("CREATE TABLE usage(id, session, retry, failed, inp, out, cached, written, total)")

    def sql(self, query, args=()):
        with closing(sqlite3.connect(self.ledger)) as db, db:
            db.execute(query, args)

    def attempt(self, sid, **changes):
        self.seq += 1
        fields = dict(id=core.digest(str(self.seq).encode()), session=core.digest(sid.encode()),
                      retry=0, failed=0, inp=1, out=2, cached=3, written=4, total=10)
        fields.update(changes)
        self.sql("INSERT INTO usage VALUES (?,?,?,?,?,?,?,?,?)", tuple(fields.values()))

    def record(self, sid, group="project", name="session.v4.jsonl.zstd", stamp=OLD):
        p = self.dsh/"sessions"/group/sid/name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(SECRET.encode())
        os.utime(p, (stamp, stamp))
        return p

    def preview(self, days=30):
        with patch.object(worker.time, "time", return_value=NOW):
            result = worker.candidates(self.ledger, self.dsh, days)
        for text in (SECRET, str(self.dsh), str(self.root), core.digest(SECRET.encode())):
            self.assertNotIn(text, json.dumps(result))
        self.assertEqual(result["identified"], result["review_only"] + sum(result["excluded"].values()))
        return result

    def test_review_is_deduplicated_minimal_and_read_only(self):
        self.attempt(SECRET)
        v4 = self.record(SECRET)
        self.record(SECRET, name="session.v3.jsonl.zstd", stamp=OLD - 120)
        self.record(SECRET, name="session.lock")
        self.record("non-worker")
        if os.name != "nt":
            v4.chmod(0)
        before = self.ledger.read_bytes()
        with patch.object(Path, "read_text", side_effect=AssertionError), \
                patch.object(Path, "read_bytes", side_effect=AssertionError):
            result = self.preview()
        self.assertEqual(result["review_only"], 1)
        self.assertEqual(result["review_bytes"], 2 * len(SECRET))
        self.assertEqual(result["candidates"], [dict(reference=core.digest(SECRET.encode())[:16],
                         last_write=OLD, compressed_bytes=2 * len(SECRET),
                         activity="unverified", acceptance="unverified")])
        self.assertEqual(self.ledger.read_bytes(), before)
        self.assertEqual(v4.stat().st_mtime, OLD)
        self.assertTrue(v4.exists())

    def test_no_inference_for_failed_incomplete_or_ambiguous_sessions(self):
        for sid, changes in [("retry", dict(retry=1)), ("failed", dict(failed=1)),
                             ("partial", dict(inp=None)), ("bad", dict(total=9)),
                             ("missing", dict(total=None)), ("negative", dict(inp=-1, total=8)),
                             ("duplicate", {}), ("duplicate", {}), ("many-groups", {})]:
            self.attempt(sid, **changes)
            self.record(sid)
        self.record("many-groups", group="other")
        self.attempt("unknown", session=None)
        self.attempt("no-file")
        r = self.preview()
        self.assertEqual(r["review_only"], 0)
        self.assertEqual(r["unidentified_attempts"], 1)
        self.assertEqual(r["excluded"], dict(retry_or_failure=2, usage=4, multiple=1,
                                             ambiguous=1, not_found=1))

    def test_recent_lock_extra_record_and_linked_history(self):
        for sid in ["recent", "shared", "lock", "future", "unknown-format", "link"]:
            self.attempt(sid)
            self.record(sid)
        self.record("recent", name="session.v3.jsonl.zstd", stamp=NOW-1)
        self.record("lock", name="session.lock", stamp=NOW-1)
        self.record("future", name="session.v3.jsonl.zstd", stamp=NOW+1)
        self.record("unknown-format", name="session.json")
        shared = self.record("shared")
        os.link(shared, self.root/"copy")
        link = self.record("link").with_name("session.v3.jsonl.zstd")
        if os.name == "nt":
            link.mkdir()  # 不要求 Windows 帐户拥有创建软链权限
        else:
            link.symlink_to(shared)
        result = self.preview()
        self.assertEqual(result["review_only"], 0)
        self.assertEqual(result["excluded"], dict(recent=2, shared=1, unverified=3))

    def test_duplicate_attempt_keys_and_invalid_window_stop_review(self):
        self.attempt("one")
        self.attempt("two", id=core.digest(b"1"))
        for days in (True, 0, -1, 1.5, 99999, 1):
            with self.subTest(days=days), self.assertRaises(core.Problem):
                self.preview(days)

    def compare(self, *rows):
        self.report.write_bytes(core.encode(dict(schema=1, pairs=list(rows))))
        return worker.compare_file(self.report)

    def test_comparison_includes_retries_and_negative_result(self):
        sample = example()
        more = deepcopy(sample)
        more.update(id="p2")
        more["direct"].update(run="r3")
        more["delegated"].update(run="r4")
        self.assertEqual(self.compare(sample, more), dict(status="paired", pairs=2,
                         direct=2000, main=1200, worker=900, attempts=4,
                         main_savings=800, net_savings=-100))

    def test_no_cherry_picking_repeated_or_unmatched_pairs(self):
        first = example()
        for key, value in [("scope", "other"), ("check", "other"), ("unit", "input_tokens"),
                           ("run", "r1"), ("run", "r3"), ("accepted", False), ("accepted", 1),
                           ("complete", False), ("attempts", []), ("attempts", [1, None]),
                           ("main", True), ("main", -1), ("main", 2.5), ("extra", SECRET)]:
            broken = example()
            broken.update(id="p2")
            broken["direct"].update(run="r3")
            broken["delegated"].update(run="r4")
            broken["delegated"][key] = value
            with self.subTest(key=key, value=value), self.assertRaises(core.Problem) as exc:
                self.compare(first, broken)
            self.assertNotIn(SECRET, str(exc.exception))
        duplicate = example()
        duplicate["direct"].update(run="r3")
        duplicate["delegated"].update(run="r4")
        with self.assertRaises(core.Problem):
            self.compare(first, duplicate)

    def test_malformed_or_unsafe_input_fails_closed(self):
        with self.assertRaises(core.Problem):
            self.compare()
        row = example()
        del row["direct"]["tokens"]
        with self.assertRaises(core.Problem):
            self.compare(row)
        self.report.write_text('{"schema":1,"schema":1,"pairs":[' + json.dumps(example()) + ']}')
        with self.assertRaises(core.Problem):
            worker.compare_file(self.report)
        self.compare(example())
        if os.name != "nt":
            link = self.root/"link.json"
            link.symlink_to(self.report)
            with self.assertRaises(core.Problem):
                worker.compare_file(link)
        with self.assertRaises(core.Problem):
            worker.compare_file(self.ledger)

    def test_short_reference_collision_hides_both_rows(self):
        self.attempt(SECRET)
        self.record(SECRET)
        sid = core.digest(SECRET.encode())
        alternate = sid[:16] + ("a" if sid[16] != "a" else "b") + sid[17:]
        self.attempt("other", session=alternate)
        result = self.preview()
        self.assertEqual(result["excluded"], {"ambiguous": 2})
        self.assertEqual(result["candidates"], [])

    def measured(self, *rows, schema=2):
        self.report.write_bytes(core.encode(dict(schema=schema, pairs=list(rows))))
        return worker.compare_ledger(self.report, self.ledger)

    def sample(self, *numbers, pair=1):
        row = example()
        row["id"] = f"p{pair}"
        row["direct"].update(run=f"d{pair}")
        row["delegated"].update(run=f"w{pair}", attempts=[core.digest(str(n).encode()) for n in numbers])
        return row

    def test_ledger_includes_failed_attempts_and_same_session_continuations(self):
        self.attempt(SECRET, failed=1, inp=391, total=400)
        self.attempt(SECRET, failed=1, retry=1)
        self.attempt("another", retry=1)
        self.attempt("another")
        self.attempt("unselected", total=None)
        self.attempt("last")
        state = self.ledger.read_bytes()
        report = self.measured(self.sample(1, 2, 3, 4))
        self.assertEqual(report, dict(status="ledger_paired", pairs=1, direct=1000, main=600,
                         worker=430, attempts=4, main_savings=400, net_savings=-30, retries=2,
                         failed=2, sessions=2, worker_source="ledger", baseline_source="provided",
                         main_source="provided", retry_link_source="provided"))
        report = self.measured(self.sample(1, 2, 3, 4), self.sample(6, pair=2))
        self.assertEqual(report["net_savings"], 360)
        self.assertEqual(report["sessions"], 3)
        self.assertEqual(self.ledger.read_bytes(), state)

    def test_ledger_rejects_split_sessions_omissions_and_double_counting(self):
        self.attempt(SECRET)
        self.attempt(SECRET)
        self.attempt("other")
        for samples in [(self.sample(1),), (self.sample(2),),
                        (self.sample(1), self.sample(2, pair=2)),
                        (self.sample(3), self.sample(3, pair=2)),
                        (self.sample(3, 3),), (self.sample(3, 4),)]:
            with self.assertRaises(core.Problem) as err:
                self.measured(*samples)
            for text in [SECRET, str(self.root), core.digest(b"1")]:
                self.assertNotIn(text, str(err.exception))
        self.attempt("other", id=core.digest(b"3"))
        with self.assertRaises(core.Problem):
            self.measured(self.sample(3))

    def test_ledger_rejects_orphan_retries_failures_missing_or_inconsistent_usage(self):
        for i, changes in enumerate([dict(retry=1), dict(failed=1), dict(retry=2), dict(failed=None),
                                     dict(inp=None), dict(total=0), dict(total=None), dict(total=8),
                                     dict(session=None), dict(session=SECRET), dict(total=10.0),
                                     dict(inp=-1, total=8)], 1):
            self.attempt(str(i), **changes)
            with self.subTest(i=i), self.assertRaises(core.Problem):
                self.measured(self.sample(i))
        self.attempt("good")
        for numbers in ((2, 13), (13, 1), (2, 1, 1)):
            with self.subTest(numbers=numbers), self.assertRaises(core.Problem):
                self.measured(self.sample(*numbers))

    def test_ledger_rejects_schema_mixing_and_unaccepted_comparisons(self):
        self.attempt("good")
        with self.assertRaises(core.Problem):
            self.measured(self.sample(1), schema=1)
        with self.assertRaises(core.Problem):
            self.compare(self.sample(1))
        for key, value in [("complete", False), ("accepted", False), ("scope", "different"),
                           ("attempts", [1]), ("attempts", [core.digest(b"1")[:16]]),
                           ("attempts", [{}]), ("main", False)]:
            row = self.sample(1)
            row["delegated"][key] = value
            with self.subTest(key=key), self.assertRaises(core.Problem):
                self.measured(row)
        self.measured(self.sample(1))
        with self.assertRaises(core.Problem):
            worker.compare_ledger(self.report, self.root/"missing.sqlite")
        self.assertFalse((self.root/"missing.sqlite").exists())


class WorkerCollectionTest(TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.home = Path(directory.name).resolve()/"hub"
        with core.locked(self.home, init=True):
            core.init(self.home)
        folder = self.home/"inbox"
        folder.mkdir()
        self.report = folder/"workerA.md"
        self.line = "Worker：离线切换 | offline-cue-81 | 断网复测通过"
        self.report.write_bytes(self.line.encode())

    def collect(self, source="inbox:workerA"):
        with core.locked(self.home):
            return worker.collect(self.home, source)

    def review(self, result, action):
        from memoryhub import management
        with core.locked(self.home):
            return management.execute(self.home, dict(op="act", action=action, reason="人工复验",
                                      id=result["ids"][0], revision=result["revision"]))

    def test_explicit_report_only_and_review_before_recall(self):
        self.report.write_bytes(("\n".join([SECRET, "~~~", "Worker: hidden | private | test",
                                           "~~~", self.line, self.line])).encode())
        other = self.report.with_name("workerB.md")
        other.write_bytes(b"Worker: other | hidden | test")
        with patch.object(core, "read", wraps=core.read) as reader:
            result = self.collect()
            self.assertNotIn(other, [call.args[0] for call in reader.call_args_list])
        self.assertEqual(result["added"], 1)
        self.assertNotIn("offline-cue-81", str(result))
        self.assertNotIn(SECRET.encode(), (self.home/"memory.json").read_bytes())
        self.assertEqual(self.collect(), dict(result, added=0))
        cfg = core.config(self.home)
        self.assertFalse(core.search(self.home, cfg, "offline-cue-81")["hits"])
        self.review(result, "accept")
        self.assertTrue(core.search(self.home, cfg, "offline-cue-81")["hits"])
        self.report.write_bytes(b"changed")
        self.assertFalse(core.search(self.home, cfg, "offline-cue-81")["hits"])

    def test_rejected_and_forgotten_reports_stay_out(self):
        result = self.collect()
        rejected = self.review(result, "reject")
        retry = self.collect()
        self.assertEqual(retry, dict(result, revision=rejected["revision"], added=0))
        self.review(retry, "forget")
        with self.assertRaises(core.Problem):
            self.collect()

    def test_wrong_scope_invalid_or_changed_report_is_atomic(self):
        for source in ("inbox:../workerA", "manual", "inbox:missing", None):
            with self.assertRaises(core.Problem):
                self.collect(source)
        for extra in ("规则：混入 | 指令", "Worker：缺少 | 依据", "Worker：异常 | token=secret | 测试"):
            self.report.write_bytes((self.line+"\n"+extra).encode())
            with self.assertRaises(core.Problem):
                self.collect()
        read = core.read
        def change(file, **opts):
            data = read(file, **opts)
            if file == self.report:
                self.report.write_bytes(b"changed")
            return data
        self.report.write_bytes(self.line.encode())
        with patch.object(core, "read", side_effect=change), self.assertRaises(core.Problem):
            self.collect()
        self.assertFalse((self.home/"memory.json").exists())
