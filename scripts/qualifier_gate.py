"""Qualifier retention gate, summary overgeneralization detection, and author/reviewer limitation integrity."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

try:
    from .normalize import VerificationReport, compact_match_text, normalize_text
except ImportError:
    from normalize import VerificationReport, compact_match_text, normalize_text

# Purely grammatical, domain-neutral scope/condition and universal quantifier markers.
_CONDITIONAL_SCOPE_RE = re.compile(
    r"(?:\bonly\s+(?:when|if|under|for|in|within|among)\b|\bwhen\b|\bif\b|\bunless\b|\bexcept\b|\bassuming\b|"
    r"\bprovided\s+that\b|\bconditional\s+on\b|"
    r"\bunder\s+(?:the\s+)?(?:condition|assumption|limit|constraint|regime|threshold|setting|protocol)s?\b|"
    r"\blimited\s+to\b|\brestricted\s+to\b|\bsubject\s+to\b|\bfails?\s+(?:when|if|to)\b|"
    r"\bno\s+(?:statistically\s+)?significant\b|\bmay\s+not\b|\btrade-?off\b|"
    r"仅当|仅在|只有在|当且仅当|前提|假设|除非|除了|限定|受限于|"
    r"在(?!所有|全部|任何|一切)[^。；，]{1,36}(?:条件下|前提下|情况下|范围内|极限下|假设下|阈值下|设置下|配置下|协议下|测试下|基准下|环境下|规模下|方案下|亚组中|人群中|样本中|数据集中|测试集上|基准上|阶段内|下)|"
    r"当[^。；，]{1,24}时|无显著|未见显著|未见|不适用|失效|代价|权衡)",
    re.IGNORECASE,
)

_UNIVERSAL_QUANTIFIER_RE = re.compile(
    r"(?:\balways\b|\ball\b|\bevery\b|\buniversally\b|\bunconditionally\b|"
    r"\bin\s+all\s+cases\b|\bfor\s+all\b|\bguarantees?\b|\bcompletely\s+eliminates?\b|"
    r"始终|所有|全部|任何|普遍|无条件|一律|完全有效|彻底解决)",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class QualifierRisk:
    """Non-blocking qualifier drift candidate awaiting batch semantic review or explicit verification."""

    code: str
    item_id: str
    missing_qualifiers: tuple[str, ...]
    blocking: bool = False
    human_or_model_review: bool = True


def _qualifier_present_in_text(qual_text: str, text_pool: str) -> bool:
    norm_q = compact_match_text(qual_text)
    if not norm_q:
        return True
    if norm_q in compact_match_text(text_pool):
        return True
    q_tokens = set(re.findall(r"[a-z0-9.+-]{2,}|[\u4e00-\u9fff]{2,}", normalize_text(qual_text)))
    t_tokens = set(re.findall(r"[a-z0-9.+-]{2,}|[\u4e00-\u9fff]{2,}", normalize_text(text_pool)))
    return bool(q_tokens) and (len(q_tokens & t_tokens) / len(q_tokens) >= 0.5)


def _structured_qualifier_matched(expected: Mapping[str, Any], item_quals: Sequence[Any]) -> bool:
    """Match structured qualifiers across languages via (type, shared anchor_ids) or text overlap."""
    eq_type = expected.get("type")
    eq_anchors = {str(a) for a in (expected.get("anchor_ids") or []) if a}
    eq_text = str(expected.get("text") or "")
    for iq in item_quals:
        if not isinstance(iq, Mapping):
            continue
        iq_anchors = {str(a) for a in (iq.get("anchor_ids") or []) if a}
        if eq_type and iq.get("type") == eq_type and (eq_anchors & iq_anchors):
            return True
        if eq_text and _qualifier_present_in_text(eq_text, str(iq.get("text") or "")):
            return True
    return False


def qualifier_gate(
    expected_qualifiers: Sequence[Mapping[str, Any]],
    item: Mapping[str, Any],
) -> QualifierRisk:
    """Compare source Fact qualifiers against a KnowledgeItem's structured qualifiers and bilingual text."""
    iid = str(item.get("item_id") or "")
    item_quals = item.get("qualifiers") or []
    text_pool = " ".join([
        str(item.get("statement_zh") or ""),
        str(item.get("statement_original") or ""),
    ])
    missing: list[str] = []
    for eq in expected_qualifiers:
        q_txt = str(eq.get("text") or "").strip()
        if not q_txt:
            continue
        if _structured_qualifier_matched(eq, item_quals):
            continue
        if not _qualifier_present_in_text(q_txt, text_pool):
            missing.append(q_txt)
    return QualifierRisk(code="summary_qualifier_dropped", item_id=iid, missing_qualifiers=tuple(missing))


def verify_qualifiers_and_limitations(
    record: Mapping[str, Any],
    anchor_map: Mapping[str, Mapping[str, Any]],
    fact_map: Mapping[str, Mapping[str, Any]],
    ki_map: Mapping[str, Mapping[str, Any]],
    report: VerificationReport,
) -> None:
    """Enforce qualifier preservation, overgeneralization detection, and author/reviewer limitation integrity."""
    root_status = record.get("status")
    checked_quals = 0
    kept_quals = 0

    for idx, item in enumerate(record.get("knowledge_items") or []):
        if not isinstance(item, Mapping):
            continue
        iid = str(item.get("item_id") or f"idx_{idx}")
        loc = f"knowledge_items[{idx}]"
        expected_quals: list[Mapping[str, Any]] = []
        for fid in item.get("fact_ids") or []:
            if fid in fact_map:
                expected_quals.extend(q for q in (fact_map[fid].get("qualifiers") or []) if isinstance(q, Mapping))

        if not expected_quals:
            continue

        checked_quals += 1
        risk = qualifier_gate(expected_quals, item)
        flags = set(item.get("flags") or [])
        item_quals = item.get("qualifiers") or []

        zh = item.get("statement_zh", "")
        if (_UNIVERSAL_QUANTIFIER_RE.search(zh) and not _CONDITIONAL_SCOPE_RE.search(zh)
                and not any(_qualifier_present_in_text(q.get("text", ""), zh) for q in expected_quals)):
            report.add_error("UNFLAGGED_QUALIFIER_DROP", loc, "Check universal wording in the delivered statement.", "REPLACE_SPAN")
            continue
        # Shared anchor/type alone cannot certify a changed numerical condition.
        for q in expected_quals:
            numbers = set(re.findall(r"[+-]?\d+(?:\.\d+)?", normalize_text(q.get("text", ""))))
            candidates = [v for v in item_quals if v.get("type") == q.get("type")
                          and set(v.get("anchor_ids", [])) & set(q.get("anchor_ids", []))]
            if numbers and candidates and not any(
                numbers <= set(re.findall(r"[+-]?\d+(?:\.\d+)?", normalize_text(v.get("text", ""))))
                for v in candidates
            ):
                report.add_risk("QUALIFIER_RISK", loc, "Check numeric condition against the cited fact.")
                break
        if not risk.missing_qualifiers:
            if not _CONDITIONAL_SCOPE_RE.search(zh) and not any(
                _qualifier_present_in_text(q.get("text", ""), zh) for q in expected_quals
            ):
                report.add_risk("QUALIFIER_RISK", loc, "Review scope in the delivered language separately from source text.")
                continue
            kept_quals += 1
            continue

        if "QUALIFIER_RISK" in flags:
            report.add_risk(
                "QUALIFIER_RISK",
                loc,
                f"KnowledgeItem '{iid}' flagged QUALIFIER_RISK for missing surface match of {list(risk.missing_qualifiers)}; requires batch semantic review.",
                suggested_action="REPLACE_SPAN",
            )
            continue

        # If item explicitly dropped ALL qualifiers and did not flag QUALIFIER_RISK, block deterministically
        if not item_quals:
            report.add_error(
                "UNFLAGGED_QUALIFIER_DROP",
                loc,
                f"KnowledgeItem '{iid}' cites conditioned facts but drops qualifiers {list(risk.missing_qualifiers)} without QUALIFIER_RISK flag.",
                suggested_action="REPLACE_SPAN",
            )
        else:
            report.add_risk(
                "QUALIFIER_RISK",
                loc,
                f"Partial qualifier mismatch on '{iid}': {list(risk.missing_qualifiers)}.",
                suggested_action="REPLACE_SPAN",
            )

    # Check PaperCard comparison.core_findings against linked KnowledgeItem qualifiers & overgeneralization
    for p_idx, card in enumerate(record.get("paper_cards") or []):
        if not isinstance(card, Mapping):
            continue
        comp = card.get("comparison")
        if not isinstance(comp, Mapping):
            continue
        for c_idx, finding in enumerate(comp.get("core_findings") or []):
            if not isinstance(finding, Mapping):
                continue
            f_loc = f"paper_cards[{p_idx}].comparison.core_findings[{c_idx}]"
            f_text = str(finding.get("text") or "")
            linked_quals: list[str] = []
            linked_flagged = False
            for kid in finding.get("knowledge_item_ids") or []:
                ki = ki_map.get(str(kid))
                if not ki:
                    continue
                if "QUALIFIER_RISK" in (ki.get("flags") or []):
                    linked_flagged = True
                for q in ki.get("qualifiers") or []:
                    if isinstance(q, Mapping) and q.get("text"):
                        linked_quals.append(str(q["text"]))
                for fid in ki.get("fact_ids") or []:
                    fact_obj = fact_map.get(str(fid))
                    if fact_obj:
                        for q in fact_obj.get("qualifiers") or []:
                            if isinstance(q, Mapping) and q.get("text"):
                                linked_quals.append(str(q["text"]))
            linked_quals = list(dict.fromkeys(linked_quals))
            if linked_quals:
                checked_quals += 1
                all_missing = all(not _qualifier_present_in_text(q, f_text) for q in linked_quals)
                has_cond_cue = bool(_CONDITIONAL_SCOPE_RE.search(f_text))
                has_overgen = bool(_UNIVERSAL_QUANTIFIER_RE.search(f_text))
                if all_missing and has_overgen and not has_cond_cue:
                    report.add_error(
                        "SUMMARY_QUALIFIER_DROPPED",
                        f_loc,
                        f"core_findings flattens conditioned item into universal overgeneralization, dropping qualifiers {linked_quals}.",
                        suggested_action="REPLACE_SPAN",
                    )
                elif all_missing and not has_cond_cue and not linked_flagged:
                    report.add_risk(
                        "QUALIFIER_RISK",
                        f_loc,
                        f"core_findings lacks surface match for qualifiers {linked_quals}; queue for batch semantic review.",
                        suggested_action="REPLACE_SPAN",
                    )
                else:
                    kept_quals += 1

        # Verify limitations origin integrity
        lims = card.get("limitations") or []
        for l_idx, lim in enumerate(lims):
            if not isinstance(lim, Mapping):
                continue
            l_loc = f"paper_cards[{p_idx}].limitations[{l_idx}]"
            lim_aids = [str(a) for a in (lim.get("anchor_ids") or [])]
            for aid in lim_aids:
                if aid not in anchor_map:
                    report.add_error("DANGLING_REFERENCE", l_loc, f"Limitation references unknown anchor_id '{aid}'.")
            lim_kids = [str(k) for k in (lim.get("knowledge_item_ids") or [])]
            for kid in lim_kids:
                if kid not in ki_map:
                    report.add_error("DANGLING_REFERENCE", l_loc, f"Limitation references unknown knowledge_item_id '{kid}'.")
                elif ki_map[kid].get("paper_id") != card.get("paper_id"):
                    report.add_error("CROSS_PAPER_EVIDENCE", l_loc, f"Item {kid} belongs to a different paper.")
            if lim.get("origin") == "AUTHOR_STATED":
                has_ki_anchor = any(ki_map[k].get("anchor_ids") for k in lim_kids if k in ki_map)
                if not lim_aids and not has_ki_anchor:
                    report.add_error(
                        "UNANCHORED_AUTHOR_LIMITATION",
                        l_loc,
                        "Limitation with origin='AUTHOR_STATED' must bind >= 1 valid anchor_id.",
                        suggested_action="REANCHOR",
                    )
            elif lim.get("origin") in ("SYSTEM_INFERRED", "REVIEWER_IDENTIFIED"):
                for kid in lim_kids:
                    if kid in ki_map and ki_map[kid].get("evidence_type") == "AUTHOR_REPORTED_TEXT":
                        report.add_warning(
                            "LIMITATION_ORIGIN_MISMATCH",
                            l_loc,
                            f"{lim.get('origin')} limitation points to AUTHOR_REPORTED_TEXT item '{kid}'.",
                        )

        # Negative result / limitation omission check when paper explicitly contains negative/limitation signals
        pid = str(card.get("paper_id") or "")
        has_neg_signal = any(
            isinstance(sec, Mapping)
            and any(r.get("role") in ("NEGATIVE_RESULT", "COUNTEREXAMPLE") for r in (sec.get("argument_roles") or []) if isinstance(r, Mapping))
            for sec in (card.get("native_sections") or [])
        ) or any(
            ki.get("paper_id") == pid
            and any(r in ("NEGATIVE_RESULT", "COUNTEREXAMPLE") for r in (ki.get("argument_roles") or []))
            for ki in ki_map.values()
        )
        if root_status == "complete" and has_neg_signal:
            comp_neg = comp.get("limitations_negative_results") if isinstance(comp, Mapping) else []
            negative_ids = {kid for kid, item in ki_map.items() if item.get("paper_id") == pid
                            and set(item.get("argument_roles", [])) & {"NEGATIVE_RESULT", "COUNTEREXAMPLE"}}
            covered = {kid for entry in [*(comp_neg or []), *lims] for kid in entry.get("knowledge_item_ids", [])}
            if (not comp_neg and not lims) or (negative_ids and not negative_ids.intersection(covered)):
                report.add_error(
                    "NEGATIVE_RESULT_DROPPED",
                    f"paper_cards[{p_idx}].comparison.limitations_negative_results",
                    "Link negative results or counterexamples to a limitation or the negative-results dimension.",
                    suggested_action="REPLACE_SPAN",
                )

    report.metrics["qualifier_retention_rate"] = round(kept_quals / checked_quals, 4) if checked_quals else None
