#!/usr/bin/env python3
"""Strict single-shot batch semantic review packet builder, isolated whitelist parser, and repair applier.

Pure Python 3.12 standard library generalization of FIA's audit.py (parse_audit_batch &
ScopeChecks), stripped of financial hardcoding and compatible with Canonical Schema 1.0.0.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

try:
    from .fact_ledger import ALLOWED_EVIDENCE_STATES, build_sentence_whitelists
    from .normalize import VerificationReport, atomic_write_json, canonical_json, loads_json_strict, read_json_strict
    from .repair import append_modification, apply_replace_span, disclose_uncertainty
except ImportError:
    from fact_ledger import ALLOWED_EVIDENCE_STATES, build_sentence_whitelists
    from normalize import VerificationReport, atomic_write_json, canonical_json, loads_json_strict, read_json_strict
    from repair import append_modification, apply_replace_span, disclose_uncertainty

ALLOWED_QUALIFIER_VERDICTS: frozenset[str] = frozenset({
    "RETAINED",
    "DROPPED",
    "SCOPE_CHANGED",
    "NOT_APPLICABLE",
})

ALLOWED_SUGGESTED_ACTIONS: frozenset[str] = frozenset({
    "REPLACE_SPAN",
    "DISCLOSE_UNCERTAINTY",
    "RECLASSIFY",
})

_HIGH_RISK_FLAGS: frozenset[str] = frozenset({"QUALIFIER_RISK", "CONFLICT_FLAG", "AMBIGUOUS_ALIAS"})


@dataclass(frozen=True)
class ScopeChecks:
    """Explicit 5-dimension scope precondition check record for one claim."""

    subject_ok: bool
    condition_ok: bool
    sample_or_domain_ok: bool
    metric_or_unit_ok: bool
    polarity_ok: bool

    def all_passed(self) -> bool:
        return (
            self.subject_ok
            and self.condition_ok
            and self.sample_or_domain_ok
            and self.metric_or_unit_ok
            and self.polarity_ok
        )


@dataclass(frozen=True)
class ReviewAssessment:
    """Validated batch review assessment for one addressable claim."""

    claim_id: str
    evidence_status: str
    qualifier_verdict: str
    evidence_ids: tuple[str, ...]
    coverage_note: str
    scope_checks: ScopeChecks
    suggested_action: str | None = None
    replacement_text: str | None = None
    missing_evidence_item: str | None = None
    missing_scope: str | None = None


@dataclass(frozen=True)
class ReviewBatchResult:
    """Strict review_batch.v1 envelope with explicit legacy degradation and failure state."""

    schema_version: str = "review_batch.v1"
    status: str = "ok"  # "ok" | "degraded_legacy" | "failed"
    assessments: tuple[ReviewAssessment, ...] = ()
    legacy_warnings: tuple[str, ...] = ()
    failure_reason: str | None = None


def _risk_locations(report: VerificationReport | None) -> set[str]:
    if report is None:
        return set()
    return {issue.location for issue in (*report.risks, *report.blocking_errors)}


def build_review_packet(
    record: Mapping[str, Any],
    report: VerificationReport | None = None,
    *,
    only_high_risk: bool = True,
    limit: int | None = None,
) -> dict[str, Any]:
    """Assemble a priority-ordered batch semantic review packet with isolated per-claim whitelists."""
    whitelists = build_sentence_whitelists(record)
    fact_map = {
        str(f["fact_id"]): f
        for f in (record.get("fact_ledger") or [])
        if isinstance(f, Mapping) and f.get("fact_id")
    }
    anchor_map = {
        str(a["anchor_id"]): a
        for a in (record.get("anchors") or [])
        if isinstance(a, Mapping) and a.get("anchor_id")
    }
    risk_locs = _risk_locations(report)

    candidates: list[tuple[int, dict[str, Any]]] = []
    selected_ki_ids: set[str] = set()

    for idx, item in enumerate(record.get("knowledge_items") or []):
        if not isinstance(item, Mapping) or not item.get("item_id"):
            continue
        iid = str(item["item_id"])
        flags = set(item.get("flags") or [])
        loc = f"knowledge_items[{idx}]"
        is_flagged = bool(flags & _HIGH_RISK_FLAGS) or (loc in risk_locs)
        is_pending = (item.get("review") or {}).get("semantic_status") == "pending"
        if (item.get("review") or {}).get("semantic_status") in ("human_confirmed", "model_checked"):
            continue
        if only_high_risk and not is_flagged:
            continue
        if not only_high_risk and not (is_flagged or is_pending):
            continue

        selected_ki_ids.add(iid)
        prio = 0
        if "CONFLICT_FLAG" in flags:
            prio += 100
        if "QUALIFIER_RISK" in flags or loc in risk_locs:
            prio += 80
        if "AMBIGUOUS_ALIAS" in flags:
            prio += 60

        expected_quals: list[Mapping[str, Any]] = []
        for fid in item.get("fact_ids") or []:
            if fid in fact_map:
                expected_quals.extend(q for q in (fact_map[fid].get("qualifiers") or []) if isinstance(q, Mapping))

        candidates.append((
            prio,
            {
                "claim_id": iid,
                "claim_kind": "knowledge_item",
                "paper_id": item.get("paper_id"),
                "statement_zh": item.get("statement_zh"),
                "statement_original": item.get("statement_original"),
                "flags": sorted(flags),
                "current_evidence_status": item.get("evidence_status"),
                "expected_qualifiers": expected_quals,
                "allowed_evidence_ids": sorted(whitelists.get(iid, frozenset())),
            },
        ))

    for p_idx, card in enumerate(record.get("paper_cards") or []):
        if not isinstance(card, Mapping):
            continue
        pid = str(card.get("paper_id") or "")
        comp = card.get("comparison")
        if not isinstance(comp, Mapping):
            continue
        for c_idx, finding in enumerate(comp.get("core_findings") or []):
            if not isinstance(finding, Mapping):
                continue
            cid = f"comparison:{pid}:core_findings:{c_idx}"
            loc = f"paper_cards[{p_idx}].comparison.core_findings[{c_idx}]"
            linked_kids = [str(k) for k in (finding.get("knowledge_item_ids") or [])]
            is_risky = (loc in risk_locs) or any(k in selected_ki_ids for k in linked_kids)
            if (finding.get("review") or {}).get("semantic_status") in ("human_confirmed", "model_checked"):
                continue
            if only_high_risk and not is_risky:
                continue
            if not only_high_risk and not (is_risky or (finding.get("review") or {}).get("semantic_status") == "pending"):
                continue

            candidates.append((
                90,
                {
                    "claim_id": cid,
                    "claim_kind": "core_finding",
                    "paper_id": pid,
                    "statement_zh": finding.get("text"),
                    "statement_original": None,
                    "flags": ["CORE_FINDING_RISK"] if loc in risk_locs else [],
                    "current_evidence_status": None,
                    "expected_qualifiers": [],
                    "allowed_evidence_ids": sorted(whitelists.get(cid, frozenset())),
                },
            ))

    candidates.sort(key=lambda pair: -pair[0])
    if limit is not None and limit < 1:
        raise ValueError("Review limit must be positive")
    ordered_claims = [c for _, c in candidates[:limit]]
    referenced_ids = {eid for c in ordered_claims for eid in c["allowed_evidence_ids"]}

    return {
        "schema_version": "review_packet.v1",
        "record_sha256": hashlib.sha256(canonical_json(record).encode("utf-8")).hexdigest(),
        "only_high_risk": only_high_risk,
        "limit": limit,
        "remaining": len(candidates) - len(ordered_claims),
        "expected_claim_ids": [c["claim_id"] for c in ordered_claims],
        "whitelists": {c["claim_id"]: c["allowed_evidence_ids"] for c in ordered_claims},
        "claims": ordered_claims,
        "facts": [f for fid, f in fact_map.items() if fid in referenced_ids],
        "anchors": [a for aid, a in anchor_map.items() if aid in referenced_ids],
    }


def _is_valid_legacy_envelope(data: Mapping[str, Any]) -> bool:
    return set(data.keys()) == {"issues"} and isinstance(data.get("issues"), list) and all(
        isinstance(x, str) for x in data["issues"]
    )


def parse_review_batch(
    raw: object,
    *,
    expected_claim_ids: frozenset[str],
    whitelists: Mapping[str, frozenset[str]],
) -> ReviewBatchResult:
    """Strictly parse and validate a review_batch.v1 response against isolated claim whitelists."""
    if isinstance(raw, str):
        try:
            parsed: object = loads_json_strict(raw)
        except ValueError as exc:
            return ReviewBatchResult(status="failed", failure_reason=f"corrupted_json:{exc}")
    elif isinstance(raw, Mapping):
        parsed = dict(raw)
    else:
        return ReviewBatchResult(status="failed", failure_reason=f"unexpected_type:{type(raw).__name__}")

    if not isinstance(parsed, Mapping):
        return ReviewBatchResult(status="failed", failure_reason="not_json_object")

    if _is_valid_legacy_envelope(parsed):
        return ReviewBatchResult(
            status="degraded_legacy",
            legacy_warnings=tuple(str(w) for w in parsed["issues"]),
            failure_reason="legacy_envelope_received",
        )

    if "issues" in parsed and "assessments" not in parsed:
        return ReviewBatchResult(status="failed", failure_reason="corrupted_legacy_envelope")

    if parsed.get("schema_version") != "review_batch.v1":
        return ReviewBatchResult(status="failed", failure_reason=f"invalid_schema_version:{parsed.get('schema_version')!r}")

    if parsed.get("status") != "ok":
        return ReviewBatchResult(status="failed", failure_reason=str(parsed.get("failure_reason") or f"non_ok_status:{parsed.get('status')}"))

    raw_assessments = parsed.get("assessments")
    if not isinstance(raw_assessments, list):
        return ReviewBatchResult(status="failed", failure_reason="assessments_not_list")

    seen_ids: list[str] = []
    validated: list[ReviewAssessment] = []

    for idx, item in enumerate(raw_assessments):
        if not isinstance(item, Mapping):
            return ReviewBatchResult(status="failed", failure_reason=f"assessment_not_object:{idx}")
        cid = item.get("claim_id")
        if not isinstance(cid, str) or not cid.strip():
            return ReviewBatchResult(status="failed", failure_reason=f"invalid_claim_id:{idx}")
        seen_ids.append(cid)

        ev_status = item.get("evidence_status")
        if not isinstance(ev_status, str) or ev_status not in ALLOWED_EVIDENCE_STATES:
            return ReviewBatchResult(status="failed", failure_reason=f"invalid_evidence_status:{cid}:{ev_status!r}")

        q_verdict = item.get("qualifier_verdict")
        if not isinstance(q_verdict, str) or q_verdict not in ALLOWED_QUALIFIER_VERDICTS:
            return ReviewBatchResult(status="failed", failure_reason=f"invalid_qualifier_verdict:{cid}:{q_verdict!r}")

        note = item.get("coverage_note")
        if not isinstance(note, str) or not note.strip():
            return ReviewBatchResult(status="failed", failure_reason=f"blank_coverage_note:{cid}")

        sc_raw = item.get("scope_checks")
        if not isinstance(sc_raw, Mapping):
            return ReviewBatchResult(status="failed", failure_reason=f"missing_scope_checks:{cid}")
        sc_keys = ("subject_ok", "condition_ok", "sample_or_domain_ok", "metric_or_unit_ok", "polarity_ok")
        if any(not isinstance(sc_raw.get(k), bool) for k in sc_keys):
            return ReviewBatchResult(status="failed", failure_reason=f"invalid_scope_checks:{cid}")
        sc = ScopeChecks(
            subject_ok=bool(sc_raw["subject_ok"]),
            condition_ok=bool(sc_raw["condition_ok"]),
            sample_or_domain_ok=bool(sc_raw["sample_or_domain_ok"]),
            metric_or_unit_ok=bool(sc_raw["metric_or_unit_ok"]),
            polarity_ok=bool(sc_raw["polarity_ok"]),
        )

        ev_ids_raw = item.get("evidence_ids")
        if not isinstance(ev_ids_raw, list) or any(not isinstance(e, str) or not e.strip() for e in ev_ids_raw):
            return ReviewBatchResult(status="failed", failure_reason=f"invalid_evidence_ids:{cid}")
        ev_ids = tuple(ev_ids_raw)

        allowed = whitelists.get(cid, frozenset())
        unrelated = sorted(set(ev_ids) - allowed)
        if unrelated:
            return ReviewBatchResult(status="failed", failure_reason=f"unrelated_evidence:{cid}:{','.join(unrelated)}")

        if ev_status in ("SUPPORTED", "CONTRADICTED") and not ev_ids:
            return ReviewBatchResult(status="failed", failure_reason=f"missing_evidence_anchor:{cid}:{ev_status}")

        if ev_status == "SUPPORTED" and not sc.all_passed():
            return ReviewBatchResult(status="failed", failure_reason=f"supported_contradicts_failed_scope_check:{cid}")

        if ev_status == "SUPPORTED" and q_verdict in ("DROPPED", "SCOPE_CHANGED"):
            return ReviewBatchResult(status="failed", failure_reason=f"supported_with_dropped_qualifier:{cid}:{q_verdict}")

        action = item.get("suggested_action")
        if action is not None and (not isinstance(action, str) or action not in ALLOWED_SUGGESTED_ACTIONS):
            return ReviewBatchResult(status="failed", failure_reason=f"invalid_suggested_action:{cid}:{action!r}")
        if action == "DISCLOSE_UNCERTAINTY" and ev_status == "SUPPORTED":
            return ReviewBatchResult(status="failed", failure_reason=f"disclose_uncertainty_on_supported:{cid}")

        if action == "REPLACE_SPAN" and (not isinstance(item.get("replacement_text"), str)
                                         or not item["replacement_text"].strip()):
            return ReviewBatchResult(status="failed", failure_reason=f"missing_replacement:{cid}")
        if cid.startswith("comparison:") and (action == "RECLASSIFY" or (
            ev_status != "SUPPORTED" and action != "DISCLOSE_UNCERTAINTY"
        )):
            return ReviewBatchResult(status="failed", failure_reason=f"finding_requires_disclosure:{cid}")
        validated.append(
            ReviewAssessment(
                claim_id=cid,
                evidence_status=str(ev_status),
                qualifier_verdict=str(q_verdict),
                evidence_ids=ev_ids,
                coverage_note=note.strip(),
                scope_checks=sc,
                suggested_action=action,
                replacement_text=str(item["replacement_text"]) if item.get("replacement_text") is not None else None,
                missing_evidence_item=str(item["missing_evidence_item"]) if item.get("missing_evidence_item") is not None else None,
                missing_scope=str(item["missing_scope"]) if item.get("missing_scope") is not None else None,
            )
        )

    if len(seen_ids) != len(set(seen_ids)):
        dups = sorted({c for c in seen_ids if seen_ids.count(c) > 1})
        return ReviewBatchResult(status="failed", failure_reason=f"duplicate_claim_ids:{','.join(dups)}")

    seen_set = frozenset(seen_ids)
    missing = sorted(expected_claim_ids - seen_set)
    if missing:
        return ReviewBatchResult(status="failed", failure_reason=f"missing_expected_claims:{','.join(missing)}")
    unexpected = sorted(seen_set - expected_claim_ids)
    if unexpected:
        return ReviewBatchResult(status="failed", failure_reason=f"unexpected_claim_ids:{','.join(unexpected)}")

    return ReviewBatchResult(schema_version="review_batch.v1", status="ok", assessments=tuple(validated))


def apply_review_batch(record: Mapping[str, Any], batch: ReviewBatchResult) -> dict[str, Any]:
    """Apply validated batch review verdicts and localized repairs without deleting core conclusions."""
    if batch.status != "ok":
        raise ValueError(f"Cannot apply non-ok review batch (status={batch.status}, reason={batch.failure_reason})")

    updated = copy.deepcopy(dict(record))
    fact_map = {
        str(f["fact_id"]): f
        for f in (updated.get("fact_ledger") or [])
        if isinstance(f, Mapping) and f.get("fact_id")
    }
    ki_by_id = {
        str(k["item_id"]): k
        for k in (updated.get("knowledge_items") or [])
        if isinstance(k, dict) and k.get("item_id")
    }

    actual_anchors = {a["anchor_id"] for a in updated.get("anchors", [])}
    mod_seq = len(updated.get("modifications") or []) + 1
    unc_seq = len(updated.get("uncertainties") or []) + 1

    for ass in batch.assessments:
        if ass.claim_id in ki_by_id:
            ki = ki_by_id[ass.claim_id]
            ki["review"] = {
                "machine_status": (ki.get("review") or {}).get("machine_status", "pass"),
                "semantic_status": "model_checked",
                "confidence": None,
                "reviewer": "batch_model_review",
            }
            anchor_refs = [eid for eid in ass.evidence_ids if eid in actual_anchors]
            if not anchor_refs:
                anchor_refs = list(ki.get("anchor_ids") or [])

            if ass.suggested_action == "REPLACE_SPAN" and ass.replacement_text:
                restored = list(ki.get("qualifiers") or [])
                if not restored:
                    for fid in ki.get("fact_ids") or []:
                        if fid in fact_map:
                            restored.extend(copy.deepcopy(q) for q in (fact_map[fid].get("qualifiers") or []))
                apply_replace_span(
                    updated,
                    ass.claim_id,
                    ass.replacement_text,
                    modification_id=f"mod:batch:{mod_seq}",
                    reason=ass.coverage_note,
                    anchor_ids=anchor_refs,
                    restored_qualifiers=restored or None,
                )
                mod_seq += 1
                ki["evidence_status"] = ass.evidence_status
            elif ass.suggested_action == "DISCLOSE_UNCERTAINTY":
                unc_id = f"unc:batch:{unc_seq}"
                unc_seq += 1
                disclose_uncertainty(
                    updated,
                    uncertainty_id=unc_id,
                    scope="knowledge_item",
                    code="BATCH_REVIEW_UNCERTAINTY",
                    message=ass.coverage_note,
                    severity="warning",
                    affected_ids=[ass.claim_id],
                    modification_id=f"mod:batch:{mod_seq}",
                )
                mod_seq += 1
                ki.setdefault("uncertainty_ids", [])
                if unc_id not in ki["uncertainty_ids"]:
                    ki["uncertainty_ids"].append(unc_id)
                ki["evidence_status"] = ass.evidence_status
            elif ass.evidence_status != ki.get("evidence_status") or ass.suggested_action == "RECLASSIFY":
                old_status = str(ki.get("evidence_status") or "")
                ki["evidence_status"] = ass.evidence_status
                append_modification(
                    updated,
                    modification_id=f"mod:batch:{mod_seq}",
                    target_id=ass.claim_id,
                    operation="RECLASSIFY",
                    before=old_status,
                    after=ass.evidence_status,
                    reason=ass.coverage_note,
                    anchor_ids=anchor_refs,
                )
                mod_seq += 1
            continue

        # Handle PaperCard comparison.core_findings claim IDs ("comparison:<paper_id>:core_findings:<idx>")
        if ass.claim_id.startswith("comparison:") and ":core_findings:" in ass.claim_id:
            pid, _, idx_str = ass.claim_id.removeprefix("comparison:").rpartition(":core_findings:")
            c_idx = int(idx_str)
            for card in updated.get("paper_cards") or []:
                if not isinstance(card, dict) or card.get("paper_id") != pid:
                    continue
                findings = (card.get("comparison") or {}).get("core_findings") or []
                if 0 <= c_idx < len(findings) and isinstance(findings[c_idx], dict):
                    entry = findings[c_idx]
                    entry["review"] = {
                        "machine_status": (entry.get("review") or {}).get("machine_status", "pass"),
                        "semantic_status": "model_checked",
                        "confidence": None,
                        "reviewer": "batch_model_review",
                    }
                    if ass.suggested_action == "DISCLOSE_UNCERTAINTY":
                        disclose_uncertainty(
                            updated, uncertainty_id=f"unc:batch:{unc_seq}", scope="knowledge_item" if entry.get("knowledge_item_ids") else "run",
                            code="BATCH_REVIEW_UNCERTAINTY", message=f"{ass.claim_id}: {ass.coverage_note}",
                            severity="warning", affected_ids=entry.get("knowledge_item_ids") or [pid],
                            modification_id=f"mod:batch:{mod_seq}",
                        )
                        entry["text"] = f"证据待核实（{ass.coverage_note}）：" + entry["text"]
                        unc_seq += 1
                        mod_seq += 1
                    elif ass.suggested_action == "REPLACE_SPAN" and ass.replacement_text:
                        old_txt = str(entry.get("text") or "")
                        entry["text"] = ass.replacement_text
                        linked_kids = entry.get("knowledge_item_ids") or []
                        target = str(linked_kids[0]) if linked_kids else pid
                        append_modification(
                            updated,
                            modification_id=f"mod:batch:{mod_seq}",
                            target_id=target,
                            operation="REPLACE_SPAN",
                            before=old_txt,
                            after=ass.replacement_text,
                            reason=ass.coverage_note,
                            anchor_ids=[eid for eid in ass.evidence_ids if eid in actual_anchors],
                        )
                        mod_seq += 1

    return updated


def _main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build or apply strict single-shot semantic review batches.")
    parser.add_argument("--build-packet", action="store_true", help="Build a review_packet.v1 JSON from --result.")
    parser.add_argument("--apply-batch", action="store_true", help="Validate and apply --batch JSON using --packet.")
    parser.add_argument("--result", required=True, metavar="FILE", help="Canonical Schema 1.0.0 record JSON.")
    parser.add_argument("--packet", metavar="FILE", help="Review packet JSON (for --apply-batch).")
    parser.add_argument("--batch", metavar="FILE", help="Model review_batch.v1 response JSON (for --apply-batch).")
    parser.add_argument("--out", metavar="FILE", help="Output file path (atomic UTF-8 JSON write).")
    parser.add_argument("--limit", type=int, default=12, help="Cap claims per packet. Rebuild for remaining claims.")
    parser.add_argument("--all-pending", action="store_true", help="Include all semantic_status=pending claims, not only high-risk.")
    parser.add_argument("--json", action="store_true", help="Print output/status JSON to stdout.")

    args = parser.parse_args(argv)
    record = read_json_strict(args.result)

    try:
        from .verify_notes import verify_notes_bundle
    except ImportError:
        from verify_notes import verify_notes_bundle
    report = verify_notes_bundle(record)
    if any(e.code.startswith("SCHEMA_") for e in report.blocking_errors):
        raise ValueError("Fix structural errors before semantic review")
    if args.build_packet:
        packet = build_review_packet(record, report, only_high_risk=not args.all_pending, limit=args.limit)
        if args.out:
            atomic_write_json(args.out, packet)
        if args.json or not args.out:
            print(json.dumps(packet, ensure_ascii=False, indent=2))
        return 0

    if args.apply_batch:
        if not args.packet or not args.batch:
            print(json.dumps({"ok": False, "error": "--apply-batch requires --packet and --batch."}), file=sys.stderr)
            return 2
        packet = read_json_strict(args.packet)
        current = build_review_packet(record, report, only_high_risk=packet["only_high_risk"], limit=packet["limit"])
        if packet != current:
            raise ValueError("Stale or altered review packet. Rebuild from current record.")
        batch_raw_text = Path(args.batch).read_text(encoding="utf-8")
        expected = frozenset(str(cid) for cid in (packet.get("expected_claim_ids") or []))
        whitelists = {
            str(cid): frozenset(str(eid) for eid in eids)
            for cid, eids in (packet.get("whitelists") or {}).items()
        }
        res = parse_review_batch(batch_raw_text, expected_claim_ids=expected, whitelists=whitelists)
        if res.status != "ok":
            print(json.dumps({"ok": False, "status": res.status, "failure_reason": res.failure_reason, "legacy_warnings": list(res.legacy_warnings)}, ensure_ascii=False, indent=2))
            return 1
        updated = apply_review_batch(record, res)
        post = verify_notes_bundle(updated)
        before = {(e.code, e.location) for e in report.blocking_errors}
        after = {(e.code, e.location) for e in post.blocking_errors}
        if after - before or (after and after == before):
            raise ValueError(f"Review did not safely resolve blockers: {sorted(after)}")
        if args.out:
            atomic_write_json(args.out, updated)
        if args.json or not args.out:
            print(json.dumps({"ok": True, "applied_count": len(res.assessments), "out": args.out}, ensure_ascii=False, indent=2))
        return 0

    parser.print_help()
    return 2


def main(argv: Sequence[str] | None = None) -> int:
    try:
        return _main(argv)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
