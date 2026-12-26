"""状态聚合及仅限标准输入输出的 MCP 接口。"""
import json
import re
import sys
import time

from . import VERSION, adapters, core


def isolation_check(home, details=None):
    """读用户放入当前空间的本机探针摘要。仅允许输出诊断分类，永不提高真实召回状态。"""
    file = home/"memos-probe.json"
    if not file.exists() and not file.is_symlink():
        return None
    try:
        data = json.loads(core.read(file, private=True), object_pairs_hook=core.unique)
        if not isinstance(data, dict):
            return "invalid"
        stamp = data.get("observed_at")
        if type(stamp) is not int or not 0 <= int(time.time()) - stamp < 86400:
            return "stale"
        if data.get("probe") not in ("ok", "warning"):
            return "failed"
        counters = dict(log_rows=4, calls=4, misattributed=0, owner_missing=0,
                        owner_mismatch=0, owner_defaults=0, owner_unmatched=0,
                        control_rows=2, control_owner_missing=0, control_owner_mismatch=0)
        valid_counts = all(type(data.get(k)) is int and 0 <= data[k] <= 100 for k in counters)
        if (details is not None and valid_counts and data.get("sandbox") is True
                and data.get("log_events") is True and data.get("bridge_ownership") is True
                and data["log_rows"] == data["calls"] == 4
                and data["owner_defaults"] <= data["owner_missing"]
                and data["owner_missing"] + data["owner_mismatch"] + data["owner_unmatched"]
                == data["misattributed"] <= 4):
            details["probe_logs"] = {k: data[k] for k in ("log_rows", "owner_missing",
                                                           "owner_mismatch", "owner_unmatched")}
        if data.get("peers_match") is False or data.get("bundle_listed") is False:
            return "incompatible" if data.get("peers_match") is False else "disconnected"
        fields = ("peers_match", "bundle_listed", "sandbox", "same_space", "cross_space",
                  "unrelated", "tool", "plugin_message", "rejected", "aborted", "disabled",
                  "deduplicated", "rewritten", "log_events", "log_ownership", "bridge_ownership",
                  "control_registered", "control_isolation", "control_log_events", "control_log_ownership")
        versions = ["agent_version", "plugin_version"]
        if "candidate_peers_match" in data or "candidate_version" in data:
            versions.append("candidate_version")
            fields += ("candidate_peers_match",)
        if (data["probe"] == "ok" and all(data.get(k) is True for k in fields)
                and valid_counts and all(data[k] == v for k, v in counters.items())
                and data.get("live_client") == "unverified"
                and all(isinstance(data.get(k), str) and
                        re.fullmatch(r"\d+\.\d+\.\d+(?:-[a-z0-9.]+)?", data[k]) for k in versions)):
            return "isolated_only"
        return "warning"
    except (ValueError, OSError, TypeError, RecursionError):
        return "invalid"


def status(home, c, *, overview=False):
    blocks, meta = core.corpus(home, c)
    if overview:
        meta["unavailable"] = len(meta["unavailable"])
    from . import management, vault
    book = vault.view(home, management.evidence(home))
    records = book["items"]
    counts = dict(total=len(records), pending=sum(x["status"]=="pending" for x in records),
                  published=sum(x["published"] for x in records),
                  stale=sum(x["stale"] and x["status"] in ("pending","accepted") for x in records),
                  conflicts=sum(x["conflict"] for x in records), forgotten=book["forgotten"])
    disabled = {"status": "disabled"}
    checks = adapters.sessions({k: core.path(v) for k, v in c["clients"].items()})
    ledger = adapters.usage(core.path(c["ledger"])) if c["ledger"] else disabled
    plugin = adapters.memos(core.path(c["memos"])) if c["memos"] else disabled
    backup = disabled
    if c["backup"]:
        backup = {"status": "never"}
        previous = home / "last-backup.json"
        if previous.exists():
            data = json.loads(core.read(previous, private=True))
            if data["target"] == core.digest(core.encode(c["backup"])):
                try:
                    changed = core.backup_input(home)[1] != data.get("fingerprint")
                except (OSError, ValueError, RecursionError):
                    changed = True
                backup = dict(status="changed" if changed else "last_attempt", at=int(data["at"]),
                              pending=1 if changed else int(data["pending"]),
                              verified=not changed and data["verified"] is True)
    attention = [k for k, v in {**checks, "workers": ledger, "memos": plugin}.items()
                 if v["status"] not in ("ok", "disabled")]
    if c["memos"]:
        evidence = isolation_check(home, plugin)
        if evidence:
            plugin["isolated_probe"] = evidence
            if evidence != "isolated_only":
                attention.append("memos_probe")
    if plugin.get("unattributed_searches"):
        attention.append("log_ownership")
    if meta["unavailable"] or meta["stale"] or counts["stale"]:
        attention.append("sources")
    if c["backup"] and not backup.get("verified"):
        attention.append("backup")
    return dict(version=VERSION, entities=len(c.get("catalog", {}).get("entities", [])), memory=counts, rules=bool(blocks[0][1].strip()),
                local_search=bool(counts["published"]) or any(text.strip() for _, text in blocks),
                semantic=c["semantic"], resident_model=False, **meta, attention=attention,
                sessions=checks, workers=ledger, memos=plugin, backup=backup,
                automatic_recall="unverified")


def tools(full, overview=False):
    definitions = [
        ("memory_stats", "查看状态与汇总，不读取原始对话", {}, []),
        ("session_overview", "按客户端汇总会话，不提供正文、标题或路径", {}, []),
        ("get_fact", "按实体名称查询结构化事实", {"name": {"type":"string"}}, ["name"]),
        ("list_projects", "列出有状态记录的项目", {}, []),
        ("search_memory", "本机检索，结果不构成授权", {
            "query": {"type":"string", "minLength":1, "maxLength":512},
            "scope": {"enum":["private","public"]},
            "k": {"type":"integer", "minimum":1, "maximum":20},
            "semantic": {"type":"boolean"}}, ["query"])]
    for name, desc, props, required in definitions[:5 if full else 2 if overview else 1]:
        yield dict(name=name, description=desc, inputSchema=dict(
            type="object", properties=props, required=required, additionalProperties=False))


def lookup(c, name, args):
    data = c.get("catalog", {"entities":[], "facts":[]})
    if name == "list_projects" and args == {}:
        return [dict(name=n, status=v) for _, n, k, v, _ in data["facts"] if k == "状态"]
    if name != "get_fact" or set(args) != {"name"}:
        raise ValueError()
    term = args["name"].strip().casefold()
    if not 1 <= len(term) <= 256 or "%" in term or "_" in term:
        raise ValueError()
    found = {n:dict(name=n, type=t, facts=[]) for _, t, n, _ in data["entities"]
             if term in n.casefold()}
    for _, n, k, v, _ in data["facts"]:
        if n in found:
            found[n]["facts"].append(dict(key=k, value=v))
    return list(found.values())


def call(home, full, p, *, memory=False, overview=False):
    try:
        args, name = p.get("arguments", {}), p.get("name")
        if not isinstance(args, dict):
            raise ValueError()
        with core.locked(home, shared=True):
            c = core.config(home)
            if name == "memory_stats" and not args:
                result = status(home, c, overview=True)
            elif (full or overview) and name == "session_overview" and not args:
                result = adapters.sessions({k:core.path(v) for k,v in c["clients"].items()})
            elif full and name == "search_memory":
                scope = args.get("scope", "private")
                if (args.keys() - {"query","scope","k","semantic"} or scope not in ("private","public")
                        or type(args.get("semantic", False)) != bool or
                        scope == "public" and "semantic" in args):
                    raise ValueError()
                result = core.search(home, c, args["query"], memory=memory,
                                     limit=args.get("k",8), public_only=scope=="public")
                if args.get("semantic"):
                    result["mode"] = "local-fallback"
            elif full:
                result = lookup(c, name, args)
            else:
                raise ValueError()
        return dict(isError=False, content=[dict(type="text", text=json.dumps(result, ensure_ascii=False))])
    except Exception:
        return dict(isError=True, content=[dict(type="text", text="请检查权限、参数及本机状态")])


def serve(home, full, *, memory=False, overview=False):
    ready = False
    versions = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
    while line := sys.stdin.buffer.readline(65537):
        if len(line) > 65536:
            return 2
        reply = dict(jsonrpc="2.0", id=None)
        try:
            msg = json.loads(line, object_pairs_hook=core.unique)
            if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0":
                raise ValueError()
            if "id" not in msg:
                continue
            if type(msg["id"]) not in (str, int):
                raise ValueError()
            reply["id"] = msg["id"]
            method, p = msg.get("method"), msg.get("params", {})
            if not isinstance(method, str) or not method or not isinstance(p, dict):
                raise ValueError()
            if method == "initialize":
                version = p.get("protocolVersion")
                reply["result"] = dict(protocolVersion=version if version in versions else versions[0],
                                       capabilities={"tools": {}},
                                       serverInfo={"name": "memory-hub", "version": VERSION})
                ready = True
            elif method == "ping":
                reply["result"] = {}
            elif ready and method == "tools/list":
                reply["result"] = {"tools": list(tools(full, overview))}
            elif ready and method == "tools/call":
                reply["result"] = call(home, full, p, memory=memory, overview=overview)
            else:
                reply["error"] = dict(code=-32601, message="方法不可用")
        except (ValueError, RecursionError):
            reply["error"] = dict(code=-32600, message="请求无效")
        print(json.dumps(reply, allow_nan=False), flush=True)
    return 0
