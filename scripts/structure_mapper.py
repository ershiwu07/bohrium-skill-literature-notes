"""Two-layer paper structure mapping: native section tree preservation + 35-role argument taxonomy."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any

try:
    from .normalize import VerificationReport, find_graph_cycles, normalize_text
except ImportError:
    from normalize import VerificationReport, find_graph_cycles, normalize_text

ALLOWED_DOCUMENT_TYPES: frozenset[str] = frozenset({
    "IMRAD_EXPERIMENT",
    "CS_ML_METHOD_ABLATION",
    "THEORY_DERIVATION",
    "SYSTEMATIC_REVIEW_SURVEY",
    "MIXED",
    "UNKNOWN",
})

ALLOWED_ARGUMENT_ROLES: frozenset[str] = frozenset({
    "RESEARCH_GAP",
    "RESEARCH_QUESTION",
    "BACKGROUND",
    "OBJECTIVE",
    "DATA",
    "POPULATION",
    "INTERVENTION",
    "COMPARATOR",
    "OUTCOME",
    "EXPERIMENT",
    "METHOD",
    "METRIC",
    "STATISTICAL_TEST",
    "RESULT",
    "NEGATIVE_RESULT",
    "ABLATION",
    "ERROR_ANALYSIS",
    "EFFICIENCY",
    "ASSUMPTION",
    "DEFINITION",
    "LEMMA",
    "THEOREM",
    "PROOF_STEP",
    "COROLLARY",
    "COUNTEREXAMPLE",
    "SEARCH_STRATEGY",
    "ELIGIBILITY",
    "TAXONOMY",
    "HETEROGENEITY",
    "CONTRADICTORY_EVIDENCE",
    "LIMITATION",
    "AUTHOR_SPECULATION",
    "FUTURE_WORK",
    "CONCLUSION",
    "OTHER",
})


_GENRE_HEADING_CUES: dict[str, tuple[re.Pattern[str], ...]] = {
    "IMRAD_EXPERIMENT": (
        re.compile(r"\b(?:materials?\s+and\s+methods?|study\s+design|participants?|patients?|subjects?)\b|材料与方法|实验设计|受试者"),
        re.compile(r"\b(?:statistical\s+analysis|clinical\s+outcomes?|endpoints?|interventions?)\b|统计分析|临床结局|干预"),
    ),
    "CS_ML_METHOD_ABLATION": (
        re.compile(r"\b(?:ablation(?:\s+stud(?:y|ies))?|component\s+analysis)\b|消融实验|消融分析"),
        re.compile(r"\b(?:model\s+architecture|experimental\s+setup|hyperparameters?|baselines?)\b|模型架构|实验设置|基线"),
    ),
    "THEORY_DERIVATION": (
        re.compile(r"\b(?:theorems?|lemmas?|corollar(?:y|ies)|propositions?|proofs?)\b|定理|引理|推论|证明"),
        re.compile(r"\b(?:assumptions?|axioms?|preliminaries|notation|counterexamples?)\b|公理|假设|预备知识|反例"),
    ),
    "SYSTEMATIC_REVIEW_SURVEY": (
        re.compile(r"\b(?:search\s+strategy|eligibility(?:\s+criteria)?|inclusion\s+and\s+exclusion|prisma)\b|检索策略|纳入与排除"),
        re.compile(r"\b(?:taxonomy|heterogeneity|quality\s+assessment|synthesis)\b|分类体系|异质性|质量评价"),
    ),
}

_GENRE_BODY_CUES: dict[str, tuple[re.Pattern[str], ...]] = {
    "IMRAD_EXPERIMENT": (
        re.compile(r"\b(?:randomiz|placebo|cohort|control\s+group)\b|随机对照|对照组"),
        re.compile(r"\bp\s*[<=>]\s*0\.[0-9]+|\bconfidence\s+interval\b|置信区间|显著性"),
    ),
    "CS_ML_METHOD_ABLATION": (
        re.compile(r"\b(?:benchmark|epoch|inference\s+latency|throughput|fine-?tun)\b|数据集|推理延迟|微调"),
        re.compile(r"\b(?:f1|bleu|accuracy|rouge|hyperparameter)\b|准确率|超参数"),
    ),
    "THEORY_DERIVATION": (
        re.compile(r"\b(?:we\s+prove|q\.e\.d\.|convergence\s+rate|upper\s+bound|lower\s+bound)\b|收敛阶|上界|下界"),
        re.compile(r"\b(?:iff|bounded|counterexample|follows\s+from\s+lemma)\b|当且仅当|反例"),
    ),
    "SYSTEMATIC_REVIEW_SURVEY": (
        re.compile(r"\b(?:systematic\s+review|meta-?analysis|databases?\s+searched|screened\s+records)\b|系统综述|meta分析"),
        re.compile(r"\b(?:publication\s+bias|forest\s+plot|pooled\s+estimate)\b|发表偏倚|合并效应"),
    ),
}


def route_document_type(headings: Sequence[str], full_text: str = "") -> dict[str, Any]:
    """Lightweight domain-neutral structural router with MIXED and UNKNOWN fallbacks."""
    joined_headings = " | ".join(normalize_text(h) for h in headings)
    norm_body = normalize_text(full_text[:20000]) if full_text else joined_headings
    signals: list[str] = []
    scores: dict[str, int] = {genre: 0 for genre in _GENRE_HEADING_CUES}

    for genre, h_pats in _GENRE_HEADING_CUES.items():
        for idx, pat in enumerate(h_pats):
            if pat.search(joined_headings):
                scores[genre] += 2
                signals.append(f"{genre.lower()}:heading_{idx}")
        for idx, pat in enumerate(_GENRE_BODY_CUES[genre]):
            if pat.search(norm_body):
                scores[genre] += 1
                signals.append(f"{genre.lower()}:body_{idx}")

    nonzero = sorted(((k, v) for k, v in scores.items() if v > 0), key=lambda kv: -kv[1])
    if not nonzero:
        return {"primary": "UNKNOWN", "confidence": 0.25, "signals": signals, "fallback_used": True}

    top_genre, top_score = nonzero[0]
    if len(nonzero) >= 2 and nonzero[1][1] >= 2 and (top_score - nonzero[1][1]) <= 1:
        return {"primary": "MIXED", "confidence": 0.5, "signals": signals, "fallback_used": True}

    confidence = min(0.95, 0.55 + 0.08 * top_score)
    return {"primary": top_genre, "confidence": round(confidence, 2), "signals": signals, "fallback_used": False}


def verify_native_structure(
    record: Mapping[str, Any],
    anchor_map: Mapping[str, Mapping[str, Any]],
    source_ids: frozenset[str],
    report: VerificationReport,
) -> tuple[frozenset[str], dict[str, set[str]]]:
    """Validate PaperCard document_type, native_sections hierarchy/order/acyclic parent_id, and roles."""
    paper_cards = record.get("paper_cards") or []
    paper_ids: set[str] = set()
    sections_by_paper: dict[str, set[str]] = {}
    all_section_ids: set[str] = set()
    root_status = record.get("status")

    for p_idx, card in enumerate(paper_cards):
        if not isinstance(card, Mapping):
            continue
        pid = str(card.get("paper_id") or "")
        p_loc = f"paper_cards[{p_idx}]"
        if pid in paper_ids:
            report.add_error("DUPLICATE_ID", p_loc, f"Duplicate paper_id '{pid}'.")
        elif pid:
            paper_ids.add(pid)

        for sid in card.get("source_ids") or []:
            if sid not in source_ids:
                report.add_error("DANGLING_REFERENCE", p_loc, f"PaperCard references unknown source_id '{sid}'.")

        doc_type = card.get("document_type")
        if isinstance(doc_type, Mapping):
            primary = doc_type.get("primary")
            if primary not in ALLOWED_DOCUMENT_TYPES:
                report.add_error("INVALID_DOCUMENT_TYPE", f"{p_loc}.document_type", f"Unknown document_type.primary {primary!r}.")
            if primary == "UNKNOWN" and doc_type.get("fallback_used") is not True:
                report.add_error(
                    "MISSING_UNKNOWN_FALLBACK_FLAG",
                    f"{p_loc}.document_type.fallback_used",
                    "document_type.primary='UNKNOWN' must set fallback_used=true.",
                )

        sections = card.get("native_sections") or []
        if not sections and root_status == "complete":
            report.add_error("MISSING_NATIVE_SECTIONS", f"{p_loc}.native_sections", "Complete paper record requires native_sections.")

        local_sections: dict[str, Mapping[str, Any]] = {}
        seen_orders: set[int] = set()
        prev_order = -1
        for s_idx, sec in enumerate(sections):
            if not isinstance(sec, Mapping):
                continue
            sec_id = str(sec.get("section_id") or "")
            s_loc = f"{p_loc}.native_sections[{s_idx}]"
            if sec_id in all_section_ids:
                report.add_error("DUPLICATE_ID", s_loc, f"Duplicate section_id '{sec_id}'.")
            elif sec_id:
                all_section_ids.add(sec_id)
                local_sections[sec_id] = sec

            order = sec.get("order")
            if isinstance(order, int):
                if order in seen_orders:
                    report.add_error("DUPLICATE_SECTION_ORDER", s_loc, f"Duplicate section order {order}.")
                if order < prev_order:
                    report.add_error(
                        "SECTION_ORDER_DRIFT",
                        s_loc,
                        f"Native section order {order} appears after {prev_order}; native progression must stay monotonic.",
                    )
                seen_orders.add(order)
                prev_order = order

            for aid in sec.get("anchor_ids") or []:
                if aid not in anchor_map:
                    report.add_error("DANGLING_REFERENCE", s_loc, f"Section references unknown anchor_id '{aid}'.")

            for r_idx, role_obj in enumerate(sec.get("argument_roles") or []):
                if not isinstance(role_obj, Mapping):
                    continue
                if role_obj.get("role") not in ALLOWED_ARGUMENT_ROLES:
                    report.add_error(
                        "INVALID_ARGUMENT_ROLE",
                        f"{s_loc}.argument_roles[{r_idx}]",
                        f"Unknown argument_role {role_obj.get('role')!r}.",
                    )
                for aid in role_obj.get("anchor_ids") or []:
                    if aid not in anchor_map:
                        report.add_error(
                            "DANGLING_REFERENCE",
                            f"{s_loc}.argument_roles[{r_idx}]",
                            f"Role assignment references unknown anchor_id '{aid}'.",
                        )

        # Verify parent_id referential integrity & acyclicity using shared graph cycle detector
        parent_edges: dict[str, set[str]] = {}
        for sec_id, sec in local_sections.items():
            parent_id = sec.get("parent_id")
            if parent_id is None:
                continue
            if parent_id not in local_sections:
                report.add_error(
                    "DANGLING_PARENT_SECTION",
                    f"section:{sec_id}",
                    f"parent_id '{parent_id}' not found in paper '{pid}'.",
                )
            else:
                parent_edges.setdefault(sec_id, set()).add(str(parent_id))
                parent = local_sections[parent_id]
                if sec.get("level", 1) <= parent.get("level", 1) or sec.get("order", 0) <= parent.get("order", 0):
                    report.add_warning("SECTION_HIERARCHY", f"section:{sec_id}", "Check parent order and level.")

        for cyc in find_graph_cycles(parent_edges):
            report.add_error(
                "SECTION_CYCLE",
                f"section:{cyc[0]}",
                f"Cycle detected in native_sections parent_id chain: {' -> '.join(cyc)}.",
            )

        sections_by_paper[pid] = set(local_sections.keys())

    # Validate KnowledgeItem section_ids belong to their paper_id
    for k_idx, item in enumerate(record.get("knowledge_items") or []):
        if not isinstance(item, Mapping):
            continue
        pid = str(item.get("paper_id") or "")
        valid_secs = sections_by_paper.get(pid, set())
        for role in item.get("argument_roles") or []:
            if role not in ALLOWED_ARGUMENT_ROLES:
                report.add_error("INVALID_ARGUMENT_ROLE", f"knowledge_items[{k_idx}].argument_roles", f"Unknown role {role!r}.")
        for sec_id in item.get("section_ids") or []:
            if sec_id not in valid_secs:
                report.add_error(
                    "DANGLING_REFERENCE",
                    f"knowledge_items[{k_idx}].section_ids",
                    f"section_id '{sec_id}' not found in paper '{pid}'.",
                )

    report.metrics["paper_count"] = len(paper_ids)
    report.metrics["native_section_count"] = len(all_section_ids)
    return frozenset(paper_ids), sections_by_paper
