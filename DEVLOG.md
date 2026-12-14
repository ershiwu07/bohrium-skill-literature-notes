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
