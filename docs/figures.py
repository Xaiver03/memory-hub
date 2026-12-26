"""从仓库根目录运行 python3 docs/figures.py，更新 README 的三幅矢量图。"""
from pathlib import Path

ROOT = Path(__file__).resolve().parent
INK, BLUE, GREEN, MUTED = "#132c42", "#2653ad", "#006b58", "#51657b"


def write(name, h, body, bg="#f3f6fa"):
    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" width="840" height="{h*1.25:g}" viewBox="0 0 672 {h}">
<rect width="672" height="{h}" rx="16" fill="{bg}"/>
<g font-family="Inter,Arial,PingFang SC,Microsoft YaHei,sans-serif" text-anchor="middle">
{body}</g></svg>
"""
    (ROOT / (name + ".svg")).write_bytes(svg.encode())


def text(x, y, label, color=INK, size=19, weight=600):
    return f'<text x="{x}" y="{y}" font-size="{size}" font-weight="{weight}" fill="{color}">{label}</text>\n'


def box(x, y, w, h, color):
    return f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="10" fill="{color}"/>\n'


def line(d, color):
    return f'<path d="{d}" stroke="{color}" fill="none" stroke-width="2.5" stroke-linejoin="round" stroke-linecap="round"/>\n'


def flow():
    body = ""
    for x, title, sub, bg, fg in [
        (24, "提交候选", "手写或提取", "#233d58", "white"),
        (252, "人工审核", "核对来源", "#244a79", "white"),
        (480, "可供检索", "已采纳且有效", "#81ebce", "#093d35"),
    ]:
        body += box(x, 28, 168, 92, bg)
        body += text(x+84, 67, title, fg, 23) + text(x+84, 95, sub, fg, 17, 400)
    for x, label in [(192, "送审"), (420, "采纳")]:
        body += text(x+30, 62, label, "#bfdaff", 17)
        body += line(f"M{x} 80h54m-8 -7 8 7-8 7", "#bfdaff")
    for x, label in [(336, "拒绝"), (564, "过期或来源变更")]:
        body += line(f"M{x} 120v54m-7 -8 7 8 7-8", "#f0bc8c")
        body += text(x, 205, label, "#ffce9f")
    body += text(108, 205, "审核前", "#ffce9f")
    body += line("M108 120v54m-7 -8 7 8 7-8", "#f0bc8c")
    body += box(24, 223, 624, 43, "#27384c") + text(336, 251, "不进入检索结果", "#ffe1c3")
    write("flow", 288, body, "#102339")


def access():
    body = ""
    for j, header in enumerate(["统计", "概览", "资料与事实", "有效记忆"]):
        body += text(277+j*104, 38, header, MUTED, 18)
    for i, name in enumerate(["mcp", "--overview-only", "--full", "--full --memory"]):
        y = 53 + i*53
        body += box(16, y, 640, 47, "#ffffff" if i%2 == 0 else "#e6edf5")
        body += text(120, y+30, name, BLUE, 19)
        for j in range(4):
            x = 277 + j*104
            if j <= i:
                body += f'<circle cx="{x}" cy="{y+23}" r="13" fill="{GREEN}"/>\n'
                body += line(f"M{x-6} {y+23}l4 4 8-9", "white")
            else:
                body += line(f"M{x-6} {y+23}h12", "#7e91a7")
    write("access", 275, body)


def modules():
    body = ""
    for x, label, color, steps in [
        (20, "写入与审核", BLUE, [("workbench.py", "接收操作"), ("management.execute", "校验请求"), ("vault.submit / act", "保存候选或审核决定")]),
        (346, "MCP 记忆检索", GREEN, [("service.call", "检查权限"), ("core.search", "读取来源和记忆视图"), ("ranking.rank", "排序、去重和截取")]),
    ]:
        body += box(x, 18, 306, 46, color) + text(x+153, 49, label, "white", 21)
        for i, (fn, desc) in enumerate(steps):
            y = 78 + i*104
            if i:
                body += line(f"M{x+153} {y-26}v21m-6 -6 6 6 6-6", color)
            body += box(x, y, 306, 78, "white")
            body += text(x+153, y+33, fn, color, 21) + text(x+153, y+59, desc, MUTED, 18, 400)
    write("modules", 384, body)


def start():
    body = ""
    for x, label, color, steps in [
        (20, "先体验 · 临时空间", BLUE, ["运行 demo.py", "模拟审核与授权", "检查四次检索结果", "自动清理"]),
        (346, "正式用 · 个人空间", GREEN, ["构建程序", "初始化本地目录", "打开工作台并采纳", "查询或接入助手"]),
    ]:
        body += box(x, 18, 306, 48, color) + text(x+153, 50, label, "white", 21)
        body += line(f"M{x+42} 102v150", color)
        for i, title in enumerate(steps):
            y = 102 + i*50
            body += f'<circle cx="{x+42}" cy="{y}" r="15" fill="{color}"/>\n'
            body += text(x+42, y+6, i+1, "white", 17) + text(x+168, y+7, title, INK, 20)
    write("start", 290, body)


if __name__ == "__main__":
    start()
    flow()
    access()
    modules()
