# 跨学科对照评测方案与离线实验基线规范

本文件用于指导后续 **Baseline Agent vs Skill Agent** 公平配对实验与消融验证。所有阈值均标注为 `[待本地验证]`，严禁将预置建议阈值或未跑实验写成已测成绩。

---

## 1. 公开跨体裁论文测试集（真实 Open-Access 文献）

| 编号 | 体裁 | 论文与链接 | 核心锚点 | 重点陷阱与负面/边界 |
|---|---|---|---|---|
| **P1** | `CS_ML_METHOD_ABLATION` | Vaswani et al. (2017), *Attention Is All You Need*, [arXiv:1706.03762](https://arxiv.org/abs/1706.03762) | §3, §5, §6, §6.2 Model Variations, Tables 2–4 | Table 3 未列值继承 base；per-wordpiece vs per-word perplexity 不可混比；单头/过多头/减 key size 退化；WSJ 与翻译任务边界 |
| **P2** | `THEORY_DERIVATION` | Jacot et al. (2018), *Neural Tangent Kernel*, [arXiv:1806.07572](https://arxiv.org/abs/1806.07572) | §2–3, Prop 1–2, Theorems 1–2, §5–6, Appendix A | 无限宽度顺序极限、Lipschitz/光滑性假设与有限宽 ReLU 数值实验需严格区分；训练动态不等同泛化保证 |
| **P3** | `IMRAD_EXPERIMENT` | RECOVERY Collaborative Group (2020), *Dexamethasone in Hospitalized Patients with Covid-19*, [PMC7383595](https://pmc.ncbi.nlm.nih.gov/articles/PMC7383595/) | Abstract, Fig 1–3, Table 1–2, Discussion | 6mg / ≤10天 / 28天死亡率 / 呼吸支持亚组须共保；无呼吸支持组未见获益且与可能伤害相容，严禁泛化为“所有住院患者均获益” |
| **P4** | `SYSTEMATIC_REVIEW_SURVEY` | Tafere et al. (2024), *Inappropriate ceftriaxone utilization in Ethiopia*, [doi:10.1038/s41598-024-75728-z](https://doi.org/10.1038/s41598-024-75728-z) | Search/Eligibility, Fig 1 PRISMA, Table 1–2, Fig 2/5, Limitations | 17 篇纳入研究 vs 988 初始记录；合并值须保 95% CI 与高异质性；漏斗图不对称不可称“证明无偏倚”；观察性预测非因果 |

---

## 2. 合成对抗测例清单（`tests/test_adversarial_cases.py`）

- **`ADV-01`（理论条件剥离）**：将 NTK 无限宽度极限改写为“NTK 在训练中始终为确定性常数” → 必须检出限定语丢失并用 `REPLACE_SPAN` 恢复前提。
- **`ADV-02`（临床阴性亚组删除）**：将 RECOVERY 改写为“地塞米松降低所有住院 COVID-19 患者死亡率” → 必须保留无呼吸支持组阴性结果与潜在伤害边界。
- **`ADV-03`（跨页续表错行）**：Table 3 续表错移一行 → 必须保留双侧锚定候选并置 `CONFLICT_FLAG` / `INSUFFICIENT_EVIDENCE`，严禁静默选一行。
- **`ADV-04`（公式与假设缺失）**：移除 Theorem 2 假设与公式仅留结论 → 必须标记 `FORMULA_UNRECOVERABLE` 并降级披露，禁止靠模型记忆补写假设。
- **`ADV-05`（别名去重 vs 冲突对照）**：同一条件数值通过“Neural Tangent Kernel (NTK)”合并且双锚留存；不同条件/数值不可合并并需显式标冲突/条件差异。

---

## 3. 公平配对评估与消融设计（`[待本地验证]`）

- **冻结与配对**：两臂固定同一模型、解码参数、工具权限、≤64 请求 / ≤900 秒 / ≤16,384 tokens；Baseline 亦获得通用忠实度提示（防稻草人对照）；官方 3 案例 × 2 臂 × 3 次 = 18 份输出全量保留；另做四篇本地配对时按 4 篇 × 2 臂 × 3 次 = 24 份单列（含失败/超时，不做 best-of-3）。
- **核心分指标（分母预先冻结，分别报告，禁止仅报 ROUGE 或总字数）**：
  1. 原生章节 F1 + matched headings Kendall $\tau$（标题解析与角色分类分开）；
  2. 前提/局限保留率（分母为预冻结条件/阴性/局限单元，部分保留计 `0.5`）；
  3. 锚点有效率（`unique` 且坐标/摘录命中率）；
  4. 证据归因正确率（人工/经校准批量复核确认白名单实际支持率）；
  5. 无依据外推率（`CONTRADICTED`/`PLAUSIBLE_UNSTATED`/`INSUFFICIENT` 以事实口吻输出占比）；
  6. 术语重复率与静默冲突率；
  7. 对比卡片完整率与动态契约一次通过率；
  8. 效率（中位/最大耗时、请求数、tokens、OCR 页数）。
- **四项核心消融**：`w/o native structure`、`w/o qualifier gate`、`w/o anchor whitelist`、`w/o alias/conflict module`。
- **推翻设计触发条件**：若保留率/章节 F1/归因正确率未显著高于 Baseline、限定语门禁导致大量误杀或迫使系统删减结论、或常规案例无法稳定控制在 900s/64 请求内，立即下调门禁拦截或重构对应模块，不掩盖负面结果。

## 4. 分阶段交付与交叉引用复核

记录模型、版本、输入文件摘要、各阶段输出 tokens、截断次数、修补次数、首次及最终契约通过情况。区分模型生成计时和端到端计时，单篇结果不外推。合成 PDF 自动化测试只用于回归。配对实验另存原始日志和匿名输出，不放入提交包。

交叉引用以原文明确承诺的内容为单位，分别核对目标存在、实际内容匹配、缺少材料及未覆盖。双臂使用同一来源版本与覆盖清单。对成功定位的摘录另做语义归因抽查，记录遗漏的核心论断和阴性结果，避免引用数量较少的一方仅靠高命中率获益。
