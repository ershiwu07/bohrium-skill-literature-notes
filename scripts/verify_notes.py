#!/usr/bin/env python3
"""Deterministic orchestrator and submission package preflight checker for Track 3 Literature Notes Skill.

Pure Python 3.12 standard library only. Coordinates schema validation, anchor verification,
native structure mapping, isolated sentence-level fact ledger checks, qualifier retention gate,
budget validation, append-only modification checks, dynamic output_contract mapping, and
submission package preflight verification.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

try:
    from .anchor_verifier import SourceTextIndex, verify_anchors
    from .budget import verify_run_budget
    from .contract_validator import (
        is_canonical_record,
        project_to_contract,
        validate_canonical_schema,
        verify_output_contract,
    )
    from .fact_ledger import (
        build_sentence_whitelists,
        verify_derivations,
        verify_fact_ledger_and_aliases,
        verify_sentence_whitelists,
    )
    from .normalize import VerificationReport, atomic_write_json, loads_json_strict, read_json_strict
    from .qualifier_gate import verify_qualifiers_and_limitations
    from .repair import verify_modifications
    from .structure_mapper import verify_native_structure
except ImportError:
    from anchor_verifier import SourceTextIndex, verify_anchors
    from budget import verify_run_budget
    from contract_validator import (
        is_canonical_record,
        project_to_contract,
        validate_canonical_schema,
        verify_output_contract,
    )
    from fact_ledger import (
        build_sentence_whitelists,
        verify_derivations,
        verify_fact_ledger_and_aliases,
        verify_sentence_whitelists,
    )
    from normalize import VerificationReport, atomic_write_json, loads_json_strict, read_json_strict
    from qualifier_gate import verify_qualifiers_and_limitations
    from repair import verify_modifications
    from structure_mapper import verify_native_structure

MAX_PACKAGE_FILES = 50
MAX_SINGLE_FILE_BYTES = 500_000
MAX_TOTAL_PACKAGE_BYTES = 2_000_000
FORBIDDEN_BINARY_EXTENSIONS: frozenset[str] = frozenset({
    ".pdf", ".docx", ".doc", ".pptx", ".ppt", ".xlsx", ".xls",
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".ico",
    ".zip", ".tar", ".gz", ".7z", ".rar",
    ".exe", ".dll", ".so", ".dylib", ".pyc", ".pyo", ".bin", ".woff", ".woff2",
})
IGNORED_WALK_DIRS: frozenset[str] = frozenset({".git", "__pycache__", ".pytest_cache", ".tmp", ".mypy_cache"})

_CREDENTIAL_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("openai_like_key", re.compile(r"\bsk-[A-Za-z0-9]{20,}\b")),
    ("github_pat", re.compile(r"\b(?:ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})\b")),
    ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("private_key_block", re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----")),
)


def _human_review_checklist() -> list[dict[str, str]]:
    return [
        {
            "field": "PaperCard.document_type & native_sections[].argument_roles",
            "reason": "Genre routing and rhetorical role fit require human/domain confirmation.",
        },
        {
            "field": "PaperCard.comparison (7 dimensions)",
            "reason": "Machine checks presence and item links; importance, accuracy, and completeness require human review.",
        },
        {
            "field": "KnowledgeItem.statement_zh & qualifiers & evidence_type",
            "reason": "Paraphrase faithfulness, causal direction, and granularity require semantic review (model_checked != human_confirmed).",
        },
        {
            "field": "PaperCard.limitations & CONFLICT_FLAG pairs",
            "reason": "Origin tags and double-anchoring are machine-verified; substantive resolution requires domain judgment.",
        },
    ]


def verify_notes_bundle(
    result_data: Mapping[str, Any],
    *,
    case_data: Mapping[str, Any] | None = None,
    source_corpus: Any = None,
    claims_audit: Sequence[Mapping[str, Any]] | None = None,
    schema_path: str | Path | None = None,
    projected: bool | None = None,
) -> VerificationReport:
    """Run full deterministic Schema 1.0.0, ledger, anchor, structure, qualifier, budget, and contract checks."""
    report = VerificationReport(ok=True)

    if not isinstance(result_data, Mapping) or (case_data is not None and not isinstance(case_data, Mapping)):
        report.add_error("INVALID_ROOT", "$", "Result and case must be JSON objects.")
        return report
    if case_data is not None and ("case_id" not in case_data or case_data.get("output_contract") is None):
        report.add_error("INVALID_CASE", "case", "Missing case_id or output_contract.")
    if projected is None:
        projected = case_data is not None and not is_canonical_record(result_data)
    report.human_review_required = _human_review_checklist()
    if projected:
        report.metrics["verification_mode"] = "projected_contract"
        if case_data is None:
            report.add_error("INVALID_CASE", "case", "Projected validation needs a case.")
        else:
            verify_output_contract(result_data, case_data, report, projected=True)
        return report

    report.metrics["verification_mode"] = "canonical_full"
    validate_canonical_schema(result_data, report, schema_path=schema_path)
    # Avoid cascading type errors while retaining independent range and reference diagnostics.
    if any(e.code in {"SCHEMA_TYPE_MISMATCH", "SCHEMA_ANYOF_FAILED", "SCHEMA_ENUM_MISMATCH"}
           for e in report.blocking_errors):
        return report
    verify_output_contract(result_data, case_data, report)
    if result_data.get("status") == "complete":
        for key in ("sources", "paper_cards", "knowledge_items"):
            if not result_data.get(key):
                report.add_error("EMPTY_COMPLETE_RESULT", key, f"Complete notes need nonempty {key}.")

    if case_data is not None and any(u.get("code") == "DRAFT" for u in result_data.get("uncertainties", [])):
        report.add_error("UNFINISHED_DRAFT", "uncertainties", "Finalize the draft with build_notes before export.")

    # 3. Budget & run metadata validation
    verify_run_budget(result_data.get("run"), result_data.get("status"), report)

    # 4. Sources & Anchors against source corpus
    source_ids = frozenset(
        str(s["source_id"]) for s in (result_data.get("sources") or []) if isinstance(s, Mapping) and s.get("source_id")
    )
    try:
        source_index = SourceTextIndex(source_corpus)
    except ValueError as exc:
        report.add_error("INVALID_SOURCE", "source", str(exc))
        return report
    anchor_map = verify_anchors(result_data, source_index, source_ids, report)

    # 5. Two-layer native structure & document_type validation
    paper_ids, _ = verify_native_structure(result_data, anchor_map, source_ids, report)

    # 6. Cross-object IDs, Fact Ledger, 4-state policy, aliases, conflicts, KnowledgeItems, derivations
    fact_map, ki_map, all_object_ids = verify_fact_ledger_and_aliases(result_data, anchor_map, paper_ids, report)
    verify_derivations(result_data, fact_map, report)

    # 7. Isolated sentence whitelists check (if audit verdicts provided)
    if claims_audit is not None:
        whitelists = build_sentence_whitelists(result_data)
        if not isinstance(claims_audit, list) or not all(isinstance(item, Mapping) for item in claims_audit):
            report.add_error("INVALID_AUDIT", "whitelists", "Expected an array of claim objects.")
        else:
            verify_sentence_whitelists(claims_audit, whitelists, report)

    # 8. Qualifier gate & author/reviewer limitation integrity
    verify_qualifiers_and_limitations(result_data, anchor_map, fact_map, ki_map, report)

    # 9. Append-only modifications log
    verify_modifications(result_data, all_object_ids, anchor_map, report)

    # 10. Status honesty: degraded/partial/failed runs should disclose uncertainties
    if result_data.get("status") in ("partial", "failed") and not (result_data.get("uncertainties") or []):
        report.add_error(
            "DEGRADED_WITHOUT_UNCERTAINTY",
            "uncertainties",
            f"Status '{result_data.get('status')}' requires at least one entry in 'uncertainties'.",
        )

    report.human_review_required = _human_review_checklist()
    return report


def _parse_yaml_frontmatter(skill_text: str) -> tuple[dict[str, str], str | None]:
    lines = skill_text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}, "SKILL.md must begin with '---' YAML frontmatter delimiter."
    end_idx = None
    for idx in range(1, len(lines)):
        if lines[idx].strip() == "---":
            end_idx = idx
            break
    if end_idx is None:
        return {}, "SKILL.md frontmatter is missing closing '---' delimiter."
    fields: dict[str, str] = {}
    current_key: str | None = None
    for raw_line in lines[1:end_idx]:
        if not raw_line.strip() or raw_line.lstrip().startswith("#"):
            continue
        if raw_line[0].isspace() and current_key is not None:
            fields[current_key] = (fields[current_key] + " " + raw_line.strip()).strip()
            continue
        if ":" not in raw_line:
            continue
        key, _, val = raw_line.partition(":")
        key = key.strip()
        val = val.strip().strip('"').strip("'")
        if val in ("|", ">", "|-", ">-"):
            val = ""
        fields[key] = val
        current_key = key
    return fields, None


def run_preflight(root_dir: str | Path) -> VerificationReport:
    """Validate Bohrium Skill submission package constraints (ARMI:2611.000028v7)."""
    root = Path(root_dir)
    report = VerificationReport(ok=True)
    if not root.is_dir():
        report.add_error("PREFLIGHT_MISSING_DIR", str(root), f"Target directory does not exist: {root}")
        return report

    for req_file in ("SKILL.md", "SUBMISSION.md", "GITHUB_URL.txt"):
        if not (root / req_file).is_file():
            report.add_error("PREFLIGHT_MISSING_ROOT_FILE", req_file, f"Required root file '{req_file}' is missing.")

    schema_file = root / "references" / "paper_knowledge.schema.json"
    if not schema_file.is_file():
        report.add_error(
            "PREFLIGHT_MISSING_SCHEMA",
            "references/paper_knowledge.schema.json",
            "Canonical schema references/paper_knowledge.schema.json is missing.",
        )

    skill_path = root / "SKILL.md"
    if skill_path.is_file():
        try:
            fm, err = _parse_yaml_frontmatter(skill_path.read_text(encoding="utf-8"))
            if err:
                report.add_error("PREFLIGHT_INVALID_FRONTMATTER", "SKILL.md", err)
            else:
                if not fm.get("name"):
                    report.add_error("PREFLIGHT_MISSING_FRONTMATTER_KEY", "SKILL.md", "Frontmatter requires non-empty 'name'.")
                if not fm.get("description"):
                    report.add_error("PREFLIGHT_MISSING_FRONTMATTER_KEY", "SKILL.md", "Frontmatter requires non-empty 'description'.")
        except UnicodeDecodeError as exc:
            report.add_error("PREFLIGHT_NON_UTF8", "SKILL.md", f"SKILL.md is not valid UTF-8: {exc}")

    url_path = root / "GITHUB_URL.txt"
    if url_path.is_file():
        try:
            if not url_path.read_text(encoding="utf-8").strip().startswith("https://github.com/"):
                report.add_error("PREFLIGHT_INVALID_GITHUB_URL", "GITHUB_URL.txt", "GITHUB_URL.txt must contain an https://github.com/... URL.")
        except UnicodeDecodeError as exc:
            report.add_error("PREFLIGHT_NON_UTF8", "GITHUB_URL.txt", f"GITHUB_URL.txt is not valid UTF-8: {exc}")

    sub_path = root / "SUBMISSION.md"
    if sub_path.is_file():
        try:
            sub_text = sub_path.read_text(encoding="utf-8")
            for heading in ("好任务", "好作品", "好效果"):
                if heading not in sub_text:
                    report.add_error("PREFLIGHT_INCOMPLETE_SUBMISSION", "SUBMISSION.md", f"SUBMISSION.md missing section '{heading}'.")
        except UnicodeDecodeError as exc:
            report.add_error("PREFLIGHT_NON_UTF8", "SUBMISSION.md", f"SUBMISSION.md is not valid UTF-8: {exc}")

    file_count = 0
    total_bytes = 0
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        cur_dir = Path(dirpath)
        kept_dirs: list[str] = []
        for dname in dirnames:
            dpath = cur_dir / dname
            if dpath.is_symlink():
                report.add_error("PREFLIGHT_SYMLINK", str(dpath.relative_to(root)), "Symlinks are forbidden.")
                continue
            if dname not in IGNORED_WALK_DIRS:
                kept_dirs.append(dname)
        dirnames[:] = kept_dirs

        for fname in filenames:
            fpath = cur_dir / fname
            rel = str(fpath.relative_to(root)).replace("\\", "/")
            if fpath.is_symlink():
                report.add_error("PREFLIGHT_SYMLINK", rel, "Symlinks are forbidden.")
                continue
            file_count += 1
            size = fpath.stat().st_size
            total_bytes += size
            if size > MAX_SINGLE_FILE_BYTES:
                report.add_error("PREFLIGHT_FILE_TOO_LARGE", rel, f"File size {size} exceeds {MAX_SINGLE_FILE_BYTES} bytes.")
            if fpath.suffix.casefold() in FORBIDDEN_BINARY_EXTENSIONS:
                report.add_error("PREFLIGHT_FORBIDDEN_BINARY", rel, f"Forbidden binary extension '{fpath.suffix}'.")
                continue
            try:
                raw_bytes = fpath.read_bytes()
                if b"\x00" in raw_bytes:
                    report.add_error("PREFLIGHT_BINARY_CONTENT", rel, "File contains NUL byte.")
                    continue
                text_content = raw_bytes.decode("utf-8")
            except UnicodeDecodeError as exc:
                report.add_error("PREFLIGHT_NON_UTF8", rel, f"File is not valid UTF-8: {exc}")
                continue
            for pat_name, pat in _CREDENTIAL_PATTERNS:
                if pat.search(text_content):
                    report.add_error("PREFLIGHT_CREDENTIAL_LEAK", rel, f"Potential credential detected ({pat_name}).")

    if file_count > MAX_PACKAGE_FILES:
        report.add_error("PREFLIGHT_TOO_MANY_FILES", ".", f"Package has {file_count} files > limit {MAX_PACKAGE_FILES}.")
    if total_bytes > MAX_TOTAL_PACKAGE_BYTES:
        report.add_error("PREFLIGHT_PACKAGE_TOO_LARGE", ".", f"Total size {total_bytes} > limit {MAX_TOTAL_PACKAGE_BYTES}.")

    report.metrics["file_count"] = file_count
    report.metrics["total_bytes"] = total_bytes
    return report


def _main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Track 3 Literature Notes v2 deterministic verifier & preflight checker.")
    parser.add_argument("--preflight", metavar="DIR", help="Run submission package preflight checks on DIR.")
    parser.add_argument("--result", metavar="FILE", help="Path to candidate result JSON (Schema 1.0.0).")
    parser.add_argument("--case", metavar="FILE", help="Optional path to /input/case.json for dynamic contract checks.")
    parser.add_argument("--source", action="append", metavar="FILE", help="Optional path to extracted source text or source_parser JSON (repeatable).")
    parser.add_argument("--whitelists", metavar="FILE", help="Optional path to claims_audit JSON list for isolated whitelist check.")
    parser.add_argument("--project", metavar="OUT_FILE", help="Project verified result to case.json output_contract and write atomically.")
    parser.add_argument("--allow-partial", action="store_true", help="Compatibility flag. Blocking errors always prevent export.")
    parser.add_argument("--projected", action="store_true", help="Check an already projected result against --case only.")
    parser.add_argument("--json", action="store_true", help="Print machine-readable JSON verification report.")

    args = parser.parse_args(argv)

    if args.preflight:
        report = run_preflight(args.preflight)
    elif args.result:
        if args.projected and (args.project or not args.case):
            parser.error("--projected needs --case and cannot be used with --project")
        if args.project and not args.case:
            print(json.dumps({"ok": False, "error": "--project requires --case FILE."}), file=sys.stderr)
            return 2
        try:
            result_data = read_json_strict(args.result)
        except (ValueError, OSError) as exc:
            print(json.dumps({"ok": False, "error": f"Strict JSON load failed: {exc}"}), file=sys.stderr)
            return 1
        if not isinstance(result_data, Mapping):
            print(json.dumps({"ok": False, "error": "Result JSON root must be an object."}), file=sys.stderr)
            return 1
        case_data = read_json_strict(args.case) if args.case else None
        if args.case and not isinstance(case_data, Mapping):
            raise ValueError("Case must be an object")
        source_corpus = None
        if args.source:
            loaded_sources = []
            for s_item in args.source:
                src_path = Path(s_item)
                raw_src = src_path.read_text(encoding="utf-8")
                loaded_sources.append(loads_json_strict(raw_src) if src_path.suffix.casefold() == ".json" else raw_src)
            source_corpus = loaded_sources[0] if len(loaded_sources) == 1 else loaded_sources
        claims_audit = read_json_strict(args.whitelists) if args.whitelists else None
        report = verify_notes_bundle(
            result_data,
            case_data=case_data,
            source_corpus=source_corpus,
            claims_audit=claims_audit,
            projected=False if args.project or args.source else (True if args.projected else None),
        )
        if args.project and case_data is not None:
            if report.ok:
                projected = project_to_contract(result_data, case_data)
                proj_report = VerificationReport(ok=True)
                verify_output_contract(projected, case_data, proj_report, projected=True)
                if proj_report.ok:
                    atomic_write_json(args.project, projected)
                    report.metrics["projected_to"] = str(args.project)
                    report.metrics["projected_ok"] = proj_report.ok
                else:
                    for err in proj_report.blocking_errors:
                        report.add_error(err.code, err.location, err.message, err.suggested_action)
    else:
        parser.print_help()
        return 2

    payload = report.to_dict()
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        state_str = "PASS" if report.ok else "FAIL"
        print(
            f"[{state_str}] blocking={len(report.blocking_errors)} "
            f"risks={len(report.risks)} warnings={len(report.warnings)} metrics={report.metrics}"
        )
        for err in report.blocking_errors:
            print(f"  ERROR [{err.code}] {err.location}: {err.message}")
        for risk in report.risks:
            print(f"  RISK  [{risk.code}] {risk.location}: {risk.message}")
        for warn in report.warnings:
            print(f"  WARN  [{warn.code}] {warn.location}: {warn.message}")

    return 0 if report.ok else 1


def main(argv: Sequence[str] | None = None) -> int:
    try:
        return _main(argv)
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
        report = VerificationReport()
        report.add_error("INVALID_INPUT", "cli", str(exc))
        print(json.dumps(report.to_dict(), ensure_ascii=False))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
