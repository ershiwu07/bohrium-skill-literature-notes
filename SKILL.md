---
name: literature-notes-structured
description: Generate section-aligned, precondition-preserving, multi-granularity anchor-linked scientific literature summaries, side-by-side Paper Cards, and retrievable Knowledge Items across IMRaD, CS/ML ablation, theoretical derivation, and systematic review papers, verified by a deterministic pure-Python audit script under Harbor runtime contracts.
---

# 文献总结与结构化笔记 Skill（赛题三 v1）

本 Skill 用于在受限科研容器内（预算上限 **64 次请求 / 900 秒 / 16,384 tokens per response**）完成学术文献深度阅读、结构化笔记生成、多篇论文卡片并排对比及确定性溯源核验。核心原则：**改写层与原始证据层分离**、**先查体裁原生骨架再对齐**、**只做基于锚点的忠实压缩，绝不靠删前提或脑补换取流畅**。

详细 Schema 定义与 `machine_verifiable` / `human_review_required` 字段边界见 [references/note_schema.md](references/note_schema.md)；可复用示意样例与合成对抗测例见 [references/illustrative_examples.json](references/illustrative_examples.json)（注意：均为示意与合成测例，非正式评测答案）。

---

## 执行流水线（6 步标准流程）

### Step 0：动态读取输入契约与预算规划
1. 读取 `/input/case.json` 与 `task.md`，**动态提取 `case_id`、`output_contract`、输入文件列表及任务目标**。
2. 严禁假设固定输入路径或固定输出结构：最终写入 `/app/output/result.json` 时，**必须完整保留原 `case_id` 与 `output_contract` 要求的全部字段及类型**，同时诚实维护 `status`、`sources`、`uncertainty` 与 `change_log`。
3. 在 64 次请求与 900 秒上限内预留预算：优先使用本地 Python 脚本（`/skills/weekly-skill/scripts/verify_notes.py` 与容器工具 `pdf-text-tool`）完成解析、分栏重排与确定性校验，把 LLM 请求集中于骨架角色识别、事实提炼、条件保留与语义复核。

### Step 1：输入体检与极端场景降级矩阵
先用本地工具探测 PDF/文档可用性（页数、文本层字符数、双栏坐标、加密/损坏状态、语种），按以下规则执行降级并如实写入 `uncertainty`：

| 极端场景 | 检测信号 | 本地处理与预算控制 | 诚实标注与输出状态 |
|---|---|---|---|
| **纯扫描件 / 无文本层 PDF** | `pdf-text-tool` 提取可打印字符极少或全乱码 | 调用 `ocr-tool`；先跑目录/摘要/结论/核心图表页，长扫描件按预算分批 OCR | `anchor.match_status="degraded_ocr"`；低置信数字或模糊文字标 `INSUFFICIENT_EVIDENCE`，写明 OCR 置信度边界 |
| **加密 / 权限锁定 / 损坏 PDF** | 解析器报错、无法解密或文件头损坏 | **严禁绕过权限或凭标题/摘要臆测全文**；尝试合法可读元数据后立即止损 | `status="failed"` 或 `"degraded"`，在 `uncertainty` 记录具体失败原因与缺失页范围 |
| **双栏 / 多栏排版错序** | 提取文本出现跨栏半句拼接或页眉页脚插入正文 | 使用带坐标的版面提取（按左栏/右栏 x 坐标聚类排序），剔除重复页眉页脚后再切段 | 在 `sources` 与 `change_log` 记录版面重排动作；跨栏疑难段落标明页码和栏位 |
| **缺图原始数据 / 公式乱码** | 仅见折线图/热图无数值表；公式含 `□`/缺失 ToUnicode | 仅叙述图例/趋势等可见定性结论，或用 `pdf-render-tool` 核查可见标签；**禁止肉眼反推未标数字** | 缺失数值处标 `INSUFFICIENT_EVIDENCE`，`uncertainty` 注明 `"figure_raw_data_missing"` / `"formula_unrecoverable"` |
| **超长论文（40–120 页 / 大附录）** | 页数超过单次精读预算（如 > 30 页） | 采用**层次化阅读**：全扫目录建立完整 `native_outline` → 精读引言/方法条件/主实验/消融/局限/结论 → 按主题按需抽查附录 | 未精读章节列入 `skipped_sections` 与 `uncertainty`（`"page_budget_truncated"`），不伪造全覆盖 |
| **非中文文献转中文笔记** | 原文为英文（或德/法/日/中英混排） | 笔记与卡片主述使用中文，**专业缩写首次出现保留英文全称，且 `SourceAnchor.excerpt`（或 `original_quote`）必须保留原文原句片段** | 保证中文改写与原文片段可跨语种做确定性核验 |

### Step 2：识别论文体裁与原生章节骨架（"对得上"）
1. 提取原文完整一/二/三级目录或标题流，构建 `native_outline`（含 `section_id`、`section_path`、`title`、`level`、`order_index`、`page_range`）。
2. 判断论文体裁 `genre`（`imrad_experimental` | `cs_ml_ablation` | `theoretical_derivation` | `systematic_review` | `hybrid_or_unknown`）与 `genre_confidence`，并将每个原生章节映射至受控词表中的 `argument_role`（见 [note_schema.md](references/note_schema.md) 第 2.2 节）。
3. **禁止套模板硬塞**：
   - 生成 `section_notes` 时**必须严格保持 `native_outline` 的 `order_index` 单调递增推进顺序**。
   - 对当前体裁不适用的 `PaperCard.genre_extensions` 槽位（如纯理论推导论文的 `ablation_summary`），显式填 `{"status": "not_applicable", "reason": "..."}`，严禁编造或强行迁移内容。

### Step 3：建立统一事实账本、多粒度锚点与术语表（"找得回"）
1. 将文中关键定量数据、实验条件、定理/假设、阴性结果与作者局限抽取至 `fact_ledger`：
   - 每个 `SourceAnchor` 绑定实际存在的定位维度（`section_path`、`paragraph_index`、`page`、`printed_page`、`figure_id`、`table_id` + `row_key`/`col_key`、`equation_id`、`char_span`、`excerpt`）。**未知维度保持 `null`，绝不猜填。**
   - 数值保持 `Decimal` 原样精度文本（`raw_value` + `object_or_value` + `unit`），避免四舍五入扭曲比较。
2. 构建文档局部 `alias_map`：将全称、缩写、符号记法及跨章节同义词统一到 `canonical_term` 并附 `definition_anchor_id`；若存在一词多义，显式填写 `homonym_note`。
3. **冲突显式保留（`CONFLICT_FLAG`）**：当正文叙述与表格/附录数据、或综述中两项研究之间出现口径/结论冲突时，**同时保留双方锚定事实与锚点**，在 `conflicts` 与对应卡片/知识点上置 `conflict_flag: true`，并将对应结论等级设为 `CONTRADICTED` 或 `INSUFFICIENT_EVIDENCE`，严禁静默覆盖取舍。

### Step 4：前置条件保留与双层产物综合（"留得住" + "用得上"）
1. 生成三类互补但溯源一致的输出结构：
   - **`section_notes`**：逐节对齐原文论证顺序，不跳节、不倒序。
   - **`paper_cards`**：面向多篇论文并排对比，必须显式包含 `research_question`、`core_contributions`、`study_objects_or_data`、`method_and_conditions`、`key_findings`（带 `retained_conditions`）、`negative_or_null_results`、`limitations`（切分 `author_stated` 与 `reviewer_identified`）、`reproducibility_availability` 及体裁扩展槽位。
   - **`knowledge_items`**：面向按主题/方法/实体检索的可复用知识条目，支持通过 `fact_ids` 与 `anchor_ids` 下钻回原文。
2. **反"去条件化"铁律**：
   - 任何从条件化事实（带有样本限制、参数阈值、假设、控制变量、适用范围或统计 caveats）压缩而来的摘要句或 `key_findings`，**必须同步在 `retained_conditions` 字段及正文中保留限定前提**。
   - 严禁把“仅在 X 条件下成立”改写为“始终/普遍成立”，也严禁在总结时略去无效实验、阴性结果或高延迟/高成本等权衡代价。
3. **四态证据判定与边界诚实**：
   - 严格区分 `SUPPORTED`、`CONTRADICTED`、`PLAUSIBLE_UNSTATED`、`INSUFFICIENT_EVIDENCE`。
   - 合理推断但原文未明说的缺口分析（如审稿视角的方法局限）若写入，必须标 `PLAUSIBLE_UNSTATED` 并置 `unstated_disclosed: true` 与登记 `uncertainty`，不可混入 `SUPPORTED`。

### Step 5：确定性核验、局部修补与 `/app/output/result.json` 输出
1. 在写入最终结果前，运行确定性核验脚本（纯 Python 标准库，零外部依赖）：
   ```bash
   python3 /skills/weekly-skill/scripts/verify_notes.py \
     --result /app/work/candidate_result.json \
     --case /input/case.json \
     --source /app/work/extracted_pages.json \
     --json
   ```
   （若无 `/input/case.json`，可用 `--result` 单独校验内部结构与原文锚点。）
2. 若返回 `blocking_errors`：
   - **`SUMMARY_QUALIFIER_DROPPED` / `NEGATIVE_RESULT_DROPPED` / `DECISION_FLIP`**：执行 `REPLACE_SPAN`，把缺失的前提条件、边界或阴性结果补回摘要与 `retained_conditions`；
   - **`ANCHOR_EXCERPT_NOT_FOUND` / `ANCHOR_PAGE_MISMATCH`**：回查提取页面修正精确页码与原句摘录；若确认原文缺失或 OCR 不可读，执行 `DISCLOSE_UNCERTAINTY`，将条目降级为 `INSUFFICIENT_EVIDENCE` 并写入 `uncertainty`；
   - **`SILENT_CONFLICT_OVERWRITE` / `UNCANONICALIZED_DUPLICATE_TERM`**：补全 `alias_map` 或拆分为带 `CONFLICT_FLAG` 的双锚点冲突记录；
   - **`CONTRACT_MISSING_FIELD` / `CONTRACT_TYPE_MISMATCH`**：对照 `/input/case.json` 的 `output_contract` 补齐缺失字段并确保 `case_id` 完全一致。
3. 验证通过（`ok: true` 或在明确降级场景下无虚假 `SUPPORTED` 阻断）后，将最终 JSON 写入 `/app/output/result.json`，并在 `change_log` 中简要记录体裁判断、降级动作与核验修补历史。
