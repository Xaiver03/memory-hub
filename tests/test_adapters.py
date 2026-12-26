"""所有客户端和台账均使用临时、合成数据。"""
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from memoryhub import adapters as a

NOW = 1_800_000_000
DAY = 86400
SENTINEL = "private-fixture-omit"
WORKER = "CREATE TABLE usage(id,session,retry,failed,inp,out,cached,written,total);"


class Adapters(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        clock = patch.object(a.time, "time", return_value=NOW)
        clock.start()
        self.addCleanup(clock.stop)

    def file(self, name, days=0):
        p = self.root / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(SENTINEL.encode())
        os.utime(p, (NOW - days * DAY,) * 2)
        return p

    def db(self, name, script):
        p = self.root / name
        p.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(p)) as db:
            db.executescript(script)
        return p

    def safe(self, value):
        text = json.dumps(value)
        self.assertNotIn(str(self.root), text)
        self.assertNotIn(SENTINEL, text)
        return value

    def session(self, name):
        return self.safe(a.sessions({name: self.root}))[name]

    def test_codex_archive_subagents_edges_and_schema_version(self):
        self.db("state_10.sqlite", f"""
            CREATE TABLE threads(id,source,agent_path,attached_thread_parent_id,archived,updated_at,title);
            CREATE TABLE thread_spawn_edges(child_thread_id);
            INSERT INTO threads VALUES
                (1,'app',NULL,NULL,0,{NOW},'{SENTINEL}'),
                (2,'{{"subagent":{{}}}}',NULL,NULL,0,{NOW},''),
                (3,'app',NULL,NULL,0,{NOW},''),
                (4,'app',NULL,NULL,1,{NOW},''),
                (5,'app',NULL,'a',0,{NOW},''),
                (6,'app','x',NULL,0,{NOW},'');
            INSERT INTO thread_spawn_edges VALUES(3);
        """)
        row = self.session("codex")
        self.assertEqual((row["count"], row["children"], row["archived"]), (1, 4, 1))
        self.file("state_9.sqlite")
        self.assertEqual(self.session("codex")["status"], "unknown")

    def test_claude_counts_only_top_level_files(self):
        self.file(f"projects/x/{SENTINEL}.jsonl")
        self.file("projects/x/subagents/child.jsonl")
        other = self.file("elsewhere/file.jsonl")
        (self.root / "projects/x/link.jsonl").symlink_to(other)
        (self.root / "projects/link").symlink_to(other.parent)
        self.assertEqual(self.session("claude")["count"], 1)

    def test_dsh_revisions_and_date_boundaries_without_reading_files(self):
        for name, days in [("one/session.v1.jsonl.zstd", 31), ("one/session.v2.jsonl.zstd", 7),
                           ("two/session.v5.jsonl.zstd", 30), ("bad/session.vx.jsonl.zstd", 0)]:
            self.file(f"sessions/{SENTINEL}/{name}", days)
        with patch.object(Path, "open", side_effect=AssertionError):
            row = self.session("dsh")
        self.assertEqual((row["count"], row["d7"], row["d30"]), (2, 1, 2))

    def test_unknown_timestamp_never_fabricates_zero_recent_activity(self):
        self.file("projects/x/a.jsonl", -2)
        row = self.session("claude")
        self.assertEqual((row["count"], row["d7"], row["latest"]), (1, None, None))

    def test_antigravity_shared_index_and_missing_row(self):
        ids = [f"00000000-0000-0000-0000-{i:012d}" for i in range(4)]
        for cid in ids[:2]:
            self.file(f"conversations/{cid}.db")
        self.db("conversation_summaries.db", f"""
            CREATE TABLE conversation_summaries(conversation_id,last_user_input_time,parent_conversation_id,title);
            INSERT INTO conversation_summaries VALUES
                ('{ids[0]}','2027-01-15 08:00:00','','{SENTINEL}'),
                ('{ids[1]}','2027-01-15 08:00:00','{ids[0]}',''),
                ('{ids[2]}','2027-01-15 08:00:00','','');
        """)
        row = self.session("antigravity")
        self.assertEqual((row["count"], row["children"], row["d7"]), (1, 1, 1))
        self.file(f"conversations/{ids[3]}.db")
        self.assertEqual(self.session("antigravity")["status"], "unknown")

    def test_unknown_client_hidden_missing_and_bad_paths_are_distinct(self):
        rows = self.safe(a.sessions({SENTINEL: self.root, "dsh": self.root, "claude": None}))
        self.assertEqual(set(rows), {"dsh", "claude"})
        self.assertEqual((rows["dsh"]["status"], rows["claude"]["status"]), ("missing", "unknown"))
        self.assertIsNone(rows["dsh"]["count"])
        (self.root / "projects").symlink_to(self.root)
        self.assertEqual(self.session("claude")["status"], "unknown")

    def test_schema_changes_views_and_damaged_database_are_unknown(self):
        bad = self.file("state_5.sqlite")
        self.assertEqual(self.session("codex")["status"], "unknown")
        self.assertEqual(list(self.root.iterdir()), [bad])
        for i, sql in enumerate(["CREATE TABLE usage(id);", "CREATE VIEW usage AS SELECT 1 AS id;"]):
            p = self.db(f"ledger{i}", sql)
            self.assertEqual(a.usage(p)["status"], "unknown")
        self.db("data/memos.db", "CREATE TABLE traces(id);")
        self.assertEqual(a.memos(self.root)["status"], "unknown")

    def test_readonly_database_and_incomplete_wal(self):
        path = self.db("ledger", WORKER)
        with self.assertRaises(sqlite3.Error), a._database(path, "usage") as source:
            source.execute("DELETE FROM usage")
        self.file("ledger-wal")
        self.assertEqual(a.usage(path)["status"], "unknown")
        self.assertFalse((self.root / "ledger-shm").exists())

    def test_worker_totals_attempts_and_privacy(self):
        path = self.db("ledger", WORKER + f"""
            INSERT INTO usage VALUES
                ('a','{SENTINEL}',0,1,NULL,NULL,NULL,NULL,NULL),
                ('b','{SENTINEL}',1,0,1,2,3,4,10),
                ('c','other',0,0,1,2,3,4,9),
                ('d',NULL,0,0,1,2,3,4,NULL);
        """)
        row = self.safe(a.usage(path))
        self.assertEqual([row[k] for k in ("attempts", "identified", "failed", "retries",
                                          "missing", "total_unknown", "inconsistent", "reported_total")],
                         [4, 2, 1, 1, 1, 1, 1, 19])
        self.assertIsNone(row["net_savings"])

    def test_unknown_ledger_and_duplicate_ids_not_accepted(self):
        self.assertIsNone(a.usage(self.root / "absent")["attempts"])
        empty = self.db("empty", WORKER)
        self.assertIsNone(a.usage(empty)["reported_total"])
        rows = "INSERT INTO usage VALUES('a','s',0,0,1,2,3,4,10);"
        self.assertEqual(a.usage(self.db("bad", WORKER + rows * 2))["status"], "unknown")

    def test_counterfactual_refuses_missing_and_reports_negative(self):
        self.assertEqual(a.compare(5, 3, 4), {"main_savings": 2, "net_savings": -2})
        for value in [True, None, -1, 0.2, "3"]:
            self.assertIsNone(a.compare(5, 3, value)["net_savings"])

    def test_memos_metadata_is_not_recall_proof(self):
        self.assertEqual(a.memos(self.root)["status"], "missing")
        path = self.db("data/memos.db", f"""
            CREATE TABLE traces(owner_agent_kind,owner_profile_id,share_scope,body);
            INSERT INTO traces VALUES('agent','{SENTINEL}','private','{SENTINEL}');
        """)
        row = self.safe(a.memos(self.root))
        self.assertEqual((row["status"], row["traces"], row["namespaces"]), ("ok", 1, 1))
        self.assertEqual(row["auto_recall"], "unverified")
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("INSERT INTO traces VALUES('agent','other','shared','')")
            db.execute("INSERT INTO traces VALUES('agent',NULL,'private','')")
        row = self.safe(a.memos(self.root))
        self.assertEqual((row["status"], row["unsafe_rows"]), ("error", 2))
        self.assertEqual(row["runtime"], "unverified")

    def test_missing_log_ownership_and_unrelated_events(self):
        self.db("data/memos.db", f"""
            CREATE TABLE traces(owner_agent_kind,owner_profile_id,share_scope);
            CREATE TABLE api_logs(owner_agent_kind,owner_profile_id,tool_name,input_json);
            INSERT INTO api_logs VALUES('unknown','default','memos_search','{SENTINEL}'),
                ('worker','default','memos_search','{SENTINEL}'),
                ('unknown','default','other','{SENTINEL}');
        """)
        row = self.safe(a.memos(self.root))
        self.assertEqual((row["searches"], row["unattributed_searches"]), (2, 1))
        self.assertEqual(row["auto_recall"], "unverified")

    def test_wuno_workspaces_are_not_cloud_history(self):
        self.file("sessions/session-one/example")
        self.file("sessions/session-not-a-directory")
        (self.root/"sessions/session-link").symlink_to(self.root)
        row = self.session("wuno")
        self.assertEqual(row["workspaces"], 1)
        self.assertIsNone(row["count"])
