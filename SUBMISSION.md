# 赛题三参赛说明：文献总结与结构化笔记（`product-arena-06-6d8cf72b`）

## 好任务｜为什么科研文献总结需要专门的 Skill

科研人员与文献综述工作流使用通用大模型总结学术论文时，表面流畅但极易产生四类隐蔽失真：
1. **对不上（模板硬套）**：用单一固定模板硬套实验型（IMRaD）、CS/ML 消融型、理论推导型与系统综述型论文，打乱原论文论证推进链或迫使模型脑补不适用槽位（如给纯定理推导论文硬写消融实验）。
2. **留不住（摘要去条件化）**：高压缩比改写时悄悄删去成立前提（样本量、参数阈值、控制变量、理论假设）、外推边界、负面/阴性结果与作者自述局限，将“条件成立”扭曲成“无条件全称判断”。
3. **找不回（锚点漂移与术语/冲突混乱）**：缺乏可追溯的章节/页码/图表/公式/原句摘录锚点；同一论文中缩写与全称未规范化导致知识点分裂重复；正文与表格或跨文献冲突被静默覆盖而不加标记。
4. **用不上（无法对比检索且受限场景易臆测）**：缺乏可并排对比的论文卡片（Paper Card）与可检索可下钻的知识点条目（Knowledge Item）；遇到扫描件、加密、双栏错序、缺图数据、超长论文或动态 `output_contract` 时容易臆测或丢字段。

---

## 好作品｜架构设计与技术亮点

本 Skill（`literature-notes-structured`）以 **「改写层与原始证据层分离」** 为核心底座，由轻量纯文本指令、Schema 规范与零外部依赖的纯 Python 标准库核验器组成：

1. **两层结构对齐（`native_outline` + `argument_role`）**
   - 第一层原样保留论文原生一/二/三级标题与 `order_index` 推进顺序；
   - 第二层映射至 17 类体裁中立论证角色，兼容 IMRaD 实验、CS/ML 消融、理论推导、系统综述与混合体裁；不适用扩展槽位显式标为 `not_applicable`。
2. **统一事实账本与多粒度锚点（与赛题四共用内核）**
   - `SourceAnchor` 绑定 `section_path`、段落索引、物理/印刷页码、`figure_id`、`table_id`+行列键、`equation_id` 与原文 `excerpt`（缺失维度保持 `null`）；
   - `Decimal` 原样精度与末位半单位（±0.5 ULP）区间比对防四舍五入误判；
   - `alias_map` 规范化同义术语/缩写，内部与跨研究矛盾保留双锚点并强制标记 `CONFLICT_FLAG`。
3. **反"去条件化"门禁与四态证据分级**
   - 任何引用带前提/边界事实的摘要句与 `PaperCard.key_findings` 必须保留 `retained_conditions`，并强制切分 `author_stated` 与 `reviewer_identified` 局限；
   - 严格区分 `SUPPORTED`、`CONTRADICTED`、`PLAUSIBLE_UNSTATED`、`INSUFFICIENT_EVIDENCE`，禁止无锚点断言标为 `SUPPORTED` 或把合理推测伪装成已验证结论。
4. **确定性核验与显式人工复核边界（`scripts/verify_notes.py`）**
   - 纯 Python 3.12 标准库实现，零额外安装开销，契合 Harbor 64 请求 / 900s 预算；
   - 自动检查动态 `case.json` `output_contract` 与 `case_id` 保真、章节顺序单调性、NFKC/跨栏归一化摘录命中与页码核对、前提保留、术语冲突、四态不变量及 `--preflight` 打包合规；
   - 显式输出 `human_review_required` 清单，诚实标出语义忠实度与因果判断等需人工复核的边界。
5. **六类极端输入降级契约**
   - 覆盖纯扫描件 OCR 置信度边界、加密/损坏止损、双栏坐标重排、缺图/公式乱码留空、40–120 页层次化阅读与 `skipped_sections` 披露、非中文文献跨语种原文摘录锚定。

---

## 好效果｜当前本地验证与后续实验计划

- **v1 已完成本地确定性测试验证（`tests/test_verify_notes.py` & `--preflight`）**：
  - 覆盖 4 类不同体裁正向样例（IMRaD 实验型、CS/ML 消融型、理论推导型、系统综述型）及跨语种中文笔记+英文原文摘录锚定验证；
  - 覆盖对抗反例拦截：摘要/卡片去条件化（`SUMMARY_QUALIFIER_DROPPED`）、阴性结果丢失（`NEGATIVE_RESULT_DROPPED`）、原文错页与摘录未命中（`ANCHOR_PAGE_MISMATCH` / `ANCHOR_EXCERPT_NOT_FOUND`）、`SUPPORTED` 无锚点或违反 `scope_checks`、未披露 `PLAUSIBLE_UNSTATED` 混入结论、同义词重复知识点分裂与静默覆盖冲突（`DUPLICATE_KNOWLEDGE_ITEM` / `SILENT_CONFLICT_OVERWRITE`）、原生章节倒序（`SECTION_ORDER_DRIFT`）、动态 `output_contract` 缺字段与 `case_id` 篡改；
  - 覆盖无误杀正例对照（正确标记 `not_applicable` 的理论论文、保留双锚点 `CONFLICT_FLAG` 的冲突记录、保留精准限定条件的压缩结论、诚实降级的加密/OCR 文档）。
- **待补充的官方与离线对照验证（尚未运行，不作虚构）**：
  - 官方 Harbor 容器内 3 个真实案例 × 3 次重复的「Baseline Agent vs Skill Agent」配对评测尚未运行；
  - 下一步 v2 将结合深度调研报告引入更多跨学科公开论文做离线配对基准对照，并补充耗时、请求次数与真实增益数据。
