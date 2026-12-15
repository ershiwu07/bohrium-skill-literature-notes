"""Append-only modification log helpers and localized REPLACE_SPAN / DISCLOSE_UNCERTAINTY repair actions."""

from __future__ import annotations

import re
from copy import deepcopy
import json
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


def patch_fields(record: Mapping[str, Any], patches: list[dict[str, Any]]) -> dict[str, Any]:
    """Edit named fields on existing objects only. The caller validates before publishing."""
    data = deepcopy(record)
    index = {}
    for group, key, fields in (
        ("anchors", "anchor_id", {"physical_page", "printed_page", "section_path", "paragraph_index",
                                   "excerpt", "char_start", "char_end", "table_ref", "bbox", "source_id",
                                   "equation_label", "figure_label"}),
        ("knowledge_items", "item_id", {"section_ids", "fact_ids", "anchor_ids", "uncertainty_ids",
                                        "qualifiers", "statement_zh", "statement_original", "evidence_status", "flags"}),
        ("fact_ledger", "fact_id", {"anchor_ids", "qualifiers", "object", "evidence_status", "flags"}),
    ):
        for obj in data[group]:
            index[obj[key]] = (obj, fields, group)
    for edit in patches:
        tid, changes = edit["target_id"], edit["set"]
        obj, allowed, group = index[tid]
        if not changes or set(changes) - allowed or not edit["reason"].strip():
            raise ValueError(f"Invalid fields or missing reason for {tid}")
        before = {key: deepcopy(obj.get(key)) for key in changes}
        if group == "anchors" and {"excerpt", "physical_page", "source_id"} & changes.keys():
            obj.update(char_start=None, char_end=None)
        for key, value in changes.items():
            if isinstance(obj.get(key), dict) and isinstance(value, dict):
                obj[key].update(value)
            else:
                obj[key] = value
        op = "REANCHOR" if group == "anchors" or "anchor_ids" in changes else (
            "RECLASSIFY" if "evidence_status" in changes else "REPLACE_SPAN")
        append_modification(data, modification_id=f"mod:edit:{len(data['modifications'])+1}",
                            target_id=tid, operation=op, before=json.dumps(before, ensure_ascii=False),
                            after=json.dumps(changes, ensure_ascii=False), reason=edit["reason"],
                            anchor_ids=[tid] if group == "anchors" else obj.get("anchor_ids"))
    # Evidence edits invalidate semantic verdicts on all affected descendants.
    changed = {edit["target_id"] for edit in patches}
    for group, key in (("fact_ledger", "fact_id"), ("knowledge_items", "item_id")):
        for obj in data[group]:
            refs = set(obj.get("fact_ids", [])) | set(obj.get("anchor_ids", []))
            for qual in obj.get("qualifiers", []):
                refs.update(qual["anchor_ids"])
            if refs & changed or obj.get(key) in changed:
                if "review" in obj:
                    obj["review"].update(semantic_status="pending", confidence=None, reviewer=None)
                if key in obj:
                    changed.add(obj[key])
    for card in data["paper_cards"]:
        for entries in [*card.get("comparison", {}).values(), card.get("limitations", [])]:
            for entry in entries:
                if "review" in entry and (set(entry.get("knowledge_item_ids", [])) | set(entry.get("anchor_ids", []))) & changed:
                    entry["review"].update(semantic_status="pending", confidence=None, reviewer=None)
    return data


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
