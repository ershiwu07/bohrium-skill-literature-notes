#!/usr/bin/env python3
"""Deterministic verification and package preflight checker for Track 3 Literature Notes Skill.

Pure Python 3.12 standard library only. Separates deterministic machine-verifiable
invariants (contract preservation, section ordering, multi-granularity anchor matching,
Decimal interval precision, qualifier/limitation preservation, alias/conflict hygiene,
four-state evidence grading, and submission preflight) from human-review checklists.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

# ---------------------------------------------------------------------------
# Controlled Vocabularies & Thresholds
# ---------------------------------------------------------------------------

ALLOWED_GENRES: frozenset[str] = frozenset({
    "imrad_experimental",
    "cs_ml_ablation",
    "theoretical_derivation",
    "systematic_review",
    "hybrid_or_unknown",
})

ALLOWED_ARGUMENT_ROLES: frozenset[str] = frozenset({
    "problem_motivation",
    "background_related",
    "hypothesis_assumptions",
    "definitions_notation",
    "data_materials",
    "method_design",
    "formal_derivation",
    "experimental_setup",
    "main_findings",
    "ablation_sensitivity",
    "negative_null_results",
    "error_failure_analysis",
    "comparison_synthesis",
    "limitations_threats",
    "conclusions_implications",
    "reproducibility_artifacts",
    "other",
})

ALLOWED_EVIDENCE_STATES: frozenset[str] = frozenset({
    "SUPPORTED",
    "CONTRADICTED",
    "PLAUSIBLE_UNSTATED",
    "INSUFFICIENT_EVIDENCE",
})

ALLOWED_EVIDENCE_TYPES: frozenset[str] = frozenset({
    "direct_experiment",
    "formal_derivation",
    "systematic_synthesis",
    "indirect_citation",
    "author_speculation",
})

ALLOWED_ANCHOR_MATCH_STATUSES: frozenset[str] = frozenset({
    "unique",
    "ambiguous",
    "unbound",
    "degraded_ocr",
})

ALLOWED_ENVELOPE_STATUSES: frozenset[str] = frozenset({
    "ok",
    "completed",
    "partial",
    "degraded",
    "failed",
    "needs_review",
})

DEGRADED_ENVELOPE_STATUSES: frozenset[str] = frozenset({"partial", "degraded", "failed", "needs_review"})

# Submission preflight limits (ARMI:2611.000028v7)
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

# Linguistic hints used ONLY alongside structural condition-preservation checks (never straight-blocks).
_CONDITIONAL_MARKER_RE = re.compile(
    r"(?:\bonly\s+(?:when|if|under|for|in)\b|\bunless\b|\bexcept\b|\bunder\s+the\s+assumption\b|"
    r"\bassuming\b|\bconditional\s+on\b|\blimited\s+to\b|\bprovided\s+that\b|"
    r"\bfails?\s+(?:when|if|to)\b|\bno\s+significant\b|\bnot\s+statistically\s+significant\b|"
    r"\bp\s*[>=]\s*0\.[0-9]+|\bmay\s+not\b|\btrade-?off\b|\bsubject\s+to\b|"
    r"仅当|仅在|只有在|前提是|假设|限定于|受限于|除非|除了|在[^。；]{1,24}条件下|"
    r"无显著差异|未见显著|不适用于|失效|代价是|权衡)",
    re.IGNORECASE,
)

_UNIVERSAL_OVERGEN_RE = re.compile(
    r"(?:\balways\b|\bin\s+all\s+cases\b|\buniversally\b|\bunconditionally\b|"
    r"\bproves\s+that\b|\bcompletely\s+eliminates\b|\bguarantees\b|"
    r"始终|在所有情况下|普遍成立|无条件|彻底解决|完全有效|绝对证明)",
    re.IGNORECASE,
)

_HYPHEN_BREAK_RE = re.compile(r"(?<=[A-Za-z])-\s*\n\s*(?=[A-Za-z])")
_NUMBER_CLEAN_RE = re.compile(r"^[+\-]?(?:\d+(?:\.\d+)?|\.\d+)$")


# ---------------------------------------------------------------------------
# Normalization, Deterministic IDs & Decimal Precision
# ---------------------------------------------------------------------------


def normalize_text(text: str) -> str:
    """Apply NFKC normalization, dash/hyphen unification, whitespace collapse, and casefolding."""
    cleaned = unicodedata.normalize("NFKC", text)
    cleaned = cleaned.replace("\u00ad", "")
    cleaned = _HYPHEN_BREAK_RE.sub("", cleaned)
    cleaned = cleaned.replace("\u2212", "-").replace("\u2013", "-").replace("\u2014", "-").replace("\u2010", "-")
    return re.sub(r"\s+", " ", cleaned).strip().casefold()


def compact_match_text(text: str) -> str:
    """Collapse all whitespace after NFKC normalization for PDF/CJK column-spacing resilience."""
    return re.sub(r"\s+", "", normalize_text(text))


def make_fact_id(*parts: object) -> str:
    """Build a deterministic SHA-256 fact identifier shared across Track 3 & Track 4."""
    payload = "|".join("" if part is None else normalize_text(str(part)) for part in parts)
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]
    return f"fact_{digest}"


def make_anchor_id(*parts: object) -> str:
    """Build a deterministic SHA-256 anchor identifier from canonical provenance coordinates."""
    payload = "|".join("" if part is None else normalize_text(str(part)) for part in parts)
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]
    return f"anc_{digest}"


def parse_decimal(raw: object) -> Decimal | None:
    """Parse a numeric representation strictly into Decimal, preserving trailing decimal precision."""
    if isinstance(raw, Decimal):
        return raw if raw.is_finite() else None
    if isinstance(raw, bool) or raw is None:
        return None
    text = unicodedata.normalize("NFKC", str(raw)).strip().replace("\u2212", "-")
    text = text.replace(",", "").rstrip("%％").strip()
    if text.startswith("(") and text.endswith(")") and text[1:-1].strip()[:1].isdigit():
        text = "-" + text[1:-1].strip()
    if not _NUMBER_CLEAN_RE.fullmatch(text):
        return None
    try:
        val = Decimal(text)
    except InvalidOperation:
        return None
    return val if val.is_finite() else None


def _ulp_interval(value: Decimal) -> tuple[Decimal, Decimal]:
    exponent = value.as_tuple().exponent
    if not isinstance(exponent, int):
        return value, value
    radius = Decimal(1).scaleb(exponent) / Decimal(2)
    return value - radius, value + radius


def decimal_interval_compatible(claimed_raw: object, source_raw: object) -> tuple[bool, str]:
    """Compare two numeric values using +/-0.5 ULP interval overlap (prevents rounding false positives)."""
    claimed = parse_decimal(claimed_raw)
    source = parse_decimal(source_raw)
    if claimed is None or source is None:
        return False, "non_numeric"
    if claimed == source:
        return True, "exact"
    c_low, c_high = _ulp_interval(claimed)
    s_low, s_high = _ulp_interval(source)
    if c_high < s_low or s_high < c_low:
        return False, f"numeric_mismatch:{claimed}!={source}"
    return True, "rounding_compatible"


def excerpt_matches_text(excerpt: str, target_text: str) -> bool:
    """Match a verbatim excerpt against source text robustly across PDF line wraps and CJK spacing."""
    norm_excerpt = normalize_text(excerpt)
    norm_target = normalize_text(target_text)
    if not norm_excerpt or not norm_target:
        return False
    if norm_excerpt.isascii() and len(norm_excerpt) < 12:
        pattern = r"(?<![a-z0-9])" + re.escape(norm_excerpt) + r"(?![a-z0-9])"
        if re.search(pattern, norm_target):
            return True
    elif norm_excerpt in norm_target:
        return True
    comp_excerpt = compact_match_text(excerpt)
    comp_target = compact_match_text(target_text)
    if len(comp_excerpt) < 6:
        return False
    # For purely short ASCII alphanumeric tokens, avoid spurious substring hits across words.
    if comp_excerpt.isascii() and len(comp_excerpt) < 12:
        return False
    return comp_excerpt in comp_target


# ---------------------------------------------------------------------------
# Report Data Structures
# ---------------------------------------------------------------------------


@dataclass
class VerificationIssue:
    code: str
    severity: str  # "blocking" | "warning"
    location: str
    message: str
    suggested_action: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "severity": self.severity,
            "location": self.location,
            "message": self.message,
            "suggested_action": self.suggested_action,
        }


@dataclass
class VerificationReport:
    ok: bool
    blocking_errors: list[VerificationIssue] = field(default_factory=list)
    warnings: list[VerificationIssue] = field(default_factory=list)
    metrics: dict[str, Any] = field(default_factory=dict)
    human_review_required: list[dict[str, str]] = field(default_factory=list)

    def add_error(self, code: str, location: str, message: str, suggested_action: str | None = None) -> None:
        self.blocking_errors.append(VerificationIssue(code, "blocking", location, message, suggested_action))
        self.ok = False

    def add_warning(self, code: str, location: str, message: str, suggested_action: str | None = None) -> None:
        self.warnings.append(VerificationIssue(code, "warning", location, message, suggested_action))

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "blocking_count": len(self.blocking_errors),
            "warning_count": len(self.warnings),
            "blocking_errors": [e.to_dict() for e in self.blocking_errors],
            "warnings": [w.to_dict() for w in self.warnings],
            "metrics": self.metrics,
            "human_review_required": self.human_review_required,
        }


# ---------------------------------------------------------------------------
# Bundle Extraction & Dynamic Contract Checking
# ---------------------------------------------------------------------------


_BUNDLE_WRAPPER_KEYS: tuple[str, ...] = (
    "structured_notes",
    "literature_notes",
    "notes_bundle",
    "notes",
)


def extract_bundle(data: Mapping[str, Any]) -> Mapping[str, Any]:
    """Locate the structured literature notes payload whether top-level or nested under an output wrapper."""
    for key in ("native_outline", "section_notes", "paper_cards", "knowledge_items", "fact_ledger"):
        if key in data:
            return data
    for wrapper in _BUNDLE_WRAPPER_KEYS:
        inner = data.get(wrapper)
        if isinstance(inner, Mapping):
            return inner
    return data


def _json_type_matches(value: Any, expected_type: str) -> bool:
    expected = expected_type.casefold()
    if expected in ("str", "string"):
        return isinstance(value, str)
    if expected in ("int", "integer"):
        return isinstance(value, int) and not isinstance(value, bool)
    if expected in ("float", "number"):
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected in ("bool", "boolean"):
        return isinstance(value, bool)
    if expected in ("list", "array"):
        return isinstance(value, list)
    if expected in ("dict", "object"):
        return isinstance(value, Mapping)
    if expected == "null":
        return value is None
    return True


def _validate_field_spec(
    spec: Any,
    value: Any,
    path: str,
    report: VerificationReport,
) -> None:
    """Validate one field value against a string type name or JSON-Schema-like dict."""
    if isinstance(spec, str):
        if spec.casefold() in {
            "str", "string", "int", "integer", "float", "number",
            "bool", "boolean", "list", "array", "dict", "object", "null",
        }:
            if not _json_type_matches(value, spec):
                report.add_error(
                    "CONTRACT_TYPE_MISMATCH",
                    path,
                    f"Field '{path}' expected type '{spec}', got {type(value).__name__}.",
                )
        return
    if not isinstance(spec, Mapping) or not spec:
        return
    expected_t = spec.get("type")
    if isinstance(expected_t, str):
        if not _json_type_matches(value, expected_t):
            report.add_error(
                "CONTRACT_TYPE_MISMATCH",
                path,
                f"Field '{path}' expected type '{expected_t}', got {type(value).__name__}.",
            )
            return
        if expected_t.casefold() == "object" or any(
            k in spec for k in ("properties", "required", "required_fields", "fields")
        ):
            _validate_contract_node(spec, value, path, report)
        return
    _validate_contract_node(spec, value, path, report)


def _validate_contract_node(
    contract: Any,
    result_node: Any,
    path: str,
    report: VerificationReport,
) -> None:
    """Validate dynamic output_contract requirements across JSON Schema, field lists, or template dicts."""
    if isinstance(contract, list):
        if not isinstance(result_node, Mapping):
            report.add_error("CONTRACT_TYPE_MISMATCH", path, f"Expected object at '{path}', got {type(result_node).__name__}")
            return
        for field_name in contract:
            if isinstance(field_name, str) and field_name not in result_node:
                report.add_error("CONTRACT_MISSING_FIELD", f"{path}.{field_name}", f"Missing required contract field '{field_name}'.")
        return

    if not isinstance(contract, Mapping):
        return

    if not isinstance(result_node, Mapping):
        report.add_error("CONTRACT_TYPE_MISMATCH", path, f"Expected object at '{path}', got {type(result_node).__name__}")
        return

    # Pattern 1: JSON-Schema-like object {"type": "object", "required": [...], "properties": {...}}
    if "properties" in contract or "required" in contract or "required_fields" in contract:
        req_list = contract.get("required") or contract.get("required_fields") or []
        if isinstance(req_list, list):
            for key in req_list:
                if isinstance(key, str) and key not in result_node:
                    report.add_error("CONTRACT_MISSING_FIELD", f"{path}.{key}", f"Missing required contract field '{key}'.")
        props = contract.get("properties")
        if not isinstance(props, Mapping):
            props = contract.get("fields") if isinstance(contract.get("fields"), Mapping) else None
        if isinstance(props, Mapping):
            for key, sub_spec in props.items():
                if key in result_node:
                    _validate_field_spec(sub_spec, result_node[key], f"{path}.{key}", report)
        return

    # Pattern 2: {"fields": [...]} or {"fields": {"k": "type"}}
    if "fields" in contract and len(contract) <= 3:
        _validate_contract_node(contract["fields"], result_node, path, report)
        return

    # Pattern 3: Example / template dictionary mapping field names -> type names or sub-dicts
    for key, spec in contract.items():
        if key not in result_node:
            report.add_error("CONTRACT_MISSING_FIELD", f"{path}.{key}", f"Missing contract field '{key}'.")
            continue
        _validate_field_spec(spec, result_node[key], f"{path}.{key}", report)


def verify_output_contract(
    result_data: Mapping[str, Any],
    case_data: Mapping[str, Any] | None,
    report: VerificationReport,
    *,
    require_envelope: bool = False,
) -> str:
    """Validate dynamic output_contract, case_id preservation, and Harbor envelope honesty."""
    status_val = str(result_data.get("status", "ok")).strip().casefold()
    if require_envelope or "status" in result_data or case_data is not None:
        if "status" not in result_data or status_val not in ALLOWED_ENVELOPE_STATUSES:
            report.add_error(
                "INVALID_ENVELOPE_STATUS",
                "result.status",
                f"Envelope 'status' must be one of {sorted(ALLOWED_ENVELOPE_STATUSES)}, got {result_data.get('status')!r}.",
            )
        for req_list_key in ("sources", "change_log"):
            if req_list_key not in result_data or not isinstance(result_data[req_list_key], list):
                report.add_error(
                    "MISSING_ENVELOPE_METADATA",
                    f"result.{req_list_key}",
                    f"Envelope field '{req_list_key}' must be present as a list.",
                )
        if "uncertainty" not in result_data or not isinstance(result_data["uncertainty"], (list, Mapping)):
            report.add_error(
                "MISSING_ENVELOPE_METADATA",
                "result.uncertainty",
                "Envelope field 'uncertainty' must be present as a list or object.",
            )
        elif status_val in DEGRADED_ENVELOPE_STATUSES and not result_data["uncertainty"]:
            report.add_error(
                "DEGRADED_WITHOUT_UNCERTAINTY",
                "result.uncertainty",
                f"Status '{status_val}' requires non-empty 'uncertainty' disclosure.",
            )

    if case_data is None:
        return status_val

    if "case_id" in case_data:
        expected_id = case_data["case_id"]
        if result_data.get("case_id") != expected_id:
            report.add_error(
                "CASE_ID_MISMATCH",
                "result.case_id",
                f"Expected case_id={expected_id!r}, got {result_data.get('case_id')!r}.",
            )

    if "output_contract" in case_data and case_data["output_contract"] is not None:
        _validate_contract_node(case_data["output_contract"], result_data, "result", report)

    return status_val


# ---------------------------------------------------------------------------
# Section Alignment, Anchors, Qualifiers, Terms & Conflicts, Evidence States
# ---------------------------------------------------------------------------


def _build_source_index(source_corpus: Any) -> tuple[dict[str, str], str]:
    """Build normalized page-level and full-text indices from str, list[str], or dict[page, str]."""
    if source_corpus is None:
        return {}, ""
    if isinstance(source_corpus, str):
        return {}, source_corpus
    if isinstance(source_corpus, Sequence):
        pages = {str(idx): str(text) for idx, text in enumerate(source_corpus, start=1)}
        return pages, "\n".join(pages.values())
    if isinstance(source_corpus, Mapping):
        # Accept {"pages": [...]} or {"1": "...", "2": "..."}
        if "pages" in source_corpus and len(source_corpus) <= 3:
            return _build_source_index(source_corpus["pages"])
        pages = {str(k): str(v) for k, v in source_corpus.items()}
        return pages, "\n".join(pages.values())
    return {}, ""


def _anchor_has_coordinate(anchor: Mapping[str, Any]) -> bool:
    for key in ("section_path", "page", "printed_page", "figure_id", "table_id", "equation_id"):
        val = anchor.get(key)
        if val is not None and str(val).strip() != "":
            return True
    return anchor.get("paragraph_index") is not None


def _is_degraded_status(envelope_status: str) -> bool:
    return envelope_status in DEGRADED_ENVELOPE_STATUSES


def verify_section_alignment(
    bundle: Mapping[str, Any],
    envelope_status: str,
    report: VerificationReport,
) -> None:
    """Verify native section skeleton preservation, monotonic reading order, coverage, and non-coercive slots."""
    outline = bundle.get("native_outline")
    section_notes = bundle.get("section_notes")
    skipped = bundle.get("skipped_sections") or []

    if not isinstance(outline, list) or not outline:
        if _is_degraded_status(envelope_status):
            report.metrics["section_coverage_ratio"] = 0.0
            return
        report.add_error("MISSING_NATIVE_OUTLINE", "native_outline", "Non-empty 'native_outline' is required.")
        report.metrics["section_coverage_ratio"] = 0.0
        return

    outline_pos: dict[str, int] = {}
    outline_path_pos: dict[str, int] = {}
    prev_order = -1
    for idx, sec in enumerate(outline):
        if not isinstance(sec, Mapping):
            report.add_error("INVALID_OUTLINE_ENTRY", f"native_outline[{idx}]", "Outline entry must be an object.")
            continue
        sec_id = str(sec.get("section_id") or "")
        sec_path = normalize_text(str(sec.get("section_path") or sec.get("title") or ""))
        order_idx = sec.get("order_index", idx)
        if not isinstance(order_idx, int) or order_idx < prev_order:
            report.add_error(
                "OUTLINE_ORDER_INVALID",
                f"native_outline[{idx}]",
                f"Outline order_index must be monotonically non-decreasing (got {order_idx} after {prev_order}).",
            )
        else:
            prev_order = order_idx
        role = sec.get("argument_role")
        if role not in ALLOWED_ARGUMENT_ROLES:
            report.add_error(
                "INVALID_ARGUMENT_ROLE",
                f"native_outline[{idx}].argument_role",
                f"Unknown argument_role {role!r}.",
            )
        if sec_id:
            outline_pos[sec_id] = idx
        if sec_path:
            outline_path_pos[sec_path] = idx

    if not isinstance(section_notes, list):
        if not _is_degraded_status(envelope_status):
            report.add_error("MISSING_SECTION_NOTES", "section_notes", "'section_notes' must be a list.")
        report.metrics["section_coverage_ratio"] = 0.0
        return

    covered_indices: set[int] = set()
    last_matched_pos = -1
    for idx, note in enumerate(section_notes):
        if not isinstance(note, Mapping):
            report.add_error("INVALID_SECTION_NOTE", f"section_notes[{idx}]", "Section note must be an object.")
            continue
        role = note.get("argument_role")
        if role not in ALLOWED_ARGUMENT_ROLES:
            report.add_error(
                "INVALID_ARGUMENT_ROLE",
                f"section_notes[{idx}].argument_role",
                f"Unknown argument_role {role!r}.",
            )
        sec_id = str(note.get("section_id") or "")
        sec_path = normalize_text(str(note.get("section_path") or ""))
        pos = outline_pos.get(sec_id) if sec_id in outline_pos else outline_path_pos.get(sec_path)
        if pos is None:
            report.add_error(
                "UNMAPPED_SECTION_NOTE",
                f"section_notes[{idx}]",
                f"Section note '{sec_id or sec_path}' does not map to any entry in native_outline.",
                suggested_action="REPLACE_SPAN",
            )
            continue
        if pos < last_matched_pos:
            report.add_error(
                "SECTION_ORDER_DRIFT",
                f"section_notes[{idx}]",
                f"Section note '{sec_id or sec_path}' (outline pos {pos}) appears out of native paper order (after {last_matched_pos}).",
                suggested_action="REPLACE_SPAN",
            )
        last_matched_pos = max(last_matched_pos, pos)
        covered_indices.add(pos)

    skipped_ids: set[str] = set()
    if isinstance(skipped, list):
        for s in skipped:
            if isinstance(s, Mapping) and s.get("section_id") and s.get("reason"):
                skipped_ids.add(str(s["section_id"]))
            elif isinstance(s, str):
                skipped_ids.add(s)

    uncovered: list[str] = []
    for idx, sec in enumerate(outline):
        if idx not in covered_indices and isinstance(sec, Mapping):
            sid = str(sec.get("section_id") or f"idx_{idx}")
            if sid not in skipped_ids:
                uncovered.append(sid)

    coverage_ratio = len(covered_indices) / len(outline)
    report.metrics["section_coverage_ratio"] = round(coverage_ratio, 4)
    if uncovered and not _is_degraded_status(envelope_status):
        report.add_error(
            "MISSING_SECTION_COVERAGE",
            "section_notes",
            f"Outline sections omitted without skipped_sections justification: {uncovered}.",
            suggested_action="DISCLOSE_UNCERTAINTY",
        )


def verify_anchors_and_ledger(
    bundle: Mapping[str, Any],
    source_corpus: Any,
    envelope_status: str,
    report: VerificationReport,
) -> tuple[dict[str, Mapping[str, Any]], dict[str, Mapping[str, Any]]]:
    """Validate SourceAnchor coordinates, verbatim source hits, Decimal precision, and ledger references."""
    ledger = bundle.get("fact_ledger") if isinstance(bundle.get("fact_ledger"), Mapping) else bundle
    raw_anchors = ledger.get("anchors") or bundle.get("anchors") or []
    raw_facts = ledger.get("facts") or bundle.get("facts") or []

    anchor_map: dict[str, Mapping[str, Any]] = {}
    fact_map: dict[str, Mapping[str, Any]] = {}

    pages_idx, full_text = _build_source_index(source_corpus)
    has_corpus = bool(pages_idx or full_text)
    hit_count = 0
    checked_count = 0

    if isinstance(raw_anchors, list):
        for idx, anc in enumerate(raw_anchors):
            if not isinstance(anc, Mapping):
                report.add_error("INVALID_ANCHOR", f"anchors[{idx}]", "Anchor entry must be an object.")
                continue
            aid = str(anc.get("anchor_id") or "").strip()
            if not aid:
                report.add_error("MISSING_ANCHOR_ID", f"anchors[{idx}]", "Anchor must have non-empty 'anchor_id'.")
                continue
            if aid in anchor_map:
                report.add_error("DUPLICATE_ANCHOR_ID", f"anchors[{idx}]", f"Duplicate anchor_id '{aid}'.")
                continue
            anchor_map[aid] = anc

            match_status = anc.get("match_status", "unique")
            if match_status not in ALLOWED_ANCHOR_MATCH_STATUSES:
                report.add_error(
                    "INVALID_ANCHOR_STATUS",
                    f"anchor:{aid}",
                    f"Invalid anchor match_status {match_status!r}.",
                )
            if not _anchor_has_coordinate(anc):
                report.add_error(
                    "ANCHOR_MISSING_COORDINATE",
                    f"anchor:{aid}",
                    "Anchor must bind at least one coordinate (section_path, page, figure_id, table_id, equation_id, or paragraph_index).",
                    suggested_action="REPLACE_SPAN",
                )
            quote = str(anc.get("original_quote") or anc.get("excerpt") or "").strip()
            if not quote and match_status != "degraded_ocr":
                report.add_error(
                    "ANCHOR_MISSING_EXCERPT",
                    f"anchor:{aid}",
                    "Anchor must include a non-empty verbatim 'excerpt' (or 'original_quote').",
                    suggested_action="REPLACE_SPAN",
                )
                continue

            if has_corpus and quote and match_status != "degraded_ocr":
                checked_count += 1
                page_val = anc.get("page")
                page_key = str(page_val) if page_val is not None else None
                if page_key is not None and pages_idx:
                    if page_key in pages_idx and excerpt_matches_text(quote, pages_idx[page_key]):
                        hit_count += 1
                    else:
                        other_pages = [p for p, ptext in pages_idx.items() if p != page_key and excerpt_matches_text(quote, ptext)]
                        if other_pages:
                            report.add_error(
                                "ANCHOR_PAGE_MISMATCH",
                                f"anchor:{aid}",
                                f"Excerpt not found on page {page_key}; matched on page(s) {other_pages}.",
                                suggested_action="REPLACE_SPAN",
                            )
                        else:
                            report.add_error(
                                "ANCHOR_EXCERPT_NOT_FOUND",
                                f"anchor:{aid}",
                                f"Excerpt not found on page {page_key} or anywhere in source corpus.",
                                suggested_action="DISCLOSE_UNCERTAINTY",
                            )
                else:
                    if excerpt_matches_text(quote, full_text):
                        hit_count += 1
                    else:
                        report.add_error(
                            "ANCHOR_EXCERPT_NOT_FOUND",
                            f"anchor:{aid}",
                            "Excerpt not found in source corpus.",
                            suggested_action="DISCLOSE_UNCERTAINTY",
                        )

    if isinstance(raw_facts, list):
        for idx, fact in enumerate(raw_facts):
            if not isinstance(fact, Mapping):
                report.add_error("INVALID_FACT", f"facts[{idx}]", "Fact entry must be an object.")
                continue
            fid = str(fact.get("fact_id") or "").strip()
            if not fid:
                report.add_error("MISSING_FACT_ID", f"facts[{idx}]", "Fact must have non-empty 'fact_id'.")
                continue
            if fid in fact_map:
                report.add_error("DUPLICATE_FACT_ID", f"facts[{idx}]", f"Duplicate fact_id '{fid}'.")
                continue
            fact_map[fid] = fact

            for ref_aid in fact.get("anchor_ids") or []:
                if ref_aid not in anchor_map:
                    report.add_error("DANGLING_REFERENCE", f"fact:{fid}", f"Fact references unknown anchor_id '{ref_aid}'.")

            # Verify Decimal precision when both object_or_value and raw_value are parseable numbers.
            claimed_val = fact.get("object_or_value")
            raw_val = fact.get("raw_value")
            if claimed_val is not None and raw_val is not None:
                c_dec = parse_decimal(claimed_val)
                r_dec = parse_decimal(raw_val)
                if c_dec is not None and r_dec is not None:
                    compat, reason = decimal_interval_compatible(c_dec, r_dec)
                    if not compat:
                        report.add_error(
                            "NUMERIC_VALUE_MISMATCH",
                            f"fact:{fid}",
                            f"Fact value '{claimed_val}' incompatible with raw_value '{raw_val}' ({reason}).",
                            suggested_action="REPLACE_SPAN",
                        )

    if not anchor_map and not _is_degraded_status(envelope_status):
        report.add_error("EMPTY_ANCHOR_LEDGER", "fact_ledger.anchors", "At least one SourceAnchor is required.")

    report.metrics["anchor_count"] = len(anchor_map)
    report.metrics["fact_count"] = len(fact_map)
    report.metrics["anchor_corpus_hit_rate"] = round(hit_count / checked_count, 4) if checked_count else None
    return anchor_map, fact_map


def _validate_ref_ids(
    item: Mapping[str, Any],
    location: str,
    anchor_map: Mapping[str, Mapping[str, Any]],
    fact_map: Mapping[str, Mapping[str, Any]],
    report: VerificationReport,
) -> list[str]:
    """Validate anchor_ids and fact_ids references, returning all resolved anchor_ids."""
    resolved_anchors: list[str] = []
    for aid in item.get("anchor_ids") or []:
        if aid not in anchor_map:
            report.add_error("DANGLING_REFERENCE", location, f"References unknown anchor_id '{aid}'.")
        else:
            resolved_anchors.append(aid)
    for fid in item.get("fact_ids") or []:
        if fid not in fact_map:
            report.add_error("DANGLING_REFERENCE", location, f"References unknown fact_id '{fid}'.")
        else:
            for aid in fact_map[fid].get("anchor_ids") or []:
                if aid in anchor_map:
                    resolved_anchors.append(aid)
    return list(dict.fromkeys(resolved_anchors))


# ---------------------------------------------------------------------------
# Precondition, Limitation & Qualifier Preservation
# ---------------------------------------------------------------------------


def _condition_is_preserved(cond_text: str, retained_list: Sequence[str], claim_text: str) -> bool:
    norm_cond = compact_match_text(cond_text)
    if not norm_cond:
        return True
    cond_tokens = set(re.findall(r"[a-z0-9.+-]{2,}|[\u4e00-\u9fff]{2,}", normalize_text(cond_text)))
    joined_retained = " ".join(str(ret) for ret in retained_list)
    norm_joined = compact_match_text(joined_retained)
    if norm_cond in norm_joined:
        return True
    for ret in retained_list:
        norm_ret = compact_match_text(str(ret))
        if norm_ret and (norm_cond in norm_ret or norm_ret in norm_cond):
            return True
    if cond_tokens:
        ret_tokens = set(re.findall(r"[a-z0-9.+-]{2,}|[\u4e00-\u9fff]{2,}", normalize_text(joined_retained)))
        if len(cond_tokens & ret_tokens) / len(cond_tokens) >= 0.5:
            return True
    norm_claim = compact_match_text(claim_text)
    if norm_cond in norm_claim:
        return True
    claim_tokens = set(re.findall(r"[a-z0-9.+-]{2,}|[\u4e00-\u9fff]{2,}", normalize_text(claim_text)))
    return bool(cond_tokens) and (len(cond_tokens & claim_tokens) / len(cond_tokens) >= 0.6)


def verify_qualifiers_and_limitations(
    bundle: Mapping[str, Any],
    anchor_map: Mapping[str, Mapping[str, Any]],
    fact_map: Mapping[str, Mapping[str, Any]],
    envelope_status: str,
    report: VerificationReport,
    *,
    top_summary: object = None,
) -> None:
    """Enforce precondition/boundary/negative-result/limitation retention against summary de-conditionalization."""
    cards = bundle.get("paper_cards") or []
    ki_by_id = {
        str(item["item_id"]): item
        for item in (bundle.get("knowledge_items") or [])
        if isinstance(item, Mapping) and item.get("item_id")
    }
    negative_fact_ids = {
        fid for fid, f in fact_map.items() if f.get("is_negative_result") is True
    }
    has_neg_section = any(
        isinstance(sn, Mapping) and sn.get("argument_role") == "negative_null_results"
        for sn in (bundle.get("section_notes") or [])
    )

    if not isinstance(cards, list) or (not cards and not _is_degraded_status(envelope_status)):
        report.add_error("MISSING_PAPER_CARD", "paper_cards", "At least one PaperCard is required.")
        return

    qualifier_checks = 0
    qualifier_kept = 0
    covered_neg_facts: set[str] = set()

    for c_idx, card in enumerate(cards):
        if not isinstance(card, Mapping):
            report.add_error("INVALID_PAPER_CARD", f"paper_cards[{c_idx}]", "PaperCard must be an object.")
            continue
        loc = f"paper_cards[{c_idx}]"
        genre = card.get("genre")
        if genre not in ALLOWED_GENRES:
            report.add_error("INVALID_GENRE", f"{loc}.genre", f"Unknown genre {genre!r}.")

        # Genre extension sanity check (uniform non-coercive slot check)
        ext = card.get("genre_extensions")
        if isinstance(ext, Mapping):
            for slot_name, slot_val in ext.items():
                if isinstance(slot_val, Mapping):
                    s_status = slot_val.get("status")
                    if s_status == "not_applicable":
                        if not str(slot_val.get("reason") or "").strip():
                            report.add_warning(
                                "MISSING_NA_REASON",
                                f"{loc}.genre_extensions.{slot_name}",
                                "Extension marked 'not_applicable' should state a reason.",
                            )
                    elif s_status == "present":
                        _validate_ref_ids(slot_val, f"{loc}.genre_extensions.{slot_name}", anchor_map, fact_map, report)

        core = card.get("core_dimensions")
        if not isinstance(core, Mapping):
            if not _is_degraded_status(envelope_status):
                report.add_error("MISSING_CORE_DIMENSIONS", f"{loc}.core_dimensions", "PaperCard requires 'core_dimensions'.")
            continue

        # Limitations check (must distinguish author_stated vs reviewer_identified)
        lims = core.get("limitations")
        if not isinstance(lims, Mapping) and not _is_degraded_status(envelope_status):
            report.add_error(
                "MISSING_LIMITATIONS",
                f"{loc}.core_dimensions.limitations",
                "PaperCard limitations must be structured with 'author_stated' and 'reviewer_identified'.",
                suggested_action="REPLACE_SPAN",
            )
        elif isinstance(lims, Mapping):
            author_lims = lims.get("author_stated") or []
            reviewer_lims = lims.get("reviewer_identified") or []
            if not author_lims and not reviewer_lims and not _is_degraded_status(envelope_status):
                report.add_error(
                    "EMPTY_LIMITATIONS",
                    f"{loc}.core_dimensions.limitations",
                    "Limitations cannot be silently omitted; include anchored author_stated limitations or explicit disclosure.",
                    suggested_action="DISCLOSE_UNCERTAINTY",
                )
            for l_idx, lim_item in enumerate(author_lims):
                if isinstance(lim_item, Mapping):
                    resolved = _validate_ref_ids(lim_item, f"{loc}.limitations.author_stated[{l_idx}]", anchor_map, fact_map, report)
                    if lim_item.get("evidence_grade") == "SUPPORTED" and not resolved:
                        report.add_error(
                            "UNANCHORED_SUPPORTED_CLAIM",
                            f"{loc}.limitations.author_stated[{l_idx}]",
                            "Author-stated limitation marked SUPPORTED must bind an anchor.",
                        )
            for l_idx, rev_item in enumerate(reviewer_lims):
                if isinstance(rev_item, Mapping):
                    grade = rev_item.get("evidence_grade", "PLAUSIBLE_UNSTATED")
                    if grade == "PLAUSIBLE_UNSTATED" and not rev_item.get("unstated_disclosed"):
                        report.add_error(
                            "UNSTATED_CLAIM_DISGUISED",
                            f"{loc}.limitations.reviewer_identified[{l_idx}]",
                            "Reviewer-identified gap marked PLAUSIBLE_UNSTATED must set unstated_disclosed=true.",
                        )

        # Negative / null results check
        neg_results = core.get("negative_or_null_results")
        if neg_results is None and not _is_degraded_status(envelope_status):
            report.add_error(
                "MISSING_NEGATIVE_RESULTS_SLOT",
                f"{loc}.core_dimensions.negative_or_null_results",
                "PaperCard must include 'negative_or_null_results' slot.",
            )
        elif isinstance(neg_results, list):
            for n_idx, neg_item in enumerate(neg_results):
                if isinstance(neg_item, Mapping):
                    _validate_ref_ids(neg_item, f"{loc}.negative_or_null_results[{n_idx}]", anchor_map, fact_map, report)
                    for fid in neg_item.get("fact_ids") or []:
                        covered_neg_facts.add(fid)

        # Check key_findings precondition & modality preservation
        findings = core.get("key_findings") or []
        for f_idx, finding in enumerate(findings):
            if not isinstance(finding, Mapping):
                continue
            f_loc = f"{loc}.key_findings[{f_idx}]"
            f_text = str(finding.get("text") or "")
            retained = [str(x) for x in (finding.get("retained_conditions") or [])]
            resolved_aids = _validate_ref_ids(finding, f_loc, anchor_map, fact_map, report)

            required_conds: list[str] = []
            for fid in finding.get("fact_ids") or []:
                if fid in fact_map:
                    required_conds.extend(str(c) for c in (fact_map[fid].get("preconditions") or []))
                    required_conds.extend(str(c) for c in (fact_map[fid].get("boundaries") or []))
                    if fid in negative_fact_ids:
                        covered_neg_facts.add(fid)
            for kid in finding.get("knowledge_item_ids") or []:
                if kid in ki_by_id:
                    required_conds.extend(str(c) for c in (ki_by_id[kid].get("preconditions") or []))
                    required_conds.extend(str(c) for c in (ki_by_id[kid].get("boundaries") or []))

            if required_conds:
                qualifier_checks += 1
                missing_conds = [c for c in required_conds if not _condition_is_preserved(c, retained, f_text)]
                if missing_conds:
                    report.add_error(
                        "SUMMARY_QUALIFIER_DROPPED",
                        f_loc,
                        f"Finding cites conditioned facts/items but drops preconditions/boundaries: {missing_conds}.",
                        suggested_action="REPLACE_SPAN",
                    )
                else:
                    qualifier_kept += 1

            # Cross-layer modality check: conditional/hedged source excerpt flattened into universal claim
            source_is_conditional = any(
                _CONDITIONAL_MARKER_RE.search(str(anchor_map[aid].get("excerpt") or ""))
                for aid in resolved_aids
                if aid in anchor_map
            )
            if source_is_conditional and not retained:
                if _UNIVERSAL_OVERGEN_RE.search(f_text) and not _CONDITIONAL_MARKER_RE.search(f_text):
                    report.add_error(
                        "SUMMARY_QUALIFIER_DROPPED",
                        f_loc,
                        "Source excerpt contains conditional/restriction markers, but finding uses unconditional universal wording with empty 'retained_conditions'.",
                        suggested_action="REPLACE_SPAN",
                    )

    # Check summary_claims (if provided) and plain top-level summary string for de-conditionalization
    for s_idx, sum_claim in enumerate(bundle.get("summary_claims") or []):
        if not isinstance(sum_claim, Mapping):
            continue
        s_loc = f"summary_claims[{s_idx}]"
        s_text = str(sum_claim.get("text") or "")
        retained = [str(x) for x in (sum_claim.get("retained_conditions") or [])]
        resolved_aids = _validate_ref_ids(sum_claim, s_loc, anchor_map, fact_map, report)
        req_conds: list[str] = []
        for fid in sum_claim.get("fact_ids") or []:
            if fid in fact_map:
                req_conds.extend(str(c) for c in (fact_map[fid].get("preconditions") or []))
                req_conds.extend(str(c) for c in (fact_map[fid].get("boundaries") or []))
        if req_conds:
            qualifier_checks += 1
            missing = [c for c in req_conds if not _condition_is_preserved(c, retained, s_text)]
            if missing:
                report.add_error(
                    "SUMMARY_QUALIFIER_DROPPED",
                    s_loc,
                    f"Summary claim drops required preconditions/boundaries: {missing}.",
                    suggested_action="REPLACE_SPAN",
                )
            else:
                qualifier_kept += 1

        if any(_CONDITIONAL_MARKER_RE.search(str(anchor_map[aid].get("excerpt") or "")) for aid in resolved_aids if aid in anchor_map):
            if not retained and _UNIVERSAL_OVERGEN_RE.search(s_text) and not _CONDITIONAL_MARKER_RE.search(s_text):
                report.add_error(
                    "SUMMARY_QUALIFIER_DROPPED",
                    s_loc,
                    "Summary claim strips conditional/hedging qualifiers from cited source excerpt.",
                    suggested_action="REPLACE_SPAN",
                )

    plain_summary = bundle.get("summary") or top_summary
    if isinstance(plain_summary, str) and plain_summary.strip():
        has_conditioned_facts = any(
            (f.get("preconditions") or f.get("boundaries")) for f in fact_map.values()
        )
        if (
            has_conditioned_facts
            and _UNIVERSAL_OVERGEN_RE.search(plain_summary)
            and not _CONDITIONAL_MARKER_RE.search(plain_summary)
        ):
            report.add_error(
                "SUMMARY_QUALIFIER_DROPPED",
                "summary",
                "Top-level summary uses universal overgeneralization without preserving condition/boundary qualifiers from conditioned ledger facts.",
                suggested_action="REPLACE_SPAN",
            )

    # Check uncaptured negative/null facts
    uncovered_neg = sorted(negative_fact_ids - covered_neg_facts)
    if uncovered_neg and not _is_degraded_status(envelope_status):
        report.add_error(
            "NEGATIVE_RESULT_DROPPED",
            "paper_cards.negative_or_null_results",
            f"Negative/null facts from ledger omitted from PaperCard: {uncovered_neg}.",
            suggested_action="REPLACE_SPAN",
        )
    elif has_neg_section and all(
        not (c.get("core_dimensions", {}).get("negative_or_null_results"))
        for c in cards if isinstance(c, Mapping)
    ) and not _is_degraded_status(envelope_status):
        report.add_error(
            "NEGATIVE_RESULT_DROPPED",
            "paper_cards.negative_or_null_results",
            "Paper contains negative_null_results section, but PaperCard negative_or_null_results is empty.",
            suggested_action="REPLACE_SPAN",
        )

    report.metrics["qualifier_retention_rate"] = (
        round(qualifier_kept / qualifier_checks, 4) if qualifier_checks else None
    )


# ---------------------------------------------------------------------------
# Term Canonicalization & Conflict Flagging
# ---------------------------------------------------------------------------


def verify_terms_and_conflicts(
    bundle: Mapping[str, Any],
    anchor_map: Mapping[str, Mapping[str, Any]],
    fact_map: Mapping[str, Mapping[str, Any]],
    report: VerificationReport,
) -> None:
    """Validate alias_map hygiene, uncanonicalized duplicate terms, CONFLICT_FLAG, and silent overwrites."""
    alias_entries = bundle.get("alias_map") or []
    alias_to_canonical: dict[str, set[str]] = {}
    alias_to_canon_with_homonym: dict[str, list[tuple[str, bool]]] = {}

    if isinstance(alias_entries, list):
        for idx, entry in enumerate(alias_entries):
            if not isinstance(entry, Mapping):
                continue
            canon = str(entry.get("canonical_term") or "").strip()
            if not canon:
                report.add_error("INVALID_ALIAS_ENTRY", f"alias_map[{idx}]", "Alias entry requires 'canonical_term'.")
                continue
            def_aid = entry.get("definition_anchor_id")
            if def_aid is not None and def_aid not in anchor_map:
                report.add_error(
                    "DANGLING_REFERENCE",
                    f"alias_map[{idx}]",
                    f"definition_anchor_id '{def_aid}' not found in anchors.",
                )
            has_homonym = bool(str(entry.get("homonym_note") or "").strip())
            norm_canon = normalize_text(canon)
            alias_to_canonical.setdefault(norm_canon, set()).add(canon)
            alias_to_canon_with_homonym.setdefault(norm_canon, []).append((canon, has_homonym))
            for al in entry.get("aliases") or []:
                norm_al = normalize_text(str(al))
                if norm_al:
                    alias_to_canonical.setdefault(norm_al, set()).add(canon)
                    alias_to_canon_with_homonym.setdefault(norm_al, []).append((canon, has_homonym))

    for norm_term, owners in alias_to_canon_with_homonym.items():
        distinct_canons = {c for c, _ in owners}
        if len(distinct_canons) > 1 and not all(has_h for _, has_h in owners):
            report.add_error(
                "ALIAS_COLLISION",
                "alias_map",
                f"Alias '{norm_term}' maps to multiple canonical terms {sorted(distinct_canons)} without homonym_note.",
                suggested_action="REPLACE_SPAN",
            )

    # Check KnowledgeItems for uncanonicalized surface aliases & duplicate items
    items = bundle.get("knowledge_items") or []
    seen_item_signatures: dict[tuple[Any, ...], str] = {}
    for idx, item in enumerate(items):
        if not isinstance(item, Mapping):
            continue
        item_id = str(item.get("item_id") or f"idx_{idx}")
        loc = f"knowledge_items[{idx}]"
        canon_entities: list[str] = []
        for ent in item.get("entities_concepts") or []:
            norm_ent = normalize_text(str(ent))
            mapped = alias_to_canonical.get(norm_ent, set())
            if len(mapped) == 1:
                only_canon = next(iter(mapped))
                if normalize_text(only_canon) != norm_ent:
                    report.add_warning(
                        "UNCANONICALIZED_TERM_USAGE",
                        loc,
                        f"Entity '{ent}' should use canonical_term '{only_canon}' from alias_map.",
                    )
                canon_entities.append(normalize_text(only_canon))
            else:
                canon_entities.append(norm_ent)

        if not item.get("conflict_flag"):
            fids_tuple = tuple(sorted(str(fid) for fid in (item.get("fact_ids") or [])))
            sig = (
                tuple(sorted(canon_entities)),
                normalize_text(str(item.get("method_category") or "")),
                tuple(sorted(normalize_text(str(p)) for p in (item.get("preconditions") or []))),
                fids_tuple,
                "" if (fids_tuple and canon_entities) else normalize_text(str(item.get("canonical_claim") or "")),
            )
            if sig in seen_item_signatures and (canon_entities or fids_tuple):
                report.add_error(
                    "DUPLICATE_KNOWLEDGE_ITEM",
                    loc,
                    f"KnowledgeItem '{item_id}' duplicates '{seen_item_signatures[sig]}' without merging or conflict flagging.",
                    suggested_action="REPLACE_SPAN",
                )
            else:
                seen_item_signatures[sig] = item_id

    # Validate explicit conflicts registry
    conflicts = bundle.get("conflicts") or []
    flagged_fact_ids: set[str] = set()
    for idx, conf in enumerate(conflicts):
        if not isinstance(conf, Mapping):
            continue
        c_loc = f"conflicts[{idx}]"
        aids = [a for a in (conf.get("anchor_ids") or []) if a in anchor_map]
        for a in conf.get("anchor_ids") or []:
            if a not in anchor_map:
                report.add_error("DANGLING_REFERENCE", c_loc, f"Conflict references unknown anchor_id '{a}'.")
        for fid in conf.get("fact_ids") or []:
            if fid not in fact_map:
                report.add_error("DANGLING_REFERENCE", c_loc, f"Conflict references unknown fact_id '{fid}'.")
            else:
                flagged_fact_ids.add(fid)
        if not conf.get("conflict_flag"):
            report.add_error("INVALID_CONFLICT_RECORD", c_loc, "Conflict record must set conflict_flag=true.")
        if len(set(aids)) < 2:
            report.add_error(
                "INVALID_CONFLICT_RECORD",
                c_loc,
                f"Conflict record requires >= 2 distinct valid anchor_ids (got {len(set(aids))}).",
                suggested_action="REPLACE_SPAN",
            )

    # Detect silent conflict overwrite across Facts sharing subject+predicate+preconditions
    grouped_facts: dict[tuple[str, str, tuple[str, ...], str], list[tuple[str, Mapping[str, Any]]]] = {}
    for fid, fact in fact_map.items():
        subj = normalize_text(str(fact.get("subject") or ""))
        if subj in alias_to_canonical and len(alias_to_canonical[subj]) == 1:
            subj = normalize_text(next(iter(alias_to_canonical[subj])))
        pred = normalize_text(str(fact.get("predicate") or ""))
        preconds = tuple(sorted(normalize_text(str(p)) for p in (fact.get("preconditions") or [])))
        unit = normalize_text(str(fact.get("unit") or ""))
        if subj and pred:
            grouped_facts.setdefault((subj, pred, preconds, unit), []).append((fid, fact))

    for group_key, group_items in grouped_facts.items():
        if len(group_items) < 2:
            continue
        vals = [str(f.get("object_or_value") or "").strip() for _, f in group_items if f.get("object_or_value") is not None]
        if len(vals) < 2:
            continue
        has_conflict = False
        first_val = vals[0]
        for other_val in vals[1:]:
            d1, d2 = parse_decimal(first_val), parse_decimal(other_val)
            if d1 is not None and d2 is not None:
                compat, _ = decimal_interval_compatible(d1, d2)
                if not compat:
                    has_conflict = True
                    break
            elif normalize_text(first_val) != normalize_text(other_val):
                has_conflict = True
                break
        if has_conflict:
            group_fids = {fid for fid, _ in group_items}
            any_marked = bool(group_fids & flagged_fact_ids) or any(
                f.get("conflict_flag") or f.get("evidence_grade") in ("CONTRADICTED", "INSUFFICIENT_EVIDENCE")
                for _, f in group_items
            )
            if not any_marked:
                report.add_error(
                    "SILENT_CONFLICT_OVERWRITE",
                    f"facts:{sorted(group_fids)}",
                    f"Facts {sorted(group_fids)} share key {group_key[:2]} with conflicting values {vals} without CONFLICT_FLAG.",
                    suggested_action="REPLACE_SPAN",
                )


# ---------------------------------------------------------------------------
# Four-State Evidence Grading & Machine/Human Verification Boundary
# ---------------------------------------------------------------------------


def _check_evidence_record(
    rec: Mapping[str, Any],
    location: str,
    anchor_map: Mapping[str, Mapping[str, Any]],
    fact_map: Mapping[str, Mapping[str, Any]],
    uncertainty_non_empty: bool,
    report: VerificationReport,
    *,
    is_core_slot: bool = False,
    valid_conflict_fact_ids: frozenset[str] = frozenset(),
    record_id: str | None = None,
) -> None:
    grade = rec.get("evidence_grade")
    if grade not in ALLOWED_EVIDENCE_STATES:
        report.add_error("INVALID_EVIDENCE_GRADE", location, f"Invalid evidence_grade {grade!r}.")
        return

    resolved_anchors = _validate_ref_ids(rec, location, anchor_map, fact_map, report)
    conflict_flag = bool(rec.get("conflict_flag"))
    conflict_refs = [a for a in (rec.get("conflict_ref_ids") or []) if a in anchor_map]
    all_anchors = list(dict.fromkeys([*resolved_anchors, *conflict_refs]))

    if conflict_flag:
        covered_by_conflict_record = record_id is not None and record_id in valid_conflict_fact_ids
        if len(all_anchors) < 2 and not covered_by_conflict_record:
            report.add_error(
                "INVALID_CONFLICT_RECORD",
                location,
                "Item with conflict_flag=true must bind >= 2 distinct anchors (directly or via conflicts[]).",
                suggested_action="REPLACE_SPAN",
            )
        if grade == "SUPPORTED":
            report.add_error(
                "CONFLICT_MARKED_SUPPORTED",
                location,
                "Conflicting item cannot have evidence_grade='SUPPORTED'; use CONTRADICTED or INSUFFICIENT_EVIDENCE.",
                suggested_action="REPLACE_SPAN",
            )

    scope_checks = rec.get("scope_checks")
    scope_failed = isinstance(scope_checks, Mapping) and any(v is False for v in scope_checks.values())

    if grade == "SUPPORTED":
        if not resolved_anchors:
            report.add_error(
                "UNANCHORED_SUPPORTED_CLAIM",
                location,
                "Claim marked SUPPORTED must bind at least one valid anchor_id or fact_id.",
                suggested_action="REPLACE_SPAN",
            )
        if scope_failed:
            report.add_error(
                "SUPPORTED_VIOLATES_SCOPE_CHECK",
                location,
                "Claim marked SUPPORTED contradicts a False flag in scope_checks.",
                suggested_action="REPLACE_SPAN",
            )
    elif grade == "CONTRADICTED":
        if not all_anchors:
            report.add_error(
                "UNANCHORED_CONTRADICTED_CLAIM",
                location,
                "Claim marked CONTRADICTED must bind at least one valid anchor_id.",
                suggested_action="REPLACE_SPAN",
            )
    elif grade == "PLAUSIBLE_UNSTATED":
        if rec.get("presented_as_verified") is True:
            report.add_error(
                "UNSTATED_CLAIM_DISGUISED",
                location,
                "PLAUSIBLE_UNSTATED item cannot set presented_as_verified=true.",
            )
        if is_core_slot and not rec.get("unstated_disclosed"):
            report.add_error(
                "UNSTATED_CLAIM_DISGUISED",
                location,
                "PLAUSIBLE_UNSTATED item inside core PaperCard findings must set unstated_disclosed=true.",
                suggested_action="DISCLOSE_UNCERTAINTY",
            )
    elif grade == "INSUFFICIENT_EVIDENCE":
        if is_core_slot and not uncertainty_non_empty:
            report.add_error(
                "MISSING_UNCERTAINTY_DISCLOSURE",
                location,
                "INSUFFICIENT_EVIDENCE in core findings requires non-empty envelope 'uncertainty' disclosure.",
                suggested_action="DISCLOSE_UNCERTAINTY",
            )


def verify_evidence_states(
    bundle: Mapping[str, Any],
    result_data: Mapping[str, Any],
    anchor_map: Mapping[str, Mapping[str, Any]],
    fact_map: Mapping[str, Mapping[str, Any]],
    report: VerificationReport,
) -> None:
    """Validate four-state evidence invariants across Facts, KnowledgeItems, and PaperCard findings."""
    uncertainty = result_data.get("uncertainty")
    uncertainty_non_empty = bool(uncertainty) if isinstance(uncertainty, (list, Mapping)) else False

    valid_conflict_fact_ids: set[str] = set()
    for conf in bundle.get("conflicts") or []:
        if not isinstance(conf, Mapping) or not conf.get("conflict_flag"):
            continue
        valid_aids = {a for a in (conf.get("anchor_ids") or []) if a in anchor_map}
        if len(valid_aids) >= 2:
            for fid in conf.get("fact_ids") or []:
                valid_conflict_fact_ids.add(str(fid))
    frozen_conflict_fids = frozenset(valid_conflict_fact_ids)

    for fid, fact in fact_map.items():
        if "evidence_grade" in fact:
            _check_evidence_record(
                fact,
                f"fact:{fid}",
                anchor_map,
                fact_map,
                uncertainty_non_empty,
                report,
                valid_conflict_fact_ids=frozen_conflict_fids,
                record_id=fid,
            )
        ev_type = fact.get("evidence_type")
        if ev_type is not None and ev_type not in ALLOWED_EVIDENCE_TYPES:
            report.add_error("INVALID_EVIDENCE_TYPE", f"fact:{fid}", f"Invalid evidence_type {ev_type!r}.")

    for idx, item in enumerate(bundle.get("knowledge_items") or []):
        if isinstance(item, Mapping):
            _check_evidence_record(item, f"knowledge_items[{idx}]", anchor_map, fact_map, uncertainty_non_empty, report)
            ev_type = item.get("evidence_type")
            if ev_type is not None and ev_type not in ALLOWED_EVIDENCE_TYPES:
                report.add_error("INVALID_EVIDENCE_TYPE", f"knowledge_items[{idx}]", f"Invalid evidence_type {ev_type!r}.")

    for c_idx, card in enumerate(bundle.get("paper_cards") or []):
        if not isinstance(card, Mapping):
            continue
        core = card.get("core_dimensions")
        if not isinstance(core, Mapping):
            continue
        for f_idx, finding in enumerate(core.get("key_findings") or []):
            if isinstance(finding, Mapping):
                _check_evidence_record(
                    finding,
                    f"paper_cards[{c_idx}].key_findings[{f_idx}]",
                    anchor_map,
                    fact_map,
                    uncertainty_non_empty,
                    report,
                    is_core_slot=True,
                )


# ---------------------------------------------------------------------------
# Public Orchestration Entry Point
# ---------------------------------------------------------------------------


def verify_notes_bundle(
    result_data: Mapping[str, Any],
    *,
    case_data: Mapping[str, Any] | None = None,
    source_corpus: Any = None,
    require_envelope: bool = False,
) -> VerificationReport:
    """Run all deterministic Track 3 verifications and attach human-review checklist boundary."""
    report = VerificationReport(ok=True)
    envelope_status = verify_output_contract(result_data, case_data, report, require_envelope=require_envelope)
    bundle = extract_bundle(result_data)

    verify_section_alignment(bundle, envelope_status, report)
    anchor_map, fact_map = verify_anchors_and_ledger(bundle, source_corpus, envelope_status, report)
    verify_qualifiers_and_limitations(
        bundle,
        anchor_map,
        fact_map,
        envelope_status,
        report,
        top_summary=result_data.get("summary"),
    )
    verify_terms_and_conflicts(bundle, anchor_map, fact_map, report)
    verify_evidence_states(bundle, result_data, anchor_map, fact_map, report)

    report.human_review_required = [
        {
            "field": "core_dimensions.research_question / core_contributions",
            "reason": "Semantic fidelity and problem framing accuracy require domain/human judgment.",
        },
        {
            "field": "section_notes[].argument_role",
            "reason": "Controlled-vocabulary membership is machine-checked; nuanced rhetorical role fit requires human review.",
        },
        {
            "field": "key_findings[].causal_framing & limitations.reviewer_identified",
            "reason": "Precondition linkage is machine-checked; subtle causal overclaiming or omitted unstated gaps need human review.",
        },
        {
            "field": "conflicts[] & alias_map[].homonym_note",
            "reason": "Structural double-anchoring is machine-checked; substantive conflict resolution requires domain judgment.",
        },
    ]
    return report


# ---------------------------------------------------------------------------
# Submission Package Preflight Checker (--preflight)
# ---------------------------------------------------------------------------


def _parse_yaml_frontmatter(skill_text: str) -> tuple[dict[str, str], str | None]:
    """Parse minimal YAML frontmatter from SKILL.md using stdlib only."""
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

    # Required root files
    for req_file in ("SKILL.md", "SUBMISSION.md", "GITHUB_URL.txt"):
        fpath = root / req_file
        if not fpath.is_file():
            report.add_error("PREFLIGHT_MISSING_ROOT_FILE", req_file, f"Required root file '{req_file}' is missing.")

    skill_path = root / "SKILL.md"
    if skill_path.is_file():
        try:
            skill_text = skill_path.read_text(encoding="utf-8")
            fm, err = _parse_yaml_frontmatter(skill_text)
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
            url_text = url_path.read_text(encoding="utf-8").strip()
            if not url_text.startswith("https://github.com/"):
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

    # Walk files checking symlinks, binary files, UTF-8, file count, size limits, and secrets
    file_count = 0
    total_bytes = 0
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        cur_dir = Path(dirpath)
        # Check directory symlinks before pruning
        kept_dirs: list[str] = []
        for dname in dirnames:
            dpath = cur_dir / dname
            if dname in IGNORED_WALK_DIRS:
                continue
            if dpath.is_symlink():
                report.add_error("PREFLIGHT_SYMLINK", str(dpath.relative_to(root)), "Symlinks are forbidden in submission packages.")
                continue
            kept_dirs.append(dname)
        dirnames[:] = kept_dirs

        for fname in filenames:
            fpath = cur_dir / fname
            rel = str(fpath.relative_to(root)).replace("\\", "/")
            if fpath.is_symlink():
                report.add_error("PREFLIGHT_SYMLINK", rel, "Symlinks are forbidden in submission packages.")
                continue
            file_count += 1
            size = fpath.stat().st_size
            total_bytes += size
            if size > MAX_SINGLE_FILE_BYTES:
                report.add_error(
                    "PREFLIGHT_FILE_TOO_LARGE",
                    rel,
                    f"File size {size} bytes exceeds {MAX_SINGLE_FILE_BYTES} bytes limit.",
                )
            if fpath.suffix.casefold() in FORBIDDEN_BINARY_EXTENSIONS:
                report.add_error("PREFLIGHT_FORBIDDEN_BINARY", rel, f"Forbidden binary/archive extension '{fpath.suffix}'.")
                continue
            try:
                raw_bytes = fpath.read_bytes()
                if b"\x00" in raw_bytes:
                    report.add_error("PREFLIGHT_BINARY_CONTENT", rel, "File contains NUL byte (non-text).")
                    continue
                text_content = raw_bytes.decode("utf-8")
            except UnicodeDecodeError as exc:
                report.add_error("PREFLIGHT_NON_UTF8", rel, f"File is not valid UTF-8: {exc}")
                continue

            for pat_name, pat in _CREDENTIAL_PATTERNS:
                if pat.search(text_content):
                    report.add_error("PREFLIGHT_CREDENTIAL_LEAK", rel, f"Potential secret detected ({pat_name}).")

    if file_count > MAX_PACKAGE_FILES:
        report.add_error(
            "PREFLIGHT_TOO_MANY_FILES",
            ".",
            f"Package contains {file_count} files, exceeding max {MAX_PACKAGE_FILES}.",
        )
    if total_bytes > MAX_TOTAL_PACKAGE_BYTES:
        report.add_error(
            "PREFLIGHT_PACKAGE_TOO_LARGE",
            ".",
            f"Total package size {total_bytes} bytes exceeds {MAX_TOTAL_PACKAGE_BYTES} bytes limit.",
        )

    report.metrics["file_count"] = file_count
    report.metrics["total_bytes"] = total_bytes
    return report


# ---------------------------------------------------------------------------
# CLI Entry Point
# ---------------------------------------------------------------------------


def _load_json(path: str) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Deterministic verifier for Track 3 Literature Notes Skill.")
    parser.add_argument("--preflight", metavar="DIR", help="Run submission package preflight checks on DIR.")
    parser.add_argument("--result", metavar="FILE", help="Path to candidate output/result.json (or structured notes JSON).")
    parser.add_argument("--case", metavar="FILE", help="Optional path to /input/case.json for dynamic contract checks.")
    parser.add_argument("--source", metavar="FILE", help="Optional path to extracted source text (.txt or .json).")
    parser.add_argument("--require-envelope", action="store_true", help="Require Harbor envelope fields (status/sources/uncertainty/change_log).")
    parser.add_argument("--json", action="store_true", help="Print machine-readable JSON verification report.")

    args = parser.parse_args(argv)

    if args.preflight:
        report = run_preflight(args.preflight)
    elif args.result:
        result_data = _load_json(args.result)
        if not isinstance(result_data, Mapping):
            print(json.dumps({"ok": False, "error": "Result JSON root must be an object."}), file=sys.stderr)
            return 1
        case_data = _load_json(args.case) if args.case else None
        source_corpus = None
        if args.source:
            src_path = Path(args.source)
            if src_path.suffix.casefold() == ".json":
                source_corpus = json.loads(src_path.read_text(encoding="utf-8"))
            else:
                source_corpus = src_path.read_text(encoding="utf-8")
        report = verify_notes_bundle(
            result_data,
            case_data=case_data,
            source_corpus=source_corpus,
            require_envelope=args.require_envelope,
        )
    else:
        parser.print_help()
        return 2

    payload = report.to_dict()
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        state_str = "PASS" if report.ok else "FAIL"
        print(f"[{state_str}] blocking={len(report.blocking_errors)} warnings={len(report.warnings)} metrics={report.metrics}")
        for err in report.blocking_errors:
            print(f"  ERROR [{err.code}] {err.location}: {err.message}")
        for warn in report.warnings:
            print(f"  WARN  [{warn.code}] {warn.location}: {warn.message}")

    return 0 if report.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
