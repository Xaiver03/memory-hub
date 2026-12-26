"""合成检索基准。所有分数与排序均使用固定的参考时间。"""
import unittest
from unittest.mock import patch

from memoryhub import core, ranking

NOW = 1_800_000_000


def item(name="a", **kw):
    data = dict(id=name*24, topic="加密归档", text="按季度验收归档", source="manual",
                sha256="a"*64, status="accepted", published=True, stale=False, expired=False,
                priority=3, updated=NOW, expires=0)
    return data | kw


class RankingTest(unittest.TestCase):
    def test_bilingual_retrieval_benchmark(self):
        blocks = [
            ("rules.md", "离线同步结束后再复核。\n部署前检查权限。"),
            ("public.md", "数据库版本回滚。\nRestore from an encrypted snapshot."),
            ("backup", "SSD 插入后回写备份。\n先复核备份再进行恢复。"),
            ("protocol", "Network reconnect policy for the WEBHOOK client."),
            ("kit", "Power off after the upload completes."),
            ("ledger", "核对 Worker 所有重试的实际用量。"),
        ]
        # 正例检查首位来源和行号，负例检查整个集合为空。
        cases = [
            ("离线同步", ("rules.md", 1)), ("如何检查部署权限", ("rules.md", 2)),
            ("数据库回滚", ("public.md", 1)), ("Encrypted RESTORE", ("public.md", 2)),
            ("ssd 备份", ("backup", 1)), ("备份恢复", ("backup", 2)),
            ("webhook NETWORK", ("protocol", 1)), ("upload Power", ("kit", 1)),
            ("Worker 用量", ("ledger", 1)), ("加密归档", ("memory/"+"a"*24+"@manual", 1)),
            ("数据库发票", None), ("webhook invoice", None), ("hook", None),
            ("天气预报", None), ("SSD 发票", None), ("invoice download", None),
        ]
        for query, expected in cases:
            with self.subTest(query=query):
                result = ranking.rank(query, blocks, [item()], now=NOW)
                got = (result[0]["source"], result[0]["line"]) if result else None
                self.assertEqual(got, expected)

    def test_version_and_scope_checks_precede_scoring(self):
        for flags in [dict(published=False), dict(published=1), dict(stale=True), dict(expired=True),
                      dict(status="rejected"), dict(status="pending"), dict(status="archived"),
                      dict(status="superseded"), dict(expires=NOW), dict(expires=NOW-1)]:
            with self.subTest(flags=flags):
                self.assertEqual(ranking.rank("验收", [], [item(**flags)], now=NOW), [])
        result, = ranking.rank("验收", [], [item(expires=NOW+1)], now=NOW)
        self.assertEqual(result["id"], "a"*24)
        self.assertEqual(result["sha256"], core.digest(result["text"].encode()))
        self.assertEqual(result["evidence_sha256"], "a"*64)

    def test_semantic_input_is_a_hint_for_exact_public_bytes_only(self):
        text = "夏天\n归档"
        blocks = [("handbook", text), ("public.md", text)]
        vector = dict(source="public.md", sha256=core.digest(text.encode()), line=1,
                      text="夏天", score=.94, ignored="do-not-copy")
        for changes in [dict(source="handbook"), dict(text="私人标记"), dict(sha256="a"*64),
                        dict(line=2), dict(line=True), dict(line=-1), dict(score=float("nan")),
                        dict(score=float("inf")), dict(score=.44), dict(score=True), dict(score=2)]:
            with self.subTest(changes=changes):
                self.assertEqual(ranking.rank("summer", blocks, [], semantic=[vector | changes]), [])
        self.assertEqual(ranking.rank("summer", blocks[:1], [], semantic=[vector]), [])
        only, = ranking.rank("summer", blocks, [], semantic=[vector])
        self.assertEqual((only["source"], only["match"]), ("public.md", "semantic"))
        self.assertNotIn("do-not-copy", repr(only))
        self.assertEqual(ranking.rank("夏天", blocks, [], semantic=[vector])[0]["match"], "hybrid")

    def test_order_freshness_priority_exactness_and_deduplication(self):
        older = item("b", text="版本检查准备", updated=NOW-17280000)
        newer = item("c", text="版本检查完成")
        important = item("d", text="版本检查通过", priority=5)
        loose = item("e", text="检查旧版本", priority=5)
        rows = [older, newer, important, loose]
        blocks = [("note", "检查版本\n版本检查通过\n版本检查通过"), ("clone", "版本检查准备")]
        result = ranking.rank("版本检查", blocks, rows, now=NOW)
        self.assertEqual([r["id"][0] for r in result], list("dcbe"))
        self.assertEqual(result[-1]["match"], "lexical")
        self.assertEqual(result, ranking.rank("版本检查", blocks, rows, now=NOW))
        chosen, = ranking.rank("版本检查", blocks[:1], [], now=NOW)
        self.assertEqual(chosen["line"], 2)

    def test_keep_original_match_when_clipping_twice(self):
        for text in ["x"*3000 + "归档", "ß"*3000 + "归档" + "x"*2000]:
            hit, = ranking.rank("归档", [("long", text)], [], budget=2)
            self.assertEqual(hit["text"], "归档")
        hit, = ranking.rank("季度", [], [item(topic="季度", text="首行"+"长"*480)], now=NOW, budget=2)
        self.assertEqual(hit["text"], "首行")

    def test_budget_caps_and_late_matches(self):
        blocks = [("many", "无关内容\n"*18000 + "X"*6000+"关键词"+"Y"*2100)]
        for i in range(30):
            blocks.append((str(i), f"第{i}行关键词"))
        for budget in (1, 10, 80, 640, 700, 8192):
            rows = ranking.rank("关键词", blocks, [], budget=budget, limit=3)
            self.assertLessEqual(sum(len(row["text"]) for row in rows), budget)
            self.assertLessEqual(len(rows), 3)
            self.assertTrue(all(0 < len(row["text"]) <= 640 for row in rows))
            self.assertEqual(rows[0]["line"], 18001)
            if budget >= 3:
                self.assertIn("关键词", rows[0]["text"])
        with patch("memoryhub.semantic.embeddings", side_effect=AssertionError("network")):
            self.assertEqual(len(ranking.rank("关键词", blocks, [], budget=8192)), 8)
        for kw in (dict(budget=True), dict(limit=0), dict(limit=21), dict(budget=8193), dict(budget=-1)):
            with self.assertRaises(core.Problem):
                ranking.rank("ok", [], [], **kw)
        for query in [None, "", " ", "X"*513, "password=not-public"]:
            with self.assertRaises(core.Problem):
                ranking.rank(query, [], [])
