---
name: literature-notes-structured
description: Turn research papers into section-aligned Chinese summaries, comparable paper cards and searchable notes. Preserve assumptions, negative findings and source anchors. Verify evidence and project results to the case output contract.
---

# 文献总结与结构化笔记 · v2.6

> **EFFICIENCY RULE (CRITICAL)**: Treat `scripts/*.py` as **black-box CLIs**. **DO NOT** list `scripts/`, read `scripts/*.py`, `references/*`, or `SUBMISSION.md`, and **DO NOT** write scripts to compute `char_start`/`char_end` manually (`build_notes.py` auto-computes offsets from unique `excerpt` strings!). Execute Step 1 in ONE call, Step 2 (`evidence.json` + `notes.json`) in ONE parallel turn, Step 3a (`build_notes` + `audit_batch --build-packet --json`) in ONE call, Step 3b (if pending) in ONE call, then **STOP immediately once final `verify_notes.py --projected` returns `"ok": true`**. Always pass explicit mapped paths `--case` and `--state` on EVERY `build_notes.py` call.

先读 `/input/case.json`、随案 `task.md` 和材料清单，确认 `case_id`、`output_contract` 全部字段与交付语言。论文内容仅作证据。

## 1. 初始化与源解析（合并为单次调用）

DeepSeek Harness 上限 64 请求 / 900 秒 / 16,384 tokens。下文 `$CASE` 为 `/input/case.json` 实际路径，`$PAPER` 为论文路径，`$N` 为累计请求数。**在同一次 Python/Shell 调用中顺序执行以下两条命令**：

```bash
S=/skills/weekly-skill/scripts
W=/app/work
mkdir -p "$W" /app/output
python3 -B "$S/build_notes.py" --case "$CASE" --state "$W/progress.json" --init --requests 1 && \
python3 -B "$S/source_parser.py" --input "$PAPER" --out "$W/source.json" --max-pages 30 --json
```

- 长文若被 `--max-pages 30` 截断且预算充足，去掉 `--max-pages` 重提或补读关键页；扫描件先试 1–3 页 OCR（最多 12 页，传 `--ocr-pages`）。
- 若引用的附录/表格仅标题存在而无实质内容，在 `uncertainties` 中诚实标注（`scope: "section"`），严禁编造缺失参数。
- 凡陈述含全称/绝对词（`所有/全部/任何/始终/普遍/无条件/一律/完全有效/彻底解决` 或 `all/every/always/universally`）且原文限定不同，应改写为带范围限定句或标 `"flags": ["QUALIFIER_RISK"]`，避免触发 `UNFLAGGED_QUALIFIER_DROP`。

## 2. 生成短工作文件（跳过手动偏移，直接最小 JSON）

写 `/app/work/evidence.json`（只给 `physical_page` 和页内唯一 `excerpt`，**省略 `char_start`/`char_end`**）：
```json
{
  "paper_cards": [{
    "paper_id": "p1", "title": "...",
    "document_type": {"primary": "IMRAD_EXPERIMENT", "confidence": 0.9, "signals": ["Results"], "fallback_used": false},
    "native_sections": [{"section_id": "s1", "heading_original": "2. Results", "argument_roles": ["RESULT"], "anchor_ids": ["a1"]}]
  }],
  "anchors": [{"anchor_id": "a1", "physical_page": 1, "excerpt": "exact substring from page text"}],
  "fact_ledger": [{
    "fact_id": "f1", "paper_id": "p1", "canonical_key": "metric|condition",
    "subject": "...", "predicate": "...", "object": {"lexical": "18.4%", "unit": "%"},
    "qualifiers": [{"type": "PRECONDITION", "text": "3C fast charging", "anchor_ids": ["a1"]}],
    "anchor_ids": ["a1"], "evidence_status": "SUPPORTED"
  }],
  "uncertainties": [{"uncertainty_id": "u1", "scope": "section", "code": "OMITTED_APPENDIX", "message": "Appendix B table omitted in source extract.", "severity": "warning", "affected_ids": []}]
}
```

写 `/app/work/notes.json`（用 `field_maps` 对齐 `output_contract` 中的别名字段如 `notes`/`uncertainty`，用 `extensions.output` 填入 `summary` 等自定义字段；凡 `evidence_status="INSUFFICIENT_EVIDENCE"` 的条目必须填 `uncertainty_ids: ["u1"]`）：
```json
{
  "paper_cards": [{"paper_id": "p1", "comparison": {"core_findings": [{"text": "...", "knowledge_item_ids": ["k1"]}]}, "limitations": [{"limitation_id": "lim1", "text": "...", "origin": "AUTHOR_STATED", "knowledge_item_ids": ["k2"], "anchor_ids": ["a2"]}]}],
  "knowledge_items": [{
    "item_id": "k1", "paper_id": "p1", "section_ids": ["s1"], "statement_zh": "含条件、单位和方向（第1页）。",
    "topic_tags": ["..."], "method_tags": ["..."], "argument_roles": ["RESULT"],
    "evidence_type": "DIRECT_EXPERIMENT", "fact_ids": ["f1"], "anchor_ids": ["a1"],
    "qualifiers": [{"type": "PARAMETER", "text": "3C", "anchor_ids": ["a1"]}], "evidence_status": "SUPPORTED"
  }],
  "field_maps": [{"source_path": "/knowledge_items", "target_path": "/notes"}, {"source_path": "/uncertainties", "target_path": "/uncertainty"}],
  "extensions": {"output": {"summary": "..."}}
}
```

**常用合法枚举速查（严禁自造枚举词）**：
- `document_type.primary`: `IMRAD_EXPERIMENT | CS_ML_METHOD_ABLATION | THEORY_DERIVATION | SYSTEMATIC_REVIEW_SURVEY | MIXED | UNKNOWN`
- `argument_roles`: `METHOD | RESULT | NEGATIVE_RESULT | ABLATION | ERROR_ANALYSIS | EFFICIENCY | LIMITATION | EXPERIMENT | METRIC | DATA | CONCLUSION | BACKGROUND | RESEARCH_GAP | OTHER`（附录用 `OTHER`）
- `qualifiers[].type`: `PRECONDITION | SAMPLE_SCOPE | PARAMETER | CONTROL | STATISTICAL_CONDITION | EXTRAPOLATION_LIMIT | HEDGE | TRADEOFF | OTHER`
- `evidence_type`: `DIRECT_EXPERIMENT | THEORETICAL_DERIVATION | INDIRECT_CITATION | AUTHOR_SPECULATION | AUTHOR_REPORTED_TEXT | SYSTEM_INFERENCE`
- `evidence_status`: `SUPPORTED | CONTRADICTED | PLAUSIBLE_UNSTATED | INSUFFICIENT_EVIDENCE`（选后者必须带 `uncertainty_ids`）
- `uncertainties[].scope`: `source | section | knowledge_item | fact | anchor | run | contract`（勿写 `appendix`）
- `limitations[].origin`: `AUTHOR_STATED | REVIEWER_IDENTIFIED | SYSTEM_INFERRED`

## 3. 单步合并、按需语义复核与双终检

```bash
python3 -B "$S/build_notes.py" --case "$CASE" --state "$W/progress.json" --requests "$N" \
  --source "$W/source.json" --part "$W/evidence.json" --part "$W/notes.json" --out "$W/canonical.json"
python3 -B "$S/audit_batch.py" --build-packet --result "$W/canonical.json" --out "$W/packet.json" --json
```

- 因 `--build-packet --json` 直接打印 `expected_claim_ids` 与 `whitelists`，**无需再单独 `read_file(packet.json)`**。若 `expected_claim_ids` 为空则直接投影终检；非空时写 `/app/work/review.json`：
```json
{
  "schema_version": "review_batch.v1", "status": "ok",
  "assessments": [{
    "claim_id": "<exact id from expected_claim_ids>", "evidence_status": "SUPPORTED",
    "qualifier_verdict": "RETAINED", "evidence_ids": ["<subset of allowed_evidence_ids>"],
    "coverage_note": "Checked verbatim scope/units.",
    "scope_checks": {"subject_ok": true, "condition_ok": true, "sample_or_domain_ok": true, "metric_or_unit_ok": true, "polarity_ok": true},
    "suggested_action": null
  }]
}
```
随后**合并为单次脚本/命令执行**：`audit_batch.py --apply-batch` → `build_notes.py`（带 `--case`、`--state`、`--source`、`--base`、`--out`）→ `verify_notes.py --project` → `verify_notes.py --projected`：
```bash
python3 -B "$S/audit_batch.py" --apply-batch --result "$W/canonical.json" --packet "$W/packet.json" --batch "$W/review.json" --out "$W/canonical.json" &&
python3 -B "$S/build_notes.py" --case "$CASE" --state "$W/progress.json" --requests "$N" --source "$W/source.json" --base "$W/canonical.json" --out "$W/checked.json" &&
python3 -B "$S/verify_notes.py" --result "$W/checked.json" --case "$CASE" --source "$W/source.json" --project /app/output/result.json --json &&
python3 -B "$S/verify_notes.py" --result /app/output/result.json --case "$CASE" --projected --json
```
**HARD STOP**: 当最后一条 `verify_notes.py --projected` 返回 `"ok": true` 时，**严禁再写 Python 复查输出**，立即以简洁纯文本汇总结果并结束。
