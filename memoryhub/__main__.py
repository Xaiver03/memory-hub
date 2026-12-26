import argparse
import json
import os
import plistlib
import shutil
from pathlib import Path
import sys
import time

from . import VERSION, adapters, clients, core, service


class StrictParser(argparse.ArgumentParser):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, allow_abbrev=False, **kwargs)

    def error(self, message):
        self.exit(2, "参数有误，请用 --help 查看完整选项\n")


def parser():
    p = StrictParser(prog="memory-hub", description="个人记忆中枢")
    p.add_argument("--version", action="version", version=VERSION)
    p.add_argument("--home", default=os.getenv("MEMORY_HUB_HOME", "~/.memory-hub"))
    sub = p.add_subparsers(dest="cmd", required=True)
    for name, desc in [("init", "初始化"), ("doctor", "分项自检"), ("dashboard", "生成本地状态页"),
                       ("lessons", "查看候选和证据"), ("checkpoint", "创建本机加密恢复点"), ("backup", "加密并尝试回写")]:
        sub.add_parser(name, help=desc)
    sub.add_parser("backup-agent", help="生成 macOS 自动回写配置，不启用")
    search = sub.add_parser("search", help="检索本机，公开资料可单独选择语义检索")
    search.add_argument("query")
    search.add_argument("--budget", type=int, default=1800)
    search.add_argument("--limit", type=int, default=8)
    sub.add_parser("memories",help="查看版本、冲突和待审记忆")
    sub.add_parser("manage",help="从标准输入接收一个记忆管理 JSON 请求")
    sub.add_parser("export",help="仅向标准输出导出当前生效的自研记忆")
    sub.add_parser("collect", help="按空间设置处理一次收件箱")
    sub.add_parser("tray", help="启动可选桌面菜单，按需打开工作台和看板")
    web = sub.add_parser("workbench", help="在本机打开临时记忆管理工作台")
    web.add_argument("--open", action="store_true", help="自动打开默认浏览器")
    web.add_argument("--idle", type=int, default=900, help="无操作退出秒数，默认 900")
    search.add_argument("--cloud", action="store_true", help="向硅基流动发送查询与 public.md")
    for name in ("plan", "sync", "undo"):
        command = sub.add_parser(name, help={"plan": "预览", "sync": "同步项目规则",
                                   "undo": "撤回最近一次同步"}[name])
        command.add_argument("project")
        if name == "sync":
            command.add_argument("--revision", help="只写入该次 plan 预览的变更")
    config = sub.add_parser("hook-config", help="生成 Codex 和 Claude Code 项目召回设置，不安装")
    config.add_argument("project")
    config.add_argument("--memory", action="store_true", help="只召回本次授权的已采纳记忆")
    hook = sub.add_parser("hook", help="仅处理已绑定目录的 UserPromptSubmit")
    hook.add_argument("project")
    hook.add_argument("binding")
    mode = hook.add_mutually_exclusive_group()
    mode.add_argument("--memory",action="store_true")
    mode.add_argument("--live",action="store_true")
    for name, label in (("connect","连接"),("disconnect","断开")):
        link = sub.add_parser(name,help=label+"指定项目的自动召回")
        link.add_argument("client", choices=["codex","claude"])
        link.add_argument("project")
    sub.add_parser("compare-ledger", help="用实际台账核对 Worker 用量").add_argument("file")
    mcp = sub.add_parser("mcp", help="默认仅提供统计")
    mcp.add_argument("--memory",action="store_true",help="额外授权读取当前生效的自研记忆")
    sub.add_parser("collect-worker", help="从指定脱敏来源提取 Worker 待审经验").add_argument("source")
    access = mcp.add_mutually_exclusive_group()
    access.add_argument("--overview-only", action="store_true", help="仅提供状态和会话概览")
    access.add_argument("--full", action="store_true", help="授权本客户端检索本地共享内容")
    s = sub.add_parser("propose", help="登记脱敏经验")
    s.add_argument("source")
    s.add_argument("lesson")
    s.add_argument("--check", required=True)
    r = sub.add_parser("review", help="采纳、拒绝、归档或重新送审")
    r.add_argument("key")
    r.add_argument("action", choices=["accepted", "rejected", "archived", "pending"])
    r.add_argument("--reason", required=True)
    sub.add_parser("compare", help="对照直接执行、派工后主模型、Worker 用量").add_argument(
        "tokens", type=int, nargs=3)
    sub.add_parser("compare-file", help="对照同条件的脱敏样本").add_argument("file")
    sub.add_parser("candidates", help="只读预览待复核 Worker，不修改会话").add_argument(
        "--days", type=int, default=30)
    restore = sub.add_parser("restore", help="解密到全新目录")
    restore.add_argument("archive")
    restore.add_argument("destination")
    return p


def dispatch(home, a):
    cmd = a.cmd
    if cmd == "init":
        result = core.init(home)
        if result["status"] == "created":
            (home/"inbox").mkdir(mode=0o700, exist_ok=True)
        return result
    if cmd == "backup" and os.name == "nt":
        raise core.Problem("Windows 暂未提供可验证外置卷的加密备份，未写入任何备份")
    if cmd in ("connect", "disconnect"):
        from .connect import configure
        return configure(home, core.path(a.project), Path(sys.argv[0]).absolute(), a.client,
                         remove=cmd=="disconnect")
    if cmd == "collect":
        from .automatic import scan
        return scan(home)
    if cmd == "compare-file":
        from .worker import compare_file
        return compare_file(core.path(a.file))
    if cmd in ("memories", "manage", "export"):
        from .management import execute
        if cmd == "manage":
            raw = sys.stdin.buffer.read(core.LIMIT+1)
            if len(raw)>core.LIMIT:
                raise core.Problem("请求超过 512 KiB")
            req = json.loads(raw.decode(),object_pairs_hook=core.unique)
        else:
            req = dict(op="list" if cmd=="memories" else "export")
        return execute(home,req)
    if cmd == "hook-config":
        from .recall import settings
        return settings(home, core.path(a.project), Path(sys.argv[0]).absolute(), memory=a.memory)
    if cmd == "restore":
        destination = core.path(a.destination)
        if destination.exists():
            raise core.Problem("恢复目标已存在，请指定尚不存在的新目录")
        if os.name == "nt":
            from .winbackup import restore
            return restore(core.path(a.archive), core.path(a.destination))
        from .backup import restore
        return restore(home, core.path(a.archive), core.path(a.destination))
    if cmd == "undo":
        try:
            return clients.undo(core.path(a.project), home)
        except (OSError, ValueError):
            raise core.Problem("无法安全撤回，请检查同步后的手工改动、权限及原空间的恢复记录") from None
    c = core.config(home)
    if a.cmd == "collect-worker":
        from .worker import collect
        return collect(home, a.source)
    if cmd == "checkpoint":
        if os.name == "nt":
            from .winbackup import checkpoint
        else:
            from .backup import checkpoint
        return checkpoint(home, core.backup_input(home)[0])
    if cmd == "compare-ledger":
        from .worker import compare_ledger
        if not c["ledger"]:
            raise core.Problem("请先配置 Worker 台账")
        return compare_ledger(core.path(a.file), core.path(c["ledger"]))
    if cmd == "candidates":
        from .worker import candidates
        if not c["ledger"] or not c["clients"].get("dsh"):
            raise core.Problem("请先配置 Worker 台账和 DSH 数据目录")
        return candidates(core.path(c["ledger"]), core.path(c["clients"]["dsh"]), a.days)
    if cmd == "backup-agent":
        if sys.platform != "darwin":
            raise core.Problem("此命令只生成 macOS 用户启动任务")
        program = Path(sys.argv[0]).absolute()
        if not c["backup"] or program.suffix != ".pyz" or not program.is_file():
            raise core.Problem("请先配置备份并使用已安装的 pyz 生成任务")
        binaries = [shutil.which(tool) for tool in ("age", "age-keygen")]
        if not all(v and os.path.isabs(v) for v in binaries):
            raise core.Problem("请安装 age 和 age-keygen")
        dirs = list(dict.fromkeys(str(Path(v).parent) for v in binaries))
        label = "local.memory-hub.backup"
        job = dict(Label=label, StartOnMount=True, StartInterval=900, RunAtLoad=True,
                   ProgramArguments=[sys.executable, "-I", str(program), "--home", str(home), "backup"],
                   EnvironmentVariables={"PATH": ":".join(dirs + ["/usr/bin", "/bin"])})
        out = home / (label + ".plist")
        core.atomic(out, plistlib.dumps(job))
        return dict(status="generated", file=str(out))
    if cmd == "doctor":
        return service.status(home, c)
    if cmd == "dashboard":
        from .dashboard import render
        target = home / "status.html"
        core.atomic(target, render(service.status(home, c, overview=True)).encode())
        return dict(snapshot=str(target))
    if cmd == "search":
        return core.search(home, c, a.query, a.cloud, budget=a.budget, limit=a.limit)
    if cmd in ("plan", "sync"):
        rules = core.clean(core.read(home/"rules.md").decode())
        try:
            if cmd == "plan":
                return clients.plan(core.path(a.project), rules, home)
            return clients.sync(core.path(a.project), rules, home, a.revision)
        except clients.StalePreview:
            raise core.Problem("预览已变化，请重新执行 plan 后再同步") from None
        except (ValueError, OSError):
            raise core.Problem("同步受阻，请检查路径、托管区、特殊权限、扩展属性、规则内容及中断记录") from None
    if cmd == "compare":
        return adapters.compare(*a.tokens)
    if cmd == "backup":
        from .backup import backup
        b = c["backup"]
        if not b:
            raise core.Problem("请先配置备份挂载点和卷 UUID")
        files, fingerprint = core.backup_input(home)
        stamp = dict(target=core.digest(core.encode(b)), at=int(time.time()), fingerprint=fingerprint)
        record = home/"last-backup.json"
        core.atomic(record, core.encode(dict(stamp, pending=1, verified=False)))
        result = backup(home, core.path(b["volume"]), b["uuid"], files)
        core.atomic(record, core.encode(dict(stamp, **result)))
        return result
    docs, _ = core.snapshot(home, c)
    if cmd == "propose":
        return core.propose(home, docs, a.source, a.lesson, a.check)
    if cmd == "review":
        return core.review(home, docs, a.key, a.action, a.reason)
    if cmd == "lessons":
        return [dict(r, current=core.current(r, docs)) for r in core.experiences(home)]
    raise core.Problem("未知命令")


def main():
    os.umask(0o077)
    if os.name == "nt":
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    a = parser().parse_args()
    if a.cmd == "hook":
        from .recall import respond
        return respond(a, sys.stdin.buffer, sys.stdout.buffer)
    try:
        home = core.path(a.home)
        if a.cmd == "mcp":
            if a.memory and not a.full:
                raise core.Problem("开放记忆检索需同时指定 --full 和 --memory")
            return service.serve(home, a.full, memory=a.memory, overview=a.overview_only)
        if a.cmd == "tray":
            from .desktop import run
            from .automatic import running
            with running(home):
                return run(home)
        if a.cmd == "workbench":
            from .workbench import serve
            from .automatic import running
            with running(home):
                return serve(home, a.idle, a.open)
        with core.operation(home, a.cmd):
            result = dispatch(home, a)
        sys.stdout.buffer.write(core.encode(result))
        return 1 if a.cmd == "doctor" and result["attention"] else 0
    except Exception as exc:
        msg = str(exc) if isinstance(exc, core.Problem) else "操作未完成，请检查文件格式、权限、依赖和并发占用"
        print(json.dumps({"error": msg}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
