"""工作台与 CLI 共用的入口。仅从专用收件箱提炼，不把原始材料放进索引。"""
from pathlib import Path
import re

from . import core, vault

_NAME = re.compile(r"[A-Za-z][\w-]{0,39}\.md")
_LABEL = re.compile(r"^(?:[-*+]\s+)?(决策|经验|规则|偏好|Worker|验证结论)\s*[：:]\s*(.*)$", re.I)
_MAX_DOCS = 64


def inbox(home):
    folder = home/"inbox"
    if folder.is_symlink() or folder.resolve() != folder:
        raise core.Problem("收件箱不能使用链接")
    if not folder.exists():
        return {}
    if not folder.is_dir():
        raise core.Problem("收件箱应为独立目录")
    if core.WINDOWS:
        core.winhost.check_path(folder)
    sources = {}
    for file in folder.iterdir():
        if not _NAME.fullmatch(file.name):
            continue
        if len(sources) >= _MAX_DOCS:
            raise core.Problem("收件箱超过 64 个来源，请分空间管理")
        sources["inbox:"+file.stem] = file
    return sources


def evidence(home):
    # 只在核对时读取，来源不可用时仍可管理、遗忘既有记录。
    docs = {}
    for alias, path in inbox(home).items():
        try:
            raw = core.read(path)
            docs[alias] = (core.digest(raw), core.clean(raw.decode()))
        except (ValueError, OSError):
            continue
    return docs


def extract(alias, pair):
    sha, raw = pair
    rows = []
    seen = set()
    fence = heading = ""
    for n, line in enumerate(raw.splitlines(), 1):
        line = line.strip()
        if fence:
            if line.startswith(fence) and not line.strip(fence[0]):
                fence = ""
            continue
        if marker := re.match(r"^(?:`{3,}|~{3,})", line):
            fence = marker[0]
            continue
        if title := re.fullmatch(r"#{1,6}\s+(.+)", line):
            heading = title[1].strip()
            continue
        match = _LABEL.fullmatch(line)
        if not match:
            continue
        fields = [t.strip() for t in match[2].split("|")]
        if len(fields) == 1:
            fields.insert(0,heading)
        if len(fields) == 2:
            fields.append("")
        if (len(fields)!=3 or not fields[0] or not fields[1] or len(fields[0])>80 or
                len(fields[1])>640 or len(fields[2])>290 or not all(t.isprintable() for t in fields)
                or (match[1].casefold()=="worker" and not fields[2])):
            raise core.Problem(f"请核对第 {n} 行的主题、结论和验证依据，Worker 必须提供依据")
        topic, text, note = fields
        key = (match[1].casefold(), topic, text, note)
        if key in seen:
            continue
        seen.add(key)
        proof = f"{match[1]} · L{n}" + (f" · {note}" if note else "")
        rows.append(dict(topic=topic, text=text, source=alias, sha256=sha,
                         evidence=proof, priority=3, expires=0))
        if len(rows)>100:
            raise core.Problem("单次最多 100 条，请拆分材料")
    if not rows:
        raise core.Problem("没有可提炼的标记行，请按说明添加决策、经验或 Worker 结论")
    return rows


def _keys(obj, *names):
    if set(obj) != {"op", *names}:
        raise core.Problem("请求字段缺失或存在多余字段")


def execute(home: Path, request):
    """入口由调用者持有空间锁。只接受有限操作，不接受任意文件名和命令。"""
    if not isinstance(request, dict):
        raise core.Problem("请求格式无效")
    op = request.get("op")
    docs = evidence(home)
    if op in ("list", "export"):
        _keys(request)
        view = vault.view(home, docs)
        if op == "list":
            return dict(view, sources=sorted(inbox(home)), automatic=core.config(home)["automatic"])
        return dict(schema=1, revision=view["revision"], items=[
            {k:r[k] for k in ("id","version","topic","text","source","sha256","expires","priority")}
            for r in view["items"] if r["published"]])
    if op == "edit":
        _keys(request, "id", "changes", "revision")
        return vault.edit(home, docs, request["id"], request["changes"], request["revision"])
    if op in ("submit", "save"):
        _keys(request,"revision","entries")
        rows = request["entries"]
        if not isinstance(rows,list) or any(not isinstance(e,dict) or e.get("source")!="manual" for e in rows):
            raise core.Problem("手工提交只能使用 manual，外部材料请先预览")
        if op == "save" and core.config(home)["automatic"]:
            if len(rows) != 1:
                raise core.Problem("一次保存一条记忆")
            from .automatic import merge
            return merge(home, docs, rows, revision=request["revision"], manual=True)
        return vault.submit(home, docs, rows, request["revision"])
    if op in ("preview","import"):
        _keys(request,"source",*(("revision","proof") if op=="import" else ()))
        alias = request["source"]
        if not isinstance(alias,str) or alias not in docs:
            raise core.Problem("来源不可读，请核对收件箱、文件权限和敏感字段")
        rows = extract(alias, docs[alias])
        proof = core.digest(core.encode(rows))
        if op=="preview":
            return dict(entries=rows, source=alias, proof=proof, revision=vault.view(home,docs)["revision"])
        if proof != request["proof"]:
            raise core.Problem("材料已变化，请重新预览")
        return vault.submit(home,docs,rows,request["revision"])
    if op=="act":
        _keys(request,"id","revision","action","reason",*(("replace",) if "replace" in request else ()))
        return vault.act(home,docs,request["id"],request["action"],request["revision"],
                         request["reason"],request.get("replace"))
    raise core.Problem("不支持此操作")
