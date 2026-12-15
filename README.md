# 文献总结与结构化笔记

从原生章节和证据摘录生成可比较的论文卡片、可检索笔记及任务要求的 JSON。入口见 [SKILL.md](SKILL.md)，两阶段短文件和复核格式见 [workflow.md](references/workflow.md)。[参赛说明](SUBMISSION.md)列出配对实验及限制。

## 本地快速检查

Python 3.10+，本地验证环境为 3.12。核心校验与文本抽取使用标准库。PDF 优先使用 pdfplumber，其他可选后端为 pypdf、pdftotext；仅文本后端无表格几何。测试需 pytest，合成 PDF 流程测试另需 reportlab 和 pdfplumber。

```bash
python3 scripts/verify_notes.py --result references/paper_knowledge.example.json --json
python3 -m pytest -v
python3 scripts/verify_notes.py --preflight .
```

无源示例仅验证内部结构。运行 `python3 -m pytest -v tests/test_delivery.py` 可在临时目录复现短片段、错误修补和契约交付。实际处理文献时用 `--source` 传入每篇原文的解析包。离开 Harbor 时，将示例命令中的 `S`、`W` 和输入输出路径改为本地位置，构建器各次调用显式传相同的 `--case` 与 `--state`。

## 提交与复用

从已检查的 Git 提交导出跟踪文件，避免把本地缓存、工作记录和 PDF 带进包。对实际导出的目录再执行 `--preflight`。[字段规范](references/note_schema.md)与[评测协议](references/eval_protocol.md)可用于接入其他任务。模型复核与程序校验各有边界，科研结论请对照原文确认。
