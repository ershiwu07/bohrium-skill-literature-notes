"""Automated unit and integration tests for Track 3 Literature Notes v2 (Canonical Schema 1.0.0)."""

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

import anchor_verifier as av  # noqa: E402
import contract_validator as cv  # noqa: E402
import fact_ledger as fl  # noqa: E402
import normalize as norm  # noqa: E402
import repair as rep  # noqa: E402
import source_parser as sp  # noqa: E402
import structure_mapper as sm  # noqa: E402
import verify_notes as vn  # noqa: E402


def _load_example() -> dict:
    path = REPO_ROOT / "references" / "paper_knowledge.example.json"
    return norm.read_json_strict(path)


def _review_pending() -> dict:
    return {"machine_status": "pass", "semantic_status": "pending", "confidence": None, "reviewer": None}


def test_canonical_example_passes_full_verification() -> None:
    """references/paper_knowledge.example.json must pass Schema 1.0.0 and all cross-object checks."""
    example = _load_example()
    report = vn.verify_notes_bundle(example)
    assert report.ok, f"Canonical example failed: {report.blocking_errors}"
    assert report.metrics["paper_count"] == 2
    assert report.metrics["qualifier_retention_rate"] == 1.0


def test_strict_json_rejects_nan_infinity_and_duplicate_keys(tmp_path: Path) -> None:
    """Strict JSON loader must reject NaN, Infinity, and duplicate keys; atomic_write_json round-trips."""
    with pytest.raises(ValueError, match="non-finite"):
        norm.loads_json_strict('{"x": NaN}')
    with pytest.raises(ValueError, match="non-finite"):
        norm.loads_json_strict('{"x": Infinity}')
    with pytest.raises(ValueError, match="Duplicate"):
        norm.loads_json_strict('{"a": 1, "a": 2}')

    out_path = tmp_path / "sub" / "atomic.json"
    norm.atomic_write_json(out_path, {"hello": "世界", "val": "1.23"})
    assert norm.read_json_strict(out_path) == {"hello": "世界", "val": "1.23"}


def test_all_genres_and_local_router() -> None:
    """Verify 4 primary genres, MIXED/UNKNOWN routing fallback, and UNKNOWN fallback_used enforcement."""
    assert sm.route_document_type(["Materials and Methods", "Participants", "Results"])["primary"] == "IMRAD_EXPERIMENT"
    assert sm.route_document_type(["Model Architecture", "Ablation Study"])["primary"] == "CS_ML_METHOD_ABLATION"
    assert sm.route_document_type(["Theorem 1", "Proof of Lemma 2"])["primary"] == "THEORY_DERIVATION"
    assert sm.route_document_type(["Search Strategy", "PRISMA", "Heterogeneity"])["primary"] == "SYSTEMATIC_REVIEW_SURVEY"
    assert sm.route_document_type(["Theorem 1", "Ablation Study"])["primary"] == "MIXED"
    unk = sm.route_document_type(["Overview", "Appendix"])
    assert unk["primary"] == "UNKNOWN" and unk["fallback_used"] is True

    rec = _load_example()
    rec["paper_cards"][0]["document_type"] = {"primary": "UNKNOWN", "confidence": 0.2, "signals": [], "fallback_used": False}
    report = vn.verify_notes_bundle(rec)
    assert "MISSING_UNKNOWN_FALLBACK_FLAG" in {e.code for e in report.blocking_errors}


def test_illegal_01_unanchored_and_non_unique_supported() -> None:
    """Illegal fixture 1: SUPPORTED cannot have 0 anchors or rely on ambiguous/unbound anchors."""
    rec = _load_example()
    rec["knowledge_items"][0]["anchor_ids"] = []
    rec["knowledge_items"][0]["fact_ids"] = []
    rec["anchors"][1]["anchor_status"] = "ambiguous"
    report = vn.verify_notes_bundle(rec)
    codes = {e.code for e in report.blocking_errors}
    assert "UNANCHORED_SUPPORTED_CLAIM" in codes
    assert "NON_UNIQUE_ANCHOR_FOR_SUPPORTED" in codes


def test_illegal_02_duplicate_ids_across_objects() -> None:
    """Illegal fixture 2: duplicate IDs within or across object classes must block."""
    rec = _load_example()
    dup_fact = copy.deepcopy(rec["fact_ledger"][0])
    rec["fact_ledger"].append(dup_fact)
    rec["anchors"][0]["anchor_id"] = "paper:transformer"  # cross-object collision
    report = vn.verify_notes_bundle(rec)
    assert "DUPLICATE_ID" in {e.code for e in report.blocking_errors}


def test_illegal_03_cross_sentence_evidence_borrowing() -> None:
    """Illegal fixture 3: isolated sentence whitelist rejects citing evidence belonging to another item."""
    rec = _load_example()
    audit_verdicts = [
        {
            "claim_id": "ki:transformer:architecture",
            "evidence_ids": ["fact:ntk:limit"],  # belongs to NTK, not Transformer!
        }
    ]
    report = vn.verify_notes_bundle(rec, claims_audit=audit_verdicts)
    assert "CROSS_SENTENCE_EVIDENCE_BORROWING" in {e.code for e in report.blocking_errors}


def test_illegal_04_summary_qualifier_stripping_vs_risk_flag() -> None:
    """Illegal fixture 4: stripping qualifiers without QUALIFIER_RISK blocks; flagging QUALIFIER_RISK stays non-blocking risk."""
    rec = _load_example()
    rec["knowledge_items"][1]["qualifiers"] = []
    rec["knowledge_items"][1]["statement_zh"] = "NTK 在所有情况下始终保持确定性常数。"
    rec["knowledge_items"][1]["statement_original"] = "NTK stays constant universally."
    rep_bad = vn.verify_notes_bundle(rec)
    codes = {e.code for e in rep_bad.blocking_errors}
    assert "UNFLAGGED_QUALIFIER_DROP" in codes

    # When flagged with QUALIFIER_RISK (and core_findings also avoids unflagged drop), it becomes non-blocking risk
    rec_risk = _load_example()
    rec_risk["knowledge_items"][1]["qualifiers"] = []
    rec_risk["knowledge_items"][1]["statement_zh"] = "NTK 收敛到显式极限核。"
    rec_risk["knowledge_items"][1]["statement_original"] = "NTK converges to an explicit limiting kernel."
    rec_risk["knowledge_items"][1]["flags"] = ["QUALIFIER_RISK"]
    rep_risk = vn.verify_notes_bundle(rec_risk)
    assert rep_risk.ok, rep_risk.blocking_errors
    assert any(r.code == "QUALIFIER_RISK" for r in rep_risk.risks)


def test_illegal_05_decimal_rounding_and_unit_mismatch() -> None:
    """Illegal fixture 5: Decimal +/-0.5 ULP allows consistent rounding while rejecting distortion and percent/ratio mixups."""
    ok_exact, _ = norm.decimal_interval_compatible("34.5", "34.50", claimed_unit="%", source_unit="%")
    ok_round, _ = norm.decimal_interval_compatible("34.5", "34.51", claimed_unit="ms", source_unit="ms")
    bad_num, _ = norm.decimal_interval_compatible("34.6", "34.51", claimed_unit="ms", source_unit="ms")
    bad_pct, _ = norm.decimal_interval_compatible("0.345", "34.5%", claimed_unit="ratio", source_unit="%")
    bad_unit, _ = norm.decimal_interval_compatible("12.0", "12.0", claimed_unit="mg", source_unit="g")

    assert ok_exact and ok_round
    assert not bad_num and not bad_pct and not bad_unit


def test_illegal_06_alias_ambiguity_cycle_and_duplicate_item() -> None:
    """Illegal fixture 6: alias cycles, unflagged ambiguous aliases, and duplicate KnowledgeItems must block."""
    rec = _load_example()
    # Cycle: A -> B -> A
    rec["paper_cards"][1]["alias_map"] = [
        {"alias_id": "alias:a", "surface": "Alpha", "canonical_id": "c:b", "canonical_form": "Beta", "scope": "paper_local", "status": "explicit", "anchor_ids": ["anchor:ntk:abstract"]},
        {"alias_id": "alias:b", "surface": "Beta", "canonical_id": "c:a", "canonical_form": "Alpha", "scope": "paper_local", "status": "explicit", "anchor_ids": ["anchor:ntk:abstract"]},
        {"alias_id": "alias:amb", "surface": "NTK", "canonical_id": "c:ntk", "canonical_form": "Neural Tangent Kernel", "scope": "paper_local", "status": "ambiguous", "anchor_ids": ["anchor:ntk:abstract"]},
    ]
    # Duplicate KnowledgeItem referencing identical fact_ids & entities
    dup_ki = copy.deepcopy(rec["knowledge_items"][1])
    dup_ki["item_id"] = "ki:ntk:limit:dup"
    rec["knowledge_items"].append(dup_ki)

    report = vn.verify_notes_bundle(rec)
    codes = {e.code for e in report.blocking_errors}
    assert "ALIAS_CYCLE" in codes
    assert "AMBIGUOUS_ALIAS_UNFLAGGED" in codes
    assert "DUPLICATE_KNOWLEDGE_ITEM" in codes


def test_illegal_07_conflict_dual_anchors_and_silent_overwrite() -> None:
    """Illegal fixture 7: silent conflict overwrite blocks; dual-anchored CONFLICT_FLAG passes; CONFLICT marked SUPPORTED fails."""
    rec = _load_example()
    f2 = copy.deepcopy(rec["fact_ledger"][1])
    f2["fact_id"] = "fact:ntk:limit:conflict"
    f2["object"] = {"lexical": "diverges_and_varies_stochastically", "unit": None}
    rec["fact_ledger"].append(f2)
    rep_silent = vn.verify_notes_bundle(rec)
    assert "SILENT_CONFLICT_OVERWRITE" in {e.code for e in rep_silent.blocking_errors}

    # Now add a second distinct anchor, mark CONFLICT_FLAG and CONTRADICTED -> must pass!
    anc2 = copy.deepcopy(rec["anchors"][1])
    anc2["anchor_id"] = "anchor:ntk:sec6"
    anc2["physical_page"] = 8
    anc2["printed_page"] = "8"
    anc2["section_path"] = ["6 Numerical experiments"]
    rec["anchors"].append(anc2)
    rec["fact_ledger"][1]["evidence_status"] = "CONTRADICTED"
    rec["fact_ledger"][1]["flags"] = ["CONFLICT_FLAG"]
    f2["anchor_ids"] = ["anchor:ntk:sec6"]
    f2["evidence_status"] = "CONTRADICTED"
    f2["flags"] = ["CONFLICT_FLAG"]
    rec["knowledge_items"][1]["evidence_status"] = "CONTRADICTED"
    rec["knowledge_items"][1]["flags"] = ["CONFLICT_FLAG"]
    rec["knowledge_items"][1]["fact_ids"] = ["fact:ntk:limit", "fact:ntk:limit:conflict"]
    rec["knowledge_items"][1]["anchor_ids"] = ["anchor:ntk:abstract", "anchor:ntk:sec6"]
    rep_dual = vn.verify_notes_bundle(rec)
    assert rep_dual.ok, rep_dual.blocking_errors

    # Marking conflict as SUPPORTED must fail
    rec["fact_ledger"][1]["evidence_status"] = "SUPPORTED"
    rep_bad_grade = vn.verify_notes_bundle(rec)
    assert "CONFLICT_MARKED_SUPPORTED" in {e.code for e in rep_bad_grade.blocking_errors}


def test_illegal_08_missing_required_fields_and_dynamic_contract() -> None:
    """Illegal fixture 8: schema additionalProperties, missing case_id, and contract roundtrip/projection."""
    rec = _load_example()
    case_data = {
        "case_id": "demo:cross-paper",
        "output_contract": {
            "type": "object",
            "required": ["case_id", "papers", "notes"],
            "properties": {
                "case_id": {"type": "string"},
                "papers": {"type": "array"},
                "notes": {"type": "array"},
            },
        },
    }
    projected = cv.project_to_contract(rec, case_data)
    assert projected["case_id"] == "demo:cross-paper"
    assert len(projected["papers"]) == 2
    assert len(projected["notes"]) == 2
    proj_rep = norm.VerificationReport(ok=True)
    cv.verify_output_contract(projected, case_data, proj_rep)
    assert proj_rep.ok, proj_rep.blocking_errors

    # Now mutate canonical record with missing case_id, extra unknown field, and bad roundtrip
    bad = copy.deepcopy(rec)
    del bad["case_id"]
    bad["unexpected_extra"] = 123
    bad["contract_mapping"]["roundtrip_pass"] = False
    rep_bad = vn.verify_notes_bundle(bad, case_data=case_data)
    codes = {e.code for e in rep_bad.blocking_errors}
    assert "SCHEMA_REQUIRED_FIELD" in codes
    assert "SCHEMA_ADDITIONAL_PROPERTY" in codes
    assert "CASE_ID_MISMATCH" in codes
    assert "CONTRACT_ROUNDTRIP_FAILED" in codes


def test_illegal_09_over_budget_offsets_bbox_and_cycles() -> None:
    """Illegal fixture 9: >900s, >64 requests, >16384 tokens, negative/inverted offsets, bad bbox, cyclic parent_id."""
    rec = _load_example()
    rec["run"] = {
        "elapsed_seconds": 901,
        "model_requests": 65,
        "max_response_tokens": 20000,
        "ocr_pages": 0,
        "status": "budget_exceeded",
    }
    rec["anchors"][0]["char_start"] = -1
    rec["anchors"][0]["char_end"] = 10
    rec["anchors"][1]["bbox"] = {"x0": 100, "y0": 50, "x1": 90, "y1": 80, "unit": "pdf_pt"}
    rec["paper_cards"][0]["native_sections"][0]["parent_id"] = "sec:transformer:variations"
    rec["paper_cards"][0]["native_sections"][1]["parent_id"] = "sec:transformer:abstract"

    report = vn.verify_notes_bundle(rec)
    codes = {e.code for e in report.blocking_errors}
    assert "BUDGET_TIME_EXCEEDED" in codes
    assert "BUDGET_REQUESTS_EXCEEDED" in codes
    assert "BUDGET_TOKENS_EXCEEDED" in codes
    assert "STATUS_BUDGET_INCONSISTENT" in codes
    assert "INVALID_CHAR_OFFSET" in codes
    assert "INVALID_BBOX_GEOMETRY" in codes
    assert "SECTION_CYCLE" in codes


def test_anchor_corpus_matching_offsets_and_cjk_normalization() -> None:
    """Verify Unicode codepoint offset slicing, page mismatch, missing excerpt, and CJK PDF spacing."""
    rec = _load_example()
    ntk_page1 = (
        "Abstract\n"
        "While the NTK is random at initialization and varies during training, "
        "in the infinite-width limit it converges to an explicit limiting kernel and it stays constant during training."
    )
    excerpt = rec["anchors"][1]["excerpt"]
    start = ntk_page1.index(excerpt)
    end = start + len(excerpt)
    rec["anchors"][1]["char_start"] = start
    rec["anchors"][1]["char_end"] = end

    corpus = {
        "src:transformer": {
            "1": "We propose a new simple network architecture, the Transformer, based solely on attention mechanisms, dispensing with recurrence and convolutions entirely."
        },
        "src:ntk": {"1": ntk_page1, "2": "Section 2 details."},
    }
    ok_rep = vn.verify_notes_bundle(rec, source_corpus=corpus)
    assert ok_rep.ok, ok_rep.blocking_errors
    assert ok_rep.metrics["anchor_corpus_unique_rate"] == 1.0

    # Page mismatch
    rec["anchors"][1]["physical_page"] = 2
    bad_page_rep = vn.verify_notes_bundle(rec, source_corpus=corpus)
    assert "ANCHOR_PAGE_MISMATCH" in {e.code for e in bad_page_rep.blocking_errors}

    # Offset mismatch on correct page
    rec["anchors"][1]["physical_page"] = 1
    rec["anchors"][1]["char_start"] = 0
    rec["anchors"][1]["char_end"] = 8
    bad_off_rep = vn.verify_notes_bundle(rec, source_corpus=corpus)
    assert "ANCHOR_OFFSET_MISMATCH" in {e.code for e in bad_off_rep.blocking_errors}

    # CJK PDF spacing + line-break hyphenation resilience + short ASCII boundary guard
    cjk_page = "在 对 照 组 中 仅 在 温 度 <= 40℃ 时 保 持 effec-\ntive stabilization (n=36)."
    assert av.excerpt_matches_text("仅在温度<=40°C时保持 effective stabilization", cjk_page) == 1
    assert av.excerpt_matches_text("age", "image processing") == 0


def test_boundary_exception_degraded_outputs_and_safe_partial() -> None:
    """Honest partial/failed outputs with uncertainty disclosure pass; degraded without uncertainty fails."""
    case_data = {"case_id": "case:locked_pdf", "output_contract": ["case_id", "status", "uncertainties"]}
    failed = cv.safe_partial_result(
        case_data,
        "ENCRYPTED_SOURCE",
        "PDF permissions lock body extraction.",
        {"elapsed_seconds": 12.0, "model_requests": 0, "max_response_tokens": 16384, "ocr_pages": 0, "status": "failed"},
    )
    rep_ok = vn.verify_notes_bundle(failed, case_data=case_data)
    assert rep_ok.ok, rep_ok.blocking_errors

    bad_failed = copy.deepcopy(failed)
    bad_failed["uncertainties"] = []
    rep_bad = vn.verify_notes_bundle(bad_failed, case_data=case_data)
    assert "DEGRADED_WITHOUT_UNCERTAINTY" in {e.code for e in rep_bad.blocking_errors}


def test_repo_preflight_passes_and_catches_violations(tmp_path: Path) -> None:
    """Actual Track 3 repo must pass preflight; invalid packages must be blocked cleanly."""
    rep_repo = vn.run_preflight(REPO_ROOT)
    assert rep_repo.ok, rep_repo.blocking_errors
    assert rep_repo.metrics["file_count"] <= vn.MAX_PACKAGE_FILES
    assert rep_repo.metrics["total_bytes"] <= vn.MAX_TOTAL_PACKAGE_BYTES

    bad_pkg = tmp_path / "bad_pkg"
    bad_pkg.mkdir()
    (bad_pkg / "SKILL.md").write_text("# Missing frontmatter\n", encoding="utf-8")
    (bad_pkg / "GITHUB_URL.txt").write_text("http://example.com\n", encoding="utf-8")
    (bad_pkg / "SUBMISSION.md").write_text("Incomplete\n", encoding="utf-8")
    fake_tok = "sk-" + ("a1b2c3d4" * 3)
    (bad_pkg / "leak.txt").write_text(f"key={fake_tok}\n", encoding="utf-8")
    (bad_pkg / "doc.pdf").write_bytes(b"%PDF-1.4")

    rep_bad = vn.run_preflight(bad_pkg)
    codes = {e.code for e in rep_bad.blocking_errors}
    assert "PREFLIGHT_MISSING_SCHEMA" in codes
    assert "PREFLIGHT_INVALID_FRONTMATTER" in codes
    assert "PREFLIGHT_INVALID_GITHUB_URL" in codes
    assert "PREFLIGHT_INCOMPLETE_SUBMISSION" in codes
    assert "PREFLIGHT_CREDENTIAL_LEAK" in codes
    assert "PREFLIGHT_FORBIDDEN_BINARY" in codes


def test_cli_end_to_end(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Verify CLI --preflight and --result/--case/--json return clean exit code 0."""
    assert vn.main(["--preflight", str(REPO_ROOT), "--json"]) == 0
    pref_json = json.loads(capsys.readouterr().out)
    assert pref_json["ok"] is True

    ex_path = REPO_ROOT / "references" / "paper_knowledge.example.json"
    case_path = tmp_path / "case.json"
    case_path.write_text(json.dumps({"case_id": "demo:cross-paper", "output_contract": ["case_id", "paper_cards"]}), encoding="utf-8")
    assert vn.main(["--result", str(ex_path), "--case", str(case_path), "--json"]) == 1
    assert "CONTRACT_HASH_MISMATCH" in capsys.readouterr().out
    rec = _load_example()
    rec["contract_mapping"]["output_contract_sha256"] = cv.hash_output_contract(norm.read_json_strict(case_path)["output_contract"])
    ex_path = tmp_path / "bound.json"
    norm.atomic_write_json(ex_path, rec)
    assert vn.main(["--result", str(ex_path), "--case", str(case_path), "--json"]) == 0
    res_json = json.loads(capsys.readouterr().out)
    assert res_json["ok"] is True


def test_cross_domain_catalysis_alias_conflict_and_condition_transfer() -> None:
    """Mechanism transfer: chemistry catalysis alias-masked conflict and arbitrary domain conditions work without hardcoding."""
    rec = _load_example()
    rec["paper_cards"] = [rec["paper_cards"][0]]
    card = rec["paper_cards"][0]
    card["paper_id"] = "paper:chem:catz"
    card["document_type"] = {"primary": "IMRAD_EXPERIMENT", "confidence": 0.9, "signals": ["reaction yield"], "fallback_used": False}
    card["native_sections"] = [
        {
            "section_id": "sec:chem:res",
            "heading_original": "Catalytic Yield",
            "level": 1,
            "order": 0,
            "parent_id": None,
            "section_path": ["Catalytic Yield"],
            "anchor_ids": ["anchor:chem:p2", "anchor:chem:p5"],
            "argument_roles": [{"role": "RESULT", "confidence": 0.9, "anchor_ids": ["anchor:chem:p2"]}],
        }
    ]
    card["alias_map"] = [
        {
            "alias_id": "alias:catz",
            "surface": "Cat-Z",
            "canonical_id": "concept:cat_z",
            "canonical_form": "Catalyst Z",
            "scope": "paper_local",
            "status": "explicit",
            "anchor_ids": ["anchor:chem:p2"],
        }
    ]
    rec["anchors"] = [
        {
            "anchor_id": "anchor:chem:p2",
            "source_id": "src:transformer",
            "section_path": ["Catalytic Yield"],
            "paragraph_index": 0,
            "physical_page": 2,
            "printed_page": "2",
            "bbox": None,
            "figure_label": None,
            "table_ref": None,
            "equation_label": None,
            "char_start": None,
            "char_end": None,
            "offset_unit": "unicode_codepoint",
            "text_version_sha256": None,
            "excerpt": "Catalyst Z achieved 82.0% yield only when T <= 300K.",
            "excerpt_normalized": "catalyst z achieved 82.0% yield only when t <= 300k.",
            "extraction_confidence": None,
            "anchor_status": "unique",
        },
        {
            "anchor_id": "anchor:chem:p5",
            "source_id": "src:transformer",
            "section_path": ["Catalytic Yield"],
            "paragraph_index": 1,
            "physical_page": 5,
            "printed_page": "5",
            "bbox": None,
            "figure_label": None,
            "table_ref": None,
            "equation_label": None,
            "char_start": None,
            "char_end": None,
            "offset_unit": "unicode_codepoint",
            "text_version_sha256": None,
            "excerpt": "Appendix notes Cat-Z gave 64.0% yield when T <= 300K.",
            "excerpt_normalized": "appendix notes cat-z gave 64.0% yield when t <= 300k.",
            "extraction_confidence": None,
            "anchor_status": "unique",
        },
    ]
    rec["fact_ledger"] = [
        {
            "fact_id": "fact:chem:1",
            "paper_id": "paper:chem:catz",
            "canonical_key": "chem|yield|sec2",
            "subject": "Catalyst Z",
            "predicate": "reaction_yield",
            "object": {"lexical": "82.0%", "unit": "%"},
            "qualifiers": [{"type": "PARAMETER", "text": "T <= 300K", "anchor_ids": ["anchor:chem:p2"]}],
            "anchor_ids": ["anchor:chem:p2"],
            "evidence_status": "SUPPORTED",
            "review": _review_pending(),
            "flags": [],
        },
        {
            "fact_id": "fact:chem:2",
            "paper_id": "paper:chem:catz",
            "canonical_key": "chem|yield|appendix",
            "subject": "Cat-Z",
            "predicate": "reaction_yield",
            "object": {"lexical": "64.0", "unit": None},
            "qualifiers": [{"type": "PARAMETER", "text": "T <= 300K", "anchor_ids": ["anchor:chem:p5"]}],
            "anchor_ids": ["anchor:chem:p5"],
            "evidence_status": "SUPPORTED",
            "review": _review_pending(),
            "flags": [],
        },
    ]
    rec["knowledge_items"] = [
        {
            "item_id": "ki:chem:1",
            "paper_id": "paper:chem:catz",
            "section_ids": ["sec:chem:res"],
            "statement_zh": "仅在温度<=300K条件下，Catalyst Z 产率为 82.0%。",
            "statement_original": "Catalyst Z achieved 82.0% yield only when T <= 300K.",
            "topic_tags": ["catalysis"],
            "method_tags": [],
            "entity_ids": ["concept:cat_z"],
            "evidence_type": "DIRECT_EXPERIMENT",
            "argument_roles": ["RESULT"],
            "fact_ids": ["fact:chem:1"],
            "anchor_ids": ["anchor:chem:p2"],
            "qualifiers": [{"type": "PARAMETER", "text": "温度 <= 300K", "anchor_ids": ["anchor:chem:p2"]}],
            "evidence_status": "SUPPORTED",
            "review": _review_pending(),
            "uncertainty_ids": [],
            "flags": [],
            "relations": [],
        }
    ]
    card["comparison"]["core_findings"] = [
        {"text": "仅在温度<=300K条件下，Catalyst Z 产率为 82.0%。", "knowledge_item_ids": ["ki:chem:1"], "review": _review_pending()}
    ]
    card["comparison"]["research_question"] = []
    card["comparison"]["core_contributions"] = []

    # Alias-masked conflict across distinct canonical_keys and unit/% mismatch must be caught!
    rep_conflict = vn.verify_notes_bundle(rec)
    assert "SILENT_CONFLICT_OVERWRITE" in {e.code for e in rep_conflict.blocking_errors}

    # Resolving to single fact verifies cross-lingual condition preservation passes without domain keywords
    rec["fact_ledger"] = [rec["fact_ledger"][0]]
    rep_ok = vn.verify_notes_bundle(rec)
    assert rep_ok.ok, rep_ok.blocking_errors


def test_unconditioned_definitional_fact_allows_universal_statement() -> None:
    """Zero-FP control: universal phrasing on an unconditioned Fact (qualifiers=[]) must pass cleanly."""
    rec = _load_example()
    rec["paper_cards"][0]["comparison"]["core_findings"] = [
        {
            "text": "Transformer 架构完全基于注意力机制，始终不使用循环或卷积。",
            "knowledge_item_ids": ["ki:transformer:architecture"],
            "review": _review_pending(),
        }
    ]
    report = vn.verify_notes_bundle(rec)
    assert report.ok, report.blocking_errors
    assert not report.risks


def test_ambiguous_alias_punctuation_and_cjk_adjacency() -> None:
    """Ambiguous aliases adjacent to CJK characters or punctuation must be caught without matching substrings."""
    assert norm.term_occurs_in_text("NTK", "在(NTK), 或NTK收敛中") is True
    assert norm.term_occurs_in_text("NTK", "unintended intk token") is False

    rec = _load_example()
    rec["paper_cards"][1]["alias_map"][0]["status"] = "ambiguous"
    rec["knowledge_items"][1]["statement_zh"] = "在无限宽度极限下，NTK收敛到显式极限核。"
    rec["knowledge_items"][1]["statement_original"] = "In the infinite-width limit, (NTK) converges."
    report = vn.verify_notes_bundle(rec)
    assert "AMBIGUOUS_ALIAS_UNFLAGGED" in {e.code for e in report.blocking_errors}


def test_multihop_table_continuation_cycle() -> None:
    """Multi-hop table_ref continuation cycle (Table 3a -> Table 3b -> Table 3a) must be caught."""
    rec = _load_example()
    anc_a = copy.deepcopy(rec["anchors"][0])
    anc_a["anchor_id"] = "anchor:tbl:a"
    anc_a["table_ref"] = {"table_id": "Table 3a", "row_keys": ["r1"], "column_keys": ["c1"], "continuation_of": "Table 3b"}
    anc_b = copy.deepcopy(rec["anchors"][0])
    anc_b["anchor_id"] = "anchor:tbl:b"
    anc_b["table_ref"] = {"table_id": "Table 3b", "row_keys": ["r2"], "column_keys": ["c1"], "continuation_of": "Table 3a"}
    rec["anchors"].extend([anc_a, anc_b])
    report = vn.verify_notes_bundle(rec)
    assert "TABLE_CONTINUATION_CYCLE" in {e.code for e in report.blocking_errors}


def test_cross_section_duplicate_knowledge_item_via_distinct_facts() -> None:
    """Two distinct fact_ids expressing identical canonical content split into 2 KnowledgeItems must be flagged."""
    rec = _load_example()
    f_dup = copy.deepcopy(rec["fact_ledger"][0])
    f_dup["fact_id"] = "fact:transformer:architecture:sec3"
    rec["fact_ledger"].append(f_dup)
    ki_dup = copy.deepcopy(rec["knowledge_items"][0])
    ki_dup["item_id"] = "ki:transformer:architecture:dup"
    ki_dup["fact_ids"] = ["fact:transformer:architecture:sec3"]
    rec["knowledge_items"].append(ki_dup)
    report = vn.verify_notes_bundle(rec)
    assert "DUPLICATE_KNOWLEDGE_ITEM" in {e.code for e in report.blocking_errors}


def test_arbitrary_custom_harbor_contract_projection_and_projected_mode() -> None:
    """Arbitrary Harbor output_contract must be checked via projection round-trip AND directly in projected mode."""
    rec = _load_example()
    custom_case = {
        "case_id": "demo:cross-paper",
        "output_contract": {
            "type": "object",
            "required": ["case_id", "executive_brief", "study_table"],
            "properties": {
                "case_id": {"type": "string"},
                "executive_brief": {"type": "array"},
                "study_table": {"type": "array"},
            },
        },
    }
    # Without mapping executive_brief / study_table, canonical round-trip check must catch missing fields!
    rec["contract_mapping"]["output_contract_sha256"] = cv.hash_output_contract(custom_case["output_contract"])
    rep_unmapped = vn.verify_notes_bundle(rec, case_data=custom_case)
    assert "CONTRACT_MISSING_FIELD" in {e.code for e in rep_unmapped.blocking_errors}

    # With proper field_maps, canonical record passes and projected Harbor result.json passes directly!
    rec["contract_mapping"]["field_maps"] = [
        {"source_path": "/knowledge_items", "target_path": "/executive_brief", "required": True, "preserve_null": True},
        {"source_path": "/paper_cards", "target_path": "/study_table", "required": True, "preserve_null": True},
    ]
    rep_canon_ok = vn.verify_notes_bundle(rec, case_data=custom_case)
    assert rep_canon_ok.ok, rep_canon_ok.blocking_errors

    projected_result = cv.project_to_contract(rec, custom_case)
    rep_proj_ok = vn.verify_notes_bundle(projected_result, case_data=custom_case)
    assert rep_proj_ok.ok, rep_proj_ok.blocking_errors
    assert rep_proj_ok.metrics["verification_mode"] == "projected_contract"


def test_scientific_notation_decimal_compatibility_and_bounds() -> None:
    """Decimal ULP checker must support scientific notation (e-notation, 10^k, Unicode superscripts) and guard extreme exponents."""
    assert norm.decimal_interval_compatible("1.5e-4", "0.00015") == (True, "exact")
    assert norm.decimal_interval_compatible("1.5×10⁻⁴", "0.000152")[0] is True
    assert norm.decimal_interval_compatible("1.5 × 10^{-4}", "0.00019")[0] is False
    assert norm.decimal_interval_compatible("10⁴", "10000") == (True, "exact")
    assert norm.decimal_interval_compatible("10⁻⁶", "1e-6") == (True, "exact")
    assert norm.decimal_interval_compatible("-2.5E+3", "-2500") == (True, "exact")
    assert norm.parse_decimal("1e9999999") is None


def test_source_parser_text_truncation_corrupt_pdf_and_two_column_order(tmp_path: Path) -> None:
    """source_parser must detect truncation, corrupt PDFs, two-column reading order, and uncertain layouts."""
    # Multi-page plain text with max_pages budget cap
    txt_file = tmp_path / "long_paper.txt"
    txt_file.write_text(
        "1. Introduction\nWe study attention.\f"
        "2. Ablation\nWe evaluate F1 on benchmark.\f"
        "3. Appendix\nExtra proofs.",
        encoding="utf-8",
    )
    out_json = tmp_path / "extracted.json"
    assert sp.main(["--input", str(txt_file), "--out", str(out_json), "--source-id", "src:transformer", "--max-pages", "2", "--json"]) == 0
    bundle = norm.read_json_strict(out_json)
    assert bundle["source"]["source_id"] == "src:transformer"
    assert bundle["source"]["text_layer_status"] == "usable"
    assert bundle["stats"]["total_pages"] == 3
    assert bundle["stats"]["extracted_pages"] == 2
    assert any(u["code"] == "TRUNCATED_INPUT" for u in bundle["uncertainties"])
    assert len(bundle["candidate_headings"]) == 2

    # Corrupt PDF created strictly inside tmp_path (never in repo)
    bad_pdf = tmp_path / "broken.pdf"
    bad_pdf.write_bytes(b"%PDF-1.4\n%%corrupted-body-no-xref")
    bad_bundle = sp.inspect_and_extract_source(bad_pdf)
    assert bad_bundle["source"]["text_layer_status"] == "corrupt"
    assert any(u["code"] == "CORRUPT_SOURCE" for u in bad_bundle["uncertainties"])

    # Geometric two-column word ordering: title banner + left column top-to-bottom + right column top-to-bottom
    words = [
        {"text": "Paper", "x0": 150, "x1": 240, "top": 20, "bottom": 35},
        {"text": "Title", "x0": 250, "x1": 360, "top": 20, "bottom": 35},
        {"text": "Left1", "x0": 40, "x1": 90, "top": 80, "bottom": 92},
        {"text": "a1", "x0": 95, "x1": 120, "top": 80, "bottom": 92},
        {"text": "a2", "x0": 125, "x1": 150, "top": 80, "bottom": 92},
        {"text": "Left2", "x0": 40, "x1": 90, "top": 110, "bottom": 122},
        {"text": "b1", "x0": 95, "x1": 120, "top": 110, "bottom": 122},
        {"text": "b2", "x0": 125, "x1": 150, "top": 110, "bottom": 122},
        {"text": "Right1", "x0": 320, "x1": 370, "top": 80, "bottom": 92},
        {"text": "c1", "x0": 375, "x1": 400, "top": 80, "bottom": 92},
        {"text": "c2", "x0": 405, "x1": 430, "top": 80, "bottom": 92},
        {"text": "Right2", "x0": 320, "x1": 370, "top": 110, "bottom": 122},
        {"text": "d1", "x0": 375, "x1": 400, "top": 110, "bottom": 122},
        {"text": "d2", "x0": 405, "x1": 430, "top": 110, "bottom": 122},
    ]
    ordered, uncertain = sp.order_page_words(words, page_width=600.0)
    assert not uncertain
    assert ordered.splitlines() == ["Paper Title", "Left1 a1 a2", "Left2 b1 b2", "Right1 c1 c2", "Right2 d1 d2"]

    # Interleaved wide crossing blocks inside column band trigger reading_order_uncertain=True
    interleaved = words + [
        {"text": f"WideSpan{i}", "x0": 100, "x1": 500, "top": 85 + i * 5, "bottom": 95 + i * 5}
        for i in range(4)
    ]
    _, uncertain_flag = sp.order_page_words(interleaved, page_width=600.0)
    assert uncertain_flag is True


def test_source_parser_bundle_consumed_by_verify_notes_and_project_cli(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """verify_notes must consume source_parser extracted.json directly and support --project atomic Harbor export."""
    rec = _load_example()
    src_txt = tmp_path / "transformer.txt"
    src_txt.write_text(
        "Abstract\nWe propose a new simple network architecture, the Transformer, based solely on attention mechanisms, dispensing with recurrence and convolutions entirely.",
        encoding="utf-8",
    )
    extracted_path = tmp_path / "extracted.json"
    sp.main(["--input", str(src_txt), "--out", str(extracted_path), "--source-id", "src:transformer"])

    # Drop NTK paper so single-source corpus resolves src:transformer cleanly
    rec_single = copy.deepcopy(rec)
    rec_single["sources"] = [rec["sources"][0]]
    rec_single["paper_cards"] = [rec["paper_cards"][0]]
    rec_single["knowledge_items"] = [rec["knowledge_items"][0]]
    rec_single["fact_ledger"] = [rec["fact_ledger"][0]]
    rec_single["anchors"] = [rec["anchors"][0]]
    rec_single["contract_mapping"]["field_maps"] = [
        {"source_path": "/paper_cards", "target_path": "/papers", "required": True, "preserve_null": True},
        {"source_path": "/knowledge_items", "target_path": "/notes", "required": True, "preserve_null": True},
    ]
    rec_path = tmp_path / "canonical.json"
    case_path = tmp_path / "case.json"
    out_result_path = tmp_path / "output" / "result.json"
    norm.atomic_write_json(
        case_path,
        {
            "case_id": "demo:cross-paper",
            "output_contract": {"type": "object", "required": ["case_id", "papers", "notes"]},
        },
    )

    rec_single["contract_mapping"]["output_contract_sha256"] = cv.hash_output_contract(norm.read_json_strict(case_path)["output_contract"])
    norm.atomic_write_json(rec_path, rec_single)
    rc = vn.main([
        "--result", str(rec_path),
        "--case", str(case_path),
        "--source", str(extracted_path),
        "--project", str(out_result_path),
        "--json",
    ])
    assert rc == 0
    cli_report = json.loads(capsys.readouterr().out)
    assert cli_report["ok"] is True
    assert cli_report["metrics"]["anchor_corpus_unique_rate"] == 1.0
    assert cli_report["metrics"]["projected_ok"] is True
    assert out_result_path.is_file()

    # Secondary independent validation of the projected /app/output/result.json
    assert vn.main(["--result", str(out_result_path), "--case", str(case_path), "--json"]) == 0
    sec_report = json.loads(capsys.readouterr().out)
    assert sec_report["ok"] is True
    assert sec_report["metrics"]["verification_mode"] == "projected_contract"

    # --project must refuse to write when verification fails
    bad_rec = copy.deepcopy(rec_single)
    bad_rec["knowledge_items"][0]["anchor_ids"] = []
    bad_rec["knowledge_items"][0]["fact_ids"] = []
    bad_path = tmp_path / "bad_canonical.json"
    blocked_out = tmp_path / "output" / "blocked_result.json"
    norm.atomic_write_json(bad_path, bad_rec)
    assert vn.main(["--result", str(bad_path), "--case", str(case_path), "--project", str(blocked_out), "--json"]) == 1
    _ = capsys.readouterr()
    assert not blocked_out.exists()


def test_unicode_format_control_chars_normalized() -> None:
    """All Unicode Cf format controls (zero-width space, BOM, word joiner, soft hyphen) must normalize cleanly."""
    dirty = "\ufeffcata\u200blytic ac\u00adtiv\u2060ity at 1.5\u200be-4 mol/L"
    assert norm.normalize_text(dirty) == "catalytic activity at 1.5e-4 mol/l"
    assert av.excerpt_matches_text("catalytic activity", dirty) == 1
    assert av.excerpt_matches_text("enzymatic activity", dirty) == 0
    assert norm.decimal_interval_compatible("1.5\u200be-4", "0.00015") == (True, "exact")
