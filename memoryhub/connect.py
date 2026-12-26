"""只合并本机用户指定的助手入口。项目身份由运行时再校验。"""
import json
import os
from pathlib import Path
import re
import shlex
import sys

from . import core, recall


def location(client):
    if client == "codex":
        folder = Path(os.environ.get("CODEX_HOME") or Path.home()/".codex")
        name = "hooks.json"
    elif client == "claude":
        folder = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home()/".claude")
        name = "settings.json"
    else:
        raise core.Problem("仅支持 codex 和 claude")
    return core.path(str(folder / name))


def command(app, home, project):
    if app.suffix != ".pyz" or not app.is_file() or app.resolve() != app:
        raise core.Problem("请使用已安装的程序")
    args = [sys.executable, "-I", "-B", str(app), "--home", str(home), "hook",
            str(project), recall.live_binding(home, project), "--live"]
    if os.name == "nt":
        if any(re.search(r'["%$!^&|<>\x00-\x1f`]', arg) for arg in args):
            raise core.Problem("该路径含命令行特殊字符，请选择普通本地目录")
        return " ".join('"'+arg.replace(chr(92), "/")+'"' if "/" in arg or chr(92) in arg else arg
                        for arg in args)
    return shlex.join(args)


def configure(home, project, app, client, remove=False):
    core.config(home)
    target = location(client)
    if not target.parent.is_dir():
        raise core.Problem("请先启动一次目标助手")
    if os.name == "nt":
        core.winhost.ensure_private(target.parent, create=False)
        if target.exists():
            core.winhost.check_private_file(target)
    else:
        info = target.parent.stat()
        if info.st_uid != os.getuid() or info.st_mode & 0o022:
            raise core.Problem("助手配置目录须归本人所有，且不可由其他用户写入")
    original = core.read(target) if target.exists() else None
    data = json.loads(original.decode(), object_pairs_hook=core.unique) if original is not None else {}
    if not isinstance(data, dict) or not isinstance(data.get("hooks", {}), dict):
        raise core.Problem("请检查助手配置格式")
    hooks = data.setdefault("hooks", {})
    groups = hooks.setdefault(recall.EVENT, [])
    if not isinstance(groups, list):
        raise core.Problem("请检查助手钩子格式")
    cmd = command(app, home, project)
    group = {"hooks":[{"type":"command", "command":cmd, "timeout":5}]}
    if remove:
        if group not in groups:
            return dict(status="absent")
        groups.remove(group)
        if not groups:
            hooks.pop(recall.EVENT)
        if not hooks:
            data.pop("hooks")
    elif group in groups:
        return dict(status="existing")
    else:
        groups.append(group)
    raw = (json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False)+"\n").encode()
    if original is not None:
        # 原件只留在该助手的配置目录，永不随记忆库备份或导出。
        backup = target.with_name(target.name+".before-hub-"+core.digest(original)[:16])
        if not backup.exists():
            core.atomic(backup, original)
        if core.read(backup, private=True) != original:
            raise core.Problem("助手配置备份不一致")
    if (core.read(target) if target.exists() else None) != original:
        raise core.Problem("助手配置发生变化，请重新操作")
    core.atomic(target, raw)
    return dict(status="disconnected" if remove else "connected", client=client)
