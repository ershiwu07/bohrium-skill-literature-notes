# DEVLOG — 赛题三：文献总结与结构化笔记 Skill

## 2026-12-14｜初始化赛道仓库与规格核对
- 新建公开 GitHub 仓库：https://github.com/ershiwu07/bohrium-skill-literature-notes （HTTP 200 免登录访问已验证）。
- 拉取并核对赛题 `product-arena-06-6d8cf72b`（`ARMI:2611.000028v7`）官方题面与 Harbor 运行时契约，沉淀至 `SPEC_SUMMARY.md`。
- 完成玻尔深度调研提示词初稿（`02-lit-notes-bohrium-prompt.md`）。
- 下一里程碑：
  - v1：构建 `SKILL.md`、多体裁结构与 Paper Card / Knowledge Item 规范、纯标准库确定性校验器 `scripts/verify_notes.py`、单元测试与 preflight 自检；
  - v2：融合玻尔深度调研结论，运行跨体裁离线对照实验与反例回归，推送 GitHub 并执行 `playground submit --dry-run`。

## 2026-12-14｜完成 v1 Skill 骨架、确定性核验底座与单元测试
- 新增核心交付文件：
  - `SKILL.md`（合法 YAML frontmatter `name: literature-notes-structured`，含动态 `output_contract` 解析、6 类极端输入降级矩阵、两层结构对齐、统一事实账本与多粒度锚点、前提/局限保留、确定性核验闭环）。
  - `references/note_schema.md`（17 类体裁中立 `argument_role`、`SourceAnchor`/`Fact`/`alias_map`/`CONFLICT_FLAG`、四态证据枚举、`PaperCard` 与 `KnowledgeItem` 结构、显式 `machine_verifiable` 与 `human_review_required` 边界表）。
  - `references/illustrative_examples.json`（显式标明「可复用示意样例与合成对抗测例，非正式案例答案」的跨体裁正向样例与合成对抗场景）。
  - `scripts/verify_notes.py`（纯 Python 标准库确定性核验器与 `--preflight` 提交包合规校验器）。
  - `SUBMISSION.md`（完整陈述「好任务 / 好作品 / 好效果」，严守仅披露本地已验证结果、不编造平台分数）。
  - `tests/test_verify_notes.py`（覆盖多体裁正向样例、摘要去条件化、阴性结果丢弃、锚点错页/未命中、四态证据不变量、术语碰撞/重复条目与静默覆盖冲突、`Decimal` ±0.5 ULP 精度、动态 `output_contract` 多形状、诚实降级、CLI 与 preflight 校验）。
- 本地验证：`D:\codex\work\FIA-report\.venv\Scripts\python.exe -m pytest -q` 与 `scripts/verify_notes.py --preflight .` 均通过（19 passed, blocking=0, warnings=0, 11 files；暂不 `git push` 与 `playground submit`）。

## 2026-12-14｜完成 v2 深度调研整合：Canonical Schema 1.0.0 与模块化纯标准库底座
- 依据 `ANTIGRAVITY_HANDOFF.md`、`paper_knowledge.schema.json` 与 `paper_knowledge.example.json` 完成 v2 升级：
  - `references/`：引入 `paper_knowledge.schema.json`（Draft 2020-12, `schema_version: "1.0.0"`）与 `paper_knowledge.example.json`（Transformer + NTK 跨论文示例），更新 `references/note_schema.md` 并新增 `references/eval_protocol.md`（四篇公开测试集、五类合成对抗测例与四项消融设计）；移除 v1 `illustrative_examples.json`。
  - `scripts/`（纯 Python 3.12 标准库模块化架构）：新增 `normalize.py`（严格 JSON 拒 `NaN`/`Infinity`/重复键、原子写、NFKC、SHA-256 ID、`Decimal` ±0.5 ULP 容差）、`budget.py`（单调时钟与 900s/64 请求/16,384 tokens 上限）、`anchor_verifier.py`（物理页/偏移/bbox/续表/唯一命中校验）、`structure_mapper.py`（原生 `native_sections` 无环树 + 35 类多标签角色 + `MIXED`/`UNKNOWN` 回退）、`fact_ledger.py`（跨对象 ID 唯一、逐句隔离白名单、别名无环与多义防护、`CONFLICT_FLAG` 双锚、四态约束）、`qualifier_gate.py`（`QUALIFIER_RISK` 非阻断初筛 + 去条件化/泛化阻断 + `AUTHOR_STATED`/`REVIEWER_IDENTIFIED`/`SYSTEM_INFERRED` 局限切分）、`contract_validator.py`（纯标准库 Draft 2020-12 Schema 校验、动态 `output_contract` SHA-256 与 JSON Pointer 投影/往返检查）、`repair.py`（追加式 `REPLACE_SPAN`/`DISCLOSE_UNCERTAINTY`），并由 `verify_notes.py` 统一编排与执行 `--preflight`。
  - `SKILL.md` 与 `SUBMISSION.md`：同步 v2 14–29 请求预算流水线、六类异常处置矩阵、隔离白名单与 `machine_status`/`semantic_status` 诚实边界。
  - `tests/`：新增 `tests/test_adversarial_cases.py`（合成对抗测例 `ADV-01`–`ADV-05`）并重写 `tests/test_verify_notes.py`（覆盖 9 类非法 fixture、Schema 1.0.0、严格 JSON、预算/偏移/bbox/续表/循环、动态契约投影与 preflight）。
- 本地验证：`pytest -v`（21 passed）、`verify_notes.py --result references/paper_knowledge.example.json --json`（`ok: true`）与 `verify_notes.py --preflight .`（`PASS`, 23 files）均通过；待完成真实公开论文 Baseline vs Skill 配对实验后推送 GitHub 与执行 `playground submit --dry-run`。

## 2026-12-14｜完成 v2.1 宏观机制泛化与跨领域验证重构
- 依据全局「从个案发现问题、从机制解决一类问题」原则清理全部事例特判并泛化底层共享机制：
  - `scripts/normalize.py`：新增通用有向图环检测 `find_graph_cycles` 与标点/中英邻接边界安全的 `term_occurs_in_text`。
  - `scripts/qualifier_gate.py`：移除与具体样本耦合的措辞（如 `infinite-width`、`all hospitalized`、`极限下` 等），改为结构化 `(type, anchor_ids)` 传播校验 + 纯语法级量词/条件作用域对比；无条件 `Fact` 允许使用全称表述，零误杀。
  - `scripts/structure_mapper.py`：移除样本词，改为按标题与正文分离线索计分，共用 `find_graph_cycles` 检测 `parent_id` 环。
  - `scripts/anchor_verifier.py`：共用 `find_graph_cycles` 检测任意跳数 `table_ref.continuation_of` 循环。
  - `scripts/fact_ledger.py`：先建 `alias_map` 再对 `Fact` 按 `canonical_key` 与别名归一化 `(subject, predicate, qualifiers)` 检测冲突（跨单位/百分比混用由 `decimal_interval_compatible` 统一拦截），并用 `term_occurs_in_text` 与语义键防同义重复 `KnowledgeItem`。
  - `scripts/contract_validator.py` & `scripts/verify_notes.py`：对 Canonical 记录通过 `project_to_contract` 做真实动态 `output_contract` 往返校验，并支持对已投影 Harbor `/app/output/result.json` 做独立契约校验（`projected_contract` 模式）。
  - `tests/test_verify_notes.py`：新增催化化学别名掩盖冲突与条件迁移、无条件定义零误杀、标点/中文邻接歧义别名、多跳续表环、跨章节语义重复条目、任意自定义 Harbor 契约投影往返等 6 项泛化与反例测试。
- 本地验证：`pytest -v`（27 passed）、`verify_notes.py --result references/paper_knowledge.example.json --json`（`ok: true`）与 `verify_notes.py --preflight .`（`PASS`, `file_count=23`）均通过（暂不 `git push` 与 `playground submit`）。

## 2026-12-14｜完成 v2.2：科学计数法精度、本地 PDF 分栏抽取与 `--project` 原子导出闭环
- 补齐实测发现的三项缺口中的两项可执行工程底座：
  - `scripts/normalize.py`：泛化 `parse_decimal` 与 `_normalize_scientific_lexical`，在 NFKC 前先转义 Unicode 上标（避免 `10⁴` 被误转为 `104`），全面支持 `1.5e-4`、`1.5×10⁻⁴`、`10^{-6}`、`1E+3` 与极端指数防护，保持 `Decimal` ±0.5 ULP 容差比较一致。
  - `scripts/source_parser.py`：新增纯标准库核心 + 可选 `pdfplumber`/`pypdf`/`pdftotext` 源文档体检与抽取脚本，实现几何双栏阅读顺序重排（`order_page_words`）、多栏交错不确定性提示（`READING_ORDER_UNCERTAIN`）、加密止损（`ENCRYPTED_SOURCE`）、损坏捕获（`CORRUPT_SOURCE`）、稀缺文本 OCR 提示（`OCR_LOW_CONFIDENCE`）、页数预算截断披露（`TRUNCATED_INPUT`）、标题预扫与体裁路由提示；`anchor_verifier.py` 支持直接消费其输出 bundle。
  - `scripts/verify_notes.py` & `SKILL.md` / `SUBMISSION.md`：新增 `--project OUT_FILE`（与 `--allow-partial`），校验通过后先做动态 `output_contract` 投影并二次独立复核，再 `atomic_write_json` 落盘（阻断时拒绝覆盖写出）。
  - `tests/test_verify_notes.py`：补充科学计数法与极值边界、`source_parser.py` 截断/损坏/双栏重排/交错不确定、以及 `source_parser -> verify_notes --project -> 二次终检` 端到端闭环测试。
- 本地验证：`pytest -v`（30 passed）、`verify_notes.py --result references/paper_knowledge.example.json --json`（`ok: true`）与 `verify_notes.py --preflight .`（`PASS`, `file_count=24`）均通过（暂不 `git push` 与 `playground submit`）。

## 2026-12-14｜完成 v2.2.1：Unicode `Cf` 不可见格式字符统一归一化
- 在 `scripts/normalize.py` 的 `normalize_text` 与 `_normalize_scientific_lexical` 中，以通用 `unicodedata.category(ch) != "Cf"` 过滤替代 `\u00ad` 单字符特判，统一消除 PDF 零宽空格（`\u200b`）、BOM（`\ufeff`）、词连接符（`\u2060`）与软连字符导致的锚点或数值误拒。
- 于 `tests/test_verify_notes.py` 增补 `test_unicode_format_control_chars_normalized`；运行 `pytest -v`（31 passed）、示例校验与 `--preflight .` 全绿后本地提交。

## 2026-12-15｜完成 v2.3：抽象移植 FIA 全部 3 项进阶工程能力（零行业硬编码）
- 完成三项高价值机制的纯标准库跨学科泛化移植：
  - `scripts/audit_batch.py`（泛化自 FIA `audit.py`）：实现高风险优先级打包（`build_review_packet`）、严格 `review_batch.v1` 信封解析（`parse_review_batch`，含 `degraded_legacy` 降级、1 对 1 `claim_id` 闭环、隔离证据白名单防跨句借用、`SUPPORTED` 禁止违反 5 维 `ScopeChecks` 或 `DROPPED` 限定语）、以及无损局部修补写回（`apply_review_batch`，显式保持 `semantic_status="model_checked"`），支持 `--build-packet` / `--apply-batch` CLI。
  - `scripts/source_parser.py`（泛化自 FIA `evidence.py`）：新增 `TableSnapshot`、无竖线 LaTeX 三线表列边界投影推断（`infer_column_bounds_from_words`）、行级单元格抽取（`extract_unruled_table_rows`）、几何与显式标题跨页续表检测及表头继承（`detect_table_continuations`，列错位时输出 `TABLE_CONTINUATION_MISMATCH`）。
  - `scripts/fact_ledger.py` & `scripts/normalize.py` & `scripts/verify_notes.py`（泛化自 FIA `ledger.py`）：暴露通用 `ulp_interval` / `is_percent_like`，新增 6 项白名单 `Decimal` 派生公式（`delta.v1`、`abs_delta.v1`、`rel_change_pct.v1`、`ratio.v1`、`share_pct.v1`、`sum.v1`）与区间传播验算（`derive_decimal`、`verify_derivations`），支持 `extensions.derivations` 算术一致、分母零/跨零保护、单位防混与环检测。
  - `SKILL.md` & `SUBMISSION.md` & `tests/test_fia_generalized.py`：同步文档并新增跨学科单测覆盖全部 3 项机制正反例。
- 本地验证：`pytest -v`（36 passed）、`verify_notes.py --result references/paper_knowledge.example.json --json`（`ok: true`）与 `verify_notes.py --preflight .`（`PASS`, `file_count=26`）均通过（暂不 `git push` 与 `playground submit`）。

## 2026-12-15｜完成 v2.4：精确计数 `EXACT_VALUE` 语义、相邻精度收紧与真实 OA 论文 PDF 端到端闭环修复
- 从机制上补齐两类通用问题并完成真实公开学术 PDF（Vaswani 2017、Jacot 2018、ResNet 2015、SIGMOD 2019）解析与核验闭环：
  - `scripts/normalize.py` & `scripts/fact_ledger.py`：`ulp_interval` 新增 `exact=True`（零宽度 `[v, v]`），`intervals_compatible` 对正宽度区间改用严格开区间重叠判定（拦截 `1` vs `2`、`17` vs `18`、`28.4` vs `28.5` 等相邻精度假兼容，同时保留 `28.4` vs `28.44`/`28.45` 等真实舍入兼容），支持 `Fact.flags` 标记 `EXACT_VALUE` 或 `extensions.derivations[]` 显式设 `exact_inputs`/`exact_output: true` 处理离散样本计数。
  - `scripts/source_parser.py`：基于真实 OA PDF 实测共性问题一次性修复五类解析机制（`EXTRACTION_VERSION="2.4.0"`）：（1）`extract_words(x_tolerance=1.5, y_tolerance=3)` 消除西文两端对齐黏连；（2）`order_page_words` 区分真实双栏持续中缝与单栏整行穿行文本，消除单栏论文假性双栏重排与 `READING_ORDER_UNCERTAIN` 误报；（3）过滤竖排边栏水印（`upright=False`，防止 arXiv 倒序侧边栏混入摘要正文）；（4）1 列 `booktabs` 三线表框内重投影分栏 + 仅对薄表头带（`<=45pt`）向栏内延伸行 + `_is_plausible_table` 剔除空框/单行图例/稠密热力图栅格/竖排坐标轴噪框；（5）标题预扫剔除行尾连字符断行、`0` 开头编号、纯数学公式短串与似罗马数字缩写（如 `MVCC` 等全大写词首）。
  - `scripts/anchor_verifier.py` & `scripts/verify_notes.py`：`excerpt_matches_text` 新增复合词换行连字符折叠匹配（如 `English-\nto-German` 匹配 `English-to-German`）；`verify_notes.py` `--source` 支持重复传参验证多论文真实源包。
- 本地最终验证：`pytest -v`（38 passed）、示例校验（`blocking=0, risks=0`）、真实 OA PDF 端到端 `--project` 闭环及 `--preflight .` 全绿；随后更新文档、推送 `origin/main` 并检查 `playground` 提交就绪状态。

## 2026-12-15｜完成 v2.5：修复未见论文配对 A/B 实测暴露的 3 项通用摩擦
- 在未见双栏论文 `arXiv:1512.03385`（ResNet 2015）上进行同模型配对 A/B 实测后，确认 Skill 将原文锚点唯一命中率从 Baseline 的 52/73（71.2%）提升至 49/49（100%），并同步将实测中暴露的 3 处通用摩擦沉淀为全场景机制修复：
  - `scripts/source_parser.py`（`EXTRACTION_VERSION="2.5.0"`）：在 `extract_candidate_headings` 中引入后置文脉状态 `seen_backmatter`，在 `References` / `Appendix` 等节点之后识别字母编号附录章节（`A.`、`A.1.`、`B.` 等），同时过滤参考文献人名缩写行（如 `A. Krizhevsky, I. Sutskever.`）及正文前置句子。
  - `scripts/qualifier_gate.py`：扩展 `_CONDITIONAL_SCOPE_RE`，识别自然中文学术限定语写法（如 `在 CIFAR-10（...）下`、`在 ... 测试下/数据集中/基准上`），同时以负向先行断言保持对全称误泛化（`在所有情况下`）与纯时态短语（`在训练中`）的拦截能力。
  - `scripts/audit_batch.py`：`--build-packet` 在非 `--all-pending` 模式下自动调用 `verify_notes_bundle` 传入实时校验报告，无需手动预先写入 `flags[]` 即可打包高风险 `QUALIFIER_RISK` 条目。
- 回归与合规复核：新增 `test_v25_letter_appendix_chinese_scope_and_audit_batch_cli_auto_report`，运行 `pytest -v`（39 passed）、示例校验（`ok: true`）与 `--preflight .`（`PASS`）全绿并推送 `origin/main`。

## 2026-12-15｜v2.6 分阶段生成、证据核验与交付收口

- 根据此前单次生成截断、局部对象覆盖、交叉引用缺口等问题，引入 scripts/build_notes.py、references/workflow.md。按来源和阶段追加工作片段，按 ID 修改字段，保留上一版，检查累计预算。SKILL.md 补充正文承诺和目标内容的核对流程。
- 区分离线结构检查、有源核验和外部契约终检。修复空源、错源、重复命中、负号与错页偏移、跨篇归属、派生单位、条件传播、别名候选、冲突顺序和续表误合并。批量复核重建白名单并校验版本，结构补丁重置关联的语义复核状态。
- 绑定实际契约哈希，保留全部声明字段，支持数组路径和嵌套检查，禁止直接导出草稿或带阻断的结果。保持 Canonical Schema 1.0.0。
- Windows Python 3.12.10 全量 pytest -v 通过 56 项，无跳过。新增 17 项含临时双页合成 PDF、文档示例逐进程执行、失败回滚和降级交付。标准无源示例通过，blocking / risk / warning 均为 0。包预检通过，29 个文件。尚未在官方 Linux Harbor 或真实模型上重新测量 v2.6 的通过率、成本和用时。
