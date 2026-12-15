"""Shared Fact Ledger, isolated sentence evidence whitelists, alias hygiene, conflict flagging, and 4-state invariants."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

try:
    from .normalize import (
        VerificationReport,
        decimal_interval_compatible,
        find_graph_cycles,
        intervals_compatible,
        is_percent_like,
        normalize_text,
        normalize_unit,
        parse_decimal,
        term_occurs_in_text,
        ulp_interval,
    )
except ImportError:
    from normalize import (
        VerificationReport,
        decimal_interval_compatible,
        find_graph_cycles,
        intervals_compatible,
        is_percent_like,
        normalize_text,
        normalize_unit,
        parse_decimal,
        term_occurs_in_text,
        ulp_interval,
    )

ALLOWED_EVIDENCE_STATES: frozenset[str] = frozenset({
    "SUPPORTED",
    "CONTRADICTED",
    "PLAUSIBLE_UNSTATED",
    "INSUFFICIENT_EVIDENCE",
})

ALLOWED_EVIDENCE_TYPES: frozenset[str] = frozenset({
    "DIRECT_EXPERIMENT",
    "THEORETICAL_DERIVATION",
    "INDIRECT_CITATION",
    "AUTHOR_SPECULATION",
    "AUTHOR_REPORTED_TEXT",
    "SYSTEM_INFERENCE",
})


def _fact_is_exact(fact: Mapping[str, Any]) -> bool:
    """Return True if a Fact explicitly marks EXACT_VALUE (e.g., exact discrete sample count)."""
    return "EXACT_VALUE" in (fact.get("flags") or ())


def build_sentence_whitelists(record: Mapping[str, Any]) -> dict[str, frozenset[str]]:
    """Construct isolated allowed evidence ID sets per KnowledgeItem and PaperCard LinkedText claim."""
    whitelists: dict[str, frozenset[str]] = {}
    ki_evidence: dict[str, set[str]] = {}
    facts = {f.get("fact_id"): f for f in record.get("fact_ledger", []) if isinstance(f, Mapping)}

    for item in record.get("knowledge_items") or []:
        if not isinstance(item, Mapping) or not item.get("item_id"):
            continue
        iid = str(item["item_id"])
        allowed = {str(x) for x in (item.get("fact_ids") or [])} | {str(x) for x in (item.get("anchor_ids") or [])}
        for obj in [item, *(facts.get(fid, {}) for fid in item.get("fact_ids", []))]:
            allowed.update(obj.get("anchor_ids", []))
            for qual in obj.get("qualifiers", []):
                allowed.update(qual.get("anchor_ids", []))
        whitelists[iid] = frozenset(allowed)
        ki_evidence[iid] = allowed

    for card in record.get("paper_cards") or []:
        if not isinstance(card, Mapping):
            continue
        pid = str(card.get("paper_id") or "")
        comp = card.get("comparison")
        if not isinstance(comp, Mapping):
            continue
        for dim, entries in comp.items():
            if not isinstance(entries, list):
                continue
            for idx, entry in enumerate(entries):
                if not isinstance(entry, Mapping):
                    continue
                claim_id = f"comparison:{pid}:{dim}:{idx}"
                allowed: set[str] = set()
                for kid in entry.get("knowledge_item_ids") or []:
                    allowed.add(str(kid))
                    allowed.update(ki_evidence.get(str(kid), set()))
                whitelists[claim_id] = frozenset(allowed)
    return whitelists


def verify_sentence_whitelists(
    claims_audit: Sequence[Mapping[str, Any]],
    whitelists: Mapping[str, frozenset[str]],
    report: VerificationReport,
) -> None:
    """Reject cross-sentence evidence borrowing when an audit entry cites evidence outside its isolated whitelist."""
    for idx, entry in enumerate(claims_audit):
        if not isinstance(entry, Mapping):
            continue
        cid = str(entry.get("claim_id") or f"idx_{idx}")
        allowed = whitelists.get(cid)
        if allowed is None:
            report.add_error("UNKNOWN_AUDIT_CLAIM", f"audit:{cid}", f"Audit claim_id '{cid}' not found in whitelists.")
            continue
        cited = {str(x) for x in (entry.get("evidence_ids") or [])}
        borrowed = sorted(cited - allowed)
        if borrowed:
            report.add_error(
                "CROSS_SENTENCE_EVIDENCE_BORROWING",
                f"audit:{cid}",
                f"Claim '{cid}' borrows evidence IDs outside its isolated whitelist: {borrowed}.",
                suggested_action="REPLACE_SPAN",
            )


def _check_cross_object_id_uniqueness(record: Mapping[str, Any], report: VerificationReport) -> set[str]:
    """Enforce global ID uniqueness across sources, paper_cards, sections, limitations, aliases, items, facts, anchors, uncertainties, modifications."""
    seen: dict[str, str] = {}
    all_ids: set[str] = set()
    if record.get("case_id"):
        all_ids.add(str(record["case_id"]))

    def register(obj_id: Any, kind: str, loc: str) -> None:
        if not obj_id:
            return
        sid = str(obj_id)
        all_ids.add(sid)
        if sid in seen and seen[sid] != kind:
            report.add_error("DUPLICATE_ID", loc, f"ID '{sid}' collides across '{seen[sid]}' and '{kind}'.")
        elif sid in seen:
            # Same-kind duplicates are handled cleanly here too
            report.add_error("DUPLICATE_ID", loc, f"Duplicate {kind} ID '{sid}'.")
        else:
            seen[sid] = kind

    for i, s in enumerate(record.get("sources") or []):
        if isinstance(s, Mapping):
            register(s.get("source_id"), "source", f"sources[{i}]")
    for p_i, card in enumerate(record.get("paper_cards") or []):
        if not isinstance(card, Mapping):
            continue
        register(card.get("paper_id"), "paper", f"paper_cards[{p_i}]")
        for s_i, sec in enumerate(card.get("native_sections") or []):
            if isinstance(sec, Mapping):
                register(sec.get("section_id"), "section", f"paper_cards[{p_i}].native_sections[{s_i}]")
        for l_i, lim in enumerate(card.get("limitations") or []):
            if isinstance(lim, Mapping):
                register(lim.get("limitation_id"), "limitation", f"paper_cards[{p_i}].limitations[{l_i}]")
        for a_i, al in enumerate(card.get("alias_map") or []):
            if isinstance(al, Mapping):
                register(al.get("alias_id"), "alias", f"paper_cards[{p_i}].alias_map[{a_i}]")
    for i, item in enumerate(record.get("knowledge_items") or []):
        if isinstance(item, Mapping):
            register(item.get("item_id"), "knowledge_item", f"knowledge_items[{i}]")
    for i, fact in enumerate(record.get("fact_ledger") or []):
        if isinstance(fact, Mapping):
            register(fact.get("fact_id"), "fact", f"fact_ledger[{i}]")
    for i, anc in enumerate(record.get("anchors") or []):
        if isinstance(anc, Mapping):
            register(anc.get("anchor_id"), "anchor", f"anchors[{i}]")
    for i, unc in enumerate(record.get("uncertainties") or []):
        if isinstance(unc, Mapping):
            register(unc.get("uncertainty_id"), "uncertainty", f"uncertainties[{i}]")
    for i, mod in enumerate(record.get("modifications") or []):
        if isinstance(mod, Mapping):
            register(mod.get("modification_id"), "modification", f"modifications[{i}]")

    return all_ids


def verify_fact_ledger_and_aliases(
    record: Mapping[str, Any],
    anchor_map: Mapping[str, Mapping[str, Any]],
    paper_ids: frozenset[str],
    report: VerificationReport,
) -> tuple[dict[str, Mapping[str, Any]], dict[str, Mapping[str, Any]], frozenset[str]]:
    """Validate Fact Ledger, four-state invariants, Decimal conflicts, alias hygiene, and KnowledgeItems."""
    all_object_ids = _check_cross_object_id_uniqueness(record, report)
    root_status = record.get("status")

    allowed_sources = {card.get("paper_id"): set(card.get("source_ids", []))
                       for card in record.get("paper_cards", []) if isinstance(card, Mapping)}

    def check_owner(obj, pid, location):
        for aid in obj.get("anchor_ids", []):
            if aid in anchor_map and anchor_map[aid].get("source_id") not in allowed_sources.get(pid, set()):
                report.add_error("CROSS_PAPER_EVIDENCE", location, f"Anchor {aid} is outside paper {pid}.")
        for qual in obj.get("qualifiers", []):
            check_owner(qual, pid, location + ".qualifiers")

    for card in record.get("paper_cards", []):
        pid = card.get("paper_id")
        for kind in ("native_sections", "alias_map", "limitations"):
            for obj in card.get(kind, []):
                check_owner(obj, pid, f"{pid}.{kind}")
                for role in obj.get("argument_roles", []):
                    check_owner(role, pid, f"{pid}.argument_roles")

    uncertainty_ids: set[str] = set()
    uncertainty_affected: set[str] = set()
    for idx, unc in enumerate(record.get("uncertainties") or []):
        if not isinstance(unc, Mapping):
            continue
        uid = str(unc.get("uncertainty_id") or "")
        if uid:
            uncertainty_ids.add(uid)
        for aff in unc.get("affected_ids") or []:
            if aff not in all_object_ids:
                report.add_error("DANGLING_REFERENCE", f"uncertainties[{idx}]", f"affected_id '{aff}' does not exist.")
            else:
                uncertainty_affected.add(str(aff))

    # Index facts
    fact_map: dict[str, Mapping[str, Any]] = {}
    for idx, fact in enumerate(record.get("fact_ledger") or []):
        if not isinstance(fact, Mapping):
            continue
        fid = str(fact.get("fact_id") or "")
        loc = f"fact:{fid or idx}"
        if fid and fid not in fact_map:
            fact_map[fid] = fact

        pid = fact.get("paper_id")
        check_owner(fact, pid, loc)
        if pid not in paper_ids:
            report.add_error("DANGLING_REFERENCE", loc, f"Fact references unknown paper_id '{pid}'.")

        aids = [str(a) for a in (fact.get("anchor_ids") or [])]
        for aid in aids:
            if aid not in anchor_map:
                report.add_error("DANGLING_REFERENCE", loc, f"Fact references unknown anchor_id '{aid}'.")
        for q_idx, qual in enumerate(fact.get("qualifiers") or []):
            if isinstance(qual, Mapping):
                for aid in qual.get("anchor_ids") or []:
                    if aid not in anchor_map:
                        report.add_error("DANGLING_REFERENCE", f"{loc}.qualifiers[{q_idx}]", f"Unknown anchor_id '{aid}'.")

        ev_status = fact.get("evidence_status")
        if ev_status == "SUPPORTED":
            for qual in fact.get("qualifiers", []):
                if any(anchor_map.get(a, {}).get("anchor_status") != "unique" for a in qual.get("anchor_ids", [])):
                    report.add_error("NON_UNIQUE_ANCHOR_FOR_SUPPORTED", loc, "Check qualifier evidence.", "REANCHOR")
            if not aids:
                report.add_error("UNANCHORED_SUPPORTED_CLAIM", loc, "Fact marked SUPPORTED requires >= 1 anchor_id.", suggested_action="REANCHOR")
            elif any(anchor_map.get(a, {}).get("anchor_status") != "unique" for a in aids if a in anchor_map):
                report.add_error(
                    "NON_UNIQUE_ANCHOR_FOR_SUPPORTED",
                    loc,
                    "Fact marked SUPPORTED cannot rely on 'ambiguous' or 'unbound' anchors.",
                    suggested_action="REANCHOR",
                )
        elif ev_status == "CONTRADICTED" and not aids:
            report.add_error("UNANCHORED_CONTRADICTED_CLAIM", loc, "Fact marked CONTRADICTED requires >= 1 anchor_id.")

    # Validate PaperCard alias_map FIRST so Fact conflict & KnowledgeItem checks are alias-aware
    ambiguous_surfaces_by_paper: dict[str, set[str]] = {}
    surface_to_canon_by_paper: dict[str, dict[str, str]] = {}
    for p_idx, card in enumerate(record.get("paper_cards") or []):
        if not isinstance(card, Mapping):
            continue
        pid = str(card.get("paper_id") or "")
        aliases = card.get("alias_map") or []
        surface_targets: dict[str, set[str]] = {}
        edges: dict[str, set[str]] = {}
        canon_entries: list[tuple[str, str]] = []
        for a_idx, al in enumerate(aliases):
            if not isinstance(al, Mapping):
                continue
            a_loc = f"paper_cards[{p_idx}].alias_map[{a_idx}]"
            for aid in al.get("anchor_ids") or []:
                if aid not in anchor_map:
                    report.add_error("DANGLING_REFERENCE", a_loc, f"Alias references unknown anchor_id '{aid}'.")
            surf = normalize_text(str(al.get("surface") or ""))
            cform = normalize_text(str(al.get("canonical_form") or ""))
            cid = normalize_text(str(al.get("canonical_id") or ""))
            canon_target = cform or cid
            if al.get("scope") != "paper_local" or al.get("status") == "candidate":
                continue
            if surf and cform and surf != cform:
                edges.setdefault(surf, set()).add(cform)
            if surf and canon_target:
                surface_targets.setdefault(surf, set()).add(cid or cform)
                canon_entries.append((surf, canon_target))
                if cform:
                    canon_entries.append((cform, canon_target))
            if al.get("status") == "ambiguous" and surf:
                ambiguous_surfaces_by_paper.setdefault(pid, set()).add(surf)

        for cyc in find_graph_cycles(edges):
            report.add_error(
                "ALIAS_CYCLE",
                f"paper_cards[{p_idx}].alias_map",
                f"Cycle detected in alias_map: {' -> '.join(cyc)}.",
            )

        for surf, targets in surface_targets.items():
            if len(targets) > 1:
                ambiguous_surfaces_by_paper.setdefault(pid, set()).add(surf)

        ambig_set = ambiguous_surfaces_by_paper.get(pid, set())
        for term, target in canon_entries:
            if term not in ambig_set:
                surface_to_canon_by_paper.setdefault(pid, {})[term] = target

    def canonicalize_term(paper_id: str, raw_term: str) -> str:
        norm_t = normalize_text(raw_term)
        return surface_to_canon_by_paper.get(paper_id, {}).get(norm_t, norm_t)

    # Index KnowledgeItems
    ki_map: dict[str, Mapping[str, Any]] = {}
    for idx, item in enumerate(record.get("knowledge_items") or []):
        if isinstance(item, Mapping) and item.get("item_id"):
            iid = str(item["item_id"])
            if iid not in ki_map:
                ki_map[iid] = item

    # Track which facts are referenced by CONFLICT_FLAG KnowledgeItems
    conflict_flagged_facts: set[str] = set()
    for item in ki_map.values():
        if "CONFLICT_FLAG" in (item.get("flags") or []):
            conflict_flagged_facts.update(str(f) for f in (item.get("fact_ids") or []))

    # Group Facts by both canonical_key and alias-normalized (subject, predicate, qualifiers)
    fact_groups: dict[tuple[str, str], list[tuple[str, Mapping[str, Any]]]] = {}
    for fid, fact in fact_map.items():
        pid = str(fact.get("paper_id") or "")
        subj = canonicalize_term(pid, str(fact.get("subject") or ""))
        pred = normalize_text(str(fact.get("predicate") or ""))
        quals = "|".join(sorted(normalize_text(str(q.get("text", ""))) for q in (fact.get("qualifiers") or []) if isinstance(q, Mapping)))
        spq_key = f"spq:{subj}|{pred}|{quals}"
        fact_groups.setdefault((pid, spq_key), []).append((fid, fact))
        ck = normalize_text(str(fact.get("canonical_key") or ""))
        if ck:
            fact_groups.setdefault((pid, f"ck:{ck}|{quals}"), []).append((fid, fact))

    conflict_group_anchors: dict[str, set[str]] = {}
    reported_conflict_clusters: set[tuple[str, ...]] = set()
    for (_, _), group in fact_groups.items():
        if len(group) < 2:
            continue
        group_anchors = {str(a) for _, f in group for a in (f.get("anchor_ids") or []) if a in anchor_map}
        for fid, _ in group:
            conflict_group_anchors.setdefault(fid, set()).update(group_anchors)

        def incompatible(left, right):
            a, b = left.get("object", {}), right.get("object", {})
            x, y = a.get("lexical", ""), b.get("lexical", "")
            if parse_decimal(x) is not None and parse_decimal(y) is not None:
                return not decimal_interval_compatible(
                    x, y, claimed_unit=a.get("unit"), source_unit=b.get("unit"),
                    claimed_exact=_fact_is_exact(left), source_exact=_fact_is_exact(right),
                )[0]
            return normalize_text(x) != normalize_text(y)

        # A broad first interval must not mask a conflict between more precise values.
        has_conflict = any(incompatible(left, right) for i, (_, left) in enumerate(group)
                           for _, right in group[i + 1:])
        if has_conflict:
            group_fids = tuple(sorted(fid for fid, _ in group))
            if group_fids in reported_conflict_clusters:
                continue
            reported_conflict_clusters.add(group_fids)
            any_flagged = bool(set(group_fids) & conflict_flagged_facts) or any(
                ("CONFLICT_FLAG" in (f.get("flags") or []))
                or (f.get("evidence_status") in ("CONTRADICTED", "INSUFFICIENT_EVIDENCE"))
                for _, f in group
            )
            if not any_flagged:
                report.add_error(
                    "SILENT_CONFLICT_OVERWRITE",
                    f"fact_ledger:{list(group_fids)}",
                    f"Conflicting facts {list(group_fids)} under same canonical key/subject-predicate-qualifiers lack CONFLICT_FLAG.",
                    suggested_action="DISCLOSE_UNCERTAINTY",
                )

    # Validate Fact CONFLICT_FLAG invariants
    for fid, fact in fact_map.items():
        if "CONFLICT_FLAG" in (fact.get("flags") or []):
            if fact.get("evidence_status") == "SUPPORTED":
                report.add_error("CONFLICT_MARKED_SUPPORTED", f"fact:{fid}", "Conflicting fact cannot have evidence_status='SUPPORTED'.")
            total_aids = set(str(a) for a in (fact.get("anchor_ids") or []) if a in anchor_map) | conflict_group_anchors.get(fid, set())
            if len(total_aids) < 2:
                report.add_error("INVALID_CONFLICT_RECORD", f"fact:{fid}", "CONFLICT_FLAG fact requires >= 2 distinct anchors across conflict pair.")

    # Validate KnowledgeItems: references, 4-state policy, duplicate suppression, ambiguous alias protection
    seen_ki_sigs: dict[tuple[Any, ...], str] = {}
    for idx, item in enumerate(record.get("knowledge_items") or []):
        if not isinstance(item, Mapping):
            continue
        iid = str(item.get("item_id") or f"idx_{idx}")
        loc = f"knowledge_items[{idx}]"
        pid = str(item.get("paper_id") or "")
        if pid not in paper_ids:
            report.add_error("DANGLING_REFERENCE", loc, f"KnowledgeItem references unknown paper_id '{pid}'.")

        check_owner(item, pid, loc)
        fids = [str(f) for f in (item.get("fact_ids") or [])]
        aids = [str(a) for a in (item.get("anchor_ids") or [])]
        for fid in fids:
            if fid not in fact_map:
                report.add_error("DANGLING_REFERENCE", loc, f"KnowledgeItem references unknown fact_id '{fid}'.")
            elif fact_map[fid].get("paper_id") != pid:
                report.add_error("CROSS_PAPER_EVIDENCE", loc, f"Fact {fid} is outside paper {pid}.")
            elif item.get("evidence_status") == "SUPPORTED" and fact_map[fid].get("evidence_status") != "SUPPORTED":
                report.add_error("UNSUPPORTED_DEPENDENCY", loc, f"Fact {fid} does not support this item.")
        for aid in aids:
            if aid not in anchor_map:
                report.add_error("DANGLING_REFERENCE", loc, f"KnowledgeItem references unknown anchor_id '{aid}'.")
        for uid in item.get("uncertainty_ids") or []:
            if uid not in uncertainty_ids:
                report.add_error("DANGLING_REFERENCE", loc, f"KnowledgeItem references unknown uncertainty_id '{uid}'.")
        for q_idx, qual in enumerate(item.get("qualifiers") or []):
            if isinstance(qual, Mapping):
                for aid in qual.get("anchor_ids") or []:
                    if aid not in anchor_map:
                        report.add_error("DANGLING_REFERENCE", f"{loc}.qualifiers[{q_idx}]", f"Unknown anchor_id '{aid}'.")

        has_dup_rel = False
        for rel in item.get("relations") or []:
            if isinstance(rel, Mapping):
                tid = rel.get("target_item_id")
                if tid not in ki_map:
                    report.add_error("DANGLING_REFERENCE", loc, f"Relation target_item_id '{tid}' does not exist.")
                if rel.get("type") == "DUPLICATE_CANDIDATE":
                    has_dup_rel = True

        resolved_aids = list(dict.fromkeys(
            [a for a in aids if a in anchor_map]
            + [str(a) for fid in fids if fid in fact_map for a in (fact_map[fid].get("anchor_ids") or []) if a in anchor_map]
        ))
        flags = set(item.get("flags") or [])
        ev_status = item.get("evidence_status")
        ev_type = item.get("evidence_type")

        if ev_status == "SUPPORTED":
            for qual in item.get("qualifiers", []):
                if any(anchor_map.get(a, {}).get("anchor_status") != "unique" for a in qual.get("anchor_ids", [])):
                    report.add_error("NON_UNIQUE_ANCHOR_FOR_SUPPORTED", loc, "Check qualifier evidence.", "REANCHOR")
            if not resolved_aids:
                report.add_error("UNANCHORED_SUPPORTED_CLAIM", loc, "KnowledgeItem marked SUPPORTED requires >= 1 valid anchor.", suggested_action="REANCHOR")
            elif any(anchor_map[a].get("anchor_status") != "unique" for a in resolved_aids):
                report.add_error(
                    "NON_UNIQUE_ANCHOR_FOR_SUPPORTED",
                    loc,
                    "KnowledgeItem marked SUPPORTED cannot use 'ambiguous' or 'unbound' anchors.",
                    suggested_action="REANCHOR",
                )
        elif ev_status == "CONTRADICTED" and not resolved_aids:
            report.add_error("UNANCHORED_CONTRADICTED_CLAIM", loc, "KnowledgeItem marked CONTRADICTED requires >= 1 anchor.")
        elif ev_status == "PLAUSIBLE_UNSTATED":
            if ev_type not in ("SYSTEM_INFERENCE", "AUTHOR_SPECULATION") and not item.get("uncertainty_ids") and iid not in uncertainty_affected:
                report.add_error(
                    "UNSTATED_CLAIM_DISGUISED",
                    loc,
                    "PLAUSIBLE_UNSTATED item must disclose inference via evidence_type ('SYSTEM_INFERENCE'/'AUTHOR_SPECULATION') or uncertainty.",
                    suggested_action="DISCLOSE_UNCERTAINTY",
                )
        elif ev_status == "INSUFFICIENT_EVIDENCE":
            if root_status == "complete" and not item.get("uncertainty_ids") and iid not in uncertainty_affected:
                report.add_error(
                    "MISSING_UNCERTAINTY_DISCLOSURE",
                    loc,
                    "INSUFFICIENT_EVIDENCE KnowledgeItem requires an uncertainty_ids or uncertainties[] reference.",
                    suggested_action="DISCLOSE_UNCERTAINTY",
                )

        if "CONFLICT_FLAG" in flags:
            if ev_status == "SUPPORTED":
                report.add_error("CONFLICT_MARKED_SUPPORTED", loc, "Conflicting KnowledgeItem cannot have evidence_status='SUPPORTED'.")
            if len(resolved_aids) < 2:
                report.add_error("INVALID_CONFLICT_RECORD", loc, "CONFLICT_FLAG KnowledgeItem requires >= 2 distinct anchors.")

        # Ambiguous alias check: boundary-safe detection across punctuation/parentheses/CJK adjacency
        ambig_surfaces = ambiguous_surfaces_by_paper.get(pid, set())
        if ambig_surfaces and "AMBIGUOUS_ALIAS" not in flags:
            joined_txt = f"{item.get('statement_zh', '')} {item.get('statement_original') or ''}"
            for amb in ambig_surfaces:
                if term_occurs_in_text(amb, joined_txt):
                    report.add_error(
                        "AMBIGUOUS_ALIAS_UNFLAGGED",
                        loc,
                        f"KnowledgeItem references ambiguous alias '{amb}' without AMBIGUOUS_ALIAS flag.",
                        suggested_action="DISCLOSE_UNCERTAINTY",
                    )

        # Semantic-key duplicate KnowledgeItem detection (catches identical canonical claims even across distinct fact_ids)
        if fids and "CONFLICT_FLAG" not in flags and not has_dup_rel:
            fact_sigs: list[tuple[Any, ...]] = []
            for fid in fids:
                fobj = fact_map.get(fid)
                if not fobj:
                    continue
                fobj_quals = tuple(
                    sorted(normalize_text(str(q.get("text", ""))) for q in (fobj.get("qualifiers") or []) if isinstance(q, Mapping))
                )
                fobj_val = normalize_text(str((fobj.get("object") or {}).get("lexical") or ""))
                fobj_unit = normalize_unit((fobj.get("object") or {}).get("unit"))
                fact_sigs.append((
                    canonicalize_term(pid, str(fobj.get("subject") or "")),
                    normalize_text(str(fobj.get("predicate") or "")),
                    fobj_val,
                    fobj_unit,
                    fobj_quals,
                ))
            quals_sig = tuple(sorted(normalize_text(str(q.get("text", ""))) for q in (item.get("qualifiers") or []) if isinstance(q, Mapping)))
            sig = (pid, tuple(sorted(fact_sigs)), tuple(sorted(str(e) for e in (item.get("entity_ids") or []))), quals_sig)
            if sig in seen_ki_sigs:
                report.add_error(
                    "DUPLICATE_KNOWLEDGE_ITEM",
                    loc,
                    f"KnowledgeItem '{iid}' duplicates '{seen_ki_sigs[sig]}' over identical canonical fact content/entities/qualifiers without merging or DUPLICATE_CANDIDATE.",
                    suggested_action="MERGE_CANDIDATE",
                )
            else:
                seen_ki_sigs[sig] = iid

    # Validate PaperCard comparison LinkedText references & core_findings unstated check
    for p_idx, card in enumerate(record.get("paper_cards") or []):
        if not isinstance(card, Mapping):
            continue
        comp = card.get("comparison")
        if not isinstance(comp, Mapping):
            continue
        for dim, entries in comp.items():
            if not isinstance(entries, list):
                continue
            for e_idx, entry in enumerate(entries):
                if not isinstance(entry, Mapping):
                    continue
                e_loc = f"paper_cards[{p_idx}].comparison.{dim}[{e_idx}]"
                for kid in entry.get("knowledge_item_ids") or []:
                    if kid not in ki_map:
                        report.add_error("DANGLING_REFERENCE", e_loc, f"LinkedText references unknown knowledge_item_id '{kid}'.")
                    elif ki_map[kid].get("paper_id") != card.get("paper_id"):
                        report.add_error("CROSS_PAPER_EVIDENCE", e_loc, f"Item {kid} belongs to a different paper.")
                    elif dim == "core_findings" and ki_map[kid].get("evidence_status") == "PLAUSIBLE_UNSTATED":
                        if not ki_map[kid].get("uncertainty_ids") and kid not in uncertainty_affected:
                            report.add_error(
                                "UNSTATED_CLAIM_DISGUISED",
                                e_loc,
                                f"core_findings cites PLAUSIBLE_UNSTATED item '{kid}' without uncertainty disclosure.",
                                suggested_action="DISCLOSE_UNCERTAINTY",
                            )

    report.metrics["fact_count"] = len(fact_map)
    report.metrics["knowledge_item_count"] = len(ki_map)
    return fact_map, ki_map, frozenset(all_object_ids)


ALLOWED_DERIVATION_FORMULAS: frozenset[str] = frozenset({
    "delta.v1",
    "abs_delta.v1",
    "rel_change_pct.v1",
    "ratio.v1",
    "share_pct.v1",
    "sum.v1",
})


@dataclass(frozen=True)
class DerivationResult:
    """Result of a whitelisted Decimal derivation with conservative +/-0.5 ULP propagated interval."""

    formula_id: str
    status: str  # "ok" | "undefined" | "incompatible"
    value: Decimal | None = None
    interval: tuple[Decimal, Decimal] | None = None
    unit: str | None = None
    reason: str | None = None


def derive_decimal(
    formula_id: str,
    input_facts: Sequence[Mapping[str, Any]],
    *,
    exact_inputs: bool = False,
) -> DerivationResult:
    """Compute a whitelisted discipline-agnostic Decimal derivation over Fact objects."""
    if formula_id not in ALLOWED_DERIVATION_FORMULAS:
        return DerivationResult(formula_id, "incompatible", reason=f"unknown_formula:{formula_id}")
    if not input_facts:
        return DerivationResult(formula_id, "undefined", reason="empty_operands")

    paper_ids = {f.get("paper_id") for f in input_facts if f.get("paper_id")}
    if len(paper_ids) > 1:
        return DerivationResult(formula_id, "incompatible", reason="cross_paper_operands")

    vals: list[Decimal] = []
    intervals: list[tuple[Decimal, Decimal]] = []
    lexicals: list[str] = []
    units: list[str | None] = []
    for f in input_facts:
        obj = f.get("object") or {}
        lex = str(obj.get("lexical") or "")
        unit = obj.get("unit")
        val = parse_decimal(lex)
        if val is None:
            return DerivationResult(formula_id, "undefined", reason="non_numeric_operand")
        vals.append(val)
        intervals.append(ulp_interval(val, exact=(exact_inputs or _fact_is_exact(f))))
        lexicals.append(lex)
        units.append(str(unit) if unit is not None else None)

    norm_units = {normalize_unit(u) for u in units if normalize_unit(u)}
    pct_flags = {is_percent_like(lex, u) for lex, u in zip(lexicals, units, strict=True)}
    common_unit = "%" if pct_flags == {True} else next((u for u in units if u), None)

    if len(pct_flags) > 1:
        return DerivationResult(formula_id, "incompatible", reason="percent_vs_ratio_mismatch")
    if formula_id != "ratio.v1":
        if len(norm_units) > 1:
            return DerivationResult(formula_id, "incompatible", reason="unit_mismatch")

    if formula_id == "sum.v1":
        total = sum(vals, Decimal(0))
        low = sum((lo for lo, _ in intervals), Decimal(0))
        high = sum((hi for _, hi in intervals), Decimal(0))
        return DerivationResult(formula_id, "ok", value=total, interval=(low, high), unit=common_unit)

    if len(vals) != 2:
        return DerivationResult(formula_id, "incompatible", reason=f"{formula_id}_requires_2_operands")

    a, b = vals
    (a_low, a_high), (b_low, b_high) = intervals

    if formula_id == "delta.v1":
        return DerivationResult(
            formula_id,
            "ok",
            value=a - b,
            interval=(a_low - b_high, a_high - b_low),
            unit="pp" if common_unit == "%" else common_unit,
        )

    if formula_id == "abs_delta.v1":
        d_low, d_high = a_low - b_high, a_high - b_low
        if d_low <= 0 <= d_high:
            lo = Decimal(0)
            hi = max(abs(d_low), abs(d_high))
        else:
            lo = min(abs(d_low), abs(d_high))
            hi = max(abs(d_low), abs(d_high))
        return DerivationResult(formula_id, "ok", value=abs(a - b), interval=(lo, hi), unit="pp" if common_unit == "%" else common_unit)

    # Division-based formulas: guard exact zero and zero-straddling denominator intervals
    if b == 0 or (b_low <= 0 <= b_high):
        return DerivationResult(formula_id, "undefined", reason="zero_denominator")

    if formula_id == "ratio.v1":
        corners = [a_low / b_low, a_low / b_high, a_high / b_low, a_high / b_high]
        return DerivationResult(formula_id, "ok", value=a / b, interval=(min(corners), max(corners)), unit=None)

    if formula_id == "share_pct.v1":
        corners = [(x / y) * Decimal(100) for x in (a_low, a_high) for y in (b_low, b_high)]
        return DerivationResult(
            formula_id,
            "ok",
            value=(a / b) * Decimal(100),
            interval=(min(corners), max(corners)),
            unit="%",
        )

    if formula_id == "rel_change_pct.v1":
        corners = [((x - y) / y) * Decimal(100) for x in (a_low, a_high) for y in (b_low, b_high)]
        return DerivationResult(
            formula_id,
            "ok",
            value=((a - b) / b) * Decimal(100),
            interval=(min(corners), max(corners)),
            unit="%",
        )

    return DerivationResult(formula_id, "incompatible", reason=f"unhandled_formula:{formula_id}")


def verify_derivations(
    record: Mapping[str, Any],
    fact_map: Mapping[str, Mapping[str, Any]],
    report: VerificationReport,
) -> None:
    """Validate optional extensions.derivations arithmetic fidelity and acyclicity."""
    extensions = record.get("extensions")
    if not isinstance(extensions, Mapping) or "derivations" not in extensions:
        return
    derivations = extensions.get("derivations")
    if derivations is None:
        return
    if not isinstance(derivations, list):
        report.add_error("INVALID_DERIVATIONS", "extensions.derivations", "'extensions.derivations' must be a list.")
        return

    seen_ids: set[str] = set()
    dep_edges: dict[str, set[str]] = {}
    for idx, entry in enumerate(derivations):
        if not isinstance(entry, Mapping):
            report.add_error("INVALID_DERIVATIONS", f"extensions.derivations[{idx}]", "Derivation entry must be an object.")
            continue
        did = str(entry.get("derivation_id") or "")
        if did in seen_ids:
            report.add_error("DUPLICATE_ID", f"extensions.derivations[{idx}]", f"Duplicate derivation_id '{did}'.")
        elif did:
            seen_ids.add(did)
        out_fid = entry.get("output_fact_id")
        in_fids = entry.get("input_fact_ids") or []
        if isinstance(out_fid, str) and out_fid and isinstance(in_fids, list):
            for inf in in_fids:
                if isinstance(inf, str) and inf:
                    dep_edges.setdefault(out_fid, set()).add(inf)

    cyclic_nodes: set[str] = set()
    for cyc in find_graph_cycles(dep_edges):
        cyclic_nodes.update(cyc)
        report.add_error(
            "DERIVATION_CYCLE",
            f"extensions.derivations:{cyc[0]}",
            f"Cyclic derivation dependency detected: {' -> '.join(cyc)}.",
        )

    for idx, entry in enumerate(derivations):
        if not isinstance(entry, Mapping):
            continue
        did = str(entry.get("derivation_id") or idx)
        loc = f"extensions.derivations:{did}"
        formula_id = str(entry.get("formula_id") or "")
        in_fids = entry.get("input_fact_ids")
        out_fid = entry.get("output_fact_id")

        if formula_id not in ALLOWED_DERIVATION_FORMULAS:
            report.add_error("DERIVATION_INCOMPATIBLE", loc, f"Unknown derivation formula '{formula_id}'.")
            continue
        if not isinstance(in_fids, list) or not in_fids:
            report.add_error("DERIVATION_UNDEFINED", loc, "Derivation requires non-empty 'input_fact_ids'.")
            continue
        if not isinstance(out_fid, str) or out_fid not in fact_map:
            report.add_error("DANGLING_REFERENCE", loc, f"output_fact_id '{out_fid}' not found in fact_ledger.")
            continue
        if out_fid in cyclic_nodes:
            continue

        missing_inputs = [fid for fid in in_fids if not isinstance(fid, str) or fid not in fact_map]
        if missing_inputs:
            report.add_error("DANGLING_REFERENCE", loc, f"Unknown input_fact_ids: {missing_inputs}.")
            continue

        if any(fact_map[fid].get("paper_id") != fact_map[out_fid].get("paper_id") for fid in in_fids):
            report.add_error("DERIVATION_INCOMPATIBLE", loc, "Inputs and output must belong to one paper.")
            continue
        raw_exact_in = entry.get("exact_inputs", False)
        raw_exact_out = entry.get("exact_output", False)
        if not isinstance(raw_exact_in, bool) or not isinstance(raw_exact_out, bool):
            report.add_error("INVALID_DERIVATIONS", loc, "'exact_inputs' and 'exact_output' must be booleans.")
            continue

        drv = derive_decimal(formula_id, [fact_map[fid] for fid in in_fids], exact_inputs=raw_exact_in)
        if drv.status == "undefined":
            report.add_error("DERIVATION_UNDEFINED", loc, f"Derivation undefined ({drv.reason}).")
            continue
        if drv.status == "incompatible" or drv.interval is None:
            report.add_error("DERIVATION_INCOMPATIBLE", loc, f"Derivation incompatible ({drv.reason}).")
            continue

        out_fact = fact_map[out_fid]
        out_obj = out_fact.get("object") or {}
        out_lex = str(out_obj.get("lexical") or "")
        out_unit = out_obj.get("unit")
        out_val = parse_decimal(out_lex)
        if out_val is None:
            report.add_error("DERIVATION_MISMATCH", loc, f"Output fact '{out_fid}' has non-numeric value {out_lex!r}.")
            continue

        if drv.unit == "%" and not is_percent_like(out_lex, out_unit):
            report.add_error("DERIVATION_INCOMPATIBLE", loc, f"Formula '{formula_id}' yields '%', but '{out_fid}' is not percentage-like.")
            continue
        if drv.unit is None and is_percent_like(out_lex, out_unit):
            report.add_error("DERIVATION_INCOMPATIBLE", loc, f"Formula '{formula_id}' yields raw ratio, but '{out_fid}' is '%'.")
            continue
        if drv.unit == "pp" and is_percent_like(out_lex, out_unit):
            report.add_error("DERIVATION_INCOMPATIBLE", loc, "A difference of percentages is in percentage points.")
            continue
        if drv.unit and drv.unit != "%" and out_unit and normalize_unit(drv.unit) != normalize_unit(out_unit):
            report.add_error("DERIVATION_INCOMPATIBLE", loc, f"Derived unit '{drv.unit}' != output unit '{out_unit}'.")
            continue

        out_interval = ulp_interval(out_val, exact=(raw_exact_out or _fact_is_exact(out_fact)))
        drv_low, drv_high = drv.interval
        if not intervals_compatible(out_interval, drv.interval):
            report.add_error(
                "DERIVATION_MISMATCH",
                loc,
                f"Output fact '{out_fid}' ({out_lex}) outside derived {formula_id} interval [{drv_low}, {drv_high}].",
                suggested_action="REPLACE_SPAN",
            )

    if derivations:
        report.metrics["derivation_count"] = len(derivations)
