"""Synthetic end-to-end controls for staged generation, projection and evidence review."""
import copy
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import anchor_verifier as av
import audit_batch as ab
import build_notes as builder
import contract_validator as cv
import fact_ledger as fl
import normalize as norm
import source_parser as sp
import verify_notes as vn


def example():
    return norm.read_json_strict(ROOT / "references/paper_knowledge.example.json")


def codes(record, **kwargs):
    return {e.code for e in vn.verify_notes_bundle(record, **kwargs).blocking_errors}


def corpus(record):
    return {a["source_id"]: {"1": a["excerpt"]} for a in record["anchors"]}


def test_stage_build_patch_rollback_and_export(tmp_path):
    def write(name, obj):
        path = tmp_path / name
        norm.atomic_write_json(path, obj)
        return str(path)

    text = "The median shift was -2.4 units."
    source = tmp_path / "研究.txt"
    source.write_text("1 Methods\nBaseline.\f2 Results\n" + text, encoding="utf8")
    bundle = sp.inspect_and_extract_source(source)
    src = write("bundle.json", bundle)
    contract = {"properties": {"schema_version": {"type": "string"}, "notes": {"type": "array"},
                               "brief": {"type": "string"}, "sources": {"type": "array"}},
                "required": ["notes"], "additionalProperties": False}
    case = write("case.json", {"case_id": "12 trial", "output_contract": contract})
    base = ["--case", case, "--state", str(tmp_path / "state.json")]
    assert builder.main(base + ["--init", "--requests", "1"]) == 0
    first = write("one.json", {
        "paper_cards": [{"paper_id": "p", "title": "Study",
                         "native_sections": [{"section_id": "s", "heading_original": "2 Results",
                                              "argument_roles": ["RESULT"], "anchor_ids": ["a"]}]}],
        "anchors": [{"anchor_id": "a", "physical_page": 1, "excerpt": text}],
        "fact_ledger": [{"fact_id": "f", "paper_id": "p", "canonical_key": "shift",
                         "subject": "sample", "predicate": "shift", "object": {"lexical": "-2.4"},
                         "anchor_ids": ["a"], "evidence_status": "SUPPORTED"}]})
    draft = tmp_path / "draft.json"
    start = base + ["--requests", "3", "--source", src, "--part", first, "--draft", "--out", str(draft)]
    assert builder.main(start) == 1 and not draft.exists()
    patch = write("page.json", [{"target_id": "a", "set": {"physical_page": 2}, "reason": "Confirmed page"}])
    assert builder.main(start + ["--patch", patch]) == 0
    d = norm.read_json_strict(draft)
    assert d["anchors"][0]["char_start"] == len("2 Results\n")
    assert d["anchors"][0]["anchor_status"] == "unique"
    assert d["status"] == "partial"
    second = write("two.json", {
        "paper_cards": [{"paper_id": "p", "comparison": {"core_findings": [
            {"text": "中位偏移为 -2.4。", "knowledge_item_ids": ["k"]}]}}],
        "knowledge_items": [{"item_id": "k", "paper_id": "p", "section_ids": ["s"],
                             "statement_zh": "中位偏移为 -2.4。", "argument_roles": ["RESULT"],
                             "fact_ids": ["unknown"], "evidence_type": "DIRECT_EXPERIMENT",
                             "evidence_status": "SUPPORTED"}],
        "field_maps": [{"source_path": "/knowledge_items", "target_path": "/notes"}],
        "extensions": {"output": {"brief": "中位偏移为 -2.4。"}}})
    full = tmp_path / "canonical.json"
    finish = base + ["--requests", "6", "--source", src, "--base", str(draft), "--part", second, "--out", str(full)]
    assert builder.main(finish) == 1 and not full.exists()
    fix = write("link.json", [{"target_id": "k", "set": {"fact_ids": ["f"]}, "reason": "Link to observed shift"}])
    assert builder.main(finish + ["--patch", fix]) == 0
    original = full.read_bytes()
    record = norm.read_json_strict(full)
    assert record["status"] == "complete" and not record["uncertainties"]
    assert len(record["modifications"]) == 2
    assert record["paper_cards"][0]["native_sections"][0]["argument_roles"][0]["role"] == "RESULT"
    assert record["knowledge_items"][0]["review"]["machine_status"] == "pass"
    bad = write("wrong.json", [{"target_id": "a", "set": {"physical_page": 1}, "reason": "Incorrect"}])
    assert builder.main(base + ["--requests", "7", "--source", src, "--base", str(full),
                                "--patch", bad, "--out", str(full)]) == 1
    assert full.read_bytes() == original
    assert builder.main(base + ["--requests", "3"]) == 1
    result = str(tmp_path / "result.json")
    export = ["--case", case, "--source", src, "--project", result]
    assert vn.main(export + ["--result", str(full)]) == 0
    assert set(norm.read_json_strict(result)) == set(contract["properties"]) | {"case_id"}
    assert vn.main(["--case", case, "--result", result, "--projected"]) == 0
    previous = Path(result).read_bytes()
    assert vn.main(export + ["--result", result, "--allow-partial"]) == 1
    assert Path(result).read_bytes() == previous


@pytest.mark.parametrize("contract", [
    {"properties": {"status": {"type": "string"}, "sources": {"type": "array"}}},
    {"required_fields": ["status"], "fields": {"status": "string", "sources": "array"}},
    ["status", "sources"], {"status": "string", "sources": "array"}])
def test_preserve_all_declared_fields(contract):
    case = {"case_id": "demo:cross-paper", "output_contract": contract}
    rec = example()
    rec["contract_mapping"].update(field_maps=[], output_contract_sha256=cv.hash_output_contract(contract))
    output = cv.project_to_contract(rec, case)
    assert set(output) == {"case_id", "status", "sources"}
    assert not codes(rec, case_data=case)
    del output["sources"]
    assert "CONTRACT_MISSING_FIELD" in codes(output, case_data=case, projected=True)


def test_array_paths_types_and_no_aliasing():
    rec = example()
    case = {"case_id": rec["case_id"], "output_contract": {"properties": {
        "titles": {"type": "array", "items": {"type": "object", "properties": {"a/b": {"type": "string"}}}}}}}
    maps = [{"source_path": "/paper_cards/0/title", "target_path": "/titles/0/a~1b"}]
    rec["contract_mapping"]["field_maps"] = maps
    output = cv.project_to_contract(rec, case)
    assert output["titles"][0]["a/b"] == rec["paper_cards"][0]["title"]
    assert not codes(output, case_data=case, projected=True)
    output["titles"][0]["a/b"] = 4
    assert "CONTRACT_TYPE_MISMATCH" in codes(output, case_data=case, projected=True)
    maps[:] = [{"source_path": "/run", "target_path": "/meta"}, {"source_path": "/case_id", "target_path": "/meta/status"}]
    with pytest.raises(ValueError):
        cv.project_to_contract(rec, case)
    assert rec["run"]["status"] == "complete"


def test_degraded_case_and_no_empty_success():
    r = example()
    case = {"case_id": "42 group", "output_contract": ["status", "uncertainties"]}
    failed = cv.safe_partial_result(case, "NO_TEXT", "Unreadable", dict(r["run"], status="failed"))
    assert not codes(failed, case_data=case)
    failed.update(status="complete", uncertainties=[], contract_mapping=r["contract_mapping"])
    assert {"EMPTY_COMPLETE_RESULT", "STATUS_BUDGET_INCONSISTENT"} <= codes(failed)


def test_bound_sources_and_offsets():
    r = example()
    c = corpus(r)
    assert not codes(r, source_corpus=c)
    wrong = {"source": {"source_id": "unknown"}, "pages": {"1": " ".join(p["1"] for p in c.values())}}
    for bad in (wrong, {k: {} for k in c}, {}, [wrong, wrong]):
        assert codes(r, source_corpus=bad)
    repeated = {s: {"1": p["1"] + "\n" + p["1"]} for s, p in c.items()}
    assert "ANCHOR_AMBIGUOUS_IN_CORPUS" in codes(r, source_corpus=repeated)
    for a in r["anchors"]:
        a.update(char_start=0, char_end=len(a["excerpt"]))
    assert not codes(r, source_corpus=repeated)
    for change in (dict(char_start=-1), dict(char_end=0), dict(physical_page=0), dict(paragraph_index=-1),
                   dict(bbox={"x0": None, "y0": 0, "x1": 1, "y1": 1, "unit": "pixel"})):
        bad = copy.deepcopy(r)
        bad["anchors"][0].update(change)
        assert codes(bad, source_corpus=c)
    r["knowledge_items"][0]["fact_ids"] = [{}]
    assert "SCHEMA_TYPE_MISMATCH" in codes(r)
    with pytest.raises(ValueError):
        norm.loads_json_strict("1e999")


def test_signs_units_and_real_wraps():
    for a, b in [("4.8", "-4.8"), ("measured change was -4.8", "measured change was 4.8"),
                 ("measured change was 4.8", "measured change was −4.8")]:
        assert not av.excerpt_matches_text(a, b)
    assert av.excerpt_matches_text("cross-domain evaluation", "cross-\ndomain evaluation") == 1
    assert not norm.decimal_interval_compatible("2", "2", claimed_unit="mM", source_unit="mm")[0]
    facts = [{"object": {"lexical": num}} for num in ("5%", "2%")]
    assert fl.derive_decimal("delta.v1", facts).unit == "pp"
    assert fl.derive_decimal("rel_change_pct.v1", facts).unit == "%"


def test_paper_scope_and_dependent_evidence():
    for kind in ("fact", "card", "item", "section"):
        rec = example()
        if kind == "fact":
            rec["fact_ledger"][0]["anchor_ids"] = rec["fact_ledger"][1]["anchor_ids"]
        if kind == "card":
            rec["paper_cards"][1]["comparison"]["core_findings"][0]["knowledge_item_ids"] = [rec["knowledge_items"][0]["item_id"]]
        if kind == "item":
            rec["knowledge_items"][0]["fact_ids"] = rec["knowledge_items"][1]["fact_ids"]
        if kind == "section":
            rec["paper_cards"][0]["native_sections"][0]["anchor_ids"] = rec["fact_ledger"][1]["anchor_ids"]
        assert "CROSS_PAPER_EVIDENCE" in codes(rec)
    rec = example()
    rec["fact_ledger"][1]["evidence_status"] = "CONTRADICTED"
    assert "UNSUPPORTED_DEPENDENCY" in codes(rec)
    rec["knowledge_items"][1]["argument_roles"] = ["UNLISTED"]
    assert "INVALID_ARGUMENT_ROLE" in codes(rec)


def test_delivered_scope_and_negative_coverage():
    r = example()
    item = r["knowledge_items"][1]
    item["statement_zh"] = "该核在所有情况下始终为常数。"
    assert "UNFLAGGED_QUALIFIER_DROP" in codes(r)
    item["qualifiers"] = []
    assert "UNFLAGGED_QUALIFIER_DROP" in codes(r)
    r = example()
    item = r["knowledge_items"][1]
    item["argument_roles"].append("COUNTEREXAMPLE")
    r["paper_cards"][1]["limitations"] = [dict(limitation_id="lim", text="Other caveat", origin="SYSTEM_INFERRED",
                                              knowledge_item_ids=[], anchor_ids=[], review=item["review"])]
    assert "NEGATIVE_RESULT_DROPPED" in codes(r)
    r["paper_cards"][1]["limitations"][0]["knowledge_item_ids"] = [item["item_id"]]
    assert not codes(r)


def test_order_independent_conflicts_and_alias_candidates():
    for values in (["10", "9.6", "10.4"], ["9.6", "10.4", "10"]):
        r = example()
        fact = r["fact_ledger"][0]
        for i, value in enumerate(values):
            r["fact_ledger"].append(dict(fact, fact_id=f"f{i}", subject="M", canonical_key="metric",
                                         object=dict(lexical=value, unit="s")))
        assert "SILENT_CONFLICT_OVERWRITE" in codes(r)
    r = example()
    alias = r["paper_cards"][1]["alias_map"][0]
    fact = r["fact_ledger"][1]
    r["fact_ledger"].append(dict(fact, subject=alias["surface"], canonical_key="different", fact_id="alt",
                                 object=dict(lexical="different", unit=None)))
    assert "SILENT_CONFLICT_OVERWRITE" in codes(r)
    alias["scope"] = "cross_paper_candidate"
    assert not codes(r)
    alias.update(scope="paper_local", status="candidate")
    assert not codes(r)


def test_separate_tables_and_source_names(tmp_path):
    col = ((0, 100), (100, 200))
    first = sp.TableSnapshot("a", 1, (0, 650, 200, 780), 800, col, ("X", "Y"), (("1", "2"),), caption="Table 1")
    second = sp.TableSnapshot("b", 2, (0, 5, 200, 150), 800, col, ("T", "Y"), (("3", "4"),), caption="Table 2")
    assert sp.detect_table_continuations([first, second])[0][-1] == second
    ids = []
    for name in ("甲", "乙"):
        p = tmp_path / (name + ".txt")
        p.write_text(name, encoding="utf8")
        ids.append(sp.inspect_and_extract_source(p)["source"]["source_id"])
    assert len(set(ids)) == 2


def test_semantic_review_transaction(tmp_path):
    record = example()
    record["knowledge_items"][1]["anchor_ids"] = []
    record["paper_cards"][1]["comparison"]["core_findings"][0]["text"] = "该核在训练期间保持不变。"
    path, packet, batch = (tmp_path / name for name in ("rec.json", "packet.json", "batch.json"))
    norm.atomic_write_json(path, record)
    assert ab.main(["--build-packet", "--result", str(path), "--out", str(packet)]) == 0
    pkt = norm.read_json_strict(packet)
    assert pkt["anchors"] and len(pkt["expected_claim_ids"]) == 1
    ass = dict(claim_id=pkt["expected_claim_ids"][0], evidence_status="INSUFFICIENT_EVIDENCE",
               qualifier_verdict="DROPPED", evidence_ids=[], coverage_note="Missing condition",
               scope_checks=dict.fromkeys(ab.ScopeChecks.__annotations__, True))
    args = ["--apply-batch", "--result", str(path), "--out", str(path), "--packet", str(packet), "--batch", str(batch)]
    original = path.read_bytes()
    for edit in (dict(suggested_action="REANCHOR"), dict(suggested_action="REPLACE_SPAN"),
                 dict(suggested_action="REPLACE_SPAN", replacement_text="始终成立。", qualifier_verdict="RETAINED",
                      evidence_status="SUPPORTED", evidence_ids=[pkt["anchors"][0]["anchor_id"]])):
        norm.atomic_write_json(batch, dict(schema_version="review_batch.v1", status="ok", assessments=[{**ass, **edit}]))
        assert ab.main(args) == 1 and path.read_bytes() == original
    ass["suggested_action"] = "DISCLOSE_UNCERTAINTY"
    norm.atomic_write_json(batch, dict(schema_version="review_batch.v1", status="ok", assessments=[ass]))
    assert ab.main(args) == 0
    updated = norm.read_json_strict(path)
    assert updated["uncertainties"] and updated["modifications"][-1]["operation"] == "DISCLOSE_UNCERTAINTY"
    assert ab.main(args) == 1 and updated == norm.read_json_strict(path)


def test_documented_parts_real_pdf_and_cli(tmp_path):
    """Run the published snippets on a generated PDF, with no downloaded fixtures."""
    import re
    import subprocess

    canvas = pytest.importorskip("reportlab.pdfgen.canvas")
    pytest.importorskip("pdfplumber")
    blocks = re.findall(r'```json\n(.*?)\n```',
                        (ROOT / "references/workflow.md").read_text(encoding="utf8"), re.S)
    evidence, notes, edits, response = [json.loads(s) for s in blocks]
    pdf = tmp_path / "paper.pdf"
    doc = canvas.Canvas(str(pdf))
    doc.drawString(50, 730, "1 Methods")
    doc.drawString(50, 710, "We collect a sample at a fixed temperature for this synthetic test.")
    doc.showPage()
    doc.drawString(50, 730, "2 Results")
    doc.drawString(50, 710, evidence["anchors"][0]["excerpt"])
    doc.showPage()
    doc.save()

    def cli(script, *args):
        proc = subprocess.run([sys.executable, "-B", "-X", "utf8", str(ROOT / "scripts" / (script + ".py")), *args],
                              cwd=tmp_path, capture_output=True, encoding="utf8", timeout=30)
        assert proc.returncode == 0, proc.stdout + proc.stderr

    case = dict(case_id="study-1", output_contract={"notes": "array", "summary": "string", "sources": "array",
                                                  "status": "string", "modifications": "array", "uncertainties": "array"})
    for name, payload in [("case", case), ("evidence", evidence), ("notes", notes), ("edits", edits), ("response", response)]:
        norm.atomic_write_json(tmp_path / (name + ".json"), payload)
    base = ["--case", "case.json", "--state", "state.json"]
    cli("build_notes", *base, "--init", "--requests", "1")
    cli("source_parser", "--input", "paper.pdf", "--out", "source.json", "--json")
    base += ["--source", "source.json"]
    cli("build_notes", *base, "--requests", "4", "--part", "evidence.json", "--draft", "--out", "draft.json")
    cli("build_notes", *base, "--requests", "7", "--base", "draft.json", "--part", "notes.json",
        "--patch", "edits.json", "--out", "canonical.json")
    cli("audit_batch", "--build-packet", "--result", "canonical.json", "--all-pending", "--limit", "1", "--out", "packet.json")
    packet = norm.read_json_strict(tmp_path / "packet.json")
    assert packet["remaining"] == 1
    response["assessments"][0]["claim_id"] = packet["expected_claim_ids"][0]
    norm.atomic_write_json(tmp_path / "response.json", response)
    cli("audit_batch", "--apply-batch", "--result", "canonical.json", "--packet", "packet.json",
        "--batch", "response.json", "--out", "canonical.json")
    cli("build_notes", *base, "--requests", "9", "--base", "canonical.json", "--out", "checked.json")
    cli("verify_notes", "--result", "checked.json", "--case", "case.json", "--source", "source.json", "--project", "result.json")
    cli("verify_notes", "--result", "result.json", "--case", "case.json", "--projected")
    result = norm.read_json_strict(tmp_path / "result.json")
    assert result["summary"] == notes["extensions"]["output"]["summary"]
    assert result["notes"][0]["fact_ids"] == ["f1"]
    assert result["sources"][0]["extraction_method"] == "pdfplumber_column_ordered"


def test_partial_budget_and_draft_protection(tmp_path, capsys):
    source = tmp_path / "blank.txt"
    source.write_text("", encoding="utf8")
    case = {"case_id": "case with spaces", "output_contract": ["case_id", "sources", "status", "uncertainties"]}
    src = sp.inspect_and_extract_source(source)
    norm.atomic_write_json(tmp_path / "src.json", src)
    norm.atomic_write_json(tmp_path / "case.json", case)
    norm.atomic_write_json(tmp_path / "part.json", {"uncertainties": [
        dict(uncertainty_id="u", code="NO_TEXT", scope="source", severity="blocking",
             message="No extractable text", affected_ids=[src["source"]["source_id"]])]})
    args = ["--state", str(tmp_path / "progress.json"), "--case", str(tmp_path / "case.json")]
    assert builder.main(args + ["--init", "--requests", "1"]) == 0
    assert builder.main(args + ["--requests", "48"]) == 0
    assert '"stop_generation": true' in capsys.readouterr().out
    assert builder.main(args + ["--requests", "65"]) == 1
    out = tmp_path / "canonical.json"
    args += ["--requests", "48", "--part", str(tmp_path / "part.json"), "--out", str(out),
             "--source", str(tmp_path / "src.json")]
    assert builder.main(args + ["--draft"]) == 0
    assert "UNFINISHED_DRAFT" in codes(norm.read_json_strict(out), case_data=case)
    assert builder.main(args + ["--status", "failed"]) == 0
    assert not codes(norm.read_json_strict(out), case_data=case)


def test_evidence_changes_reset_dependent_review():
    rec = example()
    for entry in [rec["fact_ledger"][1], rec["knowledge_items"][1], rec["paper_cards"][1]["comparison"]["core_findings"][0]]:
        entry["review"]["semantic_status"] = "model_checked"
    updated = builder.repair.patch_fields(rec, [
        {"target_id": rec["anchors"][1]["anchor_id"], "set": {"physical_page": 3}, "reason": "Check location"}])
    assert updated["knowledge_items"][1]["review"]["semantic_status"] == "pending"
    assert updated["paper_cards"][1]["comparison"]["core_findings"][0]["review"]["semantic_status"] == "pending"
    assert rec["knowledge_items"][1]["review"]["semantic_status"] == "model_checked"
    assert rec["knowledge_items"][0] == updated["knowledge_items"][0]
