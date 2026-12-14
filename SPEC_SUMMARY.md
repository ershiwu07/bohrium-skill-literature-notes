# 赛题三：文献总结与结构化笔记参赛规格摘要（Track 3）

- **赛题 ID**：`product-arena-06-6d8cf72b`（`ARMI:2611.000028v7`）
- **第 1 期截止**：2026-12-15 24:00（北京时间）
- **公开仓库**：https://github.com/ershiwu07/bohrium-skill-literature-notes
- **评审策略**：`human_review_only`（满分 100 分 + GitHub 公开链接最高 5 分）
  - 实际效果 40（完成度 15 + 正确性 15 + 完整性 5 + 可核验性 5）
  - 使用增益 25（质量增益 15 + 效率增益 5 + 增益可验证性 5）
  - 创新增益 15（新增能力 5 + 方法改进 5 + 创新证据 5）
  - 可靠体验 10（调用易用 3 + 运行稳定 4 + 异常处理 3）
  - 生态贡献 10（文档完整 3 + 可复用性 4 + 推广价值 3）

## 四大核心目标
1. **对得上**：摘要与笔记骨架对齐论文自身章节与论证顺序（兼容 IMRaD / CS-ML / 理论推导 / 系统综述）。
2. **留得住**：完整保留研究问题、数据、方法条件、主要发现、负面结果与局限（防止压缩丢前提）。
3. **找得回**：每条关键笔记绑定章节、段落、页码或图表/公式锚点，并规范化同义术语/缩写与冲突标记。
4. **用得上**：产出可检索、可并排对比的 Paper Card 与 Knowledge Item。

## Harbor 运行时与提交硬约束
- 安装路径：`/skills/weekly-skill`，由 `DeepSeek Harness` 在 **3 个固定科研案例 × 3 次重复**上运行对比（基础 Agent vs Skill Agent）。
- 预算上限：**64 次模型请求 / 900 秒 / 16,384 tokens per response**。
- 输入输出：读取 `/input/case.json` 与 `task.md`，写入 `/app/output/result.json`（**必须完整保留原 `output_contract` 所有字段及 `case_id`**，并如实记录 `status`、`sources`、`uncertainty` 与修改记录）。
- 容器预装工具：`scientific-python`、`pdf-text-tool`、`pdf-render-tool`、`ocr-tool`、`latex-compiler`、`office-renderer`、`browser-automation`、`font-discovery`。
- 提交包红线：根目录须含 `SKILL.md`（合法 YAML frontmatter）、`SUBMISSION.md`（好任务/好作品/好效果）、`GITHUB_URL.txt`；仅允许 UTF-8 文本文件（≤ 50 文件、单文件 ≤ 500 KB、总量 ≤ 2 MB、无符号链接、无二进制、无预制正式答案、无凭证）。

## 只读参考路径
- 总控规格与调研提示词：`C:\Users\28065\WPSDrive\1880354518\WPS云盘\竞赛\02-FIA-玻尔大赛Skill版\research-prompts\02-lit-notes-bohrium-prompt.md`
- FIA 可复用源码：`C:\Users\28065\WPSDrive\1880354518\WPS云盘\竞赛\02-FIA-玻尔大赛Skill版\backend\`（`app/report/evidence.py`、`audit.py`、`ledger.py`、`evaluation/claim_checks.py`）
