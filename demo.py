"""用隔离的合成订单规则演示审核、授权和来源变更。"""
import json
from pathlib import Path
import tempfile

from memoryhub import core, management, service


def run(home):
    with core.locked(home, init=True):
        core.init(home)
    folder = home / "inbox"
    folder.mkdir(mode=0o700)
    source = folder / "orders.md"
    topic = "订单号导入"
    rule = "订单号按文本读取，保留开头的零。"
    source.write_text(f"规则：{topic} | {rule} | 00123 导入后仍为 00123", encoding="utf8")

    def manage(op, **fields):
        with core.locked(home):
            return management.execute(home, dict(op=op, **fields))

    def check(stage, allow, expected):
        query = dict(name="search_memory", arguments={"query": topic})
        result = service.call(home, True, query, memory=allow)
        if result["isError"]:
            raise RuntimeError("检索调用失败")
        hits = json.loads(result["content"][0]["text"])["hits"]
        if [row["text"] for row in hits] != expected:
            raise RuntimeError(f"{stage}的结果与预期不符")
        print(f"{stage} → {len(hits)} 条", *expected)

    preview = manage("preview", source="inbox:orders")
    candidate = manage("import", source=preview["source"], proof=preview["proof"],
                       revision=preview["revision"])
    check("已提交，等待审核", True, [])
    manage("act", revision=candidate["revision"], id=candidate["ids"][0],
           action="accept", reason="演示中模拟人工核对 00123")
    check("已采纳，助手未获记忆权限", False, [])
    check("已采纳，助手已获记忆权限", True, [rule])
    source.write_text("订单格式正在调整，需重新核对。", encoding="utf8")
    check("来源文件已更新，旧结论失效", True, [])


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        run(Path(folder).resolve() / "demo")
    print("演示结束，临时空间已清理。")
