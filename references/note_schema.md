# 文献总结与结构化笔记 Schema 与核验规范（v1）

本规范定义 **赛题三（文献总结与结构化笔记，`product-arena-06-6d8cf72b`）** 的数据结构、跨体裁论证角色映射、多粒度原文锚点、条件与局限保留规则，以及 **机器可确定性校验（`machine_verifiable`）与人工/语义复核（`human_review_required`）** 边界。

底层 `FactLedger`（`Fact`、`SourceAnchor`、`AliasEntry`、`ConflictRecord`、`EvidenceGrade`）为与 **赛题四（Nanopublication）** 共用的事实账本与证据溯源内核：**改写层（Notes / Paper Card / Knowledge Item）与原始证据层（Fact Ledger / SourceAnchor）严格分离**。

---

## 1. 四态证据等级与通用枚举

### 1.1 `evidence_grade`（四态枚举）
- `SUPPORTED`：由当前文本/图表/公式锚点直接支持，且主体、条件、范围、指标单位与极性均核对一致。**硬约束**：必须绑定 ≥1 个有效 `anchor_id`（或解析至有效 `anchor_id` 的 `fact_id`），且 `scope_checks` 不可存在 `false`。
- `CONTRADICTED`：与原文锚定证据直接矛盾，或原文内部（如正文叙述 vs 表格/附录）存在实质冲突。**硬约束**：必须绑定 ≥1 个有效 `anchor_id`（内部冲突需 ≥2 个锚点并置 `conflict_flag: true`）。
- `PLAUSIBLE_UNSTATED`：符合领域常识或合理外推，但原文未明确陈述。**硬约束**：严禁伪装为 `SUPPORTED` 或无披露写入摘要/核心结论；必须显式标记 `unstated_disclosed: true` 并登记到 `uncertainty`。
- `INSUFFICIENT_EVIDENCE`：因扫描模糊、缺图/缺表原始数据、公式缺失、预算截断或原文未交代而无法核实。**硬约束**：涉及核心槽位时必须写入 `uncertainty`，缺省维度保持 `null`，禁止臆测补全。

### 1.2 `evidence_type`（证据类型枚举）
- `direct_experiment`：直接实验/观测/统计检验结果
- `formal_derivation`：数学/理论公理推导与定理证明
- `systematic_synthesis`：多文献综述归纳或 Meta 分析汇总
- `indirect_citation`：原文转引他人文献的间接陈述
- `author_speculation`：作者在讨论/展望中提出的推测或假说

### 1.3 `scope_checks`（五维范围一致性记录）
```json
{
  "subject_ok": true,
  "condition_ok": true,
  "domain_or_sample_ok": true,
  "metric_or_unit_ok": true,
  "polarity_ok": true
}
```
若任一布尔字段为 `false`，对应断言/知识点绝不可标为 `SUPPORTED`。

---

## 2. 两层结构对齐规范（"对得上"）

为防止单一固定模板扭曲不同体裁论文的论证链条，采用 **「原生骨架 + 论证角色」两层表示**：

### 2.1 第一层：`native_outline`（忠实保留原论文标题与自然推进顺序）
```json
{
  "section_id": "sec_1",
  "section_path": "1. Introduction",
  "title": "Introduction",
  "level": 1,
  "order_index": 0,
  "page_range": [1, 2],
  "argument_role": "problem_motivation"
}
```
- `section_notes` 输出顺序必须保持 `order_index` 单调非递减，严禁将理论推导论文或系统综述硬拆为 IMRaD 固定顺序。
- 若因超长论文预算截断导致部分章节未精读，必须在 `skipped_sections` 与 `uncertainty` 中显式说明，不得静默漏读。

### 2.2 第二层：`argument_role`（17 类体裁中立论证角色受控词表）
- `problem_motivation`（研究问题与动机）
- `background_related`（背景与相关工作）
- `hypothesis_assumptions`（基本假设、公理与研究假说）
- `definitions_notation`（核心定义、符号体系与概念边界）
- `data_materials`（研究对象、样本、语料、数据集与纳入排除标准）
- `method_design`（方法框架、实验流程、检索策略或模型架构）
- `formal_derivation`（引理、定理、推导与证明链）
- `experimental_setup`（实验配置、对照基线、评估指标与超参条件）
- `main_findings`（核心实验发现、主结果或定理结论）
- `ablation_sensitivity`（消融实验、敏感性分析与参数边界）
- `negative_null_results`（阴性/无显著差异结果、失败实验与权衡代价）
- `error_failure_analysis`（误差分析、反例、失效模式与效率瓶颈）
- `comparison_synthesis`（跨研究对比、分类体系 Taxonomy 与异质性分析）
- `limitations_threats`（作者自述局限、效度威胁与适用外推禁区）
- `conclusions_implications`（结论与影响边界）
- `reproducibility_artifacts`（代码、数据、伦理、附录与可复现条件）
- `other`（低置信度或跨角色过渡章节回退标记）

### 2.3 四类主要论文体裁的典型映射与回退规则
| 论文体裁 (`genre`) | 典型原生论证推进链 | 专属 `PaperCard.genre_extensions` 槽位 | 不适用槽位处理 |
|---|---|---|---|
| `imrad_experimental` | 问题 → 假设 → 样本/对照/设计 → 统计结果/阴性结果 → 机制讨论 → 局限 | `study_design`, `sample_and_controls`, `statistical_tests`, `negative_results` | `formal_proof_chain` 等记 `not_applicable` |
| `cs_ml_ablation` | 痛点 → 问题形式化 → 方法模块 → 主对比 → 消融/效率/误差 → 适用边界 | `architecture_components`, `baselines_and_datasets`, `ablation_summary`, `compute_latency_tradeoff` | `clinical_inclusion` 等记 `not_applicable` |
| `theoretical_derivation` | 基本假设/公理 → 定义记号 → 引理/定理/证明链 → 推论 → 条件与反例 | `axioms_and_assumptions`, `theorem_proof_chain`, `boundary_conditions_and_counterexamples` | `ablation_summary` 等记 `not_applicable` |
| `systematic_review` | 检索策略/纳入排除(PRISMA) → 分类体系(Taxonomy) → 异质性/矛盾证据 → 研究空白 | `search_and_screening`, `taxonomy_framework`, `heterogeneity_and_conflicts`, `research_gaps` | `ablation_summary` 等记 `not_applicable` |
| `hybrid_or_unknown` | 原样按 `native_outline` 顺序映射 `argument_role`（允许 `other`） | 仅填写原文实际存在的槽位，其余显式标注 `not_applicable` | 严禁按固定模板脑补空缺槽位 |

---

## 3. 统一事实账本与多粒度原文锚点（"找得回"）

### 3.1 `SourceAnchor`（共用多粒度锚点）
```json
{
  "anchor_id": "anc_a1b2c3d4e5f60718",
  "doc_id": "paper_main",
  "section_path": "4.2 Ablation Study",
  "paragraph_index": 3,
  "page": 7,
  "printed_page": "7",
  "figure_id": null,
  "table_id": "Table 3",
  "row_key": "Without gating",
  "col_key": "F1 (macro)",
  "equation_id": null,
  "char_span": [1240, 1385],
  "bbox": null,
  "excerpt": "Removing the gating module reduces macro-F1 from 84.2 to 79.1 on Domain-B while latency remains unchanged.",
  "original_quote": null,
  "excerpt_language": "en",
  "match_status": "unique"
}
```
- 缺失维度必须保持 `null`，严禁猜测页码或坐标。
- 非中文文献产出中文笔记时，`excerpt` 保留原文语言核心原句/表行片段（或 `original_quote` 保留原文、`excerpt` 为原文片段），确保程序可针对源文本做确定性归一化子串匹配。
- `match_status` 取值：`unique` | `ambiguous` | `unbound` | `degraded_ocr`。

### 3.2 `Fact`（原子事实账本条目）
```json
{
  "fact_id": "fact_0123456789abcdef",
  "subject": "Gating module",
  "predicate": "ablation_impact",
  "object_or_value": "-5.1",
  "raw_value": "79.1 vs 84.2",
  "unit": "macro-F1 points",
  "preconditions": ["Evaluated on Domain-B benchmark", "batch_size=32"],
  "boundaries": ["No latency improvement observed"],
  "is_negative_result": false,
  "evidence_type": "direct_experiment",
  "evidence_grade": "SUPPORTED",
  "anchor_ids": ["anc_a1b2c3d4e5f60718"]
}
```
- 数值字段支持 `Decimal` 字符串原样保存，校对时采用末位半单位（±0.5 ULP）区间比对。

### 3.3 `alias_map`（跨章节术语/缩写规范化）
```json
{
  "canonical_term": "Low-Rank Adaptation",
  "aliases": ["LoRA", "low rank adapter"],
  "definition_anchor_id": "anc_...",
  "scope": "document_local",
  "homonym_note": null
}
```
- 同一论文中不同全称/简称/符号必须映射至同一 `canonical_term`，防止将同一发现拆成多条重复或假性矛盾条目；若存在一词多义，必须显式填写 `homonym_note` 区分作用域。

### 3.4 `conflicts` 与 `CONFLICT_FLAG`（冲突显式保留）
```json
{
  "conflict_id": "conf_01",
  "canonical_subject": "Sample attrition rate",
  "description": "Body prose reports 12% dropout whereas Table 2 lists 18/120 (15.0%).",
  "anchor_ids": ["anc_body_p4", "anc_table2_r3"],
  "fact_ids": ["fact_body_12", "fact_tab2_15"],
  "conflict_flag": true,
  "resolution_status": "unresolved_requires_human_review"
}
```
- **禁止静默覆盖**：一旦正文与图表/附录或不同研究间存在冲突，必须保留双方锚定记录并置 `conflict_flag: true`，将冲突陈述标为 `CONTRADICTED` 或 `INSUFFICIENT_EVIDENCE`。

---

## 4. 前置条件、实验边界、负面结果与局限保留（"留得住"）

所有笔记与卡片必须通过以下四项保留检查：
1. **成立前提与限定条件（`preconditions`）**：样本范围、参数阈值、控制变量、理论公理/假设、统计显著性条件。
2. **实验边界与外推禁区（`boundaries`）**：方法失效条件、未覆盖人群/场景/分布偏移。
3. **负面/阴性发现与权衡代价（`negative_or_null_results`）**：对照组无显著差异、精度升但延迟/显存剧增、负迁移案例。
4. **局限性来源切分（`limitations`）**：明确区分 `author_stated`（作者自述局限，须带锚点）与 `reviewer_identified`（基于证据结构识别的方法学/覆盖缺口，可标记 `PLAUSIBLE_UNSTATED` 或 `INSUFFICIENT_EVIDENCE` 并说明依据）。

**去条件化阻断机制（`SUMMARY_QUALIFIER_DROPPED`）**：
当 `PaperCard.key_findings` 或 `summary` 引用带有 `preconditions` / `boundaries` 的 `fact_id` 或条件化原文摘录时，必须在 `retained_conditions` 字段或对应文本中显式保留该前提；若摘要把它改写为无条件全称判断且 `retained_conditions` 为空，确定性核验器将直接阻断。

---

## 5. Paper Card 与 Knowledge Item 结构（"用得上"）

### 5.1 `PaperCard`（面向多篇论文并排对比）
```json
{
  "card_id": "card_paper_1",
  "doc_id": "paper_main",
  "bibliographic_meta": {
    "title": "...",
    "authors": ["..."],
    "year": 2025,
    "venue_or_source": "...",
    "identifier": "doi:... or arXiv:..."
  },
  "genre": "cs_ml_ablation",
  "genre_confidence": "high",
  "core_dimensions": {
    "research_question": {"text": "...", "anchor_ids": ["..."], "evidence_grade": "SUPPORTED"},
    "core_contributions": [{"text": "...", "anchor_ids": ["..."], "evidence_grade": "SUPPORTED"}],
    "study_objects_or_data": {"text": "...", "anchor_ids": ["..."], "evidence_grade": "SUPPORTED"},
    "method_and_conditions": {"text": "...", "preconditions": ["..."], "anchor_ids": ["..."], "evidence_grade": "SUPPORTED"},
    "key_findings": [
      {
        "finding_id": "kf_1",
        "text": "...",
        "fact_ids": ["fact_..."],
        "anchor_ids": ["anc_..."],
        "retained_conditions": ["..."],
        "evidence_grade": "SUPPORTED",
        "conflict_flag": false,
        "scope_checks": {"subject_ok": true, "condition_ok": true, "domain_or_sample_ok": true, "metric_or_unit_ok": true, "polarity_ok": true}
      }
    ],
    "negative_or_null_results": [{"text": "...", "anchor_ids": ["..."], "evidence_grade": "SUPPORTED"}],
    "limitations": {
      "author_stated": [{"text": "...", "anchor_ids": ["..."], "evidence_grade": "SUPPORTED"}],
      "reviewer_identified": [{"text": "...", "anchor_ids": ["..."], "evidence_grade": "PLAUSIBLE_UNSTATED", "unstated_disclosed": true}]
    },
    "reproducibility_availability": {"code_or_data": "...", "status": "available|partial|not_stated", "anchor_ids": ["..."]}
  },
  "genre_extensions": {
    "ablation_summary": {"status": "present", "items": ["..."], "anchor_ids": ["..."]},
    "theorem_proof_chain": {"status": "not_applicable", "reason": "CS/ML empirical ablation paper without formal theorem chain"}
  }
}
```

### 5.2 `KnowledgeItem`（面向跨篇检索与原子事实下钻）
```json
{
  "item_id": "ki_01",
  "doc_id": "paper_main",
  "canonical_claim": "...",
  "topic_tags": ["..."],
  "method_category": "...",
  "entities_concepts": ["Canonical Term A"],
  "preconditions": ["..."],
  "boundaries": ["..."],
  "evidence_type": "direct_experiment",
  "evidence_grade": "SUPPORTED",
  "fact_ids": ["fact_..."],
  "anchor_ids": ["anc_..."],
  "scope_checks": {"subject_ok": true, "condition_ok": true, "domain_or_sample_ok": true, "metric_or_unit_ok": true, "polarity_ok": true},
  "conflict_flag": false,
  "conflict_ref_ids": [],
  "unstated_disclosed": false,
  "verifiability_level": "hybrid_machine_and_human"
}
```

---

## 6. 程序确定性校验 vs 人工/语义复核边界表

| 字段 / 检查项 | 类别 | `scripts/verify_notes.py` 确定性检查内容 | 必须人工/语义复核内容 |
|---|---|---|---|
| 动态 `output_contract` 与 `case_id` | `machine_verifiable` | 100% 校验 `case_id` 一致性、合同必选键路径与字段类型、信封 `status`/`sources`/`uncertainty`/`change_log` | 合同字段的业务语意贴合度 |
| `native_outline` 与 `section_notes` 顺序 | `machine_verifiable` | 校验 `order_index` 单调非递减、章节覆盖率、`argument_role` 受控词表合法性 | 特定章节归属哪种 `argument_role` 最精准 |
| `SourceAnchor.excerpt` 与页码命中 | `machine_verifiable` | NFKC/去连字空白归一化匹配原文本；校验页码精确命中/错页/未命中；检查缺失坐标保持 `null` | 摘录上下文是否被断章取义 |
| 数值与 `Decimal` 精度 | `machine_verifiable` | 末位半单位（±0.5 ULP）区间校验，防止四舍五入误判与数值篡改 | 统计口径（如 IQR vs SD）在学科语境下是否可比 |
| 前提条件与负面结果保留 | `machine_verifiable`（结构+线索）+ `human_review_required`（语义） | 强制校验带条件 `fact_id` 在摘要/`key_findings` 保留 `retained_conditions`；捕获无条件化改写与阴性结果漏出 | 判断摘要改写是否实质扭曲条件阈值或因果强度 |
| 术语归一化与 `CONFLICT_FLAG` | `machine_verifiable`（映射闭环）+ `human_review_required`（判定） | 校验同义词别名冲突、未合并重复知识点、冲突条目带 ≥2 锚点且禁止标为 `SUPPORTED` | 复杂同义表达跨段语义等价判定与冲突真实性复核 |
| 四态 `evidence_grade` 与 `scope_checks` | `machine_verifiable`（结构不变量）+ `human_review_required`（语义忠实度） | 禁止无锚点 `SUPPORTED`/`CONTRADICTED`、禁止 `SUPPORTED` 违反 `false` 范围项、禁止未披露的 `PLAUSIBLE_UNSTATED` 混入结论 | 论证方向是否过度因果化、论文核心研究问题概括是否准确 |
| 极端输入降级与诚实 `uncertainty` | `machine_verifiable`（自洽性）+ `human_review_required`（质量） | 校验 `degraded`/`partial` 状态必须附带结构化 `uncertainty` 原因且无空头 `SUPPORTED` | OCR 模糊段落文本还原可读性、图表缺失人工补读 |
