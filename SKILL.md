---
name: literature-notes-structured
description: Generate section-aligned, precondition-preserving, multi-granularity anchor-linked scientific literature summaries, side-by-side Paper Cards, and retrievable Knowledge Items across IMRaD, CS/ML ablation, theoretical derivation, and systematic review papers under Canonical Schema 1.0.0 and Harbor runtime contracts.
---

# 文献总结与结构化笔记 Skill（赛题三 v2 / Canonical Schema 1.0.0）

本 Skill 面向受限科研容器（硬上限 **64 次模型请求 / 900 秒 / 16,384 tokens per response**；内部软预留 **48 次请求 / 840 秒**，典型执行预算 **14–29 次请求 / ≤750 秒**），用于完成跨体裁科学文献深度阅读、双层结构化笔记、可并排对比 `PaperCard`、可检索 `KnowledgeItem` 与共享 `Fact Ledger` 溯源输出。

核心工程规范与契约文档：
- 机器可执行契约：[references/paper_knowledge.schema.json](references/paper_knowledge.schema.json)（Draft 2020-12, `schema_version: "1.0.0"`）
- 跨论文合法示例：[references/paper_knowledge.example.json](references/paper_knowledge.example.json)
- 规范与字段边界：[references/note_schema.md](references/note_schema.md)
- 评测与消融规范：[references/eval_protocol.md](references/eval_protocol.md)

---

## 一、预算配额与端到端执行流水线

```text
/input/case.json + task.md + PDF/XML
   │
   ▼ [0 请求 / ≤90s] 本地严格 JSON 读取、契约哈希(contract_mapping)、版面/文本层体检
   │
   ▼ [0–1 请求 / ≤45s] 原生章节树 (native_sections) + 体裁路由 (支持 MIXED / UNKNOWN 回退) + 多标签 argument_roles
   │
   ▼ [8–16 请求 / ≤300s] 分章节候选抽取 → alias_map → 统一 Fact Ledger + SourceAnchor (先冻结候选，不先摘要)
   │
   ▼ [2–4 请求 / ≤90s] 关键图表 (table_ref 最小单元格) 与公式核对
   │
   ▼ [2–4 请求 / ≤120s] 从账本综合 PaperCard (7 维 comparison + limitations 来源切分) 与 KnowledgeItem (逐句隔离白名单)
   │
   ▼ [0 请求 / 本地] scripts/verify_notes.py 确定性审计 (Schema / 锚点 / Decimal / 别名 / 冲突 / 限定语风险)
   │
   ▼ [1–2 请求 / ≤90s] 仅对高风险项 (QUALIFIER_RISK / 冲突) 做一次批量语义复核
   │
   ▼ [1–2 请求 / ≤60s] 追加式局部修补 (REPLACE_SPAN / DISCLOSE_UNCERTAINTY) → 投影至动态 output_contract → 原子写入
```

### Step 0：严格读取契约与预算初始化
1. 使用 `scripts/normalize.py` 的严格 JSON 解析器读取 `/input/case.json`（拒绝 `NaN`/`Infinity` 与重复键），提取并锁定 `case_id`、`output_contract` 及其 SHA-256 哈希（`contract_mapping.output_contract_sha256`）。
2. 初始化单调时钟预算器（`scripts/budget.py`）：达到软上限（48 请求 / 840 秒）即停止新增模型请求并输出已核验的部分结果（`status="partial"`），禁止隐藏重试或超时后掩盖失败。

### Step 1：本地体检与六类边界异常处置矩阵
首先调用本地体检与分栏/三线表抽取工具提取源页块、表格快照（含跨页续表检测与无竖线三线表列推断）、候选标题、体裁路由提示与异常诊断（默认建议页数配额 `--max-pages 30`）：
```bash
python3 /skills/weekly-skill/scripts/source_parser.py \
  --input <paper.pdf> \
  --out /app/work/extracted.json \
  --max-pages 30 \
  --json
```
所有配额均为初始建议值 `[待本地验证]`；异常条目必须写入根 `uncertainties[]`（含 `uncertainty_id`, `scope`, `code`, `message`, `severity`, `affected_ids`），缺失字段保持 `null`，禁止用常识补全。

| 异常场景与触发信号 | 本地动作 | 建议配额 `[待本地验证]` | 降级状态与诚实标注 |
|---|---|---|---|
| **纯扫描 / 无文本层**（可提取字符极少、图像覆盖高） | 先抽 1–3 页验证；仅对摘要、目录、结论、关键图表页调 `ocr-tool`；记录置信度 | 180 秒、≤12 页、0–2 请求 | `flags` 加 `OCR_LOW_CONFIDENCE`，低置信字段 `null`；无法取主线则 `partial/failed` |
| **权限加密 / 损坏**（解析报权限/EOF/对象错误） | **严禁绕过权限**；尝试安全备用解析器，记录错误与可用页 | 30–60 秒、0 请求 | `ENCRYPTED_SOURCE` / `CORRUPT_SOURCE`；仅输出可验证元数据，不臆测正文 |
| **双栏 / 多栏错序**（同一水平带跨栏混拼、句法断裂） | 页块聚类、栏内排序、跨栏对象单列；抽样渲染核对；不确定则保留块级锚点 | 90 秒、0–1 请求 | `READING_ORDER_UNCERTAIN`；受影响段落仅作候选，不入无条件结论 |
| **缺图原始数据 / 公式乱码**（无数据表、缺 ToUnicode） | 保留图/表/公式标签、图注与正文引用；仅抽明确可读数字，不反推不可见数值 | 60 秒、0–2 请求 | `MISSING_FIGURE_DATA` / `FORMULA_UNRECOVERABLE`，值置 `null`，标 `INSUFFICIENT_EVIDENCE` |
| **超长 40–120 页 / 庞大附录** | 目录与章节路由；摘要、引言末段、结论、局限、主表与关键证明页保底；**中间摘要只作路由，最终关键论断必须回到原始锚点** | 解析≤150 秒；总计≤36 请求、≤780 秒 | 未覆盖章节登记 `TRUNCATED_INPUT` 并列覆盖清单，不把“未读到”写成“原文没有” |
| **非中文 / 中英混排** | 分离 `statement_zh` 与 `statement_original`；保留原语言 `excerpt`、专业术语与符号 | 90 秒、1–3 请求 | `TRANSLATION_UNCERTAIN`；原文锚点不可被中文译文替代 |

### Step 2：原生章节树 + 多标签论证角色（"对得上"）
1. 原样抽取 `native_sections`（`section_id`, `heading_original`, `level`, `order`, `parent_id`, `section_path`, `anchor_ids`）：保留原题与推进顺序，**不改名、不重排**。
2. 识别 `document_type.primary`（`IMRAD_EXPERIMENT` | `CS_ML_METHOD_ABLATION` | `THEORY_DERIVATION` | `SYSTEMATIC_REVIEW_SURVEY` | `MIXED` | `UNKNOWN`）：信号冲突或低置信时仅增加 1 次分类请求；仍不确定则置 `UNKNOWN` 与 `fallback_used=true`，用通用角色覆盖。
3. 为章节与 `KnowledgeItem` 标注多标签 35 类 `argument_roles`（允许 `OTHER`），`genre_extensions` 仅填当前体裁实际存在之扩展（如 `ml_method`, `theory`, `experiment`, `systematic_review`）。

### Step 3：统一 Fact Ledger、多粒度锚点与别名/冲突（"找得回"）
1. **先抽 Fact 与 Anchor，后写笔记**：
   - `Anchor` 精确绑定 `source_id`, `section_path`, `paragraph_index`, `physical_page`, `printed_page`, `bbox`, `figure_label`, `table_ref`（含最小单元格 `row_keys`/`column_keys` 与续表 `continuation_of`）, `equation_label`, Unicode code point 偏移（`char_start`/`char_end`）及 `excerpt`/`excerpt_normalized`。
   - **只有 `anchor_status == "unique"` 的锚点才可支撑 `evidence_status == "SUPPORTED"`**；`ambiguous` 与 `unbound` 均不得判为已支持。
   - `Fact.object.lexical` 保留原始词面，数值比较采用 `Decimal` ±0.5 ULP 严格开区间重叠容差（拒绝同精度相邻整数/浮点误放行）；对精确离散计数可为 `Fact.flags` 标 `EXACT_VALUE`（或在 `extensions.derivations[]` 设 `exact_inputs`/`exact_output: true`）以启用零误差区间 `[v, v]`；涉及差值/比例/占比/相对增幅（`delta.v1` / `abs_delta.v1` / `rel_change_pct.v1` / `ratio.v1` / `share_pct.v1` / `sum.v1`）时可登记于 `extensions.derivations` 由程序自动验算，单位不同或百分比与小数比例混用不得直接判等。
2. **别名表与去重**：显式提取 `alias_map`（`paper_local` 优先），`ambiguous` 别名禁止自动合并；`cross_paper_candidate` 仅作候选提示。同 `(paper_id, fact_ids, entities, qualifiers)` 表面重复应合并为一条 `KnowledgeItem` 并聚合同源锚点。
3. **冲突双锚保留（`CONFLICT_FLAG`）**：正文、表格、附录或跨研究存在矛盾时，保留双方各自 `Fact` 与 `Anchor` 并标记 `CONFLICT_FLAG`，禁止静默覆盖；冲突项不得标为 `SUPPORTED`。

### Step 4：逐句隔离白名单、限定语保留与双层产物（"留得住" + "用得上"）
1. 为每条 `KnowledgeItem` 与 `PaperCard.comparison` 7 维 `LinkedText` 构建**隔离证据白名单**（禁止跨句借用账本中别处的 Fact/Anchor）。
2. 完整保留四类约束：`qualifiers[]`（前提/样本范围/参数/控制/理论假设/统计条件/外推边界/权衡）、`NEGATIVE_RESULT`、`limitations[]` 强制区分 `origin: AUTHOR_STATED | REVIEWER_IDENTIFIED | SYSTEM_INFERRED`。
3. 严守 `review` 双状态诚实边界：`machine_status`（`pass|fail|not_applicable`）与 `semantic_status`（`pending|model_checked|human_confirmed|disputed`）分离，**`model_checked` 绝不伪装成 `human_confirmed`**；`PLAUSIBLE_UNSTATED` 必须显式披露为推断。

### Step 5：确定性审计、高风险批量复核与动态契约输出
1. 运行纯标准库确定性核验器（支持直接检验规范记录，或通过 `--project` 一次性校验并原子投影写入 `/app/output/result.json`）：
   ```bash
   python3 /skills/weekly-skill/scripts/verify_notes.py \
     --result /app/work/canonical_record.json \
     --case /input/case.json \
     --source /app/work/extracted.json \
     --project /app/output/result.json \
     --json
   ```
   （多篇对比场景可重复传入 `--source extracted_2.json`。）
2. 若出现 `QUALIFIER_RISK` 或高风险冲突，使用 `audit_batch.py` 打包隔离白名单做 **1 次批量语义复核**，并严格校验回包后自动应用追加式局部修补（`REPLACE_SPAN` 补回前提，或 `DISCLOSE_UNCERTAINTY` 如实披露缺口；**严禁靠删除核心结论或跨句借证据换取通过**）：
   ```bash
   python3 /skills/weekly-skill/scripts/audit_batch.py --build-packet --result /app/work/canonical_record.json --out /app/work/review_packet.json
   python3 /skills/weekly-skill/scripts/audit_batch.py --apply-batch --result /app/work/canonical_record.json --packet /app/work/review_packet.json --batch /app/work/review_response.json --out /app/work/canonical_record.json
   ```
3. 当 `--project` 检测到阻断项时将拒绝写入输出文件；修复并二次通过后，再用 `verify_notes.py --result /app/output/result.json --case /input/case.json --json` 做独立终检。
