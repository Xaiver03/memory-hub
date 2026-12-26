# MemOS 隔离召回测试

[返回使用指南](../README.md) · [执行](#执行) · [判读](#判读) · [验证边界](#验证边界)

## 执行

在源码根目录运行。需要 macOS、可用的 sandbox-exec、已安装的 DeepSeek Harness 桌面版，以及默认桌面配置下的 MemOS 本地插件、semver 和匹配宿主的 SQLite 依赖。探针不会安装插件、重启桌面端或修改配置。

~~~sh
python3 -B probes/memos.py
python3 -B probes/memos.py --strict
~~~

有待装插件时，可追加 --inspect 和已解压的插件目录。探针只读取候选的 package.json，核对声明的宿主依赖，不加载候选代码。不要单独运行 mjs 文件。

## 判读

输出一份 JSON。probe=ok 表示本次隔离检查通过，warning 表示召回行为通过但接线、依赖声明或事件证据有问题。默认两者均返回 0。验收使用 --strict，使警告返回 1。failed 表示行为断言失败，返回 1。unsupported 或 unavailable 返回 2，不能算作通过。

| 字段 | 含义 |
|---|---|
| same_space、cross_space、unrelated | 合成旧记录能在同空间新会话命中，另一空间和无关词均未命中 |
| rewritten、rejected、aborted、disabled | 下游改写后只查询新文字，拒绝、取消和关闭时不调用检索 |
| tool、plugin_message、deduplicated | 排除工具及插件生成的消息，同一轮重复回调只检索一次 |
| bridge_ownership | 进入检索核心前，比对桥传入的 Agent、命名空间和合成会话是否与测试输入一致 |
| calls、log_rows、log_events | 预期桥触发四次检索，逐次检查合成会话、调用方、事件类型、成功状态和顺序 |
| owner_missing、owner_defaults | 缺少有效归属的行数。其中 Agent 为 unknown 且空间为 default 的占位行单列。单独使用 default 空间名可以合法 |
| owner_mismatch、owner_unmatched | 前者有完整归属但与唯一对应的请求不符，后者无法唯一对应请求 |
| misattributed、log_ownership | 历史总数兼容字段，合计缺失、错配和未匹配的行。只有事件齐全且三类数量均为零才通过 |
| control_registered、control_isolation | 独立对照先使用 openSession 登记两个私有空间，核对会话归属，再直接调用 searchMemory 验证同空间命中、跨空间拒绝 |
| control_rows、control_log_events、control_log_ownership | 对照组预期另有两行，事件和归属独立判定，不并入四次桥检索 |
| control_owner_missing、control_owner_mismatch | 对照组的缺失和错配行数 |
| peers_match、candidate_peers_match | 现装和可选候选插件声明的宿主依赖能否与桌面应用内组件逐项匹配 |
| bundle_listed | 桌面配置中是否声明了此插件 |
| live_client | 固定为 unverified，单独保留真实客户端的判定 |

## 验证边界

启动器只输出汇总字段。它清空继承环境变量，在临时目录中用桌面应用附带的运行时加载已装的检索桥与核心，用内存数据库初始化表并写入合成记录。沙箱禁止网络和临时目录以外的文件写入，阻止读取个人目录中的真实配置和记忆数据，例外仅限所需程序、依赖和临时目录。检索使用关键词，不接入推理与嵌入模型。

若桥传参、对照会话归属及检索隔离均通过，但两组日志都缺失归属，应检查插件日志写入和数据库列默认值。缺失不能证明跨空间泄漏。探针不补写或推断历史日志归属。

合成测试直接调用插件桥，不启动原生客户端会话，不加载宿主插件栈。若依赖不兼容、桌面未声明插件或日志归属异常，应保留警告。只有在已确认兼容且获准的独立真实配置中，用全新会话验证同空间命中、跨空间拒绝、正确注入和可信事件归属，才能判断原生自动召回已生效。
