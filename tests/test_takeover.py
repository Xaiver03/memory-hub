"""使用隔离空间验证旧客户端的授权范围与事实目录。"""
import json
from pathlib import Path
import tempfile
import unittest

from memoryhub import core, service


class Takeover(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()/"state"
        with core.locked(self.home, init=True):
            core.init(self.home)
        self.catalog = dict(entities=[[1,"项目","demo",None]],
                            facts=[[1,"demo","状态","private-canary","reference"]],
                            relations=[])
        self.cfg = dict(core.DEFAULT, catalog=self.catalog)
        core.atomic(self.home/"config.json", core.encode(self.cfg))

    def invoke(self, tool, **args):
        result = service.call(self.home, True, dict(name=tool, arguments=args))
        self.assertFalse(result["isError"])
        return json.loads(result["content"][0]["text"])

    def test_client_capabilities(self):
        self.assertEqual([len(list(service.tools(*pair))) for pair in
                          [(False,False),(False,True),(True,False)]], [1,2,5])
        for overview in (True, False):
            for name in ("get_fact","list_projects","search_memory"):
                self.assertTrue(service.call(self.home, False, {"name":name},
                                             overview=overview)["isError"])
            self.assertNotIn("private-canary", str(service.call(
                self.home, False, {"name":"memory_stats"}, overview=overview)))
        self.assertEqual(self.invoke("session_overview"), {})
        self.assertEqual(self.invoke("get_fact", name="DEMO")[0]["facts"][0]["value"],
                         self.invoke("list_projects")[0]["status"])
        self.assertEqual(self.invoke("get_fact",name="absent"), [])
        for name,args in [("get_fact",dict(name="%")),("list_projects",dict(limit=1)),
                          ("session_overview",dict(path=".")),("search_memory",dict(query="x",k=True)),
                          ("search_memory",dict(query="x",scope="public",semantic=True))]:
            self.assertTrue(service.call(self.home,True,dict(name=name,arguments=args))["isError"])

    def test_public_never_searches_private(self):
        core.atomic(self.home/"rules.md", b"private-canary")
        core.atomic(self.home/"public.md", b"public-test")
        self.assertFalse(self.invoke("search_memory",query="private-canary",scope="public")["hits"])
        self.assertTrue(self.invoke("search_memory",query="public-test",scope="public")["hits"])
        self.assertEqual(self.invoke("search_memory",query="private-canary",semantic=True)["mode"],
                         "local-fallback")

    def test_backup_and_missing_entity(self):
        files, _ = core.backup_input(self.home)
        core.validate_backup(self.home,files)
        self.catalog["entities"].clear()
        files["config.json"] = core.encode(self.cfg)
        with self.assertRaises(core.Problem):
            core.validate_backup(self.home,files)

    def test_live_sources_and_revocation(self):
        doc = self.home.parent/"rule.md"
        doc.write_bytes(b"initial-canary")
        self.cfg["sources"] = {"doc"+str(i):str(doc) for i in range(69)}
        core.atomic(self.home/"config.json", core.encode(self.cfg))
        self.assertEqual(self.invoke("memory_stats")["sources"],69)
        self.assertTrue(self.invoke("search_memory",query="initial-canary")["hits"])
        doc.write_bytes(b"replaced")
        self.assertFalse(self.invoke("search_memory",query="initial-canary")["hits"])

    def test_archived_sources_are_portable_and_do_not_reconnect(self):
        from memoryhub.__main__ import dispatch, parser
        import os
        import shutil
        if os.name != "nt" and not all(shutil.which(n) for n in ("age", "age-keygen")):
            self.skipTest("需要 age 和 age-keygen")
        doc = self.home.parent / "live.md"
        doc.write_bytes(b"first-snapshot\r\n")
        self.cfg.update(sources={"guide": str(doc)}, clients={"codex":str(self.home.parent)},
                        ledger=str(doc), memos=str(doc), semantic="siliconflow-public")
        core.atomic(self.home/"config.json", core.encode(self.cfg))
        self.assertNotIn("sources.json",core.backup_input(self.home)[0])
        self.cfg.update(archive_sources=True)
        core.atomic(self.home/"config.json", core.encode(self.cfg))
        files, before = core.backup_input(self.home)
        self.assertNotIn(str(doc),files["config.json"].decode())
        with core.locked(self.home):
            archive = dispatch(self.home,parser().parse_args(["checkpoint"]))["archive"]
        doc.write_bytes(b"second-snapshot")
        self.assertNotEqual(before,core.backup_input(self.home)[1])
        doc.rename(self.home.parent/"moved.md")
        with self.assertRaises(core.Problem):
            core.backup_input(self.home)
        other = self.home.parent/"recovered"
        with core.locked(self.home):
            dispatch(self.home,parser().parse_args(["restore",archive,str(other)]))
        restored = core.config(other)
        self.assertEqual(core.snapshot(other,restored),({"guide":(
            core.digest(b"first-snapshot\r\n"), "first-snapshot\r\n")},[]))
        self.assertEqual(core.backup_input(other)[1],before)
        for key in ("clients","memos","ledger","backup","semantic"):
            self.assertEqual(restored[key],core.DEFAULT[key])
        self.assertTrue(core.search(other,restored,"first-snapshot")["hits"])
        self.assertEqual(restored["catalog"], self.catalog)
        doc.write_bytes(b"second-snapshot")
        self.assertFalse(core.search(other,restored,"second-snapshot")["hits"])
        core.atomic(other/"sources.json", b'{"guide":"tampered"}')
        self.assertEqual(core.snapshot(other,restored),({},["guide"]))
        self.assertFalse(core.search(other,restored,"tampered")["hits"])
        with self.assertRaises(core.Problem):
            core.backup_input(other)

    def test_source_set_is_exact_and_bounded(self):
        doc = self.home.parent/"document.md"
        doc.write_bytes(b"verified")
        self.cfg.update(sources={"guide":str(doc)}, archive_sources=True)
        core.atomic(self.home/"config.json",core.encode(self.cfg))
        files,_ = core.backup_input(self.home)
        from memoryhub import winbackup
        for extra in ({},{"memory.json":b"fixture"}):
            self.assertEqual(winbackup._unpack(winbackup._pack(files|extra)),files|extra)
        for raw in (b"{}",b'{"guide":"changed"}',b'{"guide":"verified","guide":"verified"}',
                    b'{"guide":"verified","another":"v"}',bytes(core.SOURCE_LIMIT+1)):
            with self.assertRaises(core.Problem):
                core.validate_backup(self.home,files|{"sources.json":raw})
        with self.assertRaises(core.Problem):
            core.validate_backup(self.home,{k:v for k,v in files.items() if k!="sources.json"})
        with self.assertRaises(core.Problem):
            core.validate_backup(self.home,files|{"config.json":core.encode(self.cfg)})
        doc.write_bytes(b"password=synthetic-value")
        with self.assertRaises(core.Problem):
            core.backup_input(self.home)
        self.cfg["sources"] = {"doc"+str(i):str(doc) for i in range(4)}
        core.atomic(self.home/"config.json",core.encode(self.cfg))
        doc.write_bytes(b"x"*core.LIMIT)
        with self.assertRaises(core.Problem):
            core.backup_input(self.home)
