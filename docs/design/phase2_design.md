# Phase 2 · 双亲教化层 详细设计（思考闭环与经验联动）

> 状态：**设计稿，待评审**。对应 [detail_plan.md](detail_plan.md) Phase 2、[detail_plan.md](detail_plan.md) 第二节"设计口径与映射决议"（QKV = 双轨上下文加权；残差 = 经验联动；内化两级定义）。
> 范围：TALK 主链路改造、双轨上下文装配、思考五步、比较配对、冲突检测、父母仲裁协议、经验写入 KG。
> 不在本期：记忆打分/遗忘（Phase 3，见 detail_plan）、评测体系（Phase 4）、权重训练与代际内化（Phase 5）。
> 数据结构：`exp_*` / `tpl_*` / `cf_*` 的字段定义见 [phase1_kg_design.md](phase1_kg_design.md) 2.3–2.5。

---

## 一、设计目标

1. **生成三段式**：KG 骨架（想什么）+ 联网检索（查什么，仅缺口时）+ token 预测（怎么说）；
2. **思考顺序**：长期经验打底 → 引子触发 → 比较配对 → 结合 KG 骨架 → 输出结论；
3. **经验联动**：思考强制联动历史经验；出现偏差/冲突时请求父母仲裁，形成"联动新经验"写入 KG；
4. **可追溯**：所有输出带 `<path>` 路径标记，供评测（Phase 4）与代际探针（Phase 5）核对；
5. **可降级**：provider 未配置或不可用时回退 v1 三层检索（`db.find`），不破坏现有能力。

---

## 二、术语与口径

| 术语 | 定义 |
|---|---|
| 引子 | 当前输入 + 最近 N 轮会话（默认 N=4），触发本轮思考 |
| 长期经验 | 事实 + 经验条目 + 路径模板；分"常驻摘要"与"按需检索"两级 |
| 配对 | 引子与长期经验的四维比较，产出四分类结果 |
| 骨架 | KG 子图（实体+关系）+ 匹配的路径模板，约束推理路径 |
| 联动 | 经验之间可复用的关联（共享实体/同问题类型/既有 `联动` 边） |
| 仲裁 | 联动冲突时请求父母模型裁定并给结论 |
| 经验条目 | 一次思考的固化产物：问题—路径—结论—引用（`exp_*`） |
| 路径模板 | 多条同类经验收敛出的可复用步骤（`tpl_*`） |

---

## 三、TALK 主链路改造

现有 v1 链路：

```
abot <text> → process_event → bot.on_text(TALK) → TalkMode.process → db.find
```

v2 改造后（TALK 模式）：

```
process_event
 └─ bot.on_text(TALK)
     └─ TalkMode.process
         └─ mind.think(question, session)            # 新增 mind_utils/
             ① retrieve  实体链接 + KG 子图 + 事实/经验检索
             ② pair      与长期经验比较配对（四分类）
             ③ assemble  双轨上下文装配
             ④ generate  provider(C, Ollama) 生成，要求 <path>
             ⑤ supervise 仅冲突/新知识时调用父母仲裁
             ⑥ write     经验写入 KG（exp + 联动边 + cf）
         └─ 返回答案（process_event 原样返回）
 └─ main.py _build_result（文本/语音，沿用既有链路）
```

**降级**：`mind` 未配置（无 provider）时，TalkMode 直接走 `db.find`（v1 行为），日志标注 `fallback=v1`。

**会话定义**：`session = 最近 N 轮问答（N=4，可配）`；跨会话的历史经验只通过长期经验轨参与。

---

## 四、双轨上下文装配

### 4.1 提示词结构

```
[系统] 人格基线 + 宪法摘要（原则级，不含红线关键词）
[长期经验 · 背景与基础逻辑]
  - 常驻摘要：高分路径模板 top-5 + 风格要点
  - 本次检索：相似经验/问答/纠错（含路径与结论，top-k）
[当前引子]
  - 最近 2–4 轮对话（超长摘要）
  - 当前问题
[配对结果]
  - 与长期经验的一致点 / 差异点 / 冲突点
[KG 骨架]
  - 实体卡 + 关系路径 + 适用路径模板（有界：max_nodes=20, max_edges=40）
[输出要求]
  - 先输出 <path>推理路径</path>，再给结论；不确定处标注置信度
```

### 4.2 预算（以 8k 上下文为例）

| 区块 | 预算（token） | 裁剪优先级 |
|---|---|---|
| 系统（人格 + 宪法摘要） | 300–600 | 低 |
| 长期经验（摘要 + 检索） | 800–1500 | 中 |
| 引子（历史 + 问题） | 300–800 | 中高 |
| 配对结果 | 200–400 | 中 |
| KG 骨架 | 800–1500 | **最低（保底）** |
| 输出预留 | 500–800 | — |

裁剪顺序：检索摘要 → 经验 → 历史 → 骨架压缩（压到 1 跳、只保留与锚点直接相连的边）。

### 4.3 双轨权重（装配级，不改注意力层）

```
rel(e) = 0.4·实体重合 + 0.3·问题类型匹配 + 0.2·路径相似 + 0.1·新近度
w_long 基准 0.6：已知问题类型/高置信经验 → 0.6~0.8；新问题/经验缺失 → 0.4~0.5
w_session = 1 - w_long（独立归一）
```

落地方式：候选排序截断、上下文块顺序、关键句重复强调——**不修改模型参数**。

---

## 五、思考五步与伪代码

```
def think(question, session):
    anchors   = link_entities(question, session)                  # 引子解析
    base      = load_experience_summary()                         # 长期经验打底
    cands     = retrieve_experiences(anchors, base, k=5)          # 按需检索
    pairing   = pair(cands, question)                             # 四维打分 + 四分类
    skeleton  = build_skeleton(anchors, pairing)                  # KG 子图 + 路径模板
    conflicts = detect_conflicts(pairing, skeleton)               # 四类冲突
    advice    = ask_parents(question, pairing, conflicts, skeleton) if conflicts else None
    if advice:
        skeleton = merge_advice(skeleton, advice)
    answer, path = generate(question, base, pairing, skeleton)    # 要求 <path>
    exp = make_experience(question, path, answer,
                          refs=pairing.exp_ids,
                          conflict=conflicts, arbitration=advice)
    graph.upsert_experience(exp)                                  # 幂等写入
    return {"answer": answer, "path": path, "exp_id": exp["id"]}
```

---

## 六、比较配对

### 6.1 四维打分

```
entity_overlap = |anchors ∩ exp.anchors| / |anchors ∪ exp.anchors|
type_match     = 1 if 同 problem_type else 0
path_sim       = LCS(谓词序列) / max(len(谓词序列))
recency        = exp(-days_since_last_used / 30)
score          = 0.4·entity_overlap + 0.3·type_match + 0.2·path_sim + 0.1·recency
```

候选门槛：`score ≥ 0.45`；top-k=5（可配）。

### 6.2 四分类判定

| 分类 | 判定条件 | 动作 |
|---|---|---|
| 同题同解 | `type_match=1` 且 `entity_overlap≥0.5` 且结论方向一致 | 采纳旧经验结论（最高权重） |
| 同题异解 | `type_match=1` 且 `entity_overlap≥0.5` 且结论方向相反 | **触发冲突检测 → 父母仲裁** |
| 异题同构 | `path_sim≥0.7` 且 `type_match=0` | 迁移路径（类比，标注低置信） |
| 无关 | 其余 | 忽略 |

### 6.3 配对结果的使用

- 同题同解：作为"长期经验"直接进上下文，生成时可复用其结论与理由；
- 同题异解：进入仲裁（见第七、八节），仲裁结果作为本次骨架的修正；
- 异题同构：只迁移步骤，不迁移结论；
- 无关：不进入上下文，避免噪声。

---

## 七、冲突检测

| 类型 | 判据 | 是否升级仲裁 |
|---|---|---|
| 结论冲突 | 存在同题同解候选，且结论方向相反 | 是 |
| 路径冲突 | 同题但 `path_sim < 0.3` 且导出不同结论 | 是 |
| 关系冲突 | KG 同一 `(s,p)` 出现互斥 `o`，且 `p` 不在允许 1:N 的白名单 | 是 |
| 置信不足 | `score < 50` 或路径覆盖 < 0.5 或来源单一 | 否（走检索补血 / 低置信标注） |

1:N 白名单（允许一对多的谓词）：`包含 / 部分 / 相关 / 提及 / 属于类目`；其余谓词视为互斥。

---

## 八、父母仲裁协议

### 8.1 请求（结构化 JSON）

```json
{
  "request_id": "arb_20261125_0001",
  "question": "为什么天空是蓝色的",
  "question_norm": "为什么天空是蓝色的",
  "problem_type": "因果",
  "anchors": ["e_000001", "e_000042"],
  "pairing": [
    {"exp_id": "exp_000031", "match": "同题异解", "score": 0.72,
     "path": [["e_000001","散射","#瑞利散射"]], "answer": "因为空气散射所有颜色……"},
    {"exp_id": "exp_000077", "match": "同题异解", "score": 0.68,
     "path": [["e_000001","吸收","#蓝光"]], "answer": "因为臭氧吸收……"}
  ],
  "conflict": {"type": "结论冲突", "detail": "两条经验结论相反"},
  "skeleton": {"entities": ["e_000001"], "edges": [["e_000001","属于","e_000099"]], "templates": ["tpl_000001"]},
  "language": "zh"
}
```

### 8.2 响应（结构化 JSON）

```json
{
  "choice": "exp_000031",
  "reason": "瑞利散射是主因，吸收解释不成立",
  "conclusion": "因为瑞利散射……",
  "confidence": 0.85,
  "need_human_review": false,
  "from": "AB"
}
```

- `choice`：`exp_id` / `synthesize`（折中生成）/ `reject_all`；
- `from`：`A` / `B` / `AB`（一致）/ `AB_split`（分歧）。

### 8.3 裁定优先级

```
宪法安全  >  A（逻辑/事实/规则）  >  B（语境/共情/表达）
```

- A/B 分歧且均无安全问题 → 取交集；交集为空时 C 生成折中，`confidence=low`，`need_human_review=true`（进入人工复核队列）。

### 8.4 调用策略与成本控制

| 项 | 默认 | 说明 |
|---|---|---|
| 调用顺序 | 串行 A → B | B 可见 A 的裁定，做语境复核 |
| 超时 | 45s/次 | 超时视为该亲本不可用 |
| 重试 | 1 次 | 仅网络类错误 |
| 每日上限 | 200 次仲裁 | 超出后仅记录冲突、不调用 |
| 冲突缓存 | 24h | key = hash(question_norm + 冲突类型 + exp ids)，相同冲突复用裁定 |
| 失败降级 | 低置信回答 + 待仲裁队列 | `cf_*` 写 `resolution=null`，下次可重试 |

### 8.5 审计

每次仲裁写 `cf_*`（字段见 [phase1_kg_design.md](phase1_kg_design.md) 2.5），记录耗时、`from`、是否人工复核；用于调阈值与成本评估。

---

## 九、经验写入 KG

### 9.1 写入时机

| 场景 | 写入 | source |
|---|---|---|
| 普通成功思考 | `exp_*`（无冲突） | `self` |
| 仲裁后 | `exp_*` + `引用/联动/仲裁自` 边 + `cf_*` | `parent` |
| 同类经验累计达标 | 升级 `tpl_*`（Phase 3 触发） | `parent` |

### 9.2 幂等与去重

`hash(question_norm + path + answer)` 相同视为同一条经验：不新增，仅 `use_count += 1`、合并 `refs`。

### 9.3 经验链

检索命中旧经验时，经 `联动` 边 1 跳召回关联经验（`find_experiences(seed_ids)`），作为"长期经验"的候选；避免链路过长（默认只取 1 跳）。

### 9.4 与事实区的一致性

经验 `path` 中的实体/关系必须存在于图中，或在本轮写入时 upsert（`source=experience`）；若 upsert 失败 → 经验写入回滚并记录日志，**不给答案**（避免产生无依据的经验）。

---

## 十、数据流图

```plantuml
@startuml
skinparam defaultFontName "Microsoft YaHei"
skinparam componentStyle rectangle
skinparam shadowing false

title Phase 2 · 思考闭环与经验联动

actor "用户输入（引子）" as USER

package "mind_utils（新增）" {
  component "实体链接 + 检索\n（KG 事实/经验/模板）" as RET
  component "比较配对\n四维打分 + 四分类" as PAIR
  component "冲突检测\n结论/路径/关系/置信" as CONFLICT
  component "上下文装配\n双轨 + 骨架" as CTX
  component "经验写入\n幂等 + 联动边" as WRITE
}

package "父母（API）" {
  component "模型A·刚性\n规则/事实" as A
  component "模型B·柔性\n语境/共情" as B
}

package "子代 C（Ollama）" {
  component "8B 底座\n带 <path> 生成" as C
}

database "graph_utils\nentities/edges/exp/tpl/cf" as KG

USER --> RET
RET --> PAIR
PAIR --> CONFLICT
CONFLICT --> A : 冲突时仲裁请求
CONFLICT --> B
A --> CTX
B --> CTX
PAIR --> CTX
CTX --> C
C --> USER : 答案 + 路径
C --> WRITE
WRITE --> KG
KG --> RET
@enduml
```

---

## 十一、配置项（建议）

| 键 | 默认 | 说明 |
|---|---|---|
| `mind.talk.retrieval_top_k` | 5 | 经验检索条数 |
| `mind.pairing.candidate_min_score` | 0.45 | 配对候选门槛 |
| `mind.pairing.same_solution_min_score` | 0.75 | 同题同解的最低分 |
| `mind.conflict.path_sim_min` | 0.3 | 路径冲突判据 |
| `mind.context.history_turns` | 4 | 引子会话轮数 |
| `mind.context.max_nodes` / `max_edges` | 20 / 40 | 骨架上限 |
| `mind.arbitration.timeout_s` | 45 | 单亲本超时 |
| `mind.arbitration.daily_cap` | 200 | 每日仲裁上限 |
| `mind.arbitration.cache_ttl_h` | 24 | 冲突裁定缓存 |
| `mind.experience.write_on_success` | true | 成功思考是否写经验 |

> 配置载体在 Phase 0 统一确定（AstrBot `_conf_schema.json` 或等价方案）；上表为默认值建议。

---

## 十二、测试与验收

**单元测试**（`tests/test_mind.py`，mock provider 与图存储，不依赖 astrbot）：

- 配对四分类各一例（同题同解 / 同题异解 / 异题同构 / 无关）；
- 冲突检测四类各一例，置信不足不触发仲裁；
- 裁定优先级：A/B 分歧且无安全问题时走"交集/折中 + need_human_review"；
- 仲裁失败降级：父母超时 → 低置信 + 待仲裁队列；
- 经验幂等：同 problem/path/answer 重复写入不新增；
- 经验链：命中旧经验 1 跳召回联动经验；
- 上下文装配：预算裁剪顺序正确（骨架保底）。

**验收清单**（对齐 [detail_plan.md](detail_plan.md) Phase 2）：

- [ ] 同一条知识经 A/B 各自评估，认证状态正确落盘；
- [ ] 构造一次"同题异解"冲突 → 仲裁结果、`exp_*` 联动经验、`引用/联动/仲裁自` 边、`cf_*` 审计全部落盘；
- [ ] 父母超时 → 回答标注低置信，冲突进入待仲裁队列；
- [ ] 无 provider 配置时 TALK 自动回退 v1 的 `db.find`，行为与 v1 一致；
- [ ] 任意回答均带 `<path>`（可解析），供 Phase 4/5 使用。

---

## 十三、未决项

| 项 | 说明 |
|---|---|
| 阈值校准 | 0.45 / 0.75 / 0.3 等为首版经验值，需用真实对话数据校准 |
| 仲裁成本 | 200 次/日上限为建议值，需按 API 单价与预算调整 |
| 多用户/会话隔离 | 群聊场景下经验是否按用户隔离，待产品口径确定 |
| 长经验链剪枝 | 经验链 1 跳为默认，2 跳是否启用待性能测试 |
