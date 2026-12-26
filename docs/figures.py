"""运行 python3 docs/figures.py 生成直边纸张上的手绘流程示意。"""
from pathlib import Path

ROOT = Path(__file__).resolve().parent
INK, BLUE, GREEN, RUST = "#293632", "#234d7a", "#11644f", "#994529"


def pen(d, color=INK, width=2, fill="none"):
    return f'<path d="{d}" fill="{fill}" stroke="{color}" stroke-width="{width}" stroke-linejoin="miter"/>\n'


def text(x, y, label, color=INK, size=21):
    return f'<text x="{x}" y="{y}" font-size="{size}" fill="{color}">{label}</text>\n'


def mark(x, y, w, color):
    return pen(f"M{x} {y}q{w//2} -4 {w} -1l-3 13q-{w//2} -3 -{w} 1Z", "none", 0, color)


def write(name, h, body):
    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" width="840" height="{h*1.25:g}" viewBox="0 0 672 {h}">
<defs><pattern id="paper" width="16" height="16" patternUnits="userSpaceOnUse">
<rect width="16" height="16" fill="#fffcf3"/><path d="M0 1h1" stroke="#dad5c4"/></pattern></defs>
<rect width="672" height="{h}" fill="url(#paper)"/>
<g font-family="Bradley Hand,Kaiti SC,KaiTi,FangSong,FangS-SC,STKaiti,serif" text-anchor="middle">
{body}</g></svg>
"""
    (ROOT / (name + ".svg")).write_bytes(svg.encode())


def flow():
    sheet = pen("M69 33l53-5 17 16 5 57-69 6z M122 29l2 18 15-3", INK, 2.4, "#fffef9")
    sheet += pen("M83 56l41-4M84 68l46-5M86 80l26-3", BLUE)
    sheet += pen("M111 90l4-12 34-39 8 7-36 39z M115 78l6 7", INK, 2, "#f3cb78")
    lens = pen("M349 41C310 12 279 80 322 90C358 98 370 50 347 40Z", GREEN, 3, "#e2f3e7")
    lens += pen("M351 81l28 25 6-7-29-24M314 62l12 11 19-24", GREEN, 4)
    book = pen("M505 43q30-11 58 5 24-18 56-12l-1 58q-31-5-54 10-28-13-59-4z M563 48l1 56", INK, 2.5, "#fffdf8")
    book += pen("M518 57l31 3M518 69l32 2M518 81l21 1M579 57l24-5M578 69l25-6", BLUE)
    book += pen("M608 25l6-14m5 19 15-9m-11 18 14-1", RUST)
    body = sheet + lens + book
    for x, label in [(217, "提取"), (448, "自动")]:
        body += text(x, 49, label, GREEN, 19)
        body += pen(f"M{x-47} 72q42-12 95-4m-14-10 15 10-16 10", INK, 2.5)
    for x, label, note in [(110,"写下结论","明确送审"), (336,"核对来源","存在冲突"), (562,"允许检索","过期或来源变化")]:
        body += mark(x-61,133,122,"#f7e3a3")+text(x,142,label,INK,24)
        body += pen(f"M{x} 158q3 14 0 29m-7-8 7 9 7-10",RUST)
        body += text(x,217,note,RUST,20)
    body += pen("M54 228l1 12 266 1 14 10 13-10 270-2v-11",RUST)
    write("flow",302,body+text(336,280,"不进入检索结果",RUST,22))


def access():
    body = pen("M24 53Q315 50 649 54M231 15L229 263",INK)
    for j, header in enumerate(["统计","概览","资料与事实","有效记忆"]):
        body += text(278+j*104,38,header,INK,18)
    for i, name in enumerate(["mcp","--overview-only","--full","--full --memory"]):
        y = 82 + i*51
        if i == 3:
            body += mark(26,y-6,184,"#f7e3a3")
        body += text(119,y+5,name,BLUE,20)
        body += pen(f"M25 {y+23}q323 3 622 -1","#c3bda8",1)
        for j in range(4):
            x = 278 + j*104
            body += (pen(f"M{x-12} {y-2}l9 9q9-15 21-24",GREEN,3.5) if j<=i
                     else pen(f"M{x-8} {y}l16 -2","#948f80"))
    write("access",276,body)


def columns(name, data, modules=False):
    body = pen("M335 22q-4 149 1 306","#c3bda8",1.5)
    for x, (label,steps), color, tint in zip([168,504],data,[BLUE,GREEN],["#d7e8f8","#cfe8d5"]):
        body += mark(x-114,40,228,tint)+text(x,48,label,color,24)
        for i,(title,sub) in enumerate(steps):
            y = 98+i*(94 if modules else 67)
            body += text(x,y,title,INK,22)
            if sub:
                body += text(x,y+29,sub,color,18)
            if i+1<len(steps):
                body += pen(f"M{x-1} {y+(39 if sub else 12)}q4 12 0 23m-7-8 7 9 8-10",color,2.3)
    write(name,344,body)


def modules():
    columns("modules",[
        ("写入与审核",[("workbench.py","接收操作"),("management.execute","校验请求"),("vault.submit / edit / act","保存版本与审核决定")]),
        ("MCP 记忆检索",[("service.call","检查权限"),("core.search","读取来源和记忆视图"),("ranking.rank","排序、去重和截取")])], True)


def start():
    columns("start",[
        ("先体验 · 临时空间",[(s,"") for s in ["运行 demo.py","模拟审核与授权","检查四次检索结果","自动清理"]]),
        ("正式用 · 个人空间",[(s,"") for s in ["运行 start.py","安装并初始化","连接助手或打开工作台","查询或接入助手"]])])


if __name__ == "__main__":
    start()
    flow()
    access()
    modules()
