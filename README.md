# ABot

> 一个用数据库检索驱动的对话机器人，AstrBot 插件（`>=4.17.0`）。
>
> 版本更新记录见 [CHANGELOG.md](CHANGELOG.md)。

## 功能

| 能力 | 说明 |
|---|---|
| 对话 TALK | 三层检索知识库：规范化精确匹配 → jieba 分词重合度 → 编辑距离近似 |
| 学习 LEARN | `问题 => 回答`（多答案用 `|` 分隔）；支持从网页/维基百科递归抓取词条 |
| 记录 RECORD | 记录用户语录，`summary` 命令把记录汇总进知识库 |
| 语音 | 语音输入（Record/silk → wav → ASR）、语音回复（TTS，`voice on` 开启） |
| 多语言 | `lang chinese|english` 控制识别语言与 TTS 音色 |
| 计划管理 | **计划**（5W+1H 目标/途径）→ **任务**（每次实际执行，目标+过程）；中英双语命令；提醒主动推送（默认创建者）；设置截止时间自动生成到期提醒；LLM 自然语言路由；私聊/群聊白名单 |

## 快速开始

```
abot hello                       # 对话
abot switch 3                    # 进入学习模式
abot 你好 => 嗨，很高兴见到你     # 学习词条
abot switch 1                    # 回到对话模式
abot 你好                        # -> 嗨，很高兴见到你
```

## 命令

```
abot <text>                  在当前模式下对话/学习/记录
abot switch <0-3>            切换模式: 0=init 1=talk 2=record 3=learn
abot records [clear]         查看/清空记录
abot summary [keep]          把记录汇总进知识库（keep 保留记录）
abot forget <question>       删除一个已学习的词条
abot crawl <url>             从网页学习（抓正文→提名词→维基百科补定义）
abot lang <chinese|english>  设置语音语言
abot voice <on|off>          开启/关闭语音回复
abot voice <private|group>   语音输入作用域（默认仅私聊）
abot plan <sub> ...          计划管理（整体计划，见 abot plan help）
abot plan tree               查看计划树（默认文本；加 image 输出图片；默认计划不显示）
abot plan reminders          查看当前用户的提醒（默认文本；加 image 输出图片）
abot plan convert <plan_id>  把无子计划的计划转换为任务
abot task <sub> ...          任务管理（每次实际执行，见 abot task help）
abot task convert <tk_id>    把任务转换为原计划下的子计划
abot task list               任务列表（默认文本；加 image 输出图片）
abot task reminders          提醒列表（同 abot plan reminders）
abot 计划 <子命令> ...       同上（中文关键字）
abot 任务 <子命令> ...       同上（中文关键字）
abot stop                    停止并保存
abot help                    显示帮助
```

学习模式里直接发送 URL 也会触发抓取学习。

## 语音说明

- **语音输入**：收到语音后自动转写并按当前模式处理（默认仅私聊响应，避免群聊刷屏）。
- **识别引擎**：装有 `faster-whisper` 时中英文通用（本地离线）；
  否则英文回退 Sphinx，中文需安装 `pip install faster-whisper`
  或开启 AstrBot 自带 STT（转写文本会直接复用）。
- **语音回复**：`abot voice on` 后回复语音（pyttsx4 系统语音，输出 wav，
  单条回复最多朗读 200 字，超出部分只朗读开头）。
  Windows 自带中文音色（如 Huihui）；Linux 需安装 espeak-ng。
- **QQ 语音格式**：aiocqhttp 收到的语音常为 silk，需 `pip install pilk` 转码；
  装有 ffmpeg 时 amr/mp3 等格式也能自动转换。

## 计划管理

**概念**：`计划（plan）` 是整体目标（如“每周写周报”），内容按 **5W+1H** 存储：`why`（为什么）、`what`（做什么/目标）、`who`（谁做，默认创建者）、`when`（何时）、`where`（何地）、`how`（如何）；不区分正式/非正式计划。`任务（task）` 是计划的每一次实际执行（如“本周写周报”），用 `what`（目标）与 `how`（过程）描述本次执行；任务必须属于某个计划。`提醒` 是任务的执行监督方式，提醒对象默认创建者。

**默认计划**：系统只有一个默认计划 `pl_000000`（标题 `默认计划`），用于存放**临时任务**和**临时提醒**；默认计划**不能删除、不能修改、不能暂停/完成/取消**，且**默认不在计划列表中展示**，但可以通过任务/提醒命令查看其内容（`task list` / `task show` / `plan reminders`）。

**子计划**：计划可用 `parent=<父计划ID>` 挂到另一个计划下形成树；`abot plan tree` 默认输出可复制的文本，`abot plan tree image` 输出图片卡片；文本和图片都会在每个计划下列出它的全部任务（含待办/进行中/已完成/已取消）；父计划进度递归汇总自己及所有子孙计划的任务；删除父计划级联删除子计划、任务和提醒；父计划完成/取消会级联未结束的子计划并取消整个子树提醒；父子关系不能成环、父计划不能是默认计划/已结束计划；子计划在父计划已结束时不能重开。

### 快速示例

```
abot plan add 每周写周报 | why=同步团队进展 | what=每周五前提交周报 | how=周四收集周五初稿 | due=2026-12-31 | prio=2 | tag=work
abot 计划 添加 每周写周报 | 为什么=同步团队进展 | 做什么=每周五前提交周报 | 如何=周四收集周五初稿 | 截止=2026-12-31
abot task add pl_000001 | title=第 1 周写周报 | what=提交第 1 周周报 | how=收集→初稿→提交 | due=2026-12-12 18:00
abot 任务 添加 pl_000001 | 标题=第 1 周写周报 | 目标=提交周报 | 过程=列大纲、写正文 | 截止=2026-12-12 18:00
abot task add 临时任务 | 目标=买牛奶        # 不写计划号 → 放入默认计划 pl_000000
abot task convert tk_000002                 # 转为任务当前计划下的子计划
abot tk_000002 转换成计划                   # 转换快捷写法
abot plan convert pl_000009                 # 无子计划的计划转为任务
abot pl_000009 转换成任务                   # 反向转换快捷写法
abot plan add 口语 | parent=pl_000001 | what=能流利交流  # 在学英语计划下建子计划
abot plan tree                              # 查看计划层级（默认文本）
abot plan tree image                        # 计划树图片卡片
abot plan tree text                         # 强制文本（可复制/修改）
abot task list image                        # 任务列表图片卡片
abot plan reminders image                   # 提醒列表图片卡片（task reminders image 亦可）
abot plan reminders                         # 查看当前用户提醒（含默认计划的临时提醒）
abot plan list week
abot task list overdue
abot task done tk_000002 进展顺利
abot task edit tk_000013 | note=23:30 开始准备睡觉 | what=每天 00:30 前睡觉 | how=23:30 关灯
abot task 更新 tk_000013 | 备注=手机放远一点
abot plan remind tk_000002 2026-12-12 17:00 | every=none
abot plan cancel pl_000001                  # 取消计划（状态改为 cancelled）
abot plan del pl_000001                     # 彻底删除计划（级联子计划/任务/提醒）
abot 彻底删除pl_000001                       # 删除快捷写法（带 pl_ 或 tk_ ID）
abot task del tk_000002                     # 彻底删除任务（级联提醒）
abot 取消提醒tk_000002                       # 取消该任务提醒（也可用 plan/task unremind）
abot plan show pl_000001
abot plan review week
```

- 命令与参数支持中英文关键字（`plan`/`计划`、`task`/`任务`、`add`/`添加`、`due`/`截止`、`why`/`为什么`、`what`/`目标`、`who`/`谁`、`how`/`过程` 等）；
- 计划状态：`active/paused/done/cancelled`；任务状态：`todo/in_progress/blocked/done/cancelled`；
- 计划进度 = 已完成任务 / 非取消任务；
- `who` 默认为创建者（可逗号分隔指定多个）；任务 `what`/`how` 描述目标与过程；
- 任务不写 `plan_id` 时视为**临时任务**，放入默认计划 `pl_000000`；`task list` / `task show` 可查看，`plan reminders`（或 `task reminders` / `提醒列表`）可查看提醒；
- **内容/备注更新**：`task edit <id> | note=... | what=... | how=... | who=... | due=... | title=...` 更新任务备注和字段，`task 更新` 等价；`plan edit` 可更新计划的 5W+1H、备注等；自然语言“把 tk_xxx 的备注改成……”会走 `task.edit`，不会删除重建；字段留空（如 `| note=`）可清空备注；
- 列表分页可用 `page=N`（也可写成 `| page=N`）；页脚提示的 `abot task list page=2` 可以直接执行；
- 计划可创建**子计划**（`parent=pl_xxx`）；`plan list` 会以 `↳父计划ID` 标注层级，`plan tree` 展示树并列出每个计划下的全部任务；`plan show` 显示父计划/子计划；进度包含子孙任务；
- **任务转计划**：`task convert <tk_id>`（或 `abot tk_xxx 转换成计划`）会在任务当前所属计划下创建子计划，复制 title/what/how/who/due/note，转移该任务的提醒，并移除原任务；不能把默认计划作为父计划（属于默认计划的任务会转为根计划）；源计划必须是打开状态；
- **计划转任务**：`plan convert <pl_id>`（或 `abot pl_xxx 转换成任务`）只有在计划**没有子计划**时才允许；否则提示不能转换；转换后任务归入该计划的父计划（根计划则归入默认计划 `pl_000000`），原计划自身任务会移入目标计划，计划提醒转移到新任务，原计划移除；
- **取消 vs 删除**：`cancel` 只把状态改为 `cancelled`，已取消的计划/任务不能再次 `cancel`，需要彻底删除时用 `del`/`delete`；`plan del` 会级联删除子计划、任务和提醒，`task del` 会级联删除提醒；提醒本身用 `unremind` 取消（或随计划/任务删除自动清理）；
- **删除快捷写法**：明确写出 ID 的 `abot 删除pl_000005`、`abot 彻底删除pl_000005`、`abot 删除任务tk_000002`、`abot 取消提醒tk_000002` 会被直接归一化为对应命令，不经过自然语言模型；默认自然语言白名单仍不放开任意描述式删除，避免误删（需要放开可用配置 `plan_nl_allow_commands` 加入 `plan.del` / `task.del`）；
- **计划树图片卡片**：默认 `plan tree` 输出可复制的纯文本；`abot plan tree image`（或 `计划树 图片`）用本地 Pillow 渲染 PNG（层级缩进、状态标签、进度条、任务勾选/划线、截止日期、任务 ID），NapCatQQ 直接发图片；`abot plan tree text` 强制文本；生成失败回退文本；配置 `plan_tree_render_mode`（默认 text，可设为 image）控制默认模式，`plan_image_render` 可关闭图片渲染；缓存位于 `<AstrBot>/data/plugin_data/ABot/cache/`；
- **任务列表/提醒列表图片**：`abot task list`、`abot plan reminders`（或 `task reminders`）默认同样输出可复制文本；加 `image`（如 `abot task list image`、`abot plan reminders image`）输出图片卡片；`text` 强制文本；配置 `task_list_render_mode`、`reminder_list_render_mode` 可设默认模式；任务列表图片包含状态、任务 ID、所属计划、截止、阻塞/逾期与提醒数，提醒列表图片包含目标、触发时间、重复规则与状态；
- 设置/修改计划或任务的截止时间（`due`）会**自动生成到期提醒**（一次性，提醒对象默认创建者）；清除截止时间、完成/取消会取消提醒，重开会恢复未来时间的提醒；
- 列表与详情会显示提醒状态：`plan list` / `task list` 中的 `⏰ N`，`plan show` 中的 `待触发提醒：N`，`task show` 列出提醒详情；
- 完整命令：`abot plan help` / `abot 计划 帮助`，`abot task help` / `abot 任务 帮助`。

### 白名单（权限）

- 私聊白名单默认仅主人 QQ `1782436063`：`plan_private_whitelist`；
- 群聊白名单默认空：`plan_group_whitelist`（填入群号后生效；未授权群聊静默忽略）；
- 白名单通过后仍按用户隔离各自计划；
- 配置位置：AstrBot WebUI → 插件 → ABot → 配置（由 `_conf_schema.json` 生成）。

### 自然语言（LLM 路由）

在 `talk` 模式下，消息不被关键字命令命中时，会交给已配置的 AstrBot 对话模型判断意图并路由（计划创建 / 任务查询 / 状态更新等）；执行仍走白名单、权限与参数校验。

```
abot 帮我建一个每周写周报的计划，截止到 12 月底
abot 在周报计划里加一个任务，这周五写初稿
abot 我有哪些任务逾期了
abot 这周五的周报写完了，进展顺利
```

- 需要 AstrBot 已配置并启用**对话模型 Provider**；可在 ABot 插件配置中指定 `plan_llm_provider_id`（留空=使用当前会话默认模型）；
- LLM 只做路由与参数抽取，不直接读写数据；`plan.del` / `task.del` / `plan.import` / `plan.export` 不能经自然语言执行（必须用关键字命令）；
- 未配置 provider / 超时 / 非法 JSON 时自动回退到关键字解析或普通对话，不影响关键字命令；
- 创建计划时**不会反复追问**：缺少标题会直接以默认标题（`新计划` / `New plan`）创建；缺少截止/优先级/5W+1H 等可选信息也不追问，可之后再补；`who` 默认创建者；
- 自然语言可抽取 5W+1H 字段（`why`/`what`/`who`/`when`/`where`/`how`）及任务的目标/过程；
- 支持**批量创建**：一条自然语言可拆成多个 `plan.add`/`task.add` 按顺序执行（默认最多 5 条，可在插件配置 `plan_llm_max_actions` 调整），例如“帮我建三个计划：学英语、健身、读书”；
- 自然语言创建计划/任务时给出截止时间会自动生成到期提醒，不需要再额外说“提醒我”；未指定计划的临时任务会放入默认计划 `pl_000000`；
- 支持子计划：可用自然语言“在学英语计划下创建口语子计划”，路由会补上父计划 ID；也可用 `plan tree` 查看层级；自然语言中明确说“图片/图像/卡片/image”会强制按图片模式输出，说“文本/复制”会强制文本（覆盖配置默认值）；
- 支持**引用回复**：引用一条消息后说“这个计划完成了吗 / 给它加个提醒”，路由会结合被引用消息和最近对话上下文解析指代；
- 主要配置项：`plan_nl_enabled`、`plan_llm_enabled`、`plan_llm_provider_id`、`plan_llm_timeout_s`、`plan_llm_confidence_threshold`、`plan_reply_language` 等（详见 WebUI 插件配置说明）。

### 提醒

提醒是**任务的执行监督**，有两种创建方式：

- **到期自动提醒**：创建/修改计划或任务时设置 `due` 会自动生成一条到期提醒（收件人默认创建者）；修改 `due` 自动改期，清除 `due`、完成/取消自动取消，重开恢复未来时间的提醒；插件启动时也会为历史已有截止时间的计划/任务补建到期提醒（幂等）；
- **手动提醒**：`abot plan remind ...` 或直接说“提醒我…”。未指定目标时，在唯一的隐藏默认计划 `pl_000000` 下创建任务并关联提醒，不追问挂在哪个计划；提醒对象默认创建者，可用 `notify=` 指定其他用户/群。
- **查看提醒**：`abot plan reminders`（别名 `提醒列表` / `查看提醒` / `plan remind list`；`task reminders` 同义）可查看当前用户的提醒，包含默认计划下的临时提醒；`task list` / `task show` 可查看默认计划中的临时任务。

```
abot 1分钟后提醒我打字
abot plan remind tk_000002 2027-01-02 09:00 | every=daily
abot plan remind | time=23:21 | title=打字 | notify=2222,group:999
abot plan reminders
```

到期后由 AstrBot 主动消息推送（默认每 30 秒扫描一次）。任务提醒推送包含任务 ID 与任务名称（如 `⏰ 任务提醒：tk_000002 写周报（2027-01-02 09:00）`）。时间支持 `YYYY-MM-DD [HH:MM]`、`HH:MM`（今日）、`今天/明天/today/tomorrow`、`+Nm`（N 分钟后）、`+Nh`（N 小时后）、`+Nd`（N 天后）。目标可以是任务（`tk_*`）；传计划 ID（`pl_*`）时会自动选用/创建其下任务。`notify` 支持用户 ID、`group:<群号>`、完整会话字符串；默认创建者。

### 数据文件

- 运行时数据统一存于 AstrBot 持久化目录：`<AstrBot>/data/plugin_data/ABot/plans.json`；
- 插件升级/重新安装时该目录默认保留；旧版插件目录下的 `plan_utils/data/plans.json` 首次启动会自动迁移过来。

## 可选依赖

```
pip install pilk            # QQ silk 语音转码（Python<=3.11 的预编译包）
pip install faster-whisper  # 本地中英文语音识别（首次运行会下载模型）
```

## 开发与测试

```
# 端到端冒烟（无需安装 AstrBot）
python tests/smoke_repl.py

# 单元测试（pytest 可用时）
python -m pytest tests -q
# 或纯 Python 运行
python tests/run_tests.py
```

提交代码前请同步更新 [CHANGELOG.md](CHANGELOG.md) 与 `metadata.yaml` 的版本号。

## 数据文件

运行时用户数据统一存放在 AstrBot 的插件持久化目录（**不在插件代码目录内**，重新安装/升级插件默认保留）：

```
<AstrBot 根目录>/data/plugin_data/ABot/
  plans.json     # 计划/任务/提醒/语言偏好
  data.json      # 知识词条（问题: 回答；回答可为字符串或多答案数组）
  record.json    # 语录记录
```

- 首次运行新版本时会自动把旧版插件目录中的对应文件复制到上述目录（`plan_utils/data/plans.json`、`db_utils/data.json`、`db_utils/record.json`）；目标已存在时不覆盖；
- **卸载插件时不要勾选“删除插件数据”**，否则 `data/plugin_data/ABot/` 会被 AstrBot 一并删除；
- AstrBot 的备份功能会包含 `data/plugin_data`；也可用 `abot plan export` 导出计划数据；
- 可用环境变量 `ABOT_DATA_DIR` 指定其他持久化目录（高级用法）；
- 本地 CLI/测试环境无法解析 AstrBot 数据目录时，仍回退到插件内的旧路径。

---

## v2 设想：仿生心智架构（双亲教化 × 知识图谱成长 × 代际内化）

> 完整分阶段落地方案见 [docs/design/detail_plan.md](docs/design/detail_plan.md)（含三张 PlantUML 图 + Phase 0–6 大纲）；
> 原始构想见 [基于人类亲子成长规律的仿生心智LLM架构完善方案（全算法+最终总图完整版）.md](docs/design/基于人类亲子成长规律的仿生心智LLM架构完善方案（全算法+最终总图完整版）.md)。

### 整体总结

以人类亲子成长规律为唯一底层逻辑，此前三条设想在此合一：

| 设想线 | 解决的问题 | 载体 |
|---|---|---|
| 知识侧（实体关系图谱，见下节） | "知道什么" | 知识图谱 + Wikidata 外挂 |
| 心智侧（亲子成长方案） | "是谁、怎么长大" | 双亲教化 + 记忆晋升 + 人格固化 |
| 目标线（12 岁儿童水平） | 验收标准 | 知识侧认知超儿童 × 心智侧记忆/人格/成长闭环 |

**角色定义**：

- **模型A（父本）**：API 推理模型 + 刚性人格提示词——逻辑、规则、纠错；
- **模型B（母本）**：API 对话模型 + 柔性人格提示词——语境、共情、变通；
- 双亲互纠制衡（一刚一柔），只输出"教导内容"，不参与合并；
- **子代C**：本地开源权重底座（数理/代码逻辑健全的"空模型"，权重冻结）+ 知识图谱（成长介质与记忆载体）；
- **安全宪法**：Constitutional AI 式——人类定义、人类修宪、版本化管理，子代不可篡改。

**三层成长时间尺度**（"推理即学习"的落地形态：KG 在长，权重不动）：

- **L1 实时**（每轮对话）：抽取实体关系，KG 增量更新，记忆打分；
- **L2 中期**（天/周）：双亲交叉验证的知识按打分晋升入 KG（≥80 分），久置记忆衰减遗忘；
- **L3 代际**（月/评测触发）：KG 高分知识蒸馏 → LoRA 微调 → merge 回底座；
  **调整过参数的模型 + 精简后的 KG = 新一代 C**（即"拆分与合并"）。

**代际接力**：成熟的 C 经四维评测达标（71/91 分）后升格为亲本，接替外部 API 模型——
家系随代际单调增强，"子代超越双亲"由修辞变为字面事实。

**ABot 的定位**：子代 C 的成长运行时（growth harness）——AstrBot 双 provider 承载父母，
Ollama 承载 C 底座，ABot 负责记忆晋升、遗忘、人格维稳、评测与代际触发。

### 架构总图（PlantUML）

> PlantUML 需相应渲染工具查看（IDE 插件 / [plantuml.com/plantuml](https://www.plantuml.com/plantuml/) 在线渲染）。

```plantuml
@startuml
skinparam defaultFontName "Microsoft YaHei"
skinparam componentStyle rectangle
skinparam shadowing false

title ABot 仿生心智架构总图\n双亲教化 × 知识图谱成长 × 代际内化

actor "用户/环境" as USER

package "输入输出" {
  component "输入：对话·知识·语音·图像" as IN
  component "输出：刚柔并济·人格统一·合规稳定" as OUT
}

package "安全宪法层（Constitutional AI）" #FFECEC {
  component "版本化宪法\n人类定义·人类修宪·子代不可篡改" as LAW
  component "输出拦截·晋升一票否决" as VETO
}

package "父母教化层（API 成熟模型）" {
  component "模型A·父本\n推理模型+刚性人格提示词\n逻辑·规则·纠错" as PA
  component "模型B·母本\n对话模型+柔性人格提示词\n语境·共情·变通" as PB
  PA <--> PB : 双亲制衡·互纠互补
}

package "子代C（本地开源权重底座）" #E8F1FF {
  component "预训练底座\n数理/代码逻辑健全的『空模型』" as CBASE
  component "知识图谱 KG\n实体·关系·记忆·溯源\n成长介质 + 记忆载体" as KG
  CBASE ..> KG : 检索参考·学习未知
}

package "记忆演化系统" #EFFFEE {
  component "短时记忆池\n轻度强化·定时衰减" as STM
  component "晋升打分\n频次30·双亲认证30\n复用20·安全20" as SCORE
  component "长时记忆\nKG 高分区·停止衰减" as LTM
  component "仿生遗忘\n久置衰减·低于阈值降级回流" as DECAY
}

package "人格维稳" {
  component "人格基线 persona.json" as PERSONA
  component "偏差校准·矛盾认知驳回" as CALIB
}

package "成长引擎（三层时间尺度）" #FFF8E1 {
  component "L1 实时：对话中 KG 增量\n抽取实体关系·写记忆·打分" as G1
  component "L2 中期：晋升与遗忘\n天/周·双亲验证知识入 KG" as G2
  component "L3 代际：蒸馏内化\n月·高分知识→SFT→LoRA→merge" as G3
}

package "评测与代际接力" {
  component "四维成长评测\n认知30·人格30·刚柔20·安全20" as EVAL
  component "代际转换（拆分与合并）\n新权重 + 精简 KG = 新一代 C" as GEN
  component "亲本升格\n成熟 C 晋升亲本·家系代际增强" as ASCEND
}

USER --> IN
IN --> PA : 教导请求
IN --> PB : 教导请求
IN --> CBASE : 对话交互
PA --> SCORE : 交叉认证
PB --> SCORE : 交叉认证
CBASE --> OUT
STM --> SCORE
SCORE --> LTM : ≥80 分晋升
LTM --> KG
DECAY --> STM : 降级回流
G1 --> KG
G2 --> SCORE
KG --> EVAL
CBASE --> EVAL
EVAL --> GEN : 71/91 分触发
GEN --> CBASE : merge 新权重
GEN --> ASCEND : 成熟 C 升格
ASCEND --> PA : 接替亲本
ASCEND --> PB
PERSONA --> CBASE
CALIB --> PERSONA
LAW ..> VETO
VETO ..> OUT
VETO ..> SCORE
@enduml
```

记忆条目生命周期、三层成长闭环两张补充图见 [docs/design/detail_plan.md](docs/design/detail_plan.md)。

---

## v2 设想 · 知识侧：实体关系图谱 + 图引导推理（v2.x 方向）

> 当前 LLM 以自回归生成为主，隐式世界模型不可控、不可审计；长推理链存在误差累积，
> 且模型不知道自己"不知道什么"。如果把知识从扁平的 `问题 => 回答` 升级为
> **物理世界实体关联关系的显式图谱**，就能实现"图谱提供思路 + LLM 给出操作细节"：
> 图谱给出可控、可审计的推理骨架，LLM 负责填充自然语言细节。

### 与业界方案的对应

该设想与 2024 年以来被验证的神经符号融合方向一致，落地时可参考：

| 方案 | 机制 | 对本项目的参考价值 |
|---|---|---|
| Microsoft GraphRAG | LLM 抽三元组 → 社区聚类 → 层次摘要 | 建图管线参考（全量建图成本高） |
| LightRAG | 实体/关系双层检索 + 增量更新 | 最贴合本项目量级，建图成本约为 GraphRAG 的 1/10 |
| Think-on-Graph (ToG) | LLM 在图谱上规划搜索路径再作答 | "图谱提供思路"的论文级实现 |
| HippoRAG | KG + Personalized PageRank 多跳检索 | 多跳检索机制参考 |
| Kùzu / NetworkX | 嵌入式图存储 / 内存图库 | 插件形态优先选嵌入式，无外部服务依赖 |

### 分阶段路线

**Phase 1 — 三元组层（纯增量，不破坏现有架构）**
- `summary` / `crawl` 管道中让 LLM 把 wiki 摘要抽成 `(实体, 关系, 实体)` 三元组；
- 与 `data.json` 并行存 `graph.json`；
- 新命令 `abot graph <实体>`：展示 1 跳邻居，验证图质量。

**Phase 2 — 图检索层（核心设想落地）**
- 查询 → 实体链接（复用规范化精确匹配）→ 有界 k 跳子图扩展 → 子图序列化为上下文
  → LLM 基于图生成答案；
- 至此"图谱提供思路 + LLM 给出细节"字面成真，三层检索升级为图增强检索。

**Phase 3 — 全局理解层（可选）**
- 社区聚类摘要（迷你 GraphRAG），回答"整体脉络"类问题；
- 增量建图 + 实体消歧（"苹果"是公司还是水果），维护图的新鲜度。

### 预期收益与边界

- ✅ 显著提升：多跳关系推理、事实一致性、知识可审计（图里有没有，一目了然）；
- ⚠️ 收益有限：开放式生成、创意任务——纯 LLM 已够用，图谱增益小；
- ⚠️ 主要工程风险：实体消歧、建图成本、图谱新鲜度维护——决定项目成败的三件事。

---

### 历史 Todo（已在 v1.1.0 完成）

1. ~~添加自动抓取网页内容机制~~（`web_utils/crawler.py`，`abot crawl <url>`）
2. ~~文本分词、提名词并递归抓取~~（jieba 分词 + 维基百科递归补定义，递归深度≤2）
3. ~~record 模式切换与汇总入数据集合~~（`abot summary`）
