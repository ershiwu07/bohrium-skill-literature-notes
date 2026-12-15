# 文献总结与结构化笔记 Schema 与核验规范（v2 / Canonical Schema 1.0.0）

本规范与机器可执行契约 [paper_knowledge.schema.json](paper_knowledge.schema.json) 及合法跨论文示例 [paper_knowledge.example.json](paper_knowledge.example.json) 配套使用。实际生成先读[分段构建与修补示例](workflow.md)。三项设计如下。
1. **原生章节树 + 多标签论证角色**双层结构（不重排原论文、不强填固定模板）；
2. **统一 Fact Ledger + 隔离证据白名单**（改写层与原始证据层分离，兼容赛题四 Nanopublication）；
3. **确定性检查与语义复核严格分层**（`machine_status` 与 `semantic_status` 分离，`model_checked` 不等同于 `human_confirmed`）。

---

## 1. 根记录契约与赛题三/四职责边界

### 1.1 根结构（`schema_version: "1.0.0"`, `additionalProperties: false`）
必填根字段：`schema_version`、`case_id`、`status`（`complete | partial | failed`）、`sources`、`paper_cards`、`knowledge_items`、`fact_ledger`、`anchors`、`uncertainties`、`modifications`、`contract_mapping`、`run`、`extensions`。

### 1.2 赛题三与赛题四共用底座边界
| 层级 | 共用内核（Track 3 & Track 4） | 赛题三专有层（文献笔记） | 赛题四专有层（Nanopublication） |
|---|---|---|---|
| **定位与标识** | `normalize.py`、`Anchor`、`Fact`、确定性 SHA-256 ID、`Decimal` ±0.5 ULP | `native_sections` 树、35 类 `argument_roles` | SPO 三元组提取与稳定发布标识 |
| **证据与控制** | 逐句隔离白名单、四态枚举、冲突 `CONFLICT_FLAG`、`uncertainties`、`modifications`、`contract_mapping`、`run` 预算校验 | `PaperCard` 7 维 `comparison`、`KnowledgeItem` 中英双语、`genre_extensions` | `assertion` / `provenance` / `publication info` RDF 映射 |
| **发布红线** | 共用内核不裁决科学真伪，只验证可追溯结构 | 不强行将论文压扁为纯三元组列表 | 禁止将 `CONTRADICTED`/`PLAUSIBLE_UNSTATED`/`INSUFFICIENT_EVIDENCE` 发布为已成立事实 |

---

## 2. 双层结构对齐（`native_sections` + `argument_roles`）

### 2.1 原生章节树（`PaperCard.native_sections[]`）
- 保留原题 `heading_original`、层级 `level`（`>=1`）、单调顺序 `order`（`>=0`）、父节点 `parent_id`（可为 `null` 或同论文已有无环 `section_id`）、路径列表 `section_path: list[str]` 与 `anchor_ids`。
- 严禁把原论文标题重命名为“方法/结果”，也不得重排原生推进顺序。

### 2.2 体裁判别与 35 类多标签论证角色
- `document_type.primary`：`IMRAD_EXPERIMENT` | `CS_ML_METHOD_ABLATION` | `THEORY_DERIVATION` | `SYSTEMATIC_REVIEW_SURVEY` | `MIXED` | `UNKNOWN`（为 `UNKNOWN` 时 `fallback_used` 须为 `true`）。
- 章节与 Knowledge Item 支持多标签 `argument_roles`（35 值受控词表）：
  - **通用**：`RESEARCH_GAP`, `RESEARCH_QUESTION`, `BACKGROUND`, `OBJECTIVE`, `DATA`, `EXPERIMENT`, `METHOD`, `METRIC`, `RESULT`, `NEGATIVE_RESULT`, `LIMITATION`, `AUTHOR_SPECULATION`, `FUTURE_WORK`, `CONCLUSION`, `OTHER`
  - **IMRaD / 临床扩展**：`POPULATION`, `INTERVENTION`, `COMPARATOR`, `OUTCOME`, `STATISTICAL_TEST`
  - **CS / ML 扩展**：`ABLATION`, `ERROR_ANALYSIS`, `EFFICIENCY`
  - **理论推导扩展**：`ASSUMPTION`, `DEFINITION`, `LEMMA`, `THEOREM`, `PROOF_STEP`, `COROLLARY`, `COUNTEREXAMPLE`
  - **系统综述 / Meta 扩展**：`SEARCH_STRATEGY`, `ELIGIBILITY`, `TAXONOMY`, `HETEROGENEITY`, `CONTRADICTORY_EVIDENCE`
- `genre_extensions` 为按体裁可选的扩展字典（如 `ml_method`、`theory`、`experiment`、`systematic_review`），不适用体裁不填或保留为空，绝不强行填满无关槽位。

---

## 3. 多粒度锚点、Fact Ledger、别名与冲突

### 3.1 `Anchor`（多粒度原文锚点）
- 必填字段：`anchor_id`, `source_id`, `section_path`, `paragraph_index`, `physical_page`, `printed_page`, `bbox` (`{x0,y0,x1,y1,unit}`), `figure_label`, `table_ref` (`{table_id, row_keys, column_keys, continuation_of}`), `equation_label`, `char_start`, `char_end`, `offset_unit` (`const: "unicode_codepoint"`), `text_version_sha256`, `excerpt`, `excerpt_normalized`, `extraction_confidence`, `anchor_status` (`unique | ambiguous | unbound`)。
- **硬约束**：未知维度保持 `null`；`char_start < char_end` 且非负；`bbox` 满足 `x0 < x1, y0 < y1`；**只有 `anchor_status == "unique"` 的锚点才可支撑 `evidence_status == "SUPPORTED"`**。

### 3.2 `Fact` 与 `Decimal` 数值精度
- `Fact` 包含 `fact_id`, `paper_id`, `canonical_key`, `subject`, `predicate`, `object: {lexical, unit}`, `qualifiers[]`, `anchor_ids`, `evidence_status`, `review`, `flags[]`。
- 数值以原始词面字符串 `lexical` 保存，校验时用 `Decimal` 构造末位半单位（`±0.5 * 10^exponent`）容差区间；单位不同、百分比与小数比例混用或有效位数不明时标记不兼容/不确定，绝不使用二进制浮点直接判等。

### 3.3 `alias_map` 与双锚冲突保留
- `alias_map` 记录 `alias_id`, `surface`, `canonical_id`, `canonical_form`, `scope` (`paper_local | cross_paper_candidate`), `status` (`explicit | candidate | ambiguous`), `anchor_ids`。
  - `ambiguous` 或存在循环指向的别名禁止自动合并；`cross_paper_candidate` 仅作候选提示。
  - 同一 `(paper_id, canonical_key/fact_ids, qualifiers, object)` 下的重复表面表述应合并为单一 `KnowledgeItem` 并聚合多个 `anchor_ids`，否则标记 `DUPLICATE_CANDIDATE` 或阻断重复。
- **冲突处理**：当正文、表格、附录或不同研究间存在冲突时，保留双方各自 `Fact` 与 `Anchor`，设置 `CONFLICT_FLAG`（禁止静默覆盖），且冲突条目不可标为 `SUPPORTED`。

---

## 4. 四态证据、限定语门禁与局限来源切分

### 4.1 四态 `evidence_status`
- `SUPPORTED`：指定锚点支持该主张（仅表示生成器主张+形式条件满足，仍需 `review.semantic_status` 标明是否已人审）。**必须绑定 ≥1 个 `anchor_status == "unique"` 的有效锚点**。
- `CONTRADICTED`：与锚定证据直接矛盾或内部存在未消解冲突（需 ≥1 锚点；冲突项需 ≥2 锚点及 `CONFLICT_FLAG`）。
- `PLAUSIBLE_UNSTATED`：合理外推但原文未陈述。**必须显式披露**（`evidence_type` 为 `SYSTEM_INFERENCE`/`AUTHOR_SPECULATION` 或登记 `uncertainties[]`），禁止在 `comparison.core_findings` 中以无披露既定事实口吻输出。
- `INSUFFICIENT_EVIDENCE`：因扫描模糊、缺图/缺表原始数据、公式不可恢复、预算截断或原文未说明而无法核实。核心槽位标此状态时必须附带 `uncertainty_ids` / `uncertainties[]`。

### 4.2 限定语门禁（`QUALIFIER_RISK`）与局部修补
- `qualifiers[]` 类型：`PRECONDITION`, `SAMPLE_SCOPE`, `PARAMETER`, `CONTROL`, `THEORETICAL_ASSUMPTION`, `STATISTICAL_CONDITION`, `EXTRAPOLATION_LIMIT`, `HEDGE`, `TRADEOFF`, `OTHER`。
- `qualifier_gate.py` 先从被引 `Fact` 冻结 `qualifier_set`，再核对改写层是否保留条件：
  - 若本地词形未命中但已带 `"QUALIFIER_RISK"` 标记送入批量语义复核，不作硬阻断（避免跨语种合法释义误杀）；
  - 若改写层丢弃全部前提（`qualifiers: []` 且正文缺失条件，尤其是改为全称泛化）且未标 `"QUALIFIER_RISK"`，则直接阻断。
- 语义修补需追加 `modifications[]`：`REPLACE_SPAN`（回填限定条件）或 `DISCLOSE_UNCERTAINTY`（如实降级披露），禁止靠删减主结论规避风险。

### 4.3 局限来源切分（`PaperCard.limitations[]`）
- 强制区分 `origin`：`AUTHOR_STATED`（须带正文锚点）vs `REVIEWER_IDENTIFIED` vs `SYSTEM_INFERRED`。严禁把系统推断局限伪标为 `AUTHOR_STATED`。

---

## 5. `machine_verifiable` 与 `human_review_required` 边界表

| 对象 / 字段 | 类别 | `scripts/verify_notes.py` 确定性核验内容 | 必须人工 / 语义复核内容 |
|---|---|---|---|
| `schema_version`, `case_id`, `status`, `sources` | `machine_verifiable` | Schema 结构、`additionalProperties: false`、与输入 `case.json` 一致性、`source_id` 闭环 | 来源是否足以回答用户任务 |
| `PaperCard.document_type` | `hybrid` | 枚举合法、置信度 `0..1`、`UNKNOWN` 时 `fallback_used=true` | 主论证体裁划分是否贴合论文 |
| `native_sections` | `hybrid` | ID 唯一、`order` 单调、`parent_id` 无环、`argument_roles` 枚举与锚点存在 | 层级切分与修辞角色归属精准度 |
| `comparison`（7 维）& `limitations` | `hybrid` | 必填维存在、`knowledge_item_ids` 闭环、`origin` 与锚点一致性 | 内容是否准确、显著、无遗漏边界 |
| `alias_map` | `hybrid` | 无环、无悬空引用、`ambiguous` 不得自动合并、重复项检测 | 复杂同义/跨篇共指实质等价性 |
| `KnowledgeItem` & `Fact` | `hybrid` | ID 唯一、四态枚举、孤立白名单防跨句借证据、`Decimal` ±0.5 ULP、`SUPPORTED` 须 `unique` 锚点 | 中文改写忠实度、因果方向、条件完整性 |
| `Anchor` | `hybrid` | 页码/偏移/bbox 几何顺序、Unicode code point 切片匹配、NFKC 摘录唯一命中、续表闭环 | 摘录是否足够支撑整句、OCR 是否失真 |
| `review` | `hybrid` | `machine_status` / `semantic_status` 枚举合法、`confidence` 范围 | `model_checked` ≠ `human_confirmed` |
| `uncertainties` & `modifications` | `hybrid` | 必填字段、ID 闭环、追加式操作枚举与时间戳格式提示 | 异常说明与局部修补是否改善忠实度 |
| `contract_mapping` & `run` | `machine_verifiable` | 契约 SHA-256、往返校验 `roundtrip_pass`、传入预算数值上限（≤900s / ≤64 请求 / ≤16384 tokens） | 无语义豁免 |

## 6. v2.6 工作记录与交付边界

- 使用不带 case 的静态示例时，仅验证结构与内部引用。示例全零哈希属于演示占位。真实任务用构建器绑定实际契约，传入源包才能计算原文命中率。
- 源包内按来源隔离物理页。页内精确码点区间可消解重复摘录。表格快照提供人工核对线索，脚本不证明某个单元格足以支持结论。
- 原始百分数求差以 pp 表示百分点，相对变化率输出 %。不同量纲比值需要读者检查复合单位。跨论文仅用显式关系连接，不能直接借用另一篇的事实或锚点。
- 本地校验器只覆盖项目用到的 Schema 约束。契约支持字段列表、字典模板、properties、required、required_fields、fields 和嵌套 items 的基本类型检查。按任务要求保留全部声明字段。外部自定义摘要要在最终修补后对照笔记重新检查。
- 预算计数由调用方提供，单调计时从初始化开始。脚本无法直接测量模型每次响应的输出 tokens。部分交付仍须满足外部结构。独立终检仅验证投影结果；完整证据核验在投影前进行。
