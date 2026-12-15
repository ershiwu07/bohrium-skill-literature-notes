# 赛题三参赛说明：文献总结与结构化笔记（`product-arena-06-6d8cf72b`）

## 好任务｜为什么科研文献总结需要专门的 Skill

通用大模型直接总结科研论文时，实证研究表明极易产生四类隐蔽失真：
1. **体裁模板硬套导致论证骨架失真**：用单一固定模板硬套实验型（IMRaD）、CS/ML 消融型、理论推导型与系统综述型论文，会破坏原生章节推进顺序或强迫填满无关槽位（Schrader et al. 2023; Budgen et al. 2008）。
2. **高压缩比剥离前提与阴性结果（限定语去条件化）**：Peters & Chin-Yee (2025) 对 10 个模型 4,900 份摘要的实证研究显示，即使明确要求准确，模型仍普遍把限定条件下结论泛化为无条件全称判断，并遗漏阴性结果与作者自述局限（Al Azher et al. 2025; Tang et al. 2023）。
3. **无锚点或表级粗锚点导致不可回溯与静默冲突**：科学表格验证研究（Ho et al. 2025）表明表级链接不足以定位证据，必须绑定最小单元格集合与多粒度原文锚点；同时多模型在冲突证据下可能无依据偏爱某一方（Jiayang et al. 2024），导致静默覆盖或缩写分裂重复（Zilio et al. 2022）。
4. **受限运行时与自动指标不可靠**：长文困难页面解析存在跨栏错序与公式缺失（Yang et al. 2026），且单一自动事实指标在改写扰动下不稳定（Mujahid et al. 2026），必须显式区分确定性核验与人工/语义复核边界。

---

## 好作品｜v2 架构设计与技术创新

本 Skill（`literature-notes-structured`）基于 **Canonical Schema 1.0.0**（[paper_knowledge.schema.json](references/paper_knowledge.schema.json)）与纯 Python 3.12 标准库底座构建，核心实现三大设计决策：

1. **双层结构对齐（`native_sections` + 35 类多标签 `argument_roles`）**
   - `structure_mapper.py` 保留原生标题层级、`parent_id` 无环树与单调 `order`，不改名、不重排；
   - 角色层采用 35 值多标签受控词表映射，支持 `MIXED` 与 `UNKNOWN`（`fallback_used=true`）回退，兼容四类体裁及混合论文。
2. **统一 `Fact Ledger` 与隔离证据白名单（与赛题四共用内核）**
   - `normalize.py`、`anchor_verifier.py`、`source_parser.py` 与 `fact_ledger.py` 实现改写层（`PaperCard` / `KnowledgeItem`）与原始证据层（`Fact` / `Anchor`）解耦，并支持双栏阅读顺序几何重排、LaTeX 三线表/跨页续表几何抽取（`TableSnapshot`）与六类源文档异常自动诊断；
   - 支持物理/印刷页码、`bbox`、`table_ref`（最小行列键与续表 `continuation_of`）、Unicode code point 偏移与 NFKC/Unicode `Cf` 归一化唯一命中校验（仅 `anchor_status=="unique"` 可支撑 `SUPPORTED`）；
   - `Decimal`（支持科学计数法 `1.5e-4` / `1.5×10⁻⁴`）±0.5 ULP 严格区间校验（拦截同精度相邻数误放行，并支持离散计数 `EXACT_VALUE` 零误差区间）与白名单派生公式验算（`delta.v1` / `share_pct.v1` / `rel_change_pct.v1` / `ratio.v1` / `sum.v1`）防舍入误判与算术矛盾；`alias_map` 禁止循环与 `ambiguous` 别名自动合并；冲突双方保留双锚点与 `CONFLICT_FLAG`。
3. **限定语风险门禁（`qualifier_gate.py`）、批量复核严格解析（`audit_batch.py`）与局部修补（`repair.py`）**
   - 先从原句与账本冻结 `qualifiers[]`，合法跨语种释义标为非阻断 `QUALIFIER_RISK` 后由 `audit_batch.py` 打包隔离白名单送单次批量语义复核，严格拒绝漏项、跨句借证据及 `SUPPORTED` 违反前置范围检查，再通过追加式 `modifications[]`（`REPLACE_SPAN` / `DISCLOSE_UNCERTAINTY`）修复；
   - `PaperCard.limitations[]` 强制切分 `AUTHOR_STATED`、`REVIEWER_IDENTIFIED` 与 `SYSTEM_INFERRED`。
4. **严格分离 `machine_status` 与 `semantic_status`，适配动态契约与六类边界异常**
   - `contract_validator.py` 使用纯标准库实现 Draft 2020-12 Schema 校验及 `case.json` `output_contract` 哈希、JSON Pointer 投影与往返校验；
   - `budget.py` 使用单调时钟硬约束 ≤900 秒 / ≤64 请求 / ≤16,384 tokens；内置六类异常（扫描 OCR、加密/损坏、双栏错序、缺图/公式、40–120 页长文、非中文跨语种）诚实降级规范。

---

## 好效果｜当前验证与评测计划（诚实披露边界）

- **v2.4 本地确定性测试与真实 PDF 解析-核验闭环已完成**：
  - **自动化回归全绿**：`pytest -v` **38 / 38 通过**（零失败、零跳过），涵盖 [test_verify_notes.py](tests/test_verify_notes.py)、[test_adversarial_cases.py](tests/test_adversarial_cases.py) 与 [test_fia_generalized.py](tests/test_fia_generalized.py)（含 `ADV-01`–`ADV-05`、九类非法 fixture、六类边界降级、FIA 泛化机制、同精度相邻数值拦截/`EXACT_VALUE` 及真实 PDF 回归）；
  - **跨论文示例与提交包预检**：`verify_notes.py --result references/paper_knowledge.example.json --json` 退出码 `0`（`blocking=0 / risk=0 / warning=0`, `qualifier_retention_rate=1.0`）；`verify_notes.py --preflight .` 返回 `[PASS]`（全 UTF-8 纯文本、无二进制/符号链接/凭证、`file_count=26 / 50`、`total_bytes=338,874 字节 / 2 MB`）；
  - **真实公开 OA 论文 PDF 实测闭环**（本地针对 `source_parser.py -> verify_notes.py --project` 实测，已用 `x_tolerance=1.5`、单双栏中缝判别、竖排边栏水印过滤、`booktabs` 无竖线三线表列分裂、复合连字符换行回退与多源 `--source` 验证）：
    - *Attention Is All You Need*（arXiv `1706.03762`, 15 页）：`CS_ML_METHOD_ABLATION`（0.79）、0 个误报多栏页、25 个原生标题、三线表/热力图噪框过滤后保留核心参数表；
    - *Neural Tangent Kernel*（arXiv `1806.07572`, 19 页）：`THEORY_DERIVATION`（0.95）、24 个原生标题、无图框误抓；
    - *Deep Residual Learning*（arXiv `1512.03385`, 12 页双栏）与 *DuckDB*（SIGMOD 2019, 4 页双栏）：双栏顺序重排 0 误报，SIGMOD 7 / 7 原生章节精确对齐；
    - 以上解析包接入 Schema 1.0.0 跨论文笔记后，经 `verify_notes.py --source ... --source ... --case ... --project ...` 实测 `blocking=0`，唯一跨语种 `QUALIFIER_RISK` 经隔离白名单精准定位，并完成动态 `output_contract` 原子导出。
- **尚未运行的端到端对照评测（`[待本地验证]`，严禁编造分数）**：
  - 完整 LLM 智能体双臂对照实验（四篇真实 OA 论文上的 **Baseline Agent vs Skill Agent** 与四项核心消融：`w/o native structure`、`w/o qualifier gate`、`w/o anchor whitelist`、`w/o alias/conflict module`），以及官方 Harbor 容器 3 案例 × 3 次重复评测尚未执行（等待在线提交与评测流水线触发），评测方案见 [references/eval_protocol.md](references/eval_protocol.md)。
