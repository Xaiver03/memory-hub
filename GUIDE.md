# Memory Hub 使用指南

[返回项目首页](README.md) · [开始试用](#开始试用) · [管理记忆](#管理记忆) · [选择数据](#选择数据) · [连接客户端](#连接客户端) · [审核经验](#审核经验) · [备份与恢复](#备份与恢复) · [更新与验收](#更新与验收) · [隐私和发行边界](SECURITY.md)

## 开始试用

需要 Python 3.11 或更高版本。核心仅使用标准库。macOS 和 Linux 在源码目录执行以下命令。示例使用刚创建的独立目录，不改现有项目或客户端设置。

~~~sh
python3 build.py install
app="$HOME/.local/opt/memory-hub/memory-hub.pyz"
demo="$(mktemp -d)"
demo="$(cd "$demo" && pwd -P)"
export MEMORY_HUB_HOME="$demo/state"
mkdir "$demo/project"
python3 -I "$app" init
printf '%s\n' '每次交付都附上复现步骤。' > "$MEMORY_HUB_HOME/rules.md"
plan="$(python3 -I "$app" plan "$demo/project")"
printf '%s\n' "$plan"
revision="$(printf '%s' "$plan" | python3 -c 'import json,sys; print(json.load(sys.stdin)["revision"])')"
python3 -I "$app" sync "$demo/project" --revision "$revision"
python3 -I "$app" search '复现步骤'
python3 -I "$app" doctor
python3 -I "$app" dashboard
~~~

预览应列出 AGENTS.md 和 CLAUDE.md。同步后再次预览应显示 unchanged。检索结果应指向 rules.md 第 1 行，附内容摘要值。打开 dashboard 返回的本地 HTML 路径看本次快照。执行以下命令撤回最近一次有效同步，随后切回个人空间。

~~~sh
python3 -I "$app" undo "$demo/project"
unset MEMORY_HUB_HOME
python3 -I "$app" init
~~~

Windows 使用本机 NTFS 目录和已有的 Python 解释器。在 PowerShell 试用时执行以下命令。首次运行前检查示例空间名未占用。

~~~powershell
python -X utf8 -B build.py install
$app = Join-Path $HOME '.local\opt\memory-hub\memory-hub.pyz'
$env:MEMORY_HUB_HOME = Join-Path $HOME '.memory-hub-demo'
python -I $app init
python -I $app doctor
python -I $app dashboard
python -I $app checkpoint
Remove-Item Env:MEMORY_HUB_HOME
~~~

默认数据在 ~/.memory-hub。macOS 和 Linux 使用目录权限 0700、私有文件权限 0600。Windows 会检查当前用户、系统与管理员的访问范围，拒绝共享写入、目录联接和网络路径。可用全局参数 --home 指定独立绝对路径，优先于环境变量。日常在此目录编辑 rules.md 和 config.json。macOS 可双击安装目录的 Memory Hub.command 刷新默认空间的快照。不同空间使用不同数据目录。不要把数据目录放进 Git、共享目录或同步盘。

## 管理记忆

在源码目录执行 `python3 start.py`，默认使用个人安装目录。之后可直接运行安装目录中的程序。Windows PowerShell 使用 `python -I "$HOME/.local/opt/memory-hub/memory-hub.pyz" workbench --open`。启动器保留已有的配置、规则和记忆，安装更新与回退共用原来的安装记录。

**可选桌面菜单**　macOS、Windows 和带托盘菜单的 Linux 桌面可在专用 Python 环境安装 `pystray` 与 Pillow，以下两条命令使用同一个解释器。Linux 还需要可用的 GTK 3 与 PyGObject 或兼容的菜单后端。无图形会话或仅有不支持菜单的 Xorg 后端时，改用工作台。退出托盘会停止该进程打开的工作台，不影响已接入的助手。程序不注册开机启动。

~~~sh
python3 -m pip install pystray==0.19.5 Pillow
python3 start.py --tray
~~~

**自动处理**　新空间的 `config.json` 中 `automatic` 为 true。旧空间缺少该字段时视为 false。启用前核对收件箱内容与已连接的客户端。只有允许共享的资料才能写入收件箱。工作台与托盘启动时及每隔 15 秒扫描一次，手动刷新查看结果。也可运行 `python3 -I "$app" collect` 立即处理并检查跳过数量。来源不可读或格式错误的文件会被跳过。文件名以 `worker-` 开头的报告保留显式送审。关闭自动处理不会撤回已生效内容。


初始化后运行下列命令打开当前空间。工作台只在本机回环地址上临时运行。请勿转发启动链接。按 Ctrl+C 退出，默认空闲 15 分钟自动停止。dashboard 另生成只读快照。

~~~sh
python3 -I "$app" workbench --open
~~~

选择“新建记忆”，填写主题、结论和可复核的依据。自动模式下，无冲突的新主题保存即生效。待审条目可点“编辑提案”，原稿移入历史。已生效条目用“编辑记忆”保留主题并修订内容、依据、优先级或到期日。来源文件已变化时先重新提取。新旧版本并列展示，明确替换后旧版进入历史。过期、归档、已拒绝或来源校验失败的记录不参与检索。遗忘会从当前库移除同一主题的所有版本和操作记录，保留用于防止重新导入的摘要。此操作不会清理原文件、客户端缓存、导出物或历史备份。恢复旧备份可能让已遗忘内容再现。

批量提炼只处理主动放入数据目录 inbox 子目录的 UTF-8 Markdown 文件。先创建目录，放入 review.md，在“从来源提取”里预览并提交审核。示例文件内容如下。

~~~text
决策：交付清单 | 发布前复核导出文件的列名。 | 样例表对照
Worker：离线访问 | 断网时保留本地检索。 | 已通过离线测试
~~~

支持决策、经验、规则、偏好、验证结论和 Worker。每行按竖线分隔主题、正文和依据，Worker 必须附依据。也可在 Markdown 标题下写单段经验，由标题提供主题。跳过围栏代码块和未标记行，同批重复行保留第一处。最多 64 个文件，每份 512 KiB，每批 100 条。文件名以英文字母开头，主名最多 40 个字母、数字、下划线或连字符。来源变动时须重新预览，恢复原文件前相关结论会失效。不会扫描聊天记录。显式提取和送审操作保持人工审核。

~~~sh
python3 -I "$app" memories
printf '%s\n' '{"op":"preview","source":"inbox:review"}' | python3 -I "$app" manage
python3 -I "$app" search '离线访问' --budget 600 --limit 3
python3 -I "$app" export
~~~

memories 显示含历史的管理视图，export 只导出当前生效的自研记忆。两者可能含私有正文。manage 通过标准输入接收单个 JSON 对象。预览后保留 source、proof 和 revision，改用 op 为 import 的请求提交候选。审核采用 op 为 act 的请求，传当前 revision、候选 id、action 和 reason。action 可选 accept、reject、archive 或 forget，替换时另传 replace 指向当前版本的 id。过期版本拒绝写入。格式和示例见[管理接口测试](tests/test_management.py)。

本地检索按中英文匹配、优先级等排序并去重。默认最多 8 条、合计 1800 个正文字符。limit 可设 1 至 20，budget 可设 1 至 8192。预算不含元数据，不能当作 token 统计。公开材料的向量检索另需明确开启。记忆和审核记录保存在 memory.json，空间上限为该文件 4 MiB。接近上限时请保留恢复点并划分空间。

## 选择数据

init 创建唯一配置 config.json。默认 sources 与 clients 为空，ledger、memos、backup 为 null，semantic 为 off。下表是可选接入示例。只填需要的项，保留其余默认值，schema 固定为数字 1。支持绝对路径和 ~/，拒绝软链接。

| 字段 | 示例值 | 能看到什么 |
|---|---|---|
| sources | {"handbook":"~/Documents/example.md"} | 显式选定的 Markdown，最多 128 份、单份 512 KiB。每次检索重读 |
| clients | {"codex":"~/.codex","claude":"~/.claude","dsh":"~/.dsh","antigravity":"~/.gemini/antigravity","wuno":"~/.wunoos"} | 只读目录与客户端元数据，各客户端分别统计 |
| ledger | "~/.local/state/ai-worker-usage/ledger.sqlite" | 已按尝试去重的 usage 表，缺值和不一致单列 |
| memos | "~/.dsh/memos-plugin" | 私有库记录、归属、外键和搜索日志归属计数 |
| backup | {"volume":"挂载点绝对路径","uuid":"完整的卷 UUID"} | macOS 外置 APFS 或 Linux 可热插拔 ext4。Windows 保持 null |
| semantic | "siliconflow-public" | 只对手动添加 --cloud 的查询启用，见[外发范围](SECURITY.md) |

可选的 catalog 和配置一起加密备份，整个 config.json 上限 512 KiB。只接入可共享的事实。entities 每行按编号、类型、名称、属性排列，facts 按编号、实体名、键、值、来源排列，relations 按编号、起点名、终点名、关系、备注排列。三张表都用数组，行编号为整数，最后一项可为空值。查询只返回名称、类型与键值。项目列表取键名为“状态”的记录。见[示例与权限测试](tests/test_takeover.py)。

doctor 的退出码 0 表示已配置的检查没有报告异常，1 表示需处理，2 表示命令失败。空白配置、缺少召回证明与可选功能未启用分别展示。遇到 missing 检查文件位置，unknown 检查权限、多份迁移库或格式变化。未识别的值不会当作零条。DSH 包含 Worker，WunoOS Cloud 仅列本地工作目录。各应用数量不能直接相加。

## 连接客户端

**跟随当前有效记忆**　从源码目录运行 `python3 start.py --connect codex --project "/项目绝对路径"`，或把 codex 换成 claude。程序合并个人 hooks.json 或 settings.json，原配置的副本保留在助手配置目录，副本可能含敏感信息。链接文件、无权限或格式不兼容时停止。首次使用可能需要客户端信任该命令。不会修改模型地址、读取 API 密钥或要求网关。仅适用于支持 UserPromptSubmit 的本地客户端。

只在被授权的项目根目录处理当前用户提问，子代理、子目录、其他项目及多主题匹配跳过。用至少两个字符的完整主题触发，英文按完整词匹配。只提供一条生效正文和编号。该模式跟随记忆更新，授权包含今后生效的内容。若只想提供当前版本，请使用下文固定版本的 hook-config。移除前在相同 Python 环境使用原安装路径和项目路径执行 `python3 -I "$app" disconnect codex "/项目绝对路径"`，然后重启助手。若路径或解释器已变更，请在客户端删除对应的 Memory Hub 命令。卸载和迁移前先断开连接。


项目写入仅使用 rules.md。plan 返回规则摘要和 revision。核对 rules.md 允许项目成员、版本控制和客户端看到全文，再对同一路径执行 sync --revision。项目目录、待写内容或将被替换的文件已变化时会拒绝执行。省略 --revision 的旧用法直接同步当前版本。不会把外部资料、经验或历史写入项目。两份文件保留手写区。若遇到托管段冲突，先对照手改内容。macOS 文件带有额外访问控制或不支持的扩展属性时会拒绝替换，请保留原有权限。崩溃中断后用 undo 恢复。撤回也会校验后续改动，拒绝冲掉他人的编辑。

MCP 使用标准输入输出。在客户端本地 MCP 配置里将命令设为 Python 解释器绝对路径，参数依次为 -I、程序绝对路径、--home、数据目录绝对路径、mcp。默认只提供 memory_stats。仅对允许读全部选定来源的客户端在末尾加 --full，才会提供 search_memory、get_fact、list_projects 和 session_overview。仅需统计与会话概览时改用 --overview-only。旧的 --full 不开放自研库，增加 --memory 才同时开放当前生效的记忆。search_memory 接受 query、k（1 至 20）和 scope。public 限定为 public.md，不能同时指定 semantic。默认 private 搜索本机共享范围，兼容 semantic=true 时返回 local-fallback。先用合成规则查一个唯一词，再验证仅统计客户端无法读取它。MCP 不提供写入、备份或云端调用。

**可选的提示词召回**。在 macOS 或 Linux 的独立空间，只把允许进入模型请求的项目规则写为单行标记，例如 `@recall 回归检查 | 交付前核对导出文件的列名。`。一行一个关键词，用 3 至 48 个字母、数字、下划线、汉字或连字符，最多 64 条。规则正文最多 240 字。用同一解释器运行以下命令，选择客户端允许执行的解释器路径。

~~~sh
python3 -I "$app" hook-config "$demo/project"
~~~

输出仅为配置片段，含本机绝对路径，不自动安装。先审阅唯一的 UserPromptSubmit 命令，再在个人配置中合并。Claude Code 用个人 settings.json，Codex 用个人 hooks.json 并在 /hooks 审阅。不要覆盖已有钩子、重复注册或提交配置。移除该条目即可关闭。

从目标项目根目录开新会话，输入包含“回归检查”的问题。客户端收到一条带 rules.md 行号的参考资料。用其他目录和无关问题重复，均应没有补充。只处理与进程工作目录一致的用户事件。命中多个关键词、规则文件或目录身份变化、读取失败时均不注入。变化后请重新生成并复核。英文关键词按完整词匹配，中文按子串匹配。此入口不读取外部来源、对话库、public.md 或经验。MCP 与项目同步有各自的授权范围，尤其 sync 仍发送整份 rules.md 到两份项目文件。

如需按主题召回已采纳的记忆，在已有生效记忆的独立空间运行 `python3 -I "$app" hook-config "$demo/project" --memory`，用生成的片段替换旧片段。该模式只在唯一命中时提供一条参考资料，正文限 640 字。库版本、有效集合或目录身份变动时停止注入，重新核实授权后再生成配置。仅使用本地匹配。测试时用独立客户端目录和本机模拟端点，分别验证首次与新会话命中、待审内容不可见、跨项目隔离、无关查询和版本变动后停止注入。

MemOS 是选配的私有库检查。实际自动召回必须在同一客户端、同一空间的新会话命中合成标记，并在其他空间和无关查询中不命中。searches 包含手动和自动、成功和失败的检索。unattributed_searches 表示归属缺失的行。程序不会据此宣称桌面端自动召回成功。

在 macOS 可按[隔离测试说明](probes/README.md)检查已装的插件与宿主。在已配置 memos 的空间内，可将检查输出先写入同目录的私有临时文件，确认 JSON 有效并设置 0600 后原子替换 memos-probe.json。doctor 仅引用未满 24 小时的诊断分类，过期时提示复测。该文件不会进入备份。

## 审核经验

将脱敏报告放到数据目录的 inbox/workerA.md，每行使用“Worker：主题 | 结论 | 验证依据”。运行 `python3 -I "$app" collect-worker inbox:workerA` 提取待审项，再从工作台审核。混入其他类型会整批拒绝。重复运行不会重复采纳。

将已脱敏、允许共享的验证材料放入已配置的 handbook 来源。先核对来源、测试和失败反例，避免命令参数中出现会话原文或隐私。下列示例中的编号使用 propose 返回的 id。

~~~sh
python3 -I "$app" propose handbook '重试前先核对当前版本' --check '模拟两次写入后再重试'
python3 -I "$app" lessons
python3 -I "$app" review "$id" accepted --reason '已核对来源，正常和冲突场景均通过'
python3 -I "$app" compare 1000 600 450
~~~

待审项可采纳或拒绝（rejected）。通过后可归档（archived），已归档或拒绝的记录可以重新送审（pending）。只检索已采纳且来源摘要值仍匹配的经验。证据变更后重新提交。审核依赖人工判断，程序不会执行验证说明、导入聊天或删除原始会话。

对照输入依次为同等验收下直接执行、派工后主模型、Worker 含重试的 token。示例中主模型少用 400，总量多用 50。历史缺同条件对照时净节省保留未知。

同时配置 ledger 和 clients.dsh 后，用 candidates --days 30 生成待复核清单。它只核对台账、文件名、大小及修改时间等元数据，排除多次尝试、共享文件、缺失和歧义。列入清单的记录仍须人工确认已结束、成果已验收和具备恢复条件。程序不批量移动会话。

用 compare-file 加 JSON 文件绝对路径核对多组实际测量。下例和上面的 compare 算例结果相同。每个运行编号须唯一，双方任务、验收与计量口径须一致，计入所有重试。使用者负责核实输入的真实来源和可比性。

~~~json
{"schema":1,"pairs":[{"id":"p1",
 "direct":{"run":"r1","scope":"t1","check":"c1","unit":"total_tokens","accepted":true,"tokens":1000},
 "delegated":{"run":"r2","scope":"t1","check":"c1","unit":"total_tokens","accepted":true,"main":600,"attempts":[200,250],"complete":true}}]}
~~~

实际核对 Worker 台账时，在 config.json 指定 ledger。按上述格式另存一份 schema 为 2 的 JSON，把 attempts 中的数字换成 usage.id 的完整 64 位小写十六进制摘要字符串，按每次派工的首次尝试和随后重试排列。执行 compare-ledger 加文件绝对路径。程序核对每次用量、同会话完整性、重复项与重试顺序，计入失败尝试。缺少可验证的结束状态时拒绝比较。直接执行与派工后主模型的用量、跨会话重试的对应关系由使用者提供。不要发送台账或样本。

## 备份与恢复

创建快照前校验快照中所有文件的结构和内容，检查通过才替换待回写的密文。恢复旧档时先验证解密后的内容，异常时不创建目标目录。校验不包含外部资料是否仍然存在，恢复后运行 doctor 复核。三个平台都可用 checkpoint 手动创建独立本机恢复点。本机恢复点无法防止整机丢失。Windows 使用当前用户的 DPAPI 和本地访问控制，文件在 checkpoints 目录，保留原始 .dpapi 文件名。只支持原机原账户恢复，未开放外卷回写。

macOS 和 Linux 的恢复点在 backup 目录。安装 age 与 age-keygen 后可使用 checkpoint，另可配置挂载点和卷 UUID 后执行 backup。Linux 还需要 lsblk 能唯一识别可写的热插拔 ext4 卷。第一次加密在数据目录生成 backup/identity.agekey，需单独安全保管。备份包括 config.json、rules.md、public.md 和 experience.json，已有自研库时还包含 memory.json。默认快照保存来源路径，不复制外部正文。inbox、客户端文件、恢复记录、密钥和会话库均不在快照内。恢复后需重新核对本地路径。

如果需要在原始文档不可用时仍能检索，在 config.json 中显式设置 `"archive_sources": true`。这会将 sources 中可检索的 Markdown 正文随快照加密保存，单份最多 512 KiB，sources.json 编码后合计最多 2 MiB。任何来源读取失败、内容触发凭据检查或合计超限，都会终止本次备份。已有快照保留。

这种快照恢复为独立的时间点副本。来源别名对应正文摘要，检索不再读取原路径。客户端、台账、MemOS、云端语义和自动回写配置均关闭。要恢复实时更新，应先在新空间中核对数据，再重新指定可信来源和连接。旧版本无法读取新增格式。回退前保留升级前的配置与密文。

macOS 和 Linux 的外卷备份允许同时检索和查看统计，第二个备份或写入任务需等待本次备份结束再试。外卷离线时只暂存最新待回写密文，独立恢复点保留。重跑 backup 会校验卷身份、密文内容和读回结果。仅 macOS 支持 backup-agent，在数据目录生成可审阅的 macOS 启动任务文件，按登录、挂载和 900 秒间隔执行备份。默认不加载。自行启用过的任务应在卸载或搬迁前先停用。看板显示上一次尝试，不能证明卷此刻在线。

用 restore 加密文绝对路径和全新目标目录绝对路径。保留以 SHA-256 命名的原始 .age 或 .dpapi 文件。先在隔离目录核对全部文件和选定来源，再决定是否切换，避免覆盖现有状态。丢失 age 身份密钥时无法解密 .age 文件。

## 更新与验收

在已核对的新版源码目录再次运行 install 更新，rollback 交换当前和上一程序，uninstall 仅移除本工具能验证的程序文件。三个操作均使用同一 --prefix，默认为 ~/.local/opt/memory-hub。项目规则、用户数据和手工设置的客户端连接独立保留。升级前备份。可恢复旧版四文件快照。程序回退不会回退数据，旧程序无法读取新记忆，也不会为它备份。回退前请保留新版快照，避免旧程序覆盖备份队列。若安装中断，恢复可用空间后重新执行原命令，工具先根据恢复记录核对并还原原程序。若检测到第三方改动，保留原目录并换用全新独立目录。当前仅支持 schema 1。

~~~sh
python3 -B -m unittest discover -s tests
python3 -B build.py build
python3 -I dist/memory-hub.pyz --version
python3 -B verify.py --source dist/verified-source.zip
~~~

Windows 使用 python 替代 python3。测试只用合成内容。普通单测未安装 age 时可跳过对应集成测试。完整验收 verify.py 在临时目录按清单重建，校验源码、测试收集、平台跳过项、安装包检索与恢复，再输出程序与源码摘要。macOS 和 Linux 缺少 age 工具时完整验收失败。--source 只创建新文件，再次验收可省略此选项。可选探针和真实客户端需另行验证。源码包和运行包均包含 [许可全文](LICENSE)，运行包仅收录运行所需的代码及许可，版本由 [程序入口](memoryhub/__init__.py) 定义。发行前检查[试用条件](SECURITY.md)。
