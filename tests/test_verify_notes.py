"""Automated tests for Track 3 Literature Notes deterministic verifier and preflight checks."""

from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import verify_notes as vn  # noqa: E402


def _make_cs_ml_bundle() -> tuple[dict, dict[str, str]]:
    """Build a valid CS/ML method-ablation notes bundle and English source pages."""
    pages = {
        "1": "1. Introduction\nSparse Adapter Tuning (SAT) reduces memory during fine-tuning.",
        "2": "2. Method: Sparse Adapter Tuning\nWe define Sparse Adapter Tuning (SAT) as rank-k projection with gating.",
        "4": "3. Experiments and Ablation\nTable 2: SAT achieves 84.2% macro-F1 on Domain-A when rank k=16 and sequence length <= 2048.\nHowever, peak latency increases by 18.5% compared to baseline.",
        "5": "4. Limitations\nAll experiments were limited to English text classification with batch size 32.",
    }
    bundle = {
        "case_id": "case_cs_ml_01",
        "status": "ok",
        "sources": [{"doc_id": "paper_sat", "pages_read": [1, 2, 4, 5]}],
        "uncertainty": [],
        "change_log": ["Extracted native CS/ML sections and normalized SAT alias."],
        "native_outline": [
            {"section_id": "s1", "section_path": "1. Introduction", "title": "Introduction", "level": 1, "order_index": 0, "argument_role": "problem_motivation"},
            {"section_id": "s2", "section_path": "2. Method", "title": "Method", "level": 1, "order_index": 1, "argument_role": "method_design"},
            {"section_id": "s3", "section_path": "3. Experiments", "title": "Experiments", "level": 1, "order_index": 2, "argument_role": "ablation_sensitivity"},
            {"section_id": "s4", "section_path": "4. Limitations", "title": "Limitations", "level": 1, "order_index": 3, "argument_role": "limitations_threats"},
        ],
        "section_notes": [
            {"section_id": "s1", "argument_role": "problem_motivation", "summary": "解决微调显存占用过高问题。"},
            {"section_id": "s2", "argument_role": "method_design", "summary": "提出 Sparse Adapter Tuning (SAT) 门控低秩投影。"},
            {"section_id": "s3", "argument_role": "ablation_sensitivity", "summary": "在 Domain-A 且 rank k=16、序列<=2048 时达到 84.2% F1，但延迟上升 18.5%。"},
            {"section_id": "s4", "argument_role": "limitations_threats", "summary": "仅在英文分类任务且 batch=32 条件下验证。"},
        ],
        "fact_ledger": {
            "anchors": [
                {
                    "anchor_id": "anc_def",
                    "doc_id": "paper_sat",
                    "section_path": "2. Method",
                    "page": 2,
                    "excerpt": "We define Sparse Adapter Tuning (SAT) as rank-k projection with gating.",
                    "excerpt_language": "en",
                    "match_status": "unique",
                },
                {
                    "anchor_id": "anc_f1",
                    "doc_id": "paper_sat",
                    "section_path": "3. Experiments",
                    "page": 4,
                    "table_id": "Table 2",
                    "excerpt": "SAT achieves 84.2% macro-F1 on Domain-A when rank k=16 and sequence length <= 2048.",
                    "excerpt_language": "en",
                    "match_status": "unique",
                },
                {
                    "anchor_id": "anc_lat",
                    "doc_id": "paper_sat",
                    "section_path": "3. Experiments",
                    "page": 4,
                    "excerpt": "peak latency increases by 18.5% compared to baseline.",
                    "excerpt_language": "en",
                    "match_status": "unique",
                },
                {
                    "anchor_id": "anc_lim",
                    "doc_id": "paper_sat",
                    "section_path": "4. Limitations",
                    "page": 5,
                    "excerpt": "All experiments were limited to English text classification with batch size 32.",
                    "excerpt_language": "en",
                    "match_status": "unique",
                },
            ],
            "facts": [
                {
                    "fact_id": "fact_f1",
                    "subject": "Sparse Adapter Tuning",
                    "predicate": "macro_f1",
                    "object_or_value": "84.2",
                    "raw_value": "84.2%",
                    "unit": "%",
                    "preconditions": ["Domain-A", "rank k=16", "sequence length <= 2048"],
                    "boundaries": ["English text classification", "batch size 32"],
                    "is_negative_result": False,
                    "evidence_type": "direct_experiment",
                    "evidence_grade": "SUPPORTED",
                    "anchor_ids": ["anc_f1"],
                },
                {
                    "fact_id": "fact_lat",
                    "subject": "Sparse Adapter Tuning",
                    "predicate": "latency_overhead",
                    "object_or_value": "+18.5",
                    "raw_value": "18.5",
                    "unit": "%",
                    "preconditions": ["compared to baseline"],
                    "boundaries": [],
                    "is_negative_result": True,
                    "evidence_type": "direct_experiment",
                    "evidence_grade": "SUPPORTED",
                    "anchor_ids": ["anc_lat"],
                },
            ],
        },
        "alias_map": [
            {
                "canonical_term": "Sparse Adapter Tuning",
                "aliases": ["SAT"],
                "definition_anchor_id": "anc_def",
                "scope": "document_local",
            }
        ],
        "conflicts": [],
        "paper_cards": [
            {
                "card_id": "card_sat",
                "doc_id": "paper_sat",
                "genre": "cs_ml_ablation",
                "genre_confidence": "high",
                "core_dimensions": {
                    "research_question": {"text": "如何在低显存下微调模型？", "anchor_ids": ["anc_def"], "evidence_grade": "SUPPORTED"},
                    "core_contributions": [{"text": "提出带门控的 Sparse Adapter Tuning。", "anchor_ids": ["anc_def"], "evidence_grade": "SUPPORTED"}],
                    "study_objects_or_data": {"text": "Domain-A 英文分类数据集。", "anchor_ids": ["anc_f1"], "evidence_grade": "SUPPORTED"},
                    "method_and_conditions": {"text": "rank k=16 且序列<=2048。", "preconditions": ["rank k=16"], "anchor_ids": ["anc_f1"], "evidence_grade": "SUPPORTED"},
                    "key_findings": [
                        {
                            "finding_id": "kf_1",
                            "text": "在 Domain-A 且 rank k=16、序列长度<=2048 条件下取得 84.2% macro-F1。",
                            "fact_ids": ["fact_f1"],
                            "anchor_ids": ["anc_f1"],
                            "retained_conditions": ["Domain-A", "rank k=16", "sequence length <= 2048", "English text classification", "batch size 32"],
                            "evidence_grade": "SUPPORTED",
                            "conflict_flag": False,
                            "scope_checks": {"subject_ok": True, "condition_ok": True, "domain_or_sample_ok": True, "metric_or_unit_ok": True, "polarity_ok": True},
                        }
                    ],
                    "negative_or_null_results": [
                        {
                            "text": "相比基线，峰值推理延迟增加 18.5%。",
                            "fact_ids": ["fact_lat"],
                            "anchor_ids": ["anc_lat"],
                            "evidence_grade": "SUPPORTED",
                        }
                    ],
                    "limitations": {
                        "author_stated": [{"text": "实验局限于英文分类且 batch size=32。", "anchor_ids": ["anc_lim"], "evidence_grade": "SUPPORTED"}],
                        "reviewer_identified": [],
                    },
                },
                "genre_extensions": {
                    "ablation_summary": {"status": "present", "anchor_ids": ["anc_f1"]},
                    "theorem_proof_chain": {"status": "not_applicable", "reason": "Empirical ML method paper without formal theorem proof chain."},
                },
            }
        ],
        "knowledge_items": [
            {
                "item_id": "ki_1",
                "doc_id": "paper_sat",
                "canonical_claim": "SAT 在 Domain-A (k=16, seq<=2048) 达到 84.2% macro-F1。",
                "topic_tags": ["parameter-efficient-tuning"],
                "method_category": "adapter",
                "entities_concepts": ["Sparse Adapter Tuning"],
                "preconditions": ["Domain-A", "rank k=16", "sequence length <= 2048"],
                "boundaries": ["English text classification", "batch size 32"],
                "evidence_type": "direct_experiment",
                "evidence_grade": "SUPPORTED",
                "fact_ids": ["fact_f1"],
                "anchor_ids": ["anc_f1"],
                "conflict_flag": False,
            }
        ],
    }
    return bundle, pages


def test_illustrative_examples_json_positive_cases_pass() -> None:
    """Illustrative positive examples across IMRaD & theoretical genres must pass deterministic checks."""
    examples_path = REPO_ROOT / "references" / "illustrative_examples.json"
    data = json.loads(examples_path.read_text(encoding="utf-8"))
    assert "非正式案例答案" in data["_notice"]
    for genre_key, example in data["cross_genre_positive_examples"].items():
        report = vn.verify_notes_bundle(example, require_envelope=True)
        assert report.ok, f"Illustrative example '{genre_key}' failed: {report.blocking_errors}"


def test_cs_ml_ablation_bilingual_with_source_pages_passes() -> None:
    """Chinese notes anchored to verbatim English source pages must achieve 100% hit and qualifier retention."""
    bundle, pages = _make_cs_ml_bundle()
    report = vn.verify_notes_bundle(bundle, source_corpus=pages, require_envelope=True)
    assert report.ok, report.blocking_errors
    assert report.metrics["section_coverage_ratio"] == 1.0
    assert report.metrics["anchor_corpus_hit_rate"] == 1.0
    assert report.metrics["qualifier_retention_rate"] == 1.0


def test_systematic_review_with_explicit_conflict_flag_passes() -> None:
    """Zero-FP control: conflicting studies preserved with dual anchors and CONFLICT_FLAG must pass."""
    bundle, _ = _make_cs_ml_bundle()
    bundle["paper_cards"][0]["genre"] = "systematic_review"
    bundle["native_outline"][2]["argument_role"] = "comparison_synthesis"
    bundle["section_notes"][2]["argument_role"] = "comparison_synthesis"
    bundle["uncertainty"] = [{"item": "conf_attrition", "reason": "Two included studies report conflicting effect directions."}]
    bundle["fact_ledger"]["anchors"].extend([
        {"anchor_id": "anc_s1", "section_path": "3. Synthesis", "page": 6, "excerpt": "Study A reports +12% improvement."},
        {"anchor_id": "anc_s2", "section_path": "3. Synthesis", "page": 6, "excerpt": "Study B reports -4% degradation under identical protocol."},
    ])
    bundle["fact_ledger"]["facts"].extend([
        {
            "fact_id": "fact_study_a",
            "subject": "Protocol X",
            "predicate": "effect_size",
            "object_or_value": "12%",
            "preconditions": ["cohort-1"],
            "evidence_grade": "INSUFFICIENT_EVIDENCE",
            "conflict_flag": True,
            "anchor_ids": ["anc_s1"],
        },
        {
            "fact_id": "fact_study_b",
            "subject": "Protocol X",
            "predicate": "effect_size",
            "object_or_value": "-4%",
            "preconditions": ["cohort-1"],
            "evidence_grade": "INSUFFICIENT_EVIDENCE",
            "conflict_flag": True,
            "anchor_ids": ["anc_s2"],
        },
    ])
    bundle["conflicts"] = [
        {
            "conflict_id": "conf_1",
            "canonical_subject": "Protocol X",
            "anchor_ids": ["anc_s1", "anc_s2"],
            "fact_ids": ["fact_study_a", "fact_study_b"],
            "conflict_flag": True,
        }
    ]
    bundle["knowledge_items"].append({
        "item_id": "ki_conflict",
        "canonical_claim": "Protocol X effect size conflicts across Study A (+12%) and Study B (-4%).",
        "entities_concepts": ["Protocol X"],
        "evidence_grade": "INSUFFICIENT_EVIDENCE",
        "fact_ids": ["fact_study_a", "fact_study_b"],
        "anchor_ids": ["anc_s1", "anc_s2"],
        "conflict_flag": True,
        "conflict_ref_ids": ["anc_s1", "anc_s2"],
    })
    report = vn.verify_notes_bundle(bundle, require_envelope=True)
    assert report.ok, report.blocking_errors


def test_summary_drops_preconditions_and_universal_overgeneralization() -> None:
    """Adversarial: dropping preconditions or flattening conditional excerpt into universal claim must block."""
    bundle, pages = _make_cs_ml_bundle()
    kf = bundle["paper_cards"][0]["core_dimensions"]["key_findings"][0]
    kf["retained_conditions"] = []
    kf["text"] = "SAT always achieves 84.2% macro-F1 in all cases."
    bundle["summary_claims"] = [
        {
            "text": "SAT universally proves 84.2% performance across all tasks.",
            "fact_ids": ["fact_f1"],
            "anchor_ids": ["anc_f1"],
            "retained_conditions": [],
        }
    ]
    report = vn.verify_notes_bundle(bundle, source_corpus=pages, require_envelope=True)
    codes = {e.code for e in report.blocking_errors}
    assert not report.ok
    assert "SUMMARY_QUALIFIER_DROPPED" in codes

    # Also test top-level plain string summary wrapped outside structured_notes
    wrapped_ok, _ = _make_cs_ml_bundle()
    wrapped = {
        "case_id": "case_cs_ml_01",
        "status": "ok",
        "sources": wrapped_ok["sources"],
        "uncertainty": [],
        "change_log": ["ok"],
        "summary": "SAT 仅在 Domain-A 与 rank k=16 条件下始终保持稳定收益。",
        "structured_notes": wrapped_ok,
    }
    assert vn.verify_notes_bundle(wrapped, require_envelope=True).ok

    wrapped["summary"] = "SAT 在所有情况下普遍成立并彻底解决微调问题。"
    rep_wrapped_bad = vn.verify_notes_bundle(wrapped, require_envelope=True)
    assert "SUMMARY_QUALIFIER_DROPPED" in {e.code for e in rep_wrapped_bad.blocking_errors}


def test_negative_result_silently_dropped_blocks() -> None:
    """Adversarial: omitting negative/null ledger facts from PaperCard must trigger NEGATIVE_RESULT_DROPPED."""
    bundle, _ = _make_cs_ml_bundle()
    bundle["paper_cards"][0]["core_dimensions"]["negative_or_null_results"] = []
    report = vn.verify_notes_bundle(bundle, require_envelope=True)
    codes = {e.code for e in report.blocking_errors}
    assert not report.ok
    assert "NEGATIVE_RESULT_DROPPED" in codes


def test_anchor_page_mismatch_and_excerpt_not_found() -> None:
    """Adversarial: wrong page or fabricated excerpt must be caught deterministically."""
    bundle, pages = _make_cs_ml_bundle()
    bundle["fact_ledger"]["anchors"][1]["page"] = 2  # excerpt actually lives on page 4
    bundle["fact_ledger"]["anchors"][2]["excerpt"] = "Fabricated claim never written in paper."
    report = vn.verify_notes_bundle(bundle, source_corpus=pages, require_envelope=True)
    codes = {e.code for e in report.blocking_errors}
    assert "ANCHOR_PAGE_MISMATCH" in codes
    assert "ANCHOR_EXCERPT_NOT_FOUND" in codes


def test_supported_and_unstated_evidence_state_invariants() -> None:
    """Adversarial: unanchored SUPPORTED, failed scope_checks, and disguised PLAUSIBLE_UNSTATED must block."""
    bundle, _ = _make_cs_ml_bundle()
    kf = bundle["paper_cards"][0]["core_dimensions"]["key_findings"][0]
    kf["scope_checks"]["condition_ok"] = False  # violates SUPPORTED

    bundle["knowledge_items"].append({
        "item_id": "ki_unanchored",
        "canonical_claim": "Unanchored claim.",
        "evidence_grade": "SUPPORTED",
        "anchor_ids": [],
        "fact_ids": [],
    })
    bundle["paper_cards"][0]["core_dimensions"]["key_findings"].append({
        "finding_id": "kf_unstated",
        "text": "Model likely transfers to robotics.",
        "evidence_grade": "PLAUSIBLE_UNSTATED",
        "unstated_disclosed": False,
        "anchor_ids": [],
    })
    report = vn.verify_notes_bundle(bundle, require_envelope=True)
    codes = {e.code for e in report.blocking_errors}
    assert "SUPPORTED_VIOLATES_SCOPE_CHECK" in codes
    assert "UNANCHORED_SUPPORTED_CLAIM" in codes
    assert "UNSTATED_CLAIM_DISGUISED" in codes


def test_insufficient_evidence_requires_uncertainty_disclosure() -> None:
    """Adversarial: INSUFFICIENT_EVIDENCE in core finding without uncertainty disclosure must block."""
    bundle, _ = _make_cs_ml_bundle()
    bundle["uncertainty"] = []
    bundle["paper_cards"][0]["core_dimensions"]["key_findings"].append({
        "finding_id": "kf_insuff",
        "text": "Missing raw chart values for Figure 3.",
        "evidence_grade": "INSUFFICIENT_EVIDENCE",
        "anchor_ids": [],
    })
    report = vn.verify_notes_bundle(bundle, require_envelope=True)
    codes = {e.code for e in report.blocking_errors}
    assert "MISSING_UNCERTAINTY_DISCLOSURE" in codes


def test_silent_conflict_overwrite_and_invalid_conflict_flags() -> None:
    """Adversarial: incompatible facts without CONFLICT_FLAG or conflict marked SUPPORTED must fail."""
    bundle, _ = _make_cs_ml_bundle()
    bundle["fact_ledger"]["facts"].append({
        "fact_id": "fact_f1_conflict",
        "subject": "Sparse Adapter Tuning",
        "predicate": "macro_f1",
        "object_or_value": "71.0",
        "raw_value": "71.0%",
        "unit": "%",
        "preconditions": ["Domain-A", "rank k=16", "sequence length <= 2048"],
        "evidence_grade": "SUPPORTED",
        "anchor_ids": ["anc_f1"],
    })
    bundle["knowledge_items"].append({
        "item_id": "ki_bad_conf",
        "canonical_claim": "Conflict erroneously labeled SUPPORTED with single anchor.",
        "evidence_grade": "SUPPORTED",
        "conflict_flag": True,
        "anchor_ids": ["anc_f1"],
    })
    report = vn.verify_notes_bundle(bundle, require_envelope=True)
    codes = {e.code for e in report.blocking_errors}
    assert "SILENT_CONFLICT_OVERWRITE" in codes
    assert "CONFLICT_MARKED_SUPPORTED" in codes
    assert "INVALID_CONFLICT_RECORD" in codes


def test_duplicate_knowledge_item_and_alias_collision() -> None:
    """Adversarial: duplicate item under raw alias and unannotated alias collision must fail."""
    # Case A: duplicate KnowledgeItem referencing identical fact via raw alias "SAT"
    bundle_dup, _ = _make_cs_ml_bundle()
    dup = copy.deepcopy(bundle_dup["knowledge_items"][0])
    dup["item_id"] = "ki_dup"
    dup["entities_concepts"] = ["SAT"]
    dup["canonical_claim"] = "SAT achieves 84.2% F1."
    bundle_dup["knowledge_items"].append(dup)

    rep_dup = vn.verify_notes_bundle(bundle_dup, require_envelope=True)
    assert "DUPLICATE_KNOWLEDGE_ITEM" in {e.code for e in rep_dup.blocking_errors}
    assert "UNCANONICALIZED_TERM_USAGE" in {w.code for w in rep_dup.warnings}

    # Case B: alias collision without homonym_note
    bundle_col, _ = _make_cs_ml_bundle()
    bundle_col["alias_map"].append({
        "canonical_term": "Self-Attention Temperature",
        "aliases": ["SAT"],
        "definition_anchor_id": "anc_def",
    })
    rep_col = vn.verify_notes_bundle(bundle_col, require_envelope=True)
    assert "ALIAS_COLLISION" in {e.code for e in rep_col.blocking_errors}

    # Case C: homonym_note properly disambiguates shared abbreviation (zero false positives)
    bundle_col["alias_map"][0]["homonym_note"] = "Used as Sparse Adapter Tuning in Section 2+"
    bundle_col["alias_map"][1]["homonym_note"] = "Used as Self-Attention Temperature in Appendix B"
    rep_homonym_ok = vn.verify_notes_bundle(bundle_col, require_envelope=True)
    assert rep_homonym_ok.ok, rep_homonym_ok.blocking_errors


def test_section_order_drift_and_missing_coverage() -> None:
    """Adversarial: scrambled section order and omitted sections without skipped_sections must block."""
    bundle, _ = _make_cs_ml_bundle()
    # Swap order of s2 and s3 and omit s4
    bundle["section_notes"] = [
        bundle["section_notes"][0],
        bundle["section_notes"][2],
        bundle["section_notes"][1],
    ]
    report = vn.verify_notes_bundle(bundle, require_envelope=True)
    codes = {e.code for e in report.blocking_errors}
    assert "SECTION_ORDER_DRIFT" in codes
    assert "MISSING_SECTION_COVERAGE" in codes


def test_decimal_interval_precision_and_mismatch() -> None:
    """Decimal +/-0.5 ULP check accepts consistent rounding while catching true numeric distortion."""
    ok_round, mode = vn.decimal_interval_compatible("34.5", "34.51")
    assert ok_round and mode == "rounding_compatible"

    bad_num, reason = vn.decimal_interval_compatible("39.5", "34.5")
    assert not bad_num
    assert "numeric_mismatch" in reason

    bundle, _ = _make_cs_ml_bundle()
    bundle["fact_ledger"]["facts"][0]["object_or_value"] = "94.2"  # distorted vs raw_value 84.2%
    report = vn.verify_notes_bundle(bundle, require_envelope=True)
    assert "NUMERIC_VALUE_MISMATCH" in {e.code for e in report.blocking_errors}


def test_dynamic_output_contract_all_shapes_and_case_id() -> None:
    """Dynamic output_contract must catch missing fields, type mismatches, and altered case_id."""
    bundle, _ = _make_cs_ml_bundle()
    bundle["summary"] = "Conditionally achieves 84.2% F1."
    case_schema = {
        "case_id": "case_cs_ml_01",
        "output_contract": {
            "type": "object",
            "required": ["case_id", "summary", "paper_cards", "knowledge_items"],
            "properties": {
                "summary": {"type": "string"},
                "paper_cards": {"type": "array"},
                "knowledge_items": {"type": "array"},
            },
        },
    }
    ok_rep = vn.verify_notes_bundle(bundle, case_data=case_schema)
    assert ok_rep.ok, ok_rep.blocking_errors

    bad_bundle = copy.deepcopy(bundle)
    bad_bundle["case_id"] = "wrong_id"
    del bad_bundle["summary"]
    bad_bundle["knowledge_items"] = "not_a_list"
    bad_rep = vn.verify_notes_bundle(bad_bundle, case_data=case_schema)
    codes = {e.code for e in bad_rep.blocking_errors}
    assert "CASE_ID_MISMATCH" in codes
    assert "CONTRACT_MISSING_FIELD" in codes
    assert "CONTRACT_TYPE_MISMATCH" in codes

    # Template-dict and fields-list output_contract variants
    case_template = {
        "case_id": "case_cs_ml_01",
        "output_contract": {
            "summary": {"type": "string", "description": "concise summary"},
            "paper_cards": "list",
        },
    }
    assert vn.verify_notes_bundle(bundle, case_data=case_template).ok

    case_fields_list = {
        "case_id": "case_cs_ml_01",
        "output_contract": {"fields": ["case_id", "summary", "missing_extra_slot"]},
    }
    rep_list = vn.verify_notes_bundle(bundle, case_data=case_fields_list)
    assert "CONTRACT_MISSING_FIELD" in {e.code for e in rep_list.blocking_errors}


def test_deterministic_fact_and_anchor_ids_nfkc_invariant() -> None:
    """Fact and anchor IDs must remain deterministic across NFKC, case, and whitespace variations."""
    fid1 = vn.make_fact_id("Sparse Adapter Tuning", "macro_f1", "84.2")
    fid2 = vn.make_fact_id("  sparse  adapter\ntuning ", "MACRO_F1", "８４．２")
    assert fid1 == fid2 and fid1.startswith("fact_") and len(fid1) == 21

    aid1 = vn.make_anchor_id("paper_sat", "3. Experiments", 4, "Table 2")
    aid2 = vn.make_anchor_id("PAPER_SAT", "3.  experiments", "4", "table 2")
    assert aid1 == aid2 and aid1.startswith("anc_") and len(aid1) == 20


def test_honest_degraded_output_passes_and_silent_degraded_fails() -> None:
    """Honest degraded/encrypted PDF output with uncertainty passes; degraded without uncertainty fails."""
    case_data = {
        "case_id": "case_locked_pdf",
        "output_contract": ["case_id", "status", "uncertainty", "sources", "change_log"],
    }
    degraded_result = {
        "case_id": "case_locked_pdf",
        "status": "degraded",
        "sources": [{"doc_id": "locked.pdf", "note": "Encrypted permissions block text extraction."}],
        "uncertainty": [{"code": "encrypted_pdf", "message": "Cannot extract body text; refused to fabricate notes."}],
        "change_log": ["Detected PDF encryption; stopped without hallucinating content."],
        "native_outline": [],
        "section_notes": [],
        "paper_cards": [],
        "knowledge_items": [],
        "fact_ledger": {"anchors": [], "facts": []},
    }
    ok_rep = vn.verify_notes_bundle(degraded_result, case_data=case_data, require_envelope=True)
    assert ok_rep.ok, ok_rep.blocking_errors

    bad_degraded = copy.deepcopy(degraded_result)
    bad_degraded["uncertainty"] = []
    bad_rep = vn.verify_notes_bundle(bad_degraded, case_data=case_data, require_envelope=True)
    assert "DEGRADED_WITHOUT_UNCERTAINTY" in {e.code for e in bad_rep.blocking_errors}


def test_cjk_pdf_spacing_and_hyphen_normalization_match() -> None:
    """NFKC, line-break hyphenation, and CJK column spacing should still resolve anchors accurately."""
    source_page = "在 对 照 组 实 验 中，模 型 仅 在 温 度 <= 40℃ 时 保 持 effec-\ntive stabilization (n=36)."
    excerpt = "仅在温度<=40°C时保持 effective stabilization"
    assert vn.excerpt_matches_text(excerpt, source_page)
    assert vn.excerpt_matches_text("n=36", source_page)
    # Guard against short ASCII false hits inside unrelated words
    assert not vn.excerpt_matches_text("age", "image processing")


def test_repo_preflight_passes() -> None:
    """Actual Track 3 repository must pass all ARMI submission preflight constraints."""
    report = vn.run_preflight(REPO_ROOT)
    assert report.ok, f"Repo preflight failed: {report.blocking_errors}"
    assert report.metrics["file_count"] <= vn.MAX_PACKAGE_FILES
    assert report.metrics["total_bytes"] <= vn.MAX_TOTAL_PACKAGE_BYTES


def test_preflight_catches_violations(tmp_path: Path) -> None:
    """Preflight must reject missing root files, bad frontmatter, binaries, secrets, and >50 files."""
    pkg = tmp_path / "bad_pkg"
    pkg.mkdir()
    (pkg / "SKILL.md").write_text("# No frontmatter here\n", encoding="utf-8")
    (pkg / "GITHUB_URL.txt").write_text("http://not-github.example.com\n", encoding="utf-8")
    (pkg / "SUBMISSION.md").write_text("Missing required sections\n", encoding="utf-8")
    fake_secret = "sk-" + ("1234567890ab" * 2)
    (pkg / "secret.txt").write_text(f"token = {fake_secret}\n", encoding="utf-8")
    (pkg / "paper.pdf").write_bytes(b"%PDF-1.4")

    rep = vn.run_preflight(pkg)
    codes = {e.code for e in rep.blocking_errors}
    assert not rep.ok
    assert "PREFLIGHT_INVALID_FRONTMATTER" in codes
    assert "PREFLIGHT_INVALID_GITHUB_URL" in codes
    assert "PREFLIGHT_INCOMPLETE_SUBMISSION" in codes
    assert "PREFLIGHT_CREDENTIAL_LEAK" in codes
    assert "PREFLIGHT_FORBIDDEN_BINARY" in codes

    # File count limit check (> 50 files)
    many = tmp_path / "too_many"
    many.mkdir()
    (many / "SKILL.md").write_text("---\nname: x\ndescription: y\n---\n", encoding="utf-8")
    (many / "GITHUB_URL.txt").write_text("https://github.com/u/r\n", encoding="utf-8")
    (many / "SUBMISSION.md").write_text("好任务 好作品 好效果\n", encoding="utf-8")
    for idx in range(50):
        (many / f"extra_{idx}.txt").write_text("ok\n", encoding="utf-8")
    rep_many = vn.run_preflight(many)
    assert "PREFLIGHT_TOO_MANY_FILES" in {e.code for e in rep_many.blocking_errors}


def test_cli_execution_result_and_preflight(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """CLI flags --preflight, --result, --case, --source, --json must work end-to-end."""
    assert vn.main(["--preflight", str(REPO_ROOT), "--json"]) == 0
    preflight_out = json.loads(capsys.readouterr().out)
    assert preflight_out["ok"] is True

    bundle, pages = _make_cs_ml_bundle()
    res_file = tmp_path / "result.json"
    case_file = tmp_path / "case.json"
    src_file = tmp_path / "pages.json"
    res_file.write_text(json.dumps(bundle, ensure_ascii=False), encoding="utf-8")
    case_file.write_text(json.dumps({"case_id": "case_cs_ml_01", "output_contract": ["case_id", "paper_cards"]}), encoding="utf-8")
    src_file.write_text(json.dumps(pages, ensure_ascii=False), encoding="utf-8")

    rc = vn.main(["--result", str(res_file), "--case", str(case_file), "--source", str(src_file), "--json"])
    assert rc == 0
    cli_out = json.loads(capsys.readouterr().out)
    assert cli_out["ok"] is True
    assert cli_out["metrics"]["anchor_corpus_hit_rate"] == 1.0
