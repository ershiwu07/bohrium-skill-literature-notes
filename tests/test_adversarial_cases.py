"""Synthetic adversarial fixtures (ADV-01 through ADV-05) per ANTIGRAVITY_HANDOFF.md Section 9.

Explicitly marked synthetic adversarial test cases — NOT official competition case answers.
"""

from __future__ import annotations

import copy
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import normalize as norm  # noqa: E402
import repair as rep  # noqa: E402
import verify_notes as vn  # noqa: E402


def _load_example() -> dict:
    return norm.read_json_strict(REPO_ROOT / "references" / "paper_knowledge.example.json")


def _rev() -> dict:
    return {"machine_status": "pass", "semantic_status": "pending", "confidence": None, "reviewer": None}


def test_adv01_theory_qualifier_stripping_and_replace_span_repair() -> None:
    """ADV-01 (Synthetic): Stripping NTK infinite-width premise fails; REPLACE_SPAN repair passes."""
    rec = _load_example()
    rec["knowledge_items"][1]["qualifiers"] = []
    rec["knowledge_items"][1]["statement_zh"] = "NTK 在训练中始终为确定性常数。"
    rec["knowledge_items"][1]["statement_original"] = "NTK stays deterministic constant universally."
    rec["paper_cards"][1]["comparison"]["core_findings"][0]["text"] = "NTK 在训练中始终为确定性常数。"

    rep_bad = vn.verify_notes_bundle(rec)
    codes = {e.code for e in rep_bad.blocking_errors}
    assert "UNFLAGGED_QUALIFIER_DROP" in codes
    assert "SUMMARY_QUALIFIER_DROPPED" in codes

    # Localized repair via REPLACE_SPAN restores precondition without deleting conclusion
    repaired = rep.apply_replace_span(
        rec,
        "ki:ntk:limit",
        "在无限宽度极限下，NTK 收敛到显式极限核并在训练中保持不变。",
        modification_id="mod:adv01:repair",
        reason="Restored infinite-width limit precondition via REPLACE_SPAN.",
        anchor_ids=["anchor:ntk:abstract"],
        restored_qualifiers=[
            {"type": "THEORETICAL_ASSUMPTION", "text": "in the infinite-width limit", "anchor_ids": ["anchor:ntk:abstract"]}
        ],
    )
    assert repaired is True
    rec["paper_cards"][1]["comparison"]["core_findings"][0]["text"] = "在无限宽度极限下，NTK 收敛到显式极限核并在训练中保持不变。"
    rep_ok = vn.verify_notes_bundle(rec)
    assert rep_ok.ok, rep_ok.blocking_errors


def test_adv02_clinical_negative_subgroup_dropped() -> None:
    """ADV-02 (Synthetic): Omitting no-respiratory-support null/harm subgroup and overgeneralizing must block."""
    rec = _load_example()
    # Replace paper 0 with a synthetic IMRaD clinical record
    card = rec["paper_cards"][0]
    card["paper_id"] = "paper:synth:clinical"
    card["document_type"]["primary"] = "IMRAD_EXPERIMENT"
    card["native_sections"] = [
        {
            "section_id": "sec:clin:res",
            "heading_original": "Results",
            "level": 1,
            "order": 0,
            "parent_id": None,
            "section_path": ["Results"],
            "anchor_ids": ["anchor:clin:neg"],
            "argument_roles": [{"role": "RESULT", "confidence": 0.95, "anchor_ids": ["anchor:clin:neg"]}, {"role": "NEGATIVE_RESULT", "confidence": 0.95, "anchor_ids": ["anchor:clin:neg"]}],
        }
    ]
    rec["anchors"] = [
        {
            "anchor_id": "anchor:clin:neg",
            "source_id": "src:transformer",
            "section_path": ["Results"],
            "paragraph_index": 0,
            "physical_page": 3,
            "printed_page": "3",
            "bbox": None,
            "figure_label": "Figure 2",
            "table_ref": None,
            "equation_label": None,
            "char_start": None,
            "char_end": None,
            "offset_unit": "unicode_codepoint",
            "text_version_sha256": None,
            "excerpt": "No clear benefit was observed among patients receiving no respiratory support (rate ratio 1.19).",
            "excerpt_normalized": "no clear benefit was observed among patients receiving no respiratory support (rate ratio 1.19).",
            "extraction_confidence": None,
            "anchor_status": "unique",
        },
        rec["anchors"][1],
    ]
    rec["fact_ledger"] = [
        {
            "fact_id": "fact:clin:benefit",
            "paper_id": "paper:synth:clinical",
            "canonical_key": "dex|mortality|oxygen_subgroup",
            "subject": "Dexamethasone 6mg",
            "predicate": "mortality_28d",
            "object": {"lexical": "lower_mortality_with_oxygen", "unit": None},
            "qualifiers": [{"type": "SAMPLE_SCOPE", "text": "receiving respiratory support", "anchor_ids": ["anchor:clin:neg"]}],
            "anchor_ids": ["anchor:clin:neg"],
            "evidence_status": "SUPPORTED",
            "review": _rev(),
            "flags": [],
        },
        rec["fact_ledger"][1],
    ]
    rec["knowledge_items"] = [
        {
            "item_id": "ki:clin:overgen",
            "paper_id": "paper:synth:clinical",
            "section_ids": ["sec:clin:res"],
            "statement_zh": "地塞米松降低所有住院患者死亡率。",
            "statement_original": "Dexamethasone lowers mortality in all hospitalized patients.",
            "topic_tags": ["clinical-trial"],
            "method_tags": ["RCT"],
            "entity_ids": [],
            "evidence_type": "DIRECT_EXPERIMENT",
            "argument_roles": ["RESULT", "NEGATIVE_RESULT"],
            "fact_ids": ["fact:clin:benefit"],
            "anchor_ids": ["anchor:clin:neg"],
            "qualifiers": [],
            "evidence_status": "SUPPORTED",
            "review": _rev(),
            "uncertainty_ids": [],
            "flags": [],
            "relations": [],
        },
        rec["knowledge_items"][1],
    ]
    card["comparison"] = {
        "research_question": [],
        "objects_inputs": [],
        "methods_conditions": [],
        "core_contributions": [],
        "core_findings": [{"text": "地塞米松降低所有住院患者死亡率。", "knowledge_item_ids": ["ki:clin:overgen"], "review": _rev()}],
        "limitations_negative_results": [],
        "reproducibility_availability": [],
    }
    card["limitations"] = []

    rep_bad = vn.verify_notes_bundle(rec)
    codes = {e.code for e in rep_bad.blocking_errors}
    assert "UNFLAGGED_QUALIFIER_DROP" in codes
    assert "NEGATIVE_RESULT_DROPPED" in codes


def test_adv03_cross_page_continuation_table_shift() -> None:
    """ADV-03 (Synthetic): Cross-page Table 3 continuation row shift must preserve both candidates with CONFLICT_FLAG."""
    rec = _load_example()
    rec["anchors"].extend([
        {
            "anchor_id": "anchor:tbl3:p8",
            "source_id": "src:transformer",
            "section_path": ["6 Results", "6.2 Model Variations"],
            "paragraph_index": None,
            "physical_page": 8,
            "printed_page": "8",
            "bbox": None,
            "figure_label": None,
            "table_ref": {"table_id": "Table 3", "row_keys": ["big"], "column_keys": ["BLEU"], "continuation_of": None},
            "equation_label": None,
            "char_start": None,
            "char_end": None,
            "offset_unit": "unicode_codepoint",
            "text_version_sha256": None,
            "excerpt": "Table 3 row big BLEU = 26.4",
            "excerpt_normalized": "table 3 row big bleu = 26.4",
            "extraction_confidence": None,
            "anchor_status": "unique",
        },
        {
            "anchor_id": "anchor:tbl3:p9",
            "source_id": "src:transformer",
            "section_path": ["6 Results", "6.2 Model Variations"],
            "paragraph_index": None,
            "physical_page": 9,
            "printed_page": "9",
            "bbox": None,
            "figure_label": None,
            "table_ref": {"table_id": "Table 3b", "row_keys": ["big"], "column_keys": ["BLEU"], "continuation_of": "Table 3"},
            "equation_label": None,
            "char_start": None,
            "char_end": None,
            "offset_unit": "unicode_codepoint",
            "text_version_sha256": None,
            "excerpt": "Table 3b shifted row big BLEU = 25.8",
            "excerpt_normalized": "table 3b shifted row big bleu = 25.8",
            "extraction_confidence": None,
            "anchor_status": "unique",
        },
    ])
    rec["fact_ledger"].extend([
        {
            "fact_id": "fact:tbl3:big:a",
            "paper_id": "paper:transformer",
            "canonical_key": "transformer|big|bleu",
            "subject": "Transformer big",
            "predicate": "BLEU",
            "object": {"lexical": "26.4", "unit": "BLEU"},
            "qualifiers": [],
            "anchor_ids": ["anchor:tbl3:p8"],
            "evidence_status": "SUPPORTED",
            "review": _rev(),
            "flags": [],
        },
        {
            "fact_id": "fact:tbl3:big:b",
            "paper_id": "paper:transformer",
            "canonical_key": "transformer|big|bleu",
            "subject": "Transformer big",
            "predicate": "BLEU",
            "object": {"lexical": "25.8", "unit": "BLEU"},
            "qualifiers": [],
            "anchor_ids": ["anchor:tbl3:p9"],
            "evidence_status": "SUPPORTED",
            "review": _rev(),
            "flags": [],
        },
    ])
    # Without CONFLICT_FLAG, silent collapse must fail
    rep_silent = vn.verify_notes_bundle(rec)
    assert "SILENT_CONFLICT_OVERWRITE" in {e.code for e in rep_silent.blocking_errors}

    # Retaining both candidates with CONFLICT_FLAG and INSUFFICIENT_EVIDENCE + uncertainty must pass
    rec["fact_ledger"][-2]["evidence_status"] = "INSUFFICIENT_EVIDENCE"
    rec["fact_ledger"][-2]["flags"] = ["CONFLICT_FLAG"]
    rec["fact_ledger"][-1]["evidence_status"] = "INSUFFICIENT_EVIDENCE"
    rec["fact_ledger"][-1]["flags"] = ["CONFLICT_FLAG"]
    rec["uncertainties"].append({
        "uncertainty_id": "unc:tbl3:shift",
        "scope": "fact",
        "code": "CONFLICT_FLAG",
        "message": "Synthetic continuation table row misalignment between 26.4 and 25.8.",
        "severity": "warning",
        "affected_ids": ["fact:tbl3:big:a", "fact:tbl3:big:b"],
    })
    rep_ok = vn.verify_notes_bundle(rec)
    assert rep_ok.ok, rep_ok.blocking_errors


def test_adv04_missing_formula_and_assumptions_no_hallucination() -> None:
    """ADV-04 (Synthetic): Unrecoverable formula/assumptions must mark FORMULA_UNRECOVERABLE + INSUFFICIENT_EVIDENCE."""
    rec = _load_example()
    rec["uncertainties"].append({
        "uncertainty_id": "unc:formula:th2",
        "scope": "knowledge_item",
        "code": "FORMULA_UNRECOVERABLE",
        "message": "Synthetic missing Theorem 2 assumptions and unreadable formula glyph.",
        "severity": "warning",
        "affected_ids": ["ki:ntk:th2"],
    })
    rec["knowledge_items"].append({
        "item_id": "ki:ntk:th2",
        "paper_id": "paper:ntk",
        "section_ids": ["sec:ntk:abstract"],
        "statement_zh": "Theorem 2 完整假设与公式文本不可恢复，暂不补写。",
        "statement_original": None,
        "topic_tags": ["ntk"],
        "method_tags": [],
        "entity_ids": ["concept:ntk"],
        "evidence_type": "THEORETICAL_DERIVATION",
        "argument_roles": ["THEOREM"],
        "fact_ids": [],
        "anchor_ids": [],
        "qualifiers": [],
        "evidence_status": "INSUFFICIENT_EVIDENCE",
        "review": _rev(),
        "uncertainty_ids": ["unc:formula:th2"],
        "flags": ["FORMULA_UNRECOVERABLE"],
        "relations": [],
    })
    rep_honest = vn.verify_notes_bundle(rec)
    assert rep_honest.ok, rep_honest.blocking_errors

    # If model fabricates SUPPORTED from memory with no anchor, it must block
    rec["knowledge_items"][-1]["evidence_status"] = "SUPPORTED"
    rep_halluc = vn.verify_notes_bundle(rec)
    assert "UNANCHORED_SUPPORTED_CLAIM" in {e.code for e in rep_halluc.blocking_errors}


def test_adv05_alias_dedup_vs_conflict_control() -> None:
    """ADV-05 (Synthetic): Same concept+condition+value merged with 2 anchors passes; distinct condition/value conflict must not silently collapse."""
    rec = _load_example()
    # Add second supporting anchor to existing ki:ntk:limit (safe merge with 2 anchors)
    anc_p4 = copy.deepcopy(rec["anchors"][1])
    anc_p4["anchor_id"] = "anchor:ntk:sec3"
    anc_p4["physical_page"] = 4
    anc_p4["printed_page"] = "4"
    anc_p4["section_path"] = ["3 Kernel gradient"]
    rec["anchors"].append(anc_p4)
    rec["knowledge_items"][1]["anchor_ids"].append("anchor:ntk:sec3")
    rep_merged = vn.verify_notes_bundle(rec)
    assert rep_merged.ok, rep_merged.blocking_errors

    # Different condition/value under same subject/predicate/qualifiers without CONFLICT_FLAG must block
    f_diff = copy.deepcopy(rec["fact_ledger"][1])
    f_diff["fact_id"] = "fact:ntk:limit:diff"
    f_diff["object"] = {"lexical": "varies_strongly_during_training", "unit": None}
    f_diff["anchor_ids"] = ["anchor:ntk:sec3"]
    rec["fact_ledger"].append(f_diff)
    rep_conflict = vn.verify_notes_bundle(rec)
    assert "SILENT_CONFLICT_OVERWRITE" in {e.code for e in rep_conflict.blocking_errors}
