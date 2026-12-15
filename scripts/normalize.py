"""Strict JSON I/O, NFKC text normalization, deterministic SHA-256 IDs, Decimal ULP intervals, and shared report models."""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import tempfile
import unicodedata
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

_HYPHEN_BREAK_RE = re.compile(r"(?<=[A-Za-z])-\s*\n\s*(?=[A-Za-z])")
_SUPERSCRIPT_RUN_RE = re.compile(r"[⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻]+")
_SUPERSCRIPT_TRANS = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻", "0123456789+-")
_SCI_MANTISSA_RE = re.compile(
    r"^([+\-]?(?:\d+(?:\.\d+)?|\.\d+))\s*[×x*]\s*10\s*\^\s*\{?\s*([+\-]?\d+)\s*\}?$",
    re.IGNORECASE,
)
_SCI_POWER10_RE = re.compile(r"^([+\-]?)10\s*\^\s*\{?\s*([+\-]?\d+)\s*\}?$")
_NUMBER_CLEAN_RE = re.compile(r"^[+\-]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][+\-]?\d+)?$")
_MAX_DECIMAL_EXP = 1000


@dataclass
class VerificationIssue:
    """Single deterministic verification error, risk, or warning."""

    code: str
    severity: str  # "blocking" | "risk" | "warning"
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
    """Aggregated deterministic audit report separating blocking checks, risks, and human review items."""

    ok: bool = True
    blocking_errors: list[VerificationIssue] = field(default_factory=list)
    risks: list[VerificationIssue] = field(default_factory=list)
    warnings: list[VerificationIssue] = field(default_factory=list)
    metrics: dict[str, Any] = field(default_factory=dict)
    human_review_required: list[dict[str, str]] = field(default_factory=list)

    def add_error(self, code: str, location: str, message: str, suggested_action: str | None = None) -> None:
        self.blocking_errors.append(VerificationIssue(code, "blocking", location, message, suggested_action))
        self.ok = False

    def add_risk(self, code: str, location: str, message: str, suggested_action: str | None = None) -> None:
        self.risks.append(VerificationIssue(code, "risk", location, message, suggested_action))

    def add_warning(self, code: str, location: str, message: str, suggested_action: str | None = None) -> None:
        self.warnings.append(VerificationIssue(code, "warning", location, message, suggested_action))

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "blocking_count": len(self.blocking_errors),
            "risk_count": len(self.risks),
            "warning_count": len(self.warnings),
            "blocking_errors": [e.to_dict() for e in self.blocking_errors],
            "risks": [r.to_dict() for r in self.risks],
            "warnings": [w.to_dict() for w in self.warnings],
            "metrics": self.metrics,
            "human_review_required": self.human_review_required,
        }


def _reject_nonfinite_constant(token: str) -> Any:
    raise ValueError(f"Invalid non-finite JSON constant: {token!r}")


def _reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    obj: dict[str, Any] = {}
    for key, val in pairs:
        if key in obj:
            raise ValueError(f"Duplicate JSON object key: {key!r}")
        obj[key] = val
    return obj


def _finite_float(token: str) -> float:
    value = float(token)
    if not math.isfinite(value):
        _reject_nonfinite_constant(token)
    return value


def loads_json_strict(text: str) -> Any:
    """Parse JSON text strictly, rejecting NaN/Infinity constants and duplicate object keys."""
    return json.loads(
        text,
        parse_constant=_reject_nonfinite_constant,
        parse_float=_finite_float,
        object_pairs_hook=_reject_duplicate_keys,
    )


def read_json_strict(path: str | Path) -> Any:
    """Read and strictly parse a UTF-8 JSON file."""
    return loads_json_strict(Path(path).read_text(encoding="utf-8"))


def canonical_json(obj: Any) -> str:
    """Serialize obj into deterministic key-sorted compact UTF-8 JSON without NaN/Infinity."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def atomic_write_json(path: str | Path, data: Any, *, indent: int | None = 2) -> None:
    """Atomically write strict UTF-8 JSON to disk via sibling temp file and os.replace."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(data, ensure_ascii=False, indent=indent, allow_nan=False) + "\n"
    fd, tmp_name = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=str(target.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(payload)
        os.replace(tmp_name, target)
    except Exception:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise


def normalize_text(text: str) -> str:
    """Apply NFKC normalization, strip Unicode format controls (Cf), repair hyphen wraps, and casefold."""
    cleaned = unicodedata.normalize("NFKC", text)
    cleaned = "".join(ch for ch in cleaned if unicodedata.category(ch) != "Cf")
    cleaned = _HYPHEN_BREAK_RE.sub("", cleaned)
    cleaned = cleaned.replace("\u2212", "-").replace("\u2013", "-").replace("\u2014", "-").replace("\u2010", "-")
    return re.sub(r"\s+", " ", cleaned).strip().casefold()


def compact_match_text(text: str) -> str:
    """Collapse all whitespace after NFKC normalization for PDF/CJK column-spacing resilience."""
    return re.sub(r"\s+", "", normalize_text(text))


def term_occurs_in_text(term: str, text: str) -> bool:
    """Check whether term appears in text as a distinct token (ASCII boundaries) or normalized phrase."""
    norm_term = normalize_text(term)
    norm_text = normalize_text(text)
    if not norm_term or not norm_text:
        return False
    if norm_term.isascii() and any(ch.isalnum() for ch in norm_term):
        pattern = r"(?<![a-z0-9])" + re.escape(norm_term) + r"(?![a-z0-9])"
        return bool(re.search(pattern, norm_text))
    return norm_term in norm_text


def find_graph_cycles(edges: Mapping[str, Iterable[str]]) -> list[list[str]]:
    """Return directed cycles in a graph using deterministic DFS (supports 1-hop and k-hop cycles)."""
    state: dict[str, int] = {}  # 0=unvisited, 1=visiting, 2=done
    path: list[str] = []
    cycles: list[list[str]] = []
    seen_cycles: set[tuple[str, ...]] = set()

    def dfs(node: str) -> None:
        state[node] = 1
        path.append(node)
        for nxt in sorted(edges.get(node, ())):
            nxt_state = state.get(nxt, 0)
            if nxt_state == 1:
                idx = path.index(nxt)
                cyc = [*path[idx:], nxt]
                # Canonicalize rotation for deduplication
                core = cyc[:-1]
                min_pos = min(range(len(core)), key=lambda i: core[i])
                canon = tuple(core[min_pos:] + core[:min_pos])
                if canon not in seen_cycles:
                    seen_cycles.add(canon)
                    cycles.append(cyc)
            elif nxt_state == 0:
                dfs(nxt)
        path.pop()
        state[node] = 2

    for start in sorted(edges):
        if state.get(start, 0) == 0:
            dfs(start)
    return cycles


def slice_codepoints(text: str, char_start: int, char_end: int) -> str:
    """Extract a substring using Python Unicode code point offsets."""
    if char_start < 0 or char_end <= char_start or char_end > len(text):
        raise ValueError(f"Invalid codepoint slice [{char_start}:{char_end}] for length {len(text)}")
    return text[char_start:char_end]


def make_fact_id(
    paper_id: str,
    canonical_key: str,
    lexical_value: str,
    unit: str | None,
    qualifiers: list[Any] | tuple[Any, ...],
    primary_anchor_id: str | None,
) -> str:
    """Compute a deterministic SHA-256 fact identifier (fact:<24hex>) shared with Track 4."""
    norm_quals = sorted(normalize_text(str(q)) for q in qualifiers)
    payload = canonical_json({
        "paper_id": paper_id,
        "canonical_key": normalize_text(canonical_key),
        "lexical": normalize_text(lexical_value),
        "unit": normalize_unit(unit) if unit is not None else None,
        "qualifiers": norm_quals,
        "primary_anchor": primary_anchor_id,
    })
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()[:24]
    return f"fact:{digest}"


def make_anchor_id(
    source_id: str,
    physical_page: int | None,
    location_key: Any,
    excerpt_normalized: str,
) -> str:
    """Compute a deterministic SHA-256 anchor identifier (anchor:<24hex>)."""
    payload = canonical_json({
        "source_id": source_id,
        "physical_page": physical_page,
        "location": location_key,
        "excerpt_normalized": normalize_text(excerpt_normalized),
    })
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()[:24]
    return f"anchor:{digest}"


def _normalize_scientific_lexical(raw_text: str) -> str:
    """Normalize commas, format controls, Unicode minus, superscripts, and 10^k scientific forms."""
    # Convert Unicode superscript runs before NFKC so 10⁴ becomes 10^4 rather than 104.
    text = _SUPERSCRIPT_RUN_RE.sub(lambda m: "^" + m.group(0).translate(_SUPERSCRIPT_TRANS), raw_text)
    text = unicodedata.normalize("NFKC", text)
    text = "".join(ch for ch in text if unicodedata.category(ch) != "Cf")
    text = text.strip().replace("\u2212", "-").replace("\u2013", "-").replace("\u2014", "-")
    text = text.replace(",", "").rstrip("%％").strip()
    if text.startswith("(") and text.endswith(")") and text[1:-1].strip()[:1].isdigit():
        text = "-" + text[1:-1].strip()
    if match := _SCI_MANTISSA_RE.fullmatch(text):
        return f"{match.group(1)}e{match.group(2)}"
    if match := _SCI_POWER10_RE.fullmatch(text):
        return f"{match.group(1)}1e{match.group(2)}"
    return text


def parse_decimal(raw: object) -> Decimal | None:
    """Parse a lexical numeric or scientific-notation string strictly into Decimal, never using binary float."""
    if isinstance(raw, Decimal):
        if not raw.is_finite():
            return None
        exp = raw.as_tuple().exponent
        if not isinstance(exp, int) or abs(exp) > _MAX_DECIMAL_EXP or abs(raw.adjusted()) > _MAX_DECIMAL_EXP:
            return None
        return raw
    if isinstance(raw, bool) or isinstance(raw, float) or raw is None:
        return None
    text = _normalize_scientific_lexical(str(raw))
    if not _NUMBER_CLEAN_RE.fullmatch(text):
        return None
    try:
        val = Decimal(text)
    except InvalidOperation:
        return None
    if not val.is_finite():
        return None
    exp = val.as_tuple().exponent
    if not isinstance(exp, int) or abs(exp) > _MAX_DECIMAL_EXP or abs(val.adjusted()) > _MAX_DECIMAL_EXP:
        return None
    return val


def normalize_unit(unit: str | None) -> str:
    """Keep SI prefix case distinct. Only normalize known percent synonyms."""
    text = unicodedata.normalize("NFKC", unit or "").strip()
    if text.casefold() in {"percentage point", "percentage points", "百分点", "p.p."}:
        return "pp"
    return "%" if text.casefold() in {"percent", "percentage", "pct"} else text


def is_percent_like(lexical: object, unit: str | None) -> bool:
    """Return True if a lexical value or unit represents a percentage rather than a raw ratio."""
    u = normalize_text(unit or "")
    s = str(lexical or "")
    return "%" in s or "％" in s or u in {"%", "percent", "percentage", "pct"}


def ulp_interval(value: Decimal, *, exact: bool = False) -> tuple[Decimal, Decimal]:
    """Return [value, value] when exact=True, else [value - 0.5 ULP, value + 0.5 ULP] for displayed Decimal."""
    if exact:
        return value, value
    exponent = value.as_tuple().exponent
    if not isinstance(exponent, int):
        return value, value
    radius = Decimal(1).scaleb(exponent) / Decimal(2)
    return value - radius, value + radius


def intervals_compatible(a: tuple[Decimal, Decimal], b: tuple[Decimal, Decimal]) -> bool:
    """Return True if two intervals overlap (strictly on interior when both have positive width)."""
    a_low, a_high = a
    b_low, b_high = b
    if a_low < a_high and b_low < b_high:
        return a_high > b_low and b_high > a_low
    return a_high >= b_low and b_high >= a_low


def decimal_interval_compatible(
    claimed_raw: object,
    source_raw: object,
    *,
    claimed_unit: str | None = None,
    source_unit: str | None = None,
    claimed_exact: bool = False,
    source_exact: bool = False,
) -> tuple[bool, str]:
    """Compare two Decimal values using +/-0.5 ULP (or exact) interval overlap with unit/percent guards."""
    c_norm_unit = normalize_unit(claimed_unit)
    s_norm_unit = normalize_unit(source_unit)
    if is_percent_like(claimed_raw, claimed_unit) != is_percent_like(source_raw, source_unit):
        return False, "percent_vs_ratio_mismatch"
    if c_norm_unit and s_norm_unit and c_norm_unit != s_norm_unit:
        return False, f"unit_mismatch:{claimed_unit}!={source_unit}"

    claimed = parse_decimal(claimed_raw)
    source = parse_decimal(source_raw)
    if claimed is None or source is None:
        return False, "non_numeric"
    if claimed == source:
        return True, "exact"
    c_interval = ulp_interval(claimed, exact=claimed_exact)
    s_interval = ulp_interval(source, exact=source_exact)
    if not intervals_compatible(c_interval, s_interval):
        return False, f"numeric_mismatch:{claimed}!={source}"
    return True, "rounding_compatible"
