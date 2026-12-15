"""Cross-discipline tests for the 3 generalized FIA engineering mechanisms (v2.3).

Covers:
1. audit_batch.py: priority-ordered packet building, strict isolated-whitelist parsing,
   legacy envelope degradation, anti-borrowing / anti-scope-violation checks, and
   non-destructive REPLACE_SPAN / DISCLOSE_UNCERTAINTY repair application + CLI.
2. source_parser.py: unruled / LaTeX three-line table column inference, cell row
   extraction, geometric cross-page continuation header inheritance, misaligned
   continuation flagging (TABLE_CONTINUATION_MISMATCH), and zero-FP separation.
3. fact_ledger.py: whitelisted Decimal derivations (delta.v1, abs_delta.v1,
   rel_change_pct.v1, ratio.v1, share_pct.v1, sum.v1) with interval propagation,
   scientific notation, zero-denominator guard, unit mismatch, and cycle rejection.
"""

from __future__ import annotations

import copy
import json
import sys
from decimal import Decimal
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import audit_batch as ab  # noqa: E402
import anchor_verifier as av  # noqa: E402
import fact_ledger as fl  # noqa: E402
import normalize as norm  # noqa: E402
import source_parser as sp  # noqa: E402
import verify_notes as vn  # noqa: E402


def _load_example() -> dict:
    return norm.read_json_strict(REPO_ROOT / "references" / "paper_knowledge.example.json")


def _rev_pending() -> dict:
    return {"machine_status": "pass", "semantic_status": "pending", "confidence": None, "reviewer": None}


def _scope_ok() -> dict:
    return {
        "subject_ok": True,
        "condition_ok": True,
        "sample_or_domain_ok": True,
        "metric_or_unit_ok": True,
        "polarity_ok": True,
    }


# ---------------------------------------------------------------------------
# 1. audit_batch.py — Strict Batch Semantic Review & Isolated Whitelists
# ---------------------------------------------------------------------------


def test_audit_batch_packet_parse_validation_and_apply(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Verify build_review_packet, strict parse_review_batch invariants, apply_review_batch, and CLI."""
    rec = _load_example()
    # Trigger a QUALIFIER_RISK on NTK KnowledgeItem
    rec["knowledge_items"][1]["qualifiers"] = []
    rec["knowledge_items"][1]["statement_zh"] = "NTK 收敛到显式极限核。"
    rec["knowledge_items"][1]["statement_original"] = "NTK converges to an explicit limiting kernel."
    rec["knowledge_items"][1]["flags"] = ["QUALIFIER_RISK"]

    pre_report = vn.verify_notes_bundle(rec)
    assert pre_report.ok
    assert any(r.code == "QUALIFIER_RISK" for r in pre_report.risks)

    packet = ab.build_review_packet(rec, pre_report, only_high_risk=True)
    expected = frozenset(packet["expected_claim_ids"])
    whitelists = {cid: frozenset(eids) for cid, eids in packet["whitelists"].items()}
    assert "ki:ntk:limit" in expected
    assert "comparison:paper:ntk:core_findings:0" in expected
    # Transformer item is low-risk and must not bloat high-risk batch
    assert "ki:transformer:architecture" not in expected

    # Legacy envelope {"issues": [...]} degrades cleanly to degraded_legacy (never ok, never applied)
    leg = ab.parse_review_batch({"issues": ["minor phrasing"]}, expected_claim_ids=expected, whitelists=whitelists)
    assert leg.status == "degraded_legacy"
    assert leg.legacy_warnings == ("minor phrasing",)
    with pytest.raises(ValueError, match="Cannot apply non-ok"):
        ab.apply_review_batch(rec, leg)

    # Corrupted legacy rejected as failed
    assert ab.parse_review_batch({"issues": [123]}, expected_claim_ids=expected, whitelists=whitelists).status == "failed"

    # Cross-sentence evidence borrowing (citing Transformer fact on NTK claim) must be rejected
    bad_borrow = {
        "schema_version": "review_batch.v1",
        "status": "ok",
        "assessments": [
            {
                "claim_id": "ki:ntk:limit",
                "evidence_status": "SUPPORTED",
                "qualifier_verdict": "RETAINED",
                "evidence_ids": ["fact:transformer:architecture"],
                "coverage_note": "Borrowed from another paper.",
                "scope_checks": _scope_ok(),
                "suggested_action": None,
            },
            {
                "claim_id": "comparison:paper:ntk:core_findings:0",
                "evidence_status": "SUPPORTED",
                "qualifier_verdict": "RETAINED",
                "evidence_ids": ["ki:ntk:limit"],
                "coverage_note": "Covered.",
                "scope_checks": _scope_ok(),
                "suggested_action": None,
            },
        ],
    }
    res_borrow = ab.parse_review_batch(bad_borrow, expected_claim_ids=expected, whitelists=whitelists)
    assert res_borrow.status == "failed"
    assert "unrelated_evidence:ki:ntk:limit" in (res_borrow.failure_reason or "")

    # SUPPORTED contradicting False scope check or qualifier_verdict=DROPPED must be rejected
    bad_scope = copy.deepcopy(bad_borrow)
    bad_scope["assessments"][0]["evidence_ids"] = ["fact:ntk:limit", "anchor:ntk:abstract"]
    bad_scope["assessments"][0]["scope_checks"]["condition_ok"] = False
    assert "supported_contradicts_failed_scope_check" in (
        ab.parse_review_batch(bad_scope, expected_claim_ids=expected, whitelists=whitelists).failure_reason or ""
    )

    bad_drop = copy.deepcopy(bad_borrow)
    bad_drop["assessments"][0]["evidence_ids"] = ["fact:ntk:limit", "anchor:ntk:abstract"]
    bad_drop["assessments"][0]["qualifier_verdict"] = "DROPPED"
    assert "supported_with_dropped_qualifier" in (
        ab.parse_review_batch(bad_drop, expected_claim_ids=expected, whitelists=whitelists).failure_reason or ""
    )

    # Missing claim or DISCLOSE_UNCERTAINTY on SUPPORTED rejected
    bad_disclose = copy.deepcopy(bad_borrow)
    bad_disclose["assessments"][0]["evidence_ids"] = ["fact:ntk:limit"]
    bad_disclose["assessments"][0]["suggested_action"] = "DISCLOSE_UNCERTAINTY"
    assert "disclose_uncertainty_on_supported" in (
        ab.parse_review_batch(bad_disclose, expected_claim_ids=expected, whitelists=whitelists).failure_reason or ""
    )

    # Valid review batch with REPLACE_SPAN repair -> apply -> passes full verify_notes_bundle cleanly
    valid_batch = {
        "schema_version": "review_batch.v1",
        "status": "ok",
        "assessments": [
            {
                "claim_id": "ki:ntk:limit",
                "evidence_status": "SUPPORTED",
                "qualifier_verdict": "RETAINED",
                "evidence_ids": ["fact:ntk:limit", "anchor:ntk:abstract"],
                "coverage_note": "Restored infinite-width precondition from anchor:ntk:abstract.",
                "scope_checks": _scope_ok(),
                "suggested_action": "REPLACE_SPAN",
                "replacement_text": "在无限宽度极限下，NTK 收敛到显式极限核并在训练中保持不变。",
            },
            {
                "claim_id": "comparison:paper:ntk:core_findings:0",
                "evidence_status": "SUPPORTED",
                "qualifier_verdict": "RETAINED",
                "evidence_ids": ["ki:ntk:limit", "fact:ntk:limit", "anchor:ntk:abstract"],
                "coverage_note": "Core finding preserves limiting condition.",
                "scope_checks": _scope_ok(),
                "suggested_action": None,
            },
        ],
    }
    rec_path = tmp_path / "rec.json"
    pkt_path = tmp_path / "packet.json"
    batch_path = tmp_path / "batch.json"
    out_path = tmp_path / "repaired.json"
    norm.atomic_write_json(rec_path, rec)
    norm.atomic_write_json(batch_path, valid_batch)

    assert ab.main(["--build-packet", "--result", str(rec_path), "--out", str(pkt_path), "--json"]) == 0
    _ = capsys.readouterr()
    assert ab.main(["--apply-batch", "--result", str(rec_path), "--packet", str(pkt_path), "--batch", str(batch_path), "--out", str(out_path), "--json"]) == 0
    cli_res = json.loads(capsys.readouterr().out)
    assert cli_res["ok"] is True

    repaired = norm.read_json_strict(out_path)
    ki_ntk = next(k for k in repaired["knowledge_items"] if k["item_id"] == "ki:ntk:limit")
    assert ki_ntk["review"]["semantic_status"] == "model_checked"
    assert ki_ntk["review"]["semantic_status"] != "human_confirmed"
    assert "QUALIFIER_RISK" not in ki_ntk["flags"]
    assert len(ki_ntk["qualifiers"]) == 1
    assert any(m["operation"] == "REPLACE_SPAN" for m in repaired["modifications"])

    post_report = vn.verify_notes_bundle(repaired)
    assert post_report.ok, post_report.blocking_errors
    assert not post_report.risks


def test_audit_batch_disclose_uncertainty_downgrade() -> None:
    """DISCLOSE_UNCERTAINTY on INSUFFICIENT_EVIDENCE updates uncertainties[] and keeps record valid."""
    rec = _load_example()
    rec["knowledge_items"][0]["flags"] = ["QUALIFIER_RISK"]
    packet = ab.build_review_packet(rec, only_high_risk=True)
    expected = frozenset(packet["expected_claim_ids"])
    whitelists = {cid: frozenset(eids) for cid, eids in packet["whitelists"].items()}
    batch = {
        "schema_version": "review_batch.v1",
        "status": "ok",
        "assessments": [
            {
                "claim_id": "ki:transformer:architecture",
                "evidence_status": "INSUFFICIENT_EVIDENCE",
                "qualifier_verdict": "NOT_APPLICABLE",
                "evidence_ids": [],
                "coverage_note": "Source table missing exact parameter count for comparison.",
                "scope_checks": _scope_ok(),
                "suggested_action": "DISCLOSE_UNCERTAINTY",
            }
        ],
    }
    parsed = ab.parse_review_batch(batch, expected_claim_ids=expected, whitelists=whitelists)
    assert parsed.status == "ok"
    updated = ab.apply_review_batch(rec, parsed)
    assert any(u["code"] == "BATCH_REVIEW_UNCERTAINTY" for u in updated["uncertainties"])
    assert any(m["operation"] == "DISCLOSE_UNCERTAINTY" for m in updated["modifications"])
    assert vn.verify_notes_bundle(updated).ok


# ---------------------------------------------------------------------------
# 2. source_parser.py — Unruled Three-Line Tables & Cross-Page Continuations
# ---------------------------------------------------------------------------


def test_unruled_three_line_table_column_inference_and_extraction() -> None:
    """Infer column intervals on an unruled LaTeX booktabs table and extract exact cells."""
    words = [
        # Row 0 (header)
        {"text": "Model", "x0": 40, "x1": 75, "top": 100, "bottom": 112},
        {"text": "Variant", "x0": 79, "x1": 115, "top": 100, "bottom": 112},  # 4pt intra-cell space
        {"text": "BLEU", "x0": 200, "x1": 235, "top": 100, "bottom": 112},
        {"text": "Latency", "x0": 310, "x1": 355, "top": 100, "bottom": 112},
        # Row 1
        {"text": "Base", "x0": 40, "x1": 68, "top": 122, "bottom": 134},
        {"text": "Model", "x0": 72, "x1": 105, "top": 122, "bottom": 134},
        {"text": "27.3", "x0": 202, "x1": 228, "top": 122, "bottom": 134},
        {"text": "100ms", "x0": 312, "x1": 348, "top": 122, "bottom": 134},
        # Row 2
        {"text": "Sparse", "x0": 40, "x1": 78, "top": 142, "bottom": 154},
        {"text": "Gate", "x0": 82, "x1": 108, "top": 142, "bottom": 154},
        {"text": "29.1", "x0": 202, "x1": 228, "top": 142, "bottom": 154},
        {"text": "118ms", "x0": 312, "x1": 348, "top": 142, "bottom": 154},
    ]
    col_bounds = sp.infer_column_bounds_from_words(words, page_width=500.0, min_gap=8.0)
    assert len(col_bounds) == 3
    rows = sp.extract_unruled_table_rows(words, col_bounds, top=95.0, bottom=160.0)
    assert rows == [
        ("Model Variant", "BLEU", "Latency"),
        ("Base Model", "27.3", "100ms"),
        ("Sparse Gate", "29.1", "118ms"),
    ]


def test_cross_page_table_continuations_aligned_misaligned_and_zero_fp() -> None:
    """Detect geometric continuations, flag mismatched explicit continuations, and avoid false merges."""
    cols_3 = ((40.0, 150.0), (150.0, 280.0), (280.0, 420.0))
    cols_2 = ((40.0, 200.0), (200.0, 420.0))

    # Case A: Geometric continuation (page 4 bottom -> page 5 top with matching col_bounds)
    t1 = sp.TableSnapshot(
        table_id="Table 2",
        page=4,
        bbox=(40.0, 500.0, 420.0, 720.0),
        page_height=800.0,
        col_bounds=cols_3,
        headers=("Arm", "N", "Mortality"),
        rows=(("Control", "4321", "25.7%"),),
    )
    t2_cont = sp.TableSnapshot(
        table_id="tbl:p5:1",
        page=5,
        bbox=(40.0, 70.0, 420.0, 210.0),
        page_height=800.0,
        col_bounds=cols_3,
        headers=(),
        rows=(("Treatment", "2104", "22.9%"),),
    )
    # Case B: Unrelated table in middle of page 6 with different columns -> must NOT merge!
    t3_indep = sp.TableSnapshot(
        table_id="Table 3",
        page=6,
        bbox=(40.0, 350.0, 420.0, 500.0),
        page_height=800.0,
        col_bounds=cols_2,
        headers=("Subgroup", "HR"),
        rows=(("No O2", "1.19"),),
    )
    # Case C: Explicit "Table 3 (continued)" on page 7 with shifted/mismatched column count -> TABLE_CONTINUATION_MISMATCH
    t4_bad_cont = sp.TableSnapshot(
        table_id="tbl:p7:1",
        page=7,
        bbox=(40.0, 80.0, 420.0, 190.0),
        page_height=800.0,
        col_bounds=cols_3,
        headers=(),
        rows=(("Age > 70", "0.95", "extra"),),
        caption="Table 3 (continued)",
    )

    resolved, uncs = sp.detect_table_continuations([t1, t2_cont, t3_indep, t4_bad_cont])
    by_id = {t.table_id: t for t in resolved}

    assert by_id["tbl:p5:1"].continuation_of == "Table 2"
    assert by_id["tbl:p5:1"].headers == ("Arm", "N", "Mortality")
    assert by_id["Table 3"].continuation_of is None
    assert by_id["tbl:p7:1"].continuation_of == "Table 3"
    assert any(u["code"] == "TABLE_CONTINUATION_MISMATCH" for u in uncs)


# ---------------------------------------------------------------------------
# 3. fact_ledger.py — Whitelisted Decimal Derivations
# ---------------------------------------------------------------------------


def _make_fact(
    fid: str,
    lexical: str,
    unit: str | None,
    *,
    paper_id: str = "paper:transformer",
    subject: str | None = None,
) -> dict:
    return {
        "fact_id": fid,
        "paper_id": paper_id,
        "canonical_key": f"ck:{fid}",
        "subject": subject or f"Metric:{fid}",
        "predicate": "val",
        "object": {"lexical": lexical, "unit": unit},
        "qualifiers": [],
        "anchor_ids": ["anchor:transformer:abstract"],
        "evidence_status": "SUPPORTED",
        "review": _rev_pending(),
        "flags": [],
    }


def test_decimal_derivations_across_formulas_and_error_cases() -> None:
    """Verify delta, abs_delta, share_pct, rel_change_pct, ratio, sum, plus mismatch/undefined/cycle checks."""
    # 1. Direct derive_decimal checks across disciplines
    f_base = _make_fact("f:base", "84.2", "F1")
    f_abl = _make_fact("f:abl", "79.1", "F1")
    d_delta = fl.derive_decimal("delta.v1", [f_abl, f_base])
    assert d_delta.status == "ok" and d_delta.value == Decimal("-5.1") and d_delta.unit == "F1"

    f_part = _make_fact("f:part", "18", "patients")
    f_total = _make_fact("f:total", "120", "patients")
    d_share = fl.derive_decimal("share_pct.v1", [f_part, f_total])
    assert d_share.status == "ok" and d_share.value == Decimal("15.0") and d_share.unit == "%"

    f_prev = _make_fact("f:prev", "100.0", "ms")
    f_curr = _make_fact("f:curr", "118.5", "ms")
    d_rel = fl.derive_decimal("rel_change_pct.v1", [f_curr, f_prev])
    assert d_rel.status == "ok" and d_rel.value == Decimal("18.5") and d_rel.unit == "%"

    # Scientific notation ratio across distinct units
    f_num = _make_fact("f:num", "3.0e-4", "mol/L")
    f_den = _make_fact("f:den", "1.5e-4", "s")
    d_ratio = fl.derive_decimal("ratio.v1", [f_num, f_den])
    assert d_ratio.status == "ok" and d_ratio.value == Decimal("2")

    # Error guards: zero denominator, unit mismatch, cross-paper
    f_zero = _make_fact("f:zero", "0.0", "patients")
    assert fl.derive_decimal("share_pct.v1", [f_part, f_zero]).status == "undefined"
    assert fl.derive_decimal("delta.v1", [_make_fact("f:mg", "50", "mg"), _make_fact("f:g", "1", "g")]).status == "incompatible"
    assert fl.derive_decimal("sum.v1", [f_base, _make_fact("f:other", "10", "F1", paper_id="paper:ntk")]).status == "incompatible"

    # 2. Integrated verify_notes_bundle derivation checks (positive + arithmetic mismatch + cycle)
    rec = _load_example()
    rec["fact_ledger"].extend([
        f_part,
        f_total,
        _make_fact("f:pct_ok", "15%", "%"),
        _make_fact("f:sum_ok", "138", "patients"),
    ])
    rec["extensions"]["derivations"] = [
        {"derivation_id": "drv:share", "formula_id": "share_pct.v1", "input_fact_ids": ["f:part", "f:total"], "output_fact_id": "f:pct_ok"},
        {"derivation_id": "drv:sum", "formula_id": "sum.v1", "input_fact_ids": ["f:part", "f:total"], "output_fact_id": "f:sum_ok"},
    ]
    assert vn.verify_notes_bundle(rec).ok

    # Arithmetic mismatch (18 / 120 reported as 12% instead of 15%) -> DERIVATION_MISMATCH
    rec_bad = copy.deepcopy(rec)
    rec_bad["fact_ledger"][-2]["object"]["lexical"] = "12%"
    assert "DERIVATION_MISMATCH" in {e.code for e in vn.verify_notes_bundle(rec_bad).blocking_errors}

    # Percent vs raw ratio mismatch (18 / 120 reported as raw 0.15 without %) -> DERIVATION_INCOMPATIBLE
    rec_unit = copy.deepcopy(rec)
    rec_unit["fact_ledger"][-2]["object"] = {"lexical": "0.15", "unit": "ratio"}
    assert "DERIVATION_INCOMPATIBLE" in {e.code for e in vn.verify_notes_bundle(rec_unit).blocking_errors}

    # Cyclic derivation -> DERIVATION_CYCLE
    rec_cyc = copy.deepcopy(rec)
    rec_cyc["extensions"]["derivations"] = [
        {"derivation_id": "drv:1", "formula_id": "sum.v1", "input_fact_ids": ["f:sum_ok", "f:part"], "output_fact_id": "f:total"},
        {"derivation_id": "drv:2", "formula_id": "sum.v1", "input_fact_ids": ["f:part", "f:total"], "output_fact_id": "f:sum_ok"},
    ]
    assert "DERIVATION_CYCLE" in {e.code for e in vn.verify_notes_bundle(rec_cyc).blocking_errors}


def test_decimal_adjacent_ulp_rejection_and_exact_value_semantics() -> None:
    """Reject adjacent same-precision mismatches while preserving genuine rounding and EXACT_VALUE discrete counts."""
    # Adjacent same-precision values share only a boundary point (zero-measure) and must NOT be treated as compatible
    for a, b in [("1", "2"), ("17", "18"), ("28.4", "28.5"), ("28.4", "28.455")]:
        ok, _ = norm.decimal_interval_compatible(a, b)
        assert not ok, f"Expected adjacent/out-of-range mismatch for {a} vs {b}"

    # Genuine half-ULP rounding cases (e.g., 28.44, 28.45, 28.450, 28.36 rounding to 28.4) remain compatible
    for a, b in [("28.4", "28.44"), ("28.4", "28.45"), ("28.4", "28.450"), ("28.4", "28.36")]:
        ok, reason = norm.decimal_interval_compatible(a, b)
        assert ok, f"Expected rounding compatibility for {a} vs {b}, got {reason}"

    # Discrete small integer counts marked with EXACT_VALUE preserve exact intervals [1,1] / [3,3]
    f_one = _make_fact("f:one", "1", "trials")
    f_one["flags"] = ["EXACT_VALUE"]
    f_three = _make_fact("f:three", "3", "trials")
    f_three["flags"] = ["EXACT_VALUE"]
    d_exact = fl.derive_decimal("share_pct.v1", [f_one, f_three])
    assert d_exact.status == "ok" and d_exact.interval is not None
    assert d_exact.interval[0] == d_exact.interval[1]

    # Same effect via exact_inputs=True without mutating Fact flags
    f_one_plain = _make_fact("f:one_plain", "1", "trials")
    f_three_plain = _make_fact("f:three_plain", "3", "trials")
    d_param = fl.derive_decimal("share_pct.v1", [f_one_plain, f_three_plain], exact_inputs=True)
    assert d_param.status == "ok" and d_param.interval == d_exact.interval

    # Exact zero denominator must remain undefined even with EXACT_VALUE
    f_zero_exact = _make_fact("f:zero_exact", "0", "trials")
    f_zero_exact["flags"] = ["EXACT_VALUE"]
    assert fl.derive_decimal("share_pct.v1", [f_one, f_zero_exact]).status == "undefined"

    # End-to-end derivation verification: 1/3 = 33.3% passes, 34.0% and 50% fail
    rec = _load_example()
    f_pct_333 = _make_fact("f:pct_333", "33.3%", "%")
    rec["fact_ledger"].extend([f_one, f_three, f_pct_333])
    rec["extensions"]["derivations"] = [
        {"derivation_id": "drv:small_share", "formula_id": "share_pct.v1", "input_fact_ids": ["f:one", "f:three"], "output_fact_id": "f:pct_333"},
    ]
    assert vn.verify_notes_bundle(rec).ok

    for bad_val in ("34.0%", "50%"):
        rec_bad = copy.deepcopy(rec)
        rec_bad["fact_ledger"][-1]["object"]["lexical"] = bad_val
        assert "DERIVATION_MISMATCH" in {e.code for e in vn.verify_notes_bundle(rec_bad).blocking_errors}

    # Adjacent integer conflict in fact_ledger (17 studies vs 18 studies) without CONFLICT_FLAG -> SILENT_CONFLICT_OVERWRITE
    rec_conf = _load_example()
    f_17 = _make_fact("f:s17", "17", "studies", subject="IncludedStudies")
    f_18 = _make_fact("f:s18", "18", "studies", subject="IncludedStudies")
    f_17["canonical_key"] = "ck:included_studies"
    f_18["canonical_key"] = "ck:included_studies"
    rec_conf["fact_ledger"].extend([f_17, f_18])
    assert "SILENT_CONFLICT_OVERWRITE" in {e.code for e in vn.verify_notes_bundle(rec_conf).blocking_errors}


def test_real_pdf_generalized_layout_heading_table_and_anchor_fixes(tmp_path: Path) -> None:
    """Verify v2.4 general mechanisms discovered via real OA PDF testing across layout, headings, tables, and anchors."""
    # 1. Single-column full-width prose lines crossing center must stay top-to-bottom with uncertain=False
    single_col_words = []
    for line_idx in range(4):
        top = 80 + line_idx * 18
        tokens = ["Recurrent", "models", "generate", "sequences", "along", "symbol", "positions", "during", "training"]
        for w_idx, tok in enumerate(tokens):
            x0 = 60 + w_idx * 55
            single_col_words.append({"text": tok, "x0": x0, "x1": x0 + 48, "top": top, "bottom": top + 11, "upright": True})
    ordered, uncertain = sp.order_page_words(single_col_words, page_width=612.0)
    assert not uncertain
    assert len(ordered.splitlines()) == 4
    assert ordered.splitlines()[0] == "Recurrent models generate sequences along symbol positions during training"

    # 2. Candidate headings: reject wrapped hyphens, leading-zero, math tokens, Roman-lookalike acronyms; keep real headings
    pages = {
        "1": (
            "Abstract\n"
            "01 University Department\n"
            "1 Introduction\n"
            "28.4 BLEU on benchmark English-\n"
            "MVCC was chosen over optimistic locking\n"
            "1 L-1\n"
            "3.2.1 Scaled Dot-Product Attention\n"
            "II. Related Work\n"
        )
    }
    headings = [h["heading_original"] for h in sp.extract_candidate_headings(pages)]
    assert headings == ["Abstract", "1 Introduction", "3.2.1 Scaled Dot-Product Attention", "II. Related Work"]

    # 3. _is_plausible_table: keep valid data table, reject empty/1-row/dense graphic grid/rotated plot axis box
    assert sp._is_plausible_table(("Variant", "Score"), [("Base", "27.3")], [{"text": "Variant", "upright": True}]) is True
    assert sp._is_plausible_table(("OnlyOneRow", "Legend"), [], []) is False
    sparse_grid_headers = tuple(["tI" if i % 2 == 0 else "" for i in range(20)])
    assert sp._is_plausible_table(sparse_grid_headers, [sparse_grid_headers], []) is False
    rotated_words = [{"text": "error", "upright": False}, {"text": "(%)", "upright": False}, {"text": "20", "upright": True}]
    assert sp._is_plausible_table(("error", "(%)"), [("10", "20")], rotated_words) is False

    # 4. Compound hyphenated line-wrap anchor match
    assert av.excerpt_matches_text(
        "English-to-German translation task",
        "Our model achieves high accuracy on the English-\nto-German translation task.",
    ) == 1

    # 5. Repeatable --source CLI flag verifies multi-paper canonical bundle
    rec = _load_example()
    src1 = {
        "source": {"source_id": "src:transformer"},
        "pages": {
            "1": (
                "We propose a new simple network architecture, the Transformer, "
                "based solely on attention mechanisms, dispensing with recurrence and convolutions entirely."
            )
        },
    }
    src2 = {
        "source": {"source_id": "src:ntk"},
        "pages": {
            "1": (
                "While the NTK is random at initialization and varies during training, "
                "in the infinite-width limit it converges to an explicit limiting kernel and it stays constant during training."
            )
        },
    }
    rec_path = tmp_path / "rec.json"
    s1_path = tmp_path / "s1.json"
    s2_path = tmp_path / "s2.json"
    norm.atomic_write_json(rec_path, rec)
    norm.atomic_write_json(s1_path, src1)
    norm.atomic_write_json(s2_path, src2)
    rc = vn.main(["--result", str(rec_path), "--source", str(s1_path), "--source", str(s2_path)])
    assert rc == 0


def test_v25_letter_appendix_chinese_scope_and_audit_batch_cli_auto_report(tmp_path: Path) -> None:
    """Verify backmatter lettered appendix headings, natural Chinese scope clauses, and audit_batch CLI auto-report."""
    # 1. Backmatter-aware lettered appendix heading scan (positive + negative author-initial & pre-ref guards)
    pages = {
        "1": "1. Introduction\nA. Smith reported earlier optimization behavior.\n",
        "10": (
            "References\n"
            "[1] A. Krizhevsky, I. Sutskever, and G. Hinton.\n"
            "A. Object Detection Baselines\n"
            "A.1 Hyperparameters\n"
            "B. Ablation Details\n"
        ),
    }
    headings = sp.extract_candidate_headings(pages)
    names = [h["heading_original"] for h in headings]
    assert names == ["1. Introduction", "References", "A. Object Detection Baselines", "A.1 Hyperparameters", "B. Ablation Details"]
    assert next(h for h in headings if h["heading_original"] == "A. Object Detection Baselines")["level"] == 1
    assert next(h for h in headings if h["heading_original"] == "A.1 Hyperparameters")["level"] == 2

    # 2. Natural Chinese conditional framing ('在 ... 下') accepted without over-flagging, universal claims still blocked
    rec = _load_example()
    rec["paper_cards"][1]["comparison"]["core_findings"][0]["text"] = "在极限宽度的神经正切核近似（无训练阶段重参数）下，核函数保持常数。"
    rec["knowledge_items"][1]["statement_zh"] = "在渐近无限宽度设定下，NTK 收敛到显式极限核并保持常数。"
    rep_natural = vn.verify_notes_bundle(rec)
    assert rep_natural.ok
    assert not any(r.code == "QUALIFIER_RISK" for r in rep_natural.risks)

    for univ_claim in ("NTK 在所有情况下始终保持常数。", "NTK 在训练中始终保持确定性常数。"):
        rec_bad = copy.deepcopy(rec)
        rec_bad["knowledge_items"][1]["qualifiers"] = []
        rec_bad["knowledge_items"][1]["statement_zh"] = univ_claim
        rec_bad["knowledge_items"][1]["statement_original"] = "NTK stays constant unconditionally."
        assert "UNFLAGGED_QUALIFIER_DROP" in {e.code for e in vn.verify_notes_bundle(rec_bad).blocking_errors}

    # 3. audit_batch --build-packet CLI runs verify_notes_bundle automatically even when flags[] has no QUALIFIER_RISK
    rec_risk = _load_example()
    rec_risk["paper_cards"][1]["comparison"]["core_findings"][0]["text"] = "NTK 收敛到极限核并保持不变。"
    assert rec_risk["knowledge_items"][1]["flags"] == []
    res_file = tmp_path / "res_risk.json"
    pkt_file = tmp_path / "pkt_risk.json"
    norm.atomic_write_json(res_file, rec_risk)
    assert ab.main(["--build-packet", "--result", str(res_file), "--out", str(pkt_file)]) == 0
    pkt = norm.read_json_strict(pkt_file)
    assert "comparison:paper:ntk:core_findings:0" in pkt["expected_claim_ids"]
    assert "ki:transformer:architecture" not in pkt["expected_claim_ids"]
