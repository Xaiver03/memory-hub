"""只输出汇总，静态状态页无脚本、网络或应用链接。"""
from datetime import datetime
from html import escape


def render(info):
    def number(n):
        return f"{n:,}" if type(n) is int else "未知"

    def block(name, value, note):
        return f"<article><h2>{name}</h2><strong>{value}</strong><p>{note}</p></article>"

    sessions = info["sessions"]
    workers = info["workers"]
    memos = info["memos"]
    backup = info["backup"]
    state = {"ok": "已读取", "missing": "未找到", "unknown": "无法确认",
             "error": "存在异常", "disabled": "未接入", "never": "尚未执行", "changed": "内容有更新"}
    names = {"wuno": "WunoOS Cloud", "codex": "Codex", "dsh": "DeepSeek Harness", "claude": "Claude Code",
             "antigravity": "Antigravity"}
    def recent(v):
        if "workspaces" in v:
            return f'<div><b>{number(v["workspaces"])}</b><p>本地目录</p></div>'
        return f'<div><b>{number(v["d7"])}</b><p>近 7 天</p></div>'

    rows = "".join(
        f'<li><div><b>{names[k]}</b><p>{escape(v["unit"])}</p></div>'
        f'<div><b>{number(v["count"])}</b><p>{"云端" if "workspaces" in v else state[v["status"]]}</p></div>'
        f'{recent(v)}</li>'
        for k, v in sessions.items())
    if not rows:
        rows = "<li>尚未接入客户端。可在 config.json 的 clients 中选择数据目录。</li>"
    attention = len(info["attention"])
    headline = (f"{attention} 项需要检查" if attention else
                "本地检索可用" if info["local_search"] else "还没有可检索的内容")
    worker = (number(workers.get("identified")) + " 个会话" if workers["status"] == "ok"
              else state[workers["status"]])
    db = number(memos["traces"]) + " 条" if memos["status"] == "ok" else state[memos["status"]]
    verify = state.get(backup["status"], "上次已校验" if backup.get("verified") else "上次未校验")
    pending = info["lessons"].get("pending", 0) + info.get("memory", {}).get("pending", 0)
    audit = ("未记录可核对的搜索事件" if memos.get("searches") == 0 else
             "搜索日志缺少空间归属" if memos.get("unattributed_searches") else
             "已记录搜索事件" if memos.get("searches") else "日志归属未核实")
    if memos["status"] == "disabled":
        audit = "可选组件"
    reason = {
        "incompatible": "隔离测试发现 MemOS 插件与桌面宿主版本不兼容，本地检索仍可使用。",
        "disconnected": "隔离测试发现桌面配置未接入 MemOS。",
        "stale": "MemOS 隔离测试结果已过期，请重新验证。",
    }.get(memos.get("isolated_probe"), "MemOS 隔离测试未通过，请检查兼容性和日志归属。")
    tips = {
        "memos_probe": reason,
        "log_ownership": "部分 MemOS 搜索日志缺少所属空间，请勿据此判定召回成功。",
        "sources": "检查来源权限及已变更的经验证据。",
        "memos": "检查插件数据目录与库的一致性。", "workers": "检查台账路径、结构和只读权限。",
        "backup": "核对挂载点、卷标识和 age，重新执行 backup。"}
    details = "".join(f'<p>{tips.get(k, names.get(k, "") + " · 请检查客户端目录与数据版本。")}</p>'
                      for k in info["attention"])
    mode = "本机文字检索" if info["semantic"] == "off" else "公开资料可选云检索"
    return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline'">
<title>记忆中枢 · 本机快照</title>
<style>
*{{box-sizing:border-box}}body{{background:#f6f7f4;color:#173931;margin:0;font:17px/1.55 "FangSong","仿宋","FangSong_GB2312","FangS-SC","仿宋-简","STFangsong","Songti SC","Noto Serif CJK SC","SimSun",serif}}
main{{max-width:1024px;margin:auto;padding:38px 32px}}header,footer,li{{display:flex;justify-content:space-between;align-items:center;gap:12px}}
header{{padding-bottom:18px;border-bottom:1px solid #bccbc4}}header b{{font-size:20px}}p,small,footer{{font-size:14px;color:#50665f;margin:3px 0}}
h1{{margin:28px 0 4px;font-size:clamp(28px,4vw,40px);line-height:1.25}}h2{{font-size:16px;margin:0 0 10px}}strong{{font-size:24px}}
section{{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px 32px;margin:30px 0}}
article{{border-top:2px solid #2e7361;padding:16px 0 8px}}ul{{padding:0;margin:0 0 28px}}
li{{border-top:1px solid #ccd8d1;padding:14px 0}}li div:first-child{{flex:1}}li div+div{{width:100px;text-align:right}}
footer{{border-top:1px solid #bccbc4;padding-top:16px;flex-wrap:wrap}}.warning{{color:#9b4a17}}
@media(max-width:620px){{main{{padding:22px 18px}}small{{font-size:12px}}section{{grid-template-columns:1fr;gap:10px;margin:22px 0}}
li div+div{{width:54px}}li p{{font-size:12px}}li{{align-items:start;gap:8px}}strong{{font-size:21px}}article{{padding:10px 0}}h2{{margin-bottom:4px}}}}
</style><main><header><b>记忆中枢</b><small>本机快照 · {datetime.now():%m-%d %H:%M}</small></header>
<h1 class="{'warning' if attention else ''}">{headline}</h1>
<p>{mode} · 中枢不启动本地模型</p>{details}<section>
{block("项目规则与经验", "规则已就绪" if info["rules"] else "未设同步规则", f'{info["sources"]} 个外部来源 · {pending} 条待审 · {info["stale"]} 条证据过期')}
{block("加密备份", verify, "仅显示上次尝试，当前卷状态需重新检查" if backup.get("at") else "配置外置卷后执行 backup")}
{block("Worker 用量", worker, ("已报告 " + number(workers.get("reported_total")) + " token · " if workers["status"] == "ok" else "") + "净节省待对照")}
{block("MemOS 私有库", db, audit + " · 自动召回尚未验证")}
</section><h2>本地会话</h2><ul>{rows}</ul>
<footer><span>各应用统计范围不同，数量不可相加</span><span>v{escape(info["version"])}</span></footer></main></html>"""
