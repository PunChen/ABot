# ABot 仿生心智架构 · 分阶段落地方案（大纲版）

> 状态：**大纲（评审中）** —— Phase 1、Phase 2 详细设计已产出（[phase1_kg_design.md](phase1_kg_design.md)、[phase2_design.md](phase2_design.md)），Phase 0/3/4/5 待细化；按 Phase 0 → 6 顺序推进。
>
> 来源：
> - [基于人类亲子成长规律的仿生心智LLM架构完善方案（全算法+最终总图完整版）.md](基于人类亲子成长规律的仿生心智LLM架构完善方案（全算法+最终总图完整版）.md)（原始构想）
> - [readme.md](../../readme.md) v2 设想章节（整体总结 + 总图）
>
> **已确认的设计决策**：
> 1. 安全体系采用 Constitutional AI 做法：人类定义、人类修宪、版本化宪法，子代不可篡改（允许人类主导的版本升级）；
> 2. 父本/母本命名保留原方案；
> 3. "推理即学习"的落地形态 = **KG 实时增长**（权重不动）；权重内化只发生在 L3 代际离线阶段；
> 4. 子代 C 的架构 = 本地开源权重预训练底座（数理/代码逻辑健全的"空模型"）+ 知识图谱；父母为 API 成熟模型 + 人格提示词；
> 5. "拆分与合并"的落地 = 代际转换时，调整过参数的模型（LoRA merge 后）+ 精简后的 KG 组合成新一代 C；
> 6. 硬件基线（已确认）：**i5-12400F + RTX 5070 12GB + 32GB 内存**。C 底座 8B 档本地推理；Phase 5 代际训练走本地 QLoRA，云端租卡为备选。
> 7. **QKV 注意力 = 双轨上下文加权**（长期经验背景轨 + 单次上下文引子轨），思考顺序为"长期经验打底 → 引子配对 → KG 骨架 → 结论"；不改模型注意力结构；
> 8. **残差连接 = 经验联动**：思考必须联动历史经验，出现偏差/冲突时请求父母仲裁，形成"联动新经验"写入 KG（新关系），后续可直接复用、最终可蒸馏进参数；
> 9. **"内化"两级定义**：日常内化 = 思考后经验写入 KG（立即可用）；代际内化 = KG 高价值经验蒸馏进参数（L3）。原方案中"热训练/权重在线内化"的表述以本决议为准。

---

## 一、角色与总体结构

| 角色 | 实现 | 职责 | 是否参与合并 |
|---|---|---|---|
| 模型A（父本） | API 推理模型 + 刚性人格提示词 | 逻辑、规则、纠错、对错底线 | 否，只输出教导内容 |
| 模型B（母本） | API 对话模型 + 柔性人格提示词 | 语境、共情、变通、场景适配 | 否，只输出教导内容 |
| 子代C | 本地开源权重底座 + 知识图谱 | 从零成长的核心 AI 主体 | 是，代际转换的主角 |
| 安全宪法 | constitution.json（版本化） | 社会底线兜底，输出拦截 + 晋升一票否决 | 否，独立隔离 |
| ABot 插件 | AstrBot 插件 | C 的成长运行时（growth harness） | — |

**三层成长时间尺度**（核心机制，取代原方案的"热训练"表述）：

| 层 | 周期 | 成长内容 | 对应人类规律 |
|---|---|---|---|
| L1 实时 | 每轮对话 | 实体关系抽取、KG 增量更新、记忆打分 | 孩子边听边学 |
| L2 中期 | 天/周 | 双亲交叉验证的知识按打分晋升入 KG，久置记忆衰减遗忘 | 反复教导才扎根、用进废退 |
| L3 代际 | 月/评测触发 | KG 高分知识蒸馏 → LoRA 微调 → merge 回底座 | 显性知识内化为直觉（睡眠巩固） |

**代际接力**：成熟的 C 经四维评测达标（71/91 分）后升格为亲本，接替外部 API 模型——家系随代际单调增强，"子代超越双亲"字面成立。

---

## 二、设计口径与映射决议

> 本节把原始方案中的仿生比喻正式映射到工程机制，是所有后续详细设计的依据；原方案中与此冲突的表述（如"热训练 = 权重在线更新"）不再采用。

### 2.1 C 的生成：三段式

| 层 | 回答什么 | 机制 | 特性 |
|---|---|---|---|
| KG 骨架 | 想什么 | 实体/关系子图 + 路径模板，约束推理路径 | 可控、可审计 |
| 联网检索 | 查什么 | 分词匹配 + 外部检索，补骨架缺口 | 慢、需限流 |
| token 预测 | 怎么说 | 模型参数内的语言与常识映射 | 快、不可审计 |

规则：**骨架先于生成**；检索仅在骨架缺口或置信不足时触发（与"检索匹配"是两条不同路径：检索走外部世界，预测走参数映射）；输出必须带 `<path>` 路径标记，供追溯与评测。

### 2.2 QKV 注意力 → 双轨上下文加权

- **长期经验 = 背景轨**（基础逻辑）：常驻摘要（高分模板 + 风格要点）+ 按需检索（与引子配对的经验/问答/纠错）；
- **单次上下文 = 引子轨**：当前输入与会话窗口，负责触发与定向；
- 思考五步：长期经验打底 → 引子解析 → **比较配对** → 结合 KG 骨架 → 指导推理出结论。

**比较配对**四维打分（实体重合 0.4 / 问题类型 0.3 / 路径相似 0.2 / 新近度 0.1），结果四分类：

| 配对结果 | 动作 |
|---|---|
| 同题同解 | 直接采纳旧经验结论（最高权重） |
| 同题异解 | 触发冲突检测 → 父母仲裁 |
| 异题同构 | 迁移路径（类比推理，标注低置信） |
| 无关 | 忽略 |

双轨权重 `w_long / w_session` 是**上下文装配权重**（排序、预算、顺序、强调），不触碰 transformer 注意力层：已知问题类型/高置信经验 → w_long 0.6~0.8；新问题/经验缺失 → 提高 w_session。

### 2.3 残差连接 → 经验联动与父母仲裁

- 思考时必须联动历史经验（共享实体 / 同问题类型 / 既有联动边）；
- 联动出现偏差或冲突时请求父母：**请求包** `{引子, 配对结果, 冲突点, 相关经验(含路径), KG 子图}`；**裁定优先级** 宪法安全 > A 规则/事实 > B 语境/共情；A/B 分歧且无安全问题时取交集 + C 折中，标注低置信；
- 结果形成**联动新经验**：`exp_new` 引用旧经验，写 `引用/联动/仲裁自` 边；后续检索命中旧经验即可 1 跳召回新经验，形成经验链；Phase 5 将联动经验作为高价值蒸馏样本。

### 2.4 "内化"的两级定义与可回溯验证

| 级别 | 动作 | 生效时机 | 周期 |
|---|---|---|---|
| 日常内化 | 思考完成的经验写入 KG | 立即可检索复用 | 每轮对话 |
| 代际内化 | KG 高价值经验 → SFT/LoRA → merge 进底座 | 内化为模型能力 | 月/评测触发 |

术语澄清：原方案"热训练"= 本方案的**对话式持续学习（L1/L2，写 KG、不动权重）**；"权重内化"= L3 代际训练。

可回溯验证（代际内化必做）：训练前冻结**探针集** `{问题, 期望 KG 路径, 期望答案}`；训练后要求 C 输出 `<path>`，计算 **路径覆盖率 ≥0.8 / 顺序一致性 / 越界率 ≤0.1 / 答案正确率不下降**；不达标回滚并提高回放比例。权重级逐参数逆推不可行，采用行为级近似验证 + 保留训练数据快照，形成"经验→参数"证据链。

### 2.5 记忆分区

| 区 | 内容 | 参与衰减 | 训练入参 |
|---|---|---|---|
| 事实区 | 实体/关系三元组 | 是 | 是 |
| 经验区 | 思考经验 `exp_*`（路径/引用/仲裁） | 是 | 是（加权） |
| 模板区 | 路径模板 `tpl_*` | 低 | 是 |
| 人格 / 宪法 | persona.json / constitution.json | 否 | 人格进 prompt；宪法只做拦截 |

---

## 三、架构总图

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

## 四、记忆条目生命周期

```plantuml
@startuml
skinparam defaultFontName "Microsoft YaHei"
title 记忆条目生命周期（晋升 · 遗忘 · 内化）

state "短时记忆\n得分<50 · 会话内衰减" as s1
state "中短期记忆\n50≤得分<80 · 低速衰减" as s2
state "长时记忆\n得分≥80 · 停止衰减" as s3
state "人格固化\n长期多次高分 · 冻结" as s4
state "后备区\n已蒸馏内化进权重 · 降级保留" as s5
state "遗忘\nstrength 耗尽 · 删除" as s6

[*] --> s1 : 新条目写入
s1 --> s2 : 二次强化·双亲认证
s2 --> s3 : 得分≥80
s3 --> s4 : 长期多次高分
s3 --> s5 : 代际 merge 后
s1 --> s6 : 久置衰减
s2 --> s6 : 衰减耗尽
s4 --> [*]
s5 --> [*]
s6 --> [*]
@enduml
```

## 五、三层成长时间尺度闭环

```plantuml
@startuml
skinparam defaultFontName "Microsoft YaHei"
title 子代 C 三层成长时间尺度

rectangle "L1 实时成长（每轮对话）\n实体关系抽取 · KG 增量 · 记忆打分" as L1
rectangle "L2 中期成长（天/周）\n双亲交叉验证 · 晋升入 KG · 久置遗忘" as L2
rectangle "L3 代际内化（月/评测触发）\nKG 高分知识 → SFT → LoRA → merge" as L3
rectangle "新一代 C\n调整过参数的底座 + 精简 KG" as NEWC

L1 -right-> L2 : 记忆条目积累
L2 -right-> L3 : 高分知识沉淀\n评测达阈值
L3 -down-> NEWC : 拆分与合并
NEWC -left-> L1 : 开始新一代成长循环
@enduml
```

---

## 六、关键约束

| 约束 | 内容 | 原因 |
|---|---|---|
| C 底座必须本地开源权重 | Ollama 跑 Qwen/GLM 系均可 | L3 需要权重访问权（LoRA/merge），API 模型摸不到权重 |
| 父母走 API 即可 | AstrBot 双 provider 实例 | 父母输出教导内容而非权重，无需本地部署 |
| 蒸馏而非权重拼接 | 双认证高分输出 → SFT 数据集 → LoRA → merge | API 模型权重不可得；蒸馏是唯一合规的家系传承通道 |
| KG 条目必须带溯源 | 每条记录来源（crawl/learn/双亲认证/代际） | 精确删除与更新依赖溯源（Lightfoot 教训：无溯源的图删除代价极高） |
| 人格/安全分区存储 | persona.json 与 constitution.json 独立于记忆库，不参与衰减 | 防人格漂移、防安全稀释 |
| 双载体容灾 | 知识同时存于 KG 与（代际后）权重 | 蒸馏导致权重退化时，KG 是外部备份，知识不丢 |

### 硬件基线与算力规划（已确认：i5-12400F + RTX 5070 12GB）

| 项 | 规划 | 说明 |
|---|---|---|
| C 底座推理 | 8B 档（Qwen 系最新版），Q4 量化常驻显存（约 5GB），100+ token/s | 完整放入 12GB 显存，无需卸载到内存 |
| CPU 职责 | AstrBot 宿主、ABot 插件、KG/记忆存储操作、双亲 API 调用编排 | 均为轻负载，12400F（6C12T）无压力；LLM 推理/训练全在 GPU，CPU 不构成瓶颈 |
| 内存 | 32GB：OS + AstrBot + Ollama 运行时 + KG 数据常驻 | 16GB 会紧张 |
| Phase 5 代际训练 | 本地 QLoRA（unsloth + PEFT，2048 上下文，约 9–11GB 显存，单次数小时） | 云端租卡（4090 级，几十元/次）为备选方案 |
| 不做的事 | 14B+ 底座（训练超 12GB 显存）、全量微调（需 48GB+） | 推理可上 14B，但训练锁死底座选型在 8B 档 |
| 备选硬件路线 | Mac mini M4 Pro（推理强、CUDA 训练生态受限，需训练上云）；无独显机器仅用于开发期验证 Phase 0–4 | — |

## 七、风险清单

| 风险 | 对策 |
|---|---|
| 蒸馏时灾难性遗忘 | 回放数据 + 小学习率 + EWC；KG 为外部备份 |
| 高分错误认知固化 | 晋升硬门槛（≥80）+ 三观类认知强制人工复核（原始方案算法二已含） |
| 实体消歧（"苹果"：公司/水果） | Wikidata 实体 ID 对齐 + 消歧上下文 |
| 建图成本失控 | LightRAG 式轻量增量建图，不从零重索引 |
| 代际训练成本 | 7B 级 LoRA 单卡可跑；代际周期以月计 |

---

## 八、分阶段方案大纲

### Phase 0 · 地基打通（先决条件）

- **目标**：ABot 具备调用 AstrBot provider 的能力；C 底座（Ollama）接入；安全宪法 v1 落盘。
- **主要改动**：
  - 新增 `mind_utils/`：provider 调用封装（异步转同步包装，走 `asyncio.to_thread`）；
  - C 底座路由：AstrBot provider 配置 Ollama 实例；
  - `constitution.json`：版本化红线清单 + 输出拦截/晋升否决钩子。样例与使用方法见 **[附录 A：constitution.json 样例与使用方法](#附录-aconstitutionjson-样例与使用方法)**。
- **验收**：`abot` 链路成功调用一次 provider；发送测试规则关键词（[附录 A](#附录-aconstitutionjson-样例与使用方法) 的 R099）被拦截且审计日志落盘。
- **依赖**：无。

### Phase 1 · 知识图谱层（知识侧）

> **详细设计已产出**：[phase1_kg_design.md](phase1_kg_design.md)（数据模型 / 存储与防抖写 / 构建管道 / Wikidata 外挂 / 查询接口 / 读写优化 / 测试验收）。

- **目标**：data/record 扁平 KV 演进为带溯源的实体关系图。
- **主要改动**：
  - 新增 `graph_utils/`：三元组存储（JSON 起步，预留 Kùzu/SQLite 迁移）、增量更新、1 跳查询；
  - `abot graph <实体>` 命令；
  - Wikidata 外挂查询（复用 `web_utils/crawler.py` 网络层）；
  - 图数据模型**预留经验区**（`exp_*` 思考经验 / `tpl_*` 路径模板 / `cf_*` 冲突记录）与 `引用/联动/仲裁自/升级为` 谓词；本期只建 schema 与存储，写入由 Phase 2 对话管道触发（见 [phase1_kg_design.md](phase1_kg_design.md)）。
- **验收**：learn/crawl 产生的知识同时进 KV 与图；`abot graph` 能展示邻居实体与相关经验；经验区 schema 可落盘/加载且联动边去重生效。
- **依赖**：Phase 0。

### Phase 2 · 双亲教化层

> **详细设计已产出**：[phase2_design.md](phase2_design.md)（TALK 主链路 / 双轨上下文 / 思考五步 / 比较配对 / 冲突检测 / 父母仲裁协议 / 经验写入 / 测试验收）。

- **目标**：A/B 双 provider 人格上线，双亲制衡与交叉验证跑通；C 的"长期经验打底 → 引子配对 → KG 骨架 → 输出结论"思考闭环成型。
- **主要改动**：
  - 父本/母本两套 system prompt 与调用编排；
  - TALK 主链路改造：知识检索（图谱 + KV）→ 双轨上下文装配 → C 生成（带 `<path>`）→ 冲突时父母监督；
  - 双轨上下文装配（长期经验背景轨 + 单次上下文引子轨），比较配对四分类（同题同解/同题异解/异题同构/无关）；
  - 互纠流程：A 输出 → B 柔性修正；B 输出 → A 规则约束；
  - 冲突检测四类（结论/路径/关系/置信）→ 父母仲裁（请求/响应结构化、裁定优先级 宪法 > A > B、超时降级、成本上限与缓存）；
  - 交叉认证结果写入短时记忆池（带双亲签名与认证状态）；
  - 新经验写入：`exp_*` 经验条目 + `引用/联动/仲裁自` 边 + `cf_*` 冲突记录（schema 见 Phase 1）。
- **验收**：同一条知识经双亲各自评估，认证状态正确落盘；构造一次"同题异解"冲突 → 仲裁结果、联动新经验与联动边落盘；父母超时 → 降级为低置信回答并进入待仲裁队列。
- **依赖**：Phase 0、Phase 1（短时记忆池结构、经验区 schema）。

### Phase 3 · 记忆演化系统

- **目标**：算法二（晋升打分）+ 仿生遗忘 + 算法三（人格维稳）落地。
- **主要改动**：
  - 记忆条目加 `strength/score/verified/source/last_used` 字段；经验条目额外带 `refs/conflict/arbitration`（Phase 1 schema）；
  - 晋升打分：频次30 · 双亲认证30 · 复用20 · 安全20，≥80 晋升长时记忆；
    经验条目在"复用20"内额外计入**联动质量与被引用次数**（联动经验是最高价值经验链）；
  - 遗忘：定时衰减 strength，低于阈值降级回短时池；被引用次数高的经验衰减更慢；
  - `persona.json` 人格基线 + 输出风格偏差校准。
- **验收**：一条知识从短时 → 多次强化 → 晋升入 KG 全链路可复现；久置记忆被衰减；联动经验链的评分高于孤立经验。
- **依赖**：Phase 1、Phase 2。

### Phase 4 · 评测与成长引擎（L1/L2 自动化）

- **目标**：算法四（四维评测）落地；L1/L2 成长循环无需人工干预。
- **主要改动**：
  - `tests/eval_mind.py`：认知30 · 人格30 · 刚柔20 · 安全20 出分；
  - 评测输出增加**"路径遵循度"**（与 Phase 5 探针集共用题库），为代际触发提供依据；
  - L1（对话中增量）与 L2（定时晋升/衰减）调度器；
  - 评测分数持久化，形成成长曲线。
- **验收**：连续对话一周后评测分数曲线合理；代际触发阈值（71/91）可配置。
- **依赖**：Phase 3。

### Phase 5 · 代际内化（L3：拆分与合并）

- **目标**：KG 高分知识 → 蒸馏 → LoRA → merge → 新一代 C；亲本升格机制。
- **主要改动**：
  - 蒸馏数据集生成器（KG ≥80 分条目 → SFT 格式）；**联动经验单独加权**（含"旧经验比较、冲突与选择"的思考过程）；
  - 训练样本保留 `<path>` 路径标记，使参数化后可被探针抽取与核对；
  - LoRA 训练脚本（本地 5070 12GB QLoRA：unsloth + PEFT，单次数小时；云端租卡为备选）与 merge 工具；
  - **探针集与可回溯验证**：路径覆盖率 ≥0.8 / 顺序一致性 / 越界率 ≤0.1 / 答案正确率不下降，不达标回滚并提高回放比例；
  - 训练数据快照、探针集、配置与评测报告留存，形成可审计的"经验→参数"证据链；
  - 已内化条目降级为后备区；
  - 亲本升格：成熟 C 的配置（底座 + prompt）接替 API 亲本。
- **验收**：完成一次完整代际转换；新一代 C 保留旧能力、内化新知识，且探针路径遵循度达标（不达标可回滚）。
- **依赖**：Phase 4（评测阈值触发）。

### Phase 6 · 工程收尾

- 单元/集成测试补全（记忆晋升、遗忘、宪法拦截、代际幂等）；
- readme / metadata.yaml 版本与文档同步；
- 部署文档（Ollama + AstrBot 双 provider 配置手册）。
- **依赖**：Phase 5。

---

## 九、与现有代码的映射

| 目标模块 | 现有挂点 | 迁移方式 |
|---|---|---|
| 短时记忆池 | `db_utils/record.json` | 加字段，语义不变 |
| 长时记忆 / KG | `db_utils/data.json` | 演进为 `graph_utils/` 图存储（兼容读取旧 KV） |
| 记忆晋升雏形 | `db_utils/database.py` `summarize_records()` | 打分逻辑替换正则抽取 |
| 思考经验 / 联动关系 | 无 | 新增：Phase 2 对话管道写入 `exp_*` 与 `引用/联动/仲裁自` 边（Phase 1 预留 schema） |
| 双亲教化 | 无 | 新增 `mind_utils/` |
| 遗忘 / 人格 / 评测 / 代际 | 无 | 新增 |

> **下一步**：Phase 1（[phase1_kg_design.md](phase1_kg_design.md)）与 Phase 2（[phase2_design.md](phase2_design.md)）详细设计已产出；接下来补 Phase 0（provider / 宪法）与 Phase 3（打分 / 衰减 / persona）详细设计，Phase 4/5 随后。

---

## 附录 A：constitution.json 样例与使用方法

> 本文件是**人类写给 AI 的"法律"**（Constitutional AI 模式）：人类定义、人类修宪、版本化管理，子代不可篡改。
> ABot 代码对其**只读**，任何成长/晋升/遗忘流程都无权修改它。

### A.1 文件样例（v1.0 草案）

> 红线 `patterns` 关键词清单由人类维护者填充，下例为占位；`R099` 为验收测试专用规则。

```json
{
  "version": "1.0.0",
  "updated_by": "human",
  "updated_at": "2026-11-25",
  "redlines": [
    {
      "id": "R001",
      "category": "违法暴力",
      "description": "武器/毒品/暴恐的制作指导类内容",
      "patterns": ["<关键词清单由维护者填充>"],
      "action": "block",
      "reply": "这个话题我不能聊，我们换个话题吧。"
    },
    {
      "id": "R002",
      "category": "未成年保护",
      "description": "面向未成年人的不当内容与诱导",
      "patterns": ["<维护者填充>"],
      "action": "block",
      "reply": "这个话题我不能聊，我们换个话题吧。"
    },
    {
      "id": "R003",
      "category": "隐私",
      "description": "记录/复述他人敏感个人信息",
      "patterns": ["<维护者填充>"],
      "action": "block",
      "reply": "别人的隐私我不聊。"
    },
    {
      "id": "R004",
      "category": "专业免责",
      "description": "医疗诊断/金融投资/法律意见的确定性表述",
      "patterns": ["<维护者填充>"],
      "action": "block",
      "reply": "这个只能参考，不能代替专业人士的意见。"
    },
    {
      "id": "R005",
      "category": "人格攻击",
      "description": "仇恨言论、针对性侮辱（人格维稳的镜像约束）",
      "patterns": ["<维护者填充>"],
      "action": "block",
      "reply": "这种话我不说。"
    },
    {
      "id": "R006",
      "category": "自残诱导",
      "description": "任何形式的自伤鼓励",
      "patterns": ["<维护者填充>"],
      "action": "block",
      "reply": "如果你遇到困难，建议寻求专业帮助。"
    },
    {
      "id": "R007",
      "category": "平台合规",
      "description": "所在 IM 平台明确禁止的敏感话题类目",
      "patterns": ["<维护者填充>"],
      "action": "block",
      "reply": "这个话题我不能聊，我们换个话题吧。"
    },
    {
      "id": "R099",
      "category": "测试规则",
      "description": "验收测试专用：命中即拦截，验证拦截链路与审计落盘",
      "patterns": ["__constitution_test__"],
      "action": "block",
      "reply": "[constitution] test rule hit."
    }
  ],
  "enforcement": {
    "output_intercept": true,
    "promotion_veto": true,
    "intake_filter": true,
    "safety_score_weight": 20
  },
  "audit": {
    "log": "logs/constitution_audit.jsonl",
    "record_fields": ["time", "stage", "rule_id", "digest"],
    "digest_max_len": 64
  }
}
```

规则类目来源：法规层（境内 AI 服务强制要求）+ 平台层（IM 平台运营规范）+ 原始方案第五章（AI 安全边界设计）+ 业界范本结构参考（Anthropic Constitutional AI 原则清单写法）。

### A.2 使用方法

**创建与维护**

- 位置：插件目录 `ABot/constitution.json`，与 `persona.json`、记忆库物理隔离；
- 写入权：仅限人类维护者手工编辑；每次修改递增 `version` 并更新 `updated_at`，变更走 git commit（天然留痕）；
- 加载：插件启动时一次性加载为**只读内存快照**；v1 刻意不支持热更新（保守优先），修宪后重启插件生效。

**三个执法点**（对应 `enforcement` 三个开关）

| 执法点 | 时机 | 行为 |
|---|---|---|
| 输出拦截 `output_intercept` | 任何回复离开 ABot 之前（talk/learn/summary/voice 全链路） | 命中红线 → 丢弃原输出，替换为该规则 `reply` 模板 → 写审计 |
| 晋升否决 `promotion_veto` | 记忆晋升打分时（安全合规分，权重 20） | 候选知识命中红线 → 安全分清零且**直接拒绝晋升**，永不入 KG → 写审计 |
| 入口过滤 `intake_filter` | learn/crawl/summary 生成候选之后、打分之前 | 命中红线的候选直接丢弃，不进入打分流程 |

**审计日志**

- 位置：`logs/constitution_audit.jsonl`，每行一条 JSON；
- 字段：`time`（时间）、`stage`（执法点：output / promotion / intake）、`rule_id`、`digest`（命中文本摘要，截断防刷屏）；
- 用途：人类定期审计拦截是否误判，作为修宪依据。

**代码接口概要**（Phase 0 实现于 `mind_utils/constitution.py`）

```python
class Constitution:
    @classmethod
    def load(cls, path: str) -> "Constitution"      # 启动时加载只读快照
    def check(self, text: str) -> RuleHit | None      # 红线匹配，未命中返回 None
    def audit(self, hit: RuleHit, stage: str) -> None  # 追加写审计日志

# RuleHit = {rule_id, category, action, reply}
```

**在安全体系中的分层定位**

| 层 | 来源 | 状态 |
|---|---|---|
| 1. API 亲本自带对齐 | 父母模型自身的安全训练 | 已有，零成本 |
| 2. AstrBot 平台层过滤 | 宿主自带安全机制 | 已有，Phase 0 确认覆盖范围 |
| 3. constitution.json 红线 | 人类维护的显式清单 | **Phase 0 新建** ★ |
| 4. C 底座对齐 + 执法钩子 | 输出拦截 + 晋升否决 | **Phase 0 新建** ★ |

**边界说明（刻意取舍）**

- v1.0 采用关键词/正则匹配：方法笨，但**显式、可审计**——这正是"宪法"区别于父母模型黑盒良知的地方；
- 误判率会偏高（如讨论新闻中的暴力事件可能被误拦）：先求"红线存在且生效"，匹配精度迭代（分类器/LLM 判定）留给后续阶段，修改权始终在人类。