"""Shared Fact Ledger, isolated sentence evidence whitelists, alias hygiene, conflict flagging, and 4-state invariants."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

try:
    from .normalize import (
        VerificationReport,
        decimal_interval_compatible,
        find_graph_cycles,
        normalize_text,
        parse_decimal,
        term_occurs_in_text,
    )
except ImportError:
    from normalize import (
        VerificationReport,
        decimal_interval_compatible,
        find_graph_cycles,
        normalize_text,
        parse_decimal,
        term_occurs_in_text,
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


def build_sentence_whitelists(record: Mapping[str, Any]) -> dict[str, frozenset[str]]:
    """Construct isolated allowed evidence ID sets per KnowledgeItem and PaperCard LinkedText claim."""
    whitelists: dict[str, frozenset[str]] = {}
    ki_evidence: dict[str, set[str]] = {}

    for item in record.get("knowledge_items") or []:
        if not isinstance(item, Mapping) or not item.get("item_id"):
            continue
        iid = str(item["item_id"])
        allowed = {str(x) for x in (item.get("fact_ids") or [])} | {str(x) for x in (item.get("anchor_ids") or [])}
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
            if surf and cform:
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
            fact_groups.setdefault((pid, f"ck:{ck}"), []).append((fid, fact))

    conflict_group_anchors: dict[str, set[str]] = {}
    reported_conflict_clusters: set[tuple[str, ...]] = set()
    for (_, _), group in fact_groups.items():
        if len(group) < 2:
            continue
        group_anchors = {str(a) for _, f in group for a in (f.get("anchor_ids") or []) if a in anchor_map}
        for fid, _ in group:
            conflict_group_anchors.setdefault(fid, set()).update(group_anchors)

        first_obj = group[0][1].get("object") or {}
        first_lex = str(first_obj.get("lexical") or "")
        first_unit = first_obj.get("unit")
        has_conflict = False
        for _, other_fact in group[1:]:
            other_obj = other_fact.get("object") or {}
            other_lex = str(other_obj.get("lexical") or "")
            other_unit = other_obj.get("unit")
            if parse_decimal(first_lex) is not None and parse_decimal(other_lex) is not None:
                compat, _ = decimal_interval_compatible(first_lex, other_lex, claimed_unit=first_unit, source_unit=other_unit)
                if not compat:
                    has_conflict = True
                    break
            elif normalize_text(first_lex) != normalize_text(other_lex):
                has_conflict = True
                break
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

        fids = [str(f) for f in (item.get("fact_ids") or [])]
        aids = [str(a) for a in (item.get("anchor_ids") or [])]
        for fid in fids:
            if fid not in fact_map:
                report.add_error("DANGLING_REFERENCE", loc, f"KnowledgeItem references unknown fact_id '{fid}'.")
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
                fobj_unit = normalize_text(str((fobj.get("object") or {}).get("unit") or ""))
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
