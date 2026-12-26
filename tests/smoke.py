"""以最终 pyz 走通独立目录、两个 MCP 权限、规则与密文恢复。仅合成数据。"""
import hashlib
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile


def require(value, label):
    if not value:
        raise RuntimeError(label)


def exercise(app):
    version = subprocess.check_output([sys.executable, "-I", str(app), "--version"],
                                      timeout=20).decode().strip()
    with tempfile.TemporaryDirectory() as box:
        root = Path(box).resolve()
        home, project, isolated = root/"空间 甲", root/"测试 项目", root/"空间 乙"
        project.mkdir()
        env = {k:v for k,v in os.environ.items() if k.upper() in
               {"SYSTEMROOT", "WINDIR", "COMSPEC", "PATH", "PATHEXT", "LANG", "LC_ALL"}}
        env.update(HOME=str(root), USERPROFILE=str(root), TEMP=str(root), TMP=str(root),
                   TMPDIR=str(root), LOCALAPPDATA=str(root), APPDATA=str(root))

        def call(*args, folder=home, rpc=None, code=0):
            proc = subprocess.run([sys.executable, "-I", str(app), "--home", str(folder), *args],
                                  input=rpc or b"", env=env, cwd=root, capture_output=True, timeout=40)
            require(proc.returncode == code, args[0])
            if code:
                require(b"Traceback" not in proc.stderr and not proc.stdout, "error")
                return
            require(not proc.stderr, "warnings")
            return (list(map(json.loads, proc.stdout.splitlines())) if args[0]=="mcp" else json.loads(proc.stdout))

        token = "synthetic-case-71"
        call("init")
        call("init", folder=isolated)
        (home/"rules.md").write_bytes((token+"\n独立复查").encode())
        (project/"AGENTS.md").write_bytes(b"local\r\n")
        preview = call("plan", project)
        require(len(preview["changed"]) == 2, "plan")
        call("sync", project, "--revision", "invalid", code=2)
        call("sync", project, "--revision", preview["revision"])
        require(call("sync", project)["changed"] == [], "repeat")
        for name in ("AGENTS.md", "CLAUDE.md"):
            require(token.encode() in (project/name).read_bytes(), name)
        call("undo", project)
        require((project/"AGENTS.md").read_bytes() == b"local\r\n" and
                not (project/"CLAUDE.md").exists(), "undo")
        requests = [dict(method="initialize"), dict(method="tools/list"),
                    dict(method="tools/call",params=dict(name="search_memory",arguments={"query":token}))]
        stream = b"".join((json.dumps(dict(obj,jsonrpc="2.0",id=i))+"\n").encode()
                          for i,obj in enumerate(requests))
        for folder, flags, found in [(home, (), False), (isolated, ("--full",), False),
                                     (home, ("--full",), True)]:
            replies = call("mcp", *flags, folder=folder, rpc=stream)
            require(len(replies)==3 and len(replies[1]["result"]["tools"])==(5 if flags else 1),
                    "capability")
            last = replies[2]["result"]
            require(last["isError"] == (not flags) and (token in str(last)) == found, "scope")
        require(token not in Path(call("dashboard")["snapshot"]).read_text(encoding="utf8"), "html")
        if os.name != "nt":
            before = (home/"rules.md").read_bytes()
            (home/"rules.md").write_bytes(before + b"\n@recall glacier | ridge-37")
            hook = call("hook-config", project)["hooks"]["UserPromptSubmit"][0]["hooks"][0]
            args = shlex.split(hook["command"])
            require(args[:-1] == [sys.executable, "-I", "-B", str(app), "--home", str(home),
                                 "hook", str(project)], "hook launch")
            for cwd in [project, root]:
                payload = dict(hook_event_name="UserPromptSubmit", cwd=str(cwd),
                               session_id="synthetic", prompt="glacier")
                response = subprocess.run(args, cwd=cwd, input=json.dumps(payload).encode(),
                                          capture_output=True, env=env, timeout=15, check=True)
                require(not response.stderr and (b"ridge-37" in response.stdout) == (cwd == project)
                        and token.encode() not in response.stdout, "hook scope")
            (home/"rules.md").write_bytes(before)
        else:
            call("hook-config", project, code=2)
        def action(op,**kw):
            return call("manage",rpc=json.dumps(dict(op=op,**kw)).encode())
        state = call("memories")
        data = dict(topic="组件检查",text="frost-418 校验离线清单",source="manual")
        a = action("submit",revision=state["revision"],entries=[data])
        require(not call("search","frost-418")["hits"], "pending exposed")
        action("act",revision=a["revision"],id=a["ids"][0],action="accept",reason="复查合成样本")
        require(call("export")["items"][0]["text"]==data["text"],"verified export")
        point = call("checkpoint")
        archive = Path(point["archive"])
        require(point["verified"] and token.encode() not in archive.read_bytes(), "cipher")
        dest = root/"新目录"
        call("restore", archive, dest)
        call("restore", archive, dest, code=2)
        original = {k:(home/k).read_bytes() for k in
                    ["rules.md","public.md","experience.json","config.json","memory.json"]}
        require({f.name:f.read_bytes() for f in dest.iterdir()} == original, "restore")
        require(call("search","frost-418",folder=dest)["hits"][0]["id"]==a["ids"][0], "restored memory")
        require(call("search", token, folder=dest)["hits"][0]["line"] == 1, "restore search")
    return dict(version=version, sha256=hashlib.sha256(app.read_bytes()).hexdigest(),
                smoke="passed", mcp_profiles=2, isolation=True, restore_files=5,
                checkpoint=archive.suffix, cleaned=not root.exists())


if __name__ == "__main__":
    print(json.dumps(exercise(Path(sys.argv[1]).resolve())))
