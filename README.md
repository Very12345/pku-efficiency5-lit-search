# literature-search — 使用与方法说明

一个面向「给定研究问题 + 给定材料，找出相关文献并留下筛选依据」的 Skill。
脚本做确定性工作，模型做判断题：读懂问题、选择文献真正使用的措辞、给边缘文献定级。

- 版本：1.0.0
- 依赖：Python 3.9+，**只用标准库**，无需安装任何包
- 网络：官方路径**不联网**；开发时可联网，但提交版本不依赖

---

## 1. 适用与不适用

**适用**：需要「候选文献 + 排序依据 + 查询溯源 + 遗漏说明」的检索任务；
材料是存档的数据库响应、题录导出、PDF 或混合目录。

**不适用**：单篇论文精读、全文理解、写作润色、文献库整理——题面已把这几项排除。

---

## 2. 快速上手

在 Skill 根目录执行，默认路径即官方目录：

```bash
python3 scripts/probe.py                 # P0 探测输入、识别契约与问题
python3 scripts/extract.py               # P1 抽取题录、去重合并、记录冲突
python3 scripts/build_queries.py         # P2 生成 plan.json 草稿
#  ↓ 人工/模型编辑 work/plan.json：补英文术语、同义词、缩写，修正角色标签
python3 scripts/rank.py --top 20 --table # P3 分面覆盖打分与定级
python3 scripts/emit.py --out /app/output/result.json --check   # P4 严格按契约出件
```

本地跑夹具时加 `--input` / `--work`：

```bash
python3 scripts/probe.py --input examples/example-01/input --work /tmp/ex
```

---

## 3. 方法

### 3.1 为什么这样切分

检索任务的失败往往不在"调不到接口"，而在三处：问题理解错、术语对不上、结果说不清来路。
这三件事性质不同——最后一件是纯机械的，前两件需要判断。所以：

| 交给脚本（确定性） | 交给模型（判断） |
|---|---|
| 解析任意格式的题录 | 读懂研究问题 |
| 去重、合并、字段冲突 | 跨语言术语改写 |
| 分面覆盖打分、定级 | 分面角色归属 |
| 严格按契约渲染 | 边缘文献的取舍与理由 |
| 溯源记录、覆盖度记账 | 说明"漏了什么、为什么" |

### 3.2 分面覆盖与定级

排序不看"像不像"，看**覆盖了问题的哪几块**。问题被拆成三类分面：

- `object`：研究对象（研究什么）
- `method`：方法（怎么研究）
- `condition`：条件／比较／结果约束

每条文献对每个分面算一个覆盖度（按分面词权重加权，达到 30% 词质量即视为"覆盖"），再定级：

| 级别 | 规则 |
|---|---|
| `core` | 覆盖 object，且覆盖 method 或 condition，总分 ≥ 0.40 |
| `important` | 命中 ≥2 个分面，总分 ≥ 0.28 |
| `related` | 只命中 1 个分面 |
| `background` | 命中 object 但 **method 分面为空** → 判定为"题名相近但方法不符" |
| `background` | 其余弱相关，仅为上下文保留 |

`background` 的第二种情形是本 Skill 与普通关键词检索最大的行为差异：**标题命中不等于相关**。

每条结果都带 `tier_reason` 和分面命中明细，评审可逐条复核为什么是这一级。

### 3.3 缺口补检索（只做一次）

首轮排序后，若某个重要分面在前 N 条里覆盖不足阈值，脚本会从**已找到文献**中挖掘高频术语，
对同一批证据做**一次**补充扫描，并单独记录：用了哪些词、提升了哪些文献、还有哪些分面没覆盖。
只做一次是刻意设计——第二轮基本只是在重排噪声。

### 3.4 严格契约

`result.json` **只包含案例声明的键**，一个不多。字段名按契约映射（含逐条字段，
如 `paper_title`→title、`publication_year`→year、`why_relevant`→rationale）。
契约没声明、或无法映射的，写 `null` 并在 `work/contract_resolution.json` 说明。

所有不能进 `result.json` 的证据写到同级独立文件：
`candidates_full.json`（完整候选与前因后果）、`evidence.json`（覆盖度、遗漏、
不确定性、排序公式、查询计划）。

---

## 4. 输入输出

**输入**

| 路径 | 内容 |
|---|---|
| `/input/case.json` | case_id、研究问题、约束、`output_contract` |
| `/input/**` | 材料：存档响应、题录导出、PDF、说明文件 |

**输出**

| 路径 | 内容 |
|---|---|
| `/app/output/result.json` | 严格符合契约的结果 |
| `/app/output/candidates_full.json` | 候选全字段（含摘要、分面覆盖） |
| `/app/output/evidence.json` | 契约解析、覆盖度、遗漏、不确定性、排序依据、查询计划 |
| `/app/work/*` | 中间证据：probe、records、plan、ranked、coverage、emit_check |

---

## 5. 异常与边界（已实现并有夹具覆盖）

| 情形 | 行为 |
|---|---|
| 输入目录为空 | `status: failed`，说明缺什么；不合成语料 |
| 某个文件损坏 | 记入 `known_gaps`（`access`），继续处理其余文件 |
| 零条记录 | `status: partial`，`known_gaps` 给出 `recall` 条目 |
| 无 DOI 但来源可靠 | 保留，标 `missing_but_sourced`，在 `why_relevant` 里说明 |
| 同工作预印本与期刊版 | 按 DOI 合并，年份/期刊冲突**保留不覆盖** |
| 题名相近但方法不符 | 判 `background` 并写明理由 |
| 契约字段无法映射 | 写 `null` 并单列，不猜 |
| 首轮漏掉分面 | 一次补充扫描 + 单独记录增益与残留遗漏 |

---

## 6. 限制（如实说明）

1. **相关性是词面代理**。离线路径没有语义模型，覆盖度基于词面匹配；
   这正是需要模型介入定级与写理由的原因，不宣称语义理解。
2. **召回受材料边界限制**。结果不超出 `/input` 提供的证据；不联网即不覆盖实时数据库。
3. **内置词表很小**。只覆盖通用科研词汇；领域术语由模型在 `plan.json` 补，
   这是刻意设计，不是遗漏。
4. **PDF 只做低置信度抽取**。没有可用的 PDF 文本工具时，PDF 被记为不可读，
   不会凭文件名臆测内容。
5. **不做全文理解**。题面明确排除。

---

## 7. 自查方法

```bash
python3 scripts/verify.py --result <out> --input /input     # 逐条回查：文献是否真的在材料里
python3 scripts/emit.py --work <work> --out <out> --check    # 退出码 5 表示有检查未过
cat <work>/emit_check.json                                   # 逐项结果
cat <work>/coverage_extract.json                             # 每个文件的解析情况
```

自查清单：

- [ ] `result.json` 的键集合与契约完全一致（`keys_match_contract`）
- [ ] 逐条字段集合与契约一致（`item_keys_match_contract`）
- [ ] `verify.py` 退出码为 0（每条候选的 DOI/标题都能在输入文件里找到，且文件哈希未变）
- [ ] 每条候选都能凭 `evidence` 的文件名 + locator 回到原文
- [ ] `status: partial` 时 `known_gaps` 非空
- [ ] 没有 DOI/年份/期刊是凭印象补的

---

## 8. 开发期验证记录（实测，非官方评测）

官方 3 个案例不可见，以下为自建夹具与本地对照，所有数字为本机实测。

### 8.1 三个夹具

| 夹具 | 材料 | 记录数 | 结果 |
|---|---|---|---|
| example-01 | 1 份合成存档响应（含 1 条方法不符陷阱） | 3 | 陷阱判为 background，并写明"matches the research object but not the method" |
| example-02-real | 5 条**真实** Crossref 题录（英文文献/英文问题） | 5 | 3 core / 1 related / 1 background，字段全部来自材料 |
| case-a | 2 份 Crossref 真实响应 + 1 份落地页导出 + 版本 CSV | 14 | 无 DOI 记录保留；预印本与期刊版合并并保留年份/期刊冲突 |
| example-03-degraded | 仅 case.json + 1 个损坏 JSON + 说明文本 | 0 | `status: partial`，`known_gaps` 三条，五个阶段全部退出码 0 |

### 8.2 与基线的对照

案例 case-a，两条件同输入、同模型、同 900s/64 请求预算；基线被明确要求不得使用任何 Skill。

k=5

| 条件 | P@5 | nDCG@5 | Recall@5 (grade3) |
|---|---|---|---|
| 基线（无 Skill） | 0.800 | 0.830 | 0.571 |
| 本 Skill | **1.000** | **0.878** | 0.571 |

k=8（本案 `top_k`）

| 条件 | P@8 | nDCG@8 | Recall@8 (grade3) |
|---|---|---|---|
| 基线（无 Skill） | 0.875 | 0.763 | 0.571 |
| 本 Skill | **1.000** | **0.898** | **0.857** |

**需要说清楚的三点：**

1. gold 是作者按题名/摘要标注的本地标准（分级 3/2/1），**不是官方 gold**，数字只用于两条件比较。
2. 这轮对照首先抓到的是本 Skill 自己的两个缺陷——合并时取到最不完整的记录、
   `source_evidence` 被 venue 抢先匹配。修复前本 Skill 的 nDCG 反而低于基线。
   也就是说，这个数字是修完 bug 之后的，不是设计时的预期。
3. 语料只有 14 条时，基线可以直接通读全部记录，优势本来就不该体现在召回上。
   本 Skill 在这个规模上的价值是：排序可复现、每条带分面覆盖明细、契约字段自动对齐、
   证据可回溯。**更大赛语料下是否仍有增益，本轮没有验证，不作宣称。**

### 8.3 原生加载

在 DeepSeek Harness 中作为用户 Skill 安装后，被自动发现并可由 `skill` 工具加载；
独立上下文的子代理按其 SKILL.md 跑完 P0–P4，产出严格符合契约的 `result.json`。

## 9. 维护

- 新增可识别的题录字段：改 `scripts/_common.py` 的 `TITLE_KEYS` / `VENUE_KEYS` 等常量。
- 新增跳过解析的嵌套结构：改 `_common.SKIP_SUBTREES`。
- 调整定级阈值：改 `scripts/rank.py` 的 `FACET_SATURATION` 与 `tier_for`。
- 扩充通用词表：改 `assets/lexicon.json`（领域词请放在 `plan.json`，不要塞进通用词表）。
- 新增数据源说明：改 `references/sources.md`。

改动后请重跑 `examples/example-01/` 的三个断言：核心论文仍为 core、
方法不符陷阱仍为 background、结果键仍与契约一致。
