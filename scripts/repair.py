"""Append-only modification log helpers and localized REPLACE_SPAN / DISCLOSE_UNCERTAINTY repair actions."""

from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import datetime
from typing import Any

try:
    from .normalize import VerificationReport
except ImportError:
    from normalize import VerificationReport

ALLOWED_MODIFICATION_OPS: frozenset[str] = frozenset({
    "CREATE",
    "REPLACE_SPAN",
    "DISCLOSE_UNCERTAINTY",
    "RECLASSIFY",
    "REANCHOR",
    "MERGE_CANDIDATE",
})

_ISO_DT_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}")


def append_modification(
    record: dict[str, Any],
    *,
    modification_id: str,
    target_id: str,
    operation: str,
    before: str | None,
    after: str | None,
    reason: str,
    anchor_ids: list[str] | None = None,
    timestamp: str | None = None,
) -> dict[str, Any]:
    """Append a structured modification record without deleting historical trace entries."""
    if operation not in ALLOWED_MODIFICATION_OPS:
        raise ValueError(f"Unsupported modification operation: {operation!r}")
    entry = {
        "modification_id": modification_id,
        "target_id": target_id,
        "operation": operation,
        "before": before,
        "after": after,
        "reason": reason,
        "anchor_ids": list(anchor_ids or []),
        "timestamp": timestamp,
    }
    record.setdefault("modifications", []).append(entry)
    return entry


def apply_replace_span(
    record: dict[str, Any],
    item_id: str,
    new_statement_zh: str,
    *,
    modification_id: str,
    reason: str,
    anchor_ids: list[str],
    restored_qualifiers: list[dict[str, Any]] | None = None,
) -> bool:
    """Locally repair a KnowledgeItem text/qualifiers via REPLACE_SPAN while preserving modification history."""
    for item in record.get("knowledge_items") or []:
        if isinstance(item, dict) and item.get("item_id") == item_id:
            old_text = str(item.get("statement_zh") or "")
            item["statement_zh"] = new_statement_zh
            if restored_qualifiers is not None:
                item["qualifiers"] = restored_qualifiers
            flags = [f for f in (item.get("flags") or []) if f != "QUALIFIER_RISK"]
            item["flags"] = flags
            append_modification(
                record,
                modification_id=modification_id,
                target_id=item_id,
                operation="REPLACE_SPAN",
                before=old_text,
                after=new_statement_zh,
                reason=reason,
                anchor_ids=anchor_ids,
            )
            return True
    return False


def disclose_uncertainty(
    record: dict[str, Any],
    *,
    uncertainty_id: str,
    scope: str,
    code: str,
    message: str,
    severity: str,
    affected_ids: list[str],
    modification_id: str,
) -> dict[str, Any]:
    """Record an explicit uncertainty disclosure and append a DISCLOSE_UNCERTAINTY modification entry."""
    unc = {
        "uncertainty_id": uncertainty_id,
        "scope": scope,
        "code": code,
        "message": message,
        "severity": severity,
        "affected_ids": list(affected_ids),
    }
    record.setdefault("uncertainties", []).append(unc)
    target = affected_ids[0] if affected_ids else str(record.get("case_id") or "run")
    append_modification(
        record,
        modification_id=modification_id,
        target_id=target,
        operation="DISCLOSE_UNCERTAINTY",
        before=None,
        after=f"{code}:{message}",
        reason=message,
        anchor_ids=[],
    )
    return unc


def verify_modifications(
    record: Mapping[str, Any],
    valid_ids: frozenset[str],
    anchor_map: Mapping[str, Mapping[str, Any]],
    report: VerificationReport,
) -> None:
    """Validate append-only modifications log target references, operations, anchors, and timestamps."""
    for idx, mod in enumerate(record.get("modifications") or []):
        if not isinstance(mod, Mapping):
            continue
        loc = f"modifications[{idx}]"
        op = mod.get("operation")
        if op not in ALLOWED_MODIFICATION_OPS:
            report.add_error("INVALID_MODIFICATION_OP", loc, f"Unknown modification operation {op!r}.")
        tid = mod.get("target_id")
        if tid not in valid_ids:
            report.add_error("DANGLING_REFERENCE", loc, f"Modification target_id '{tid}' does not exist.")
        for aid in mod.get("anchor_ids") or []:
            if aid not in anchor_map:
                report.add_error("DANGLING_REFERENCE", loc, f"Modification references unknown anchor_id '{aid}'.")
        ts = mod.get("timestamp")
        if isinstance(ts, str):
            if not _ISO_DT_RE.match(ts):
                report.add_warning("INVALID_TIMESTAMP_FORMAT", loc, f"Timestamp {ts!r} is not ISO-8601 format.")
            else:
                try:
                    datetime.fromisoformat(ts.replace("Z", "+00:00"))
                except ValueError:
                    report.add_warning("INVALID_TIMESTAMP_FORMAT", loc, f"Unparseable ISO-8601 timestamp {ts!r}.")
