#!/usr/bin/env python3
"""Build checked Canonical records from small additive parts, or patch an existing record."""
from __future__ import annotations

import argparse
import hashlib
import json
import time
from pathlib import Path

if __package__:
    from . import anchor_verifier as av, budget, contract_validator as cv, normalize as norm, repair
    from .verify_notes import verify_notes_bundle
else:
    import anchor_verifier as av, budget, contract_validator as cv, normalize as norm, repair
    from verify_notes import verify_notes_bundle


def review():
    return dict(machine_status="not_applicable", semantic_status="pending", confidence=None, reviewer=None)


def checkpoint(state, requests, ocr):
    tracker = budget.BudgetTracker(_start_monotonic=state["start"], model_requests=requests, ocr_pages=ocr)
    if requests < 0 or ocr < 0 or requests < state["requests"] or ocr < state["ocr_pages"]:
        raise ValueError("Use cumulative request and OCR counts")
    state.update(requests=requests, ocr_pages=ocr)
    return tracker


def expand_anchor(a, index):
    """Only derive coordinates from literal page text. Never select the first of multiple hits."""
    excerpt = a["excerpt"]
    if not excerpt.strip():
        raise ValueError("Blank anchor excerpt")
    source = a["source_id"]
    pages = index.get_pages(source)
    for key in ("paragraph_index", "physical_page", "printed_page", "bbox", "figure_label",
                "table_ref", "equation_label", "char_start", "char_end", "extraction_confidence"):
        a.setdefault(key, None)
    a.setdefault("section_path", [])
    if a["physical_page"] is None:
        matches = [k for k, text in pages.items() if av.excerpt_matches_text(excerpt, text)]
        if len(matches) == 1:
            a["physical_page"] = int(matches[0])
    page = pages.get(str(a["physical_page"]), "")
    if a["char_start"] is None and a["char_end"] is None and page.count(excerpt) == 1:
        a["char_start"] = page.index(excerpt)
        a["char_end"] = a["char_start"] + len(excerpt)
    a.update(offset_unit="unicode_codepoint", excerpt_normalized=norm.normalize_text(excerpt),
             text_version_sha256=hashlib.sha256(page.encode("utf-8")).hexdigest() if page else None)
    location = [a["char_start"], a["char_end"], a["table_ref"]]
    a.setdefault("anchor_id", norm.make_anchor_id(source, a["physical_page"], location, excerpt))
    a["anchor_status"], _ = av.verify_anchor_against_source(a, index)


def new_card(data, sources):
    if len(sources) == 1:
        data.setdefault("source_ids", [sources[0]["source_id"]])
    data.setdefault("bibliography", {})
    for key, val in dict(authors=[], year=None, venue=None, identifiers={}).items():
        data["bibliography"].setdefault(key, val)
    data.setdefault("document_type", dict(primary="UNKNOWN", confidence=0, signals=[], fallback_used=True))
    data.update(native_sections=[], limitations=[], alias_map=[], comparison={}, genre_extensions={})
    for key in cv.load_canonical_schema()["$defs"]["ComparisonDimensions"]["required"]:
        data["comparison"][key] = []
    return data


def merge_part(record, part):
    allowed = {"anchors", "fact_ledger", "paper_cards", "knowledge_items", "uncertainties",
               "extensions", "field_maps", "modifications"}
    if set(part) - allowed:
        raise ValueError(f"Unknown part fields: {sorted(set(part) - allowed)}")
    for key in ("anchors", "fact_ledger", "knowledge_items", "uncertainties", "modifications"):
        record[key].extend(part.get(key, []))
    for key, value in part.get("extensions", {}).items():
        if key in record["extensions"]:
            if not isinstance(value, list) or not isinstance(record["extensions"][key], list):
                raise ValueError(f"Repeated extension {key}")
            record["extensions"][key].extend(value)
        else:
            record["extensions"][key] = value
    for mapping in part.get("field_maps", []):
        record["contract_mapping"]["field_maps"].append(
            {"required": True, "preserve_null": True, **mapping})
    cards = {c["paper_id"]: c for c in record["paper_cards"]}
    for src in part.get("paper_cards", []):
        pid = src["paper_id"]
        fields = {"native_sections", "limitations", "alias_map", "comparison", "genre_extensions"}
        metadata = {k: v for k, v in src.items() if k not in fields}
        if pid not in cards:
            cards[pid] = new_card(metadata, record["sources"])
            record["paper_cards"].append(cards[pid])
        card = cards[pid]
        if any(card.get(k) != v for k, v in metadata.items()):
            raise ValueError(f"Conflicting metadata for {pid}")
        for key in ("native_sections", "limitations", "alias_map"):
            card[key].extend(src.get(key, []))
        for dim, entries in src.get("comparison", {}).items():
            card["comparison"][dim].extend(entries)
        for k, v in src.get("genre_extensions", {}).items():
            if k in card["genre_extensions"]:
                raise ValueError(f"Repeated genre extension {pid}.{k}")
            card["genre_extensions"][k] = v


def expand(record, index):
    for a in record["anchors"]:
        if len(record["sources"]) == 1:
            a.setdefault("source_id", record["sources"][0]["source_id"])
        expand_anchor(a, index)
    for card in record["paper_cards"]:
        paths = {}
        for i, sec in enumerate(card["native_sections"]):
            sec.setdefault("parent_id", None)
            parent = paths.get(sec["parent_id"], [])
            sec.setdefault("section_path", parent + [sec["heading_original"]])
            paths[sec["section_id"]] = sec["section_path"]
            sec.setdefault("level", len(sec["section_path"]))
            sec.setdefault("order", i)
            sec.setdefault("anchor_ids", [])
            sec["argument_roles"] = [
                dict(role=role, confidence=None, anchor_ids=sec["anchor_ids"]) if isinstance(role, str) else role
                for role in sec.get("argument_roles", [])]
        for entries in [*card["comparison"].values(), card["limitations"]]:
            for entry in entries:
                entry.setdefault("review", review())
    for fact in record["fact_ledger"]:
        fact.setdefault("qualifiers", [])
        fact.setdefault("flags", [])
        fact.setdefault("review", review())
        fact["object"].setdefault("unit", None)
        fact.setdefault("fact_id", norm.make_fact_id(
            fact["paper_id"], fact["canonical_key"], fact["object"]["lexical"], fact["object"]["unit"],
            fact["qualifiers"], next(iter(fact["anchor_ids"]), None)))
    for item in record["knowledge_items"]:
        item.setdefault("statement_original", None)
        item.setdefault("review", review())
        for key in ("topic_tags", "method_tags", "entity_ids", "flags", "relations",
                    "qualifiers", "uncertainty_ids", "anchor_ids", "fact_ids"):
            item.setdefault(key, [])


def run(args):
    case = norm.read_json_strict(args.case)
    contract = case["output_contract"]
    digest = cv.hash_output_contract(contract)
    if (args.init and (args.part or args.base or args.patch)) or (args.patch and not (args.part or args.base)):
        raise ValueError("Use --init separately. Edits require --base or --part.")
    if args.init:
        if Path(args.state).exists():
            raise ValueError("State already exists. Reuse it or choose another --state.")
        state = dict(start=time.monotonic(), case_id=case["case_id"], contract=digest, requests=0, ocr_pages=0)
    else:
        state = norm.read_json_strict(args.state)
    if state["contract"] != digest or state["case_id"] != case["case_id"]:
        raise ValueError("Case or output contract changed")
    tracker = checkpoint(state, args.requests, args.ocr_pages if args.ocr_pages is not None else state["ocr_pages"])
    print(json.dumps(dict(elapsed=round(tracker.elapsed_seconds(), 2), requests=tracker.model_requests,
                          stop_generation=not tracker.can_request(), fields=list(cv._fields(contract)))))
    if tracker.model_requests > budget.HARD_MAX_REQUESTS or tracker.elapsed_seconds() > budget.HARD_MAX_SECONDS:
        raise ValueError("Hard budget exceeded")
    norm.atomic_write_json(args.state, state)
    if args.init or not (args.part or args.base):
        return 0
    if not args.out or not args.source:
        raise ValueError("Build needs --source and --out")
    bundles = [norm.read_json_strict(p) for p in args.source]
    index = av.SourceTextIndex(bundles)
    if args.base:
        record = norm.read_json_strict(args.base)
        drafts = [u for u in record["uncertainties"] if u["uncertainty_id"] == "unc:work" and u["code"] == "DRAFT"]
        if drafts:
            record["uncertainties"].remove(drafts[0])
            record.pop("status", None)
        if (record["case_id"] != case["case_id"] or record["contract_mapping"]["output_contract_sha256"] != digest
                or record["sources"] != [b["source"] for b in bundles]):
            raise ValueError("Base does not match case or sources")
    else:
        record = dict(schema_version="1.0.0", case_id=case["case_id"], sources=[b["source"] for b in bundles],
                      anchors=[], paper_cards=[], knowledge_items=[], fact_ledger=[], modifications=[], extensions={},
                      uncertainties=[u for b in bundles for u in b.get("uncertainties", [])],
                      contract_mapping=dict(output_contract_sha256=digest, field_maps=[],
                                            unmapped_required_fields=[], roundtrip_pass=False))
    for path in args.part or []:
        merge_part(record, norm.read_json_strict(path))
    if args.patch:
        record = repair.patch_fields(record, norm.read_json_strict(args.patch))
    expand(record, index)
    # Custom task content is explicit. No guessing from field names or coercing objects to strings.
    maps = record["contract_mapping"]["field_maps"]
    output = record["extensions"].get("output", {})
    for name in cv._fields(contract):
        path = "/" + cv._escape(name)
        if name in output and not any(m["target_path"] == path for m in maps):
            maps.append(dict(source_path="/extensions/output" + path, target_path=path,
                             required=True, preserve_null=True))
    status = args.status or record.get("status", "complete")
    record.update(status=status, run=tracker.to_run_dict(status))
    if args.draft:
        # Check references and evidence without requiring later stages or a final projection.
        record["contract_mapping"]["roundtrip_pass"] = False
        record["run"]["status"] = record["status"] = "partial"
        record["uncertainties"].append(dict(uncertainty_id="unc:work", scope="run", severity="info",
                                            code="DRAFT", message="Assembly in progress.", affected_ids=[]))
    else:
        record["contract_mapping"]["roundtrip_pass"] = True
    report = verify_notes_bundle(record, source_corpus=bundles, case_data=None if args.draft else case, projected=False)
    if not report.ok:
        print(json.dumps([e.to_dict() for e in report.blocking_errors[:12]], ensure_ascii=False))
        return 1
    for obj in [*record["knowledge_items"], *record["fact_ledger"]]:
        if obj["review"]["machine_status"] == "not_applicable":
            obj["review"]["machine_status"] = "pass"
    norm.atomic_write_json(args.out, record)
    print(json.dumps({"out": args.out, "risks": len(report.risks), **report.metrics}))
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", default="/input/case.json")
    parser.add_argument("--state", default="/app/work/progress.json")
    parser.add_argument("--init", action="store_true")
    parser.add_argument("--requests", type=int, required=True, help="Cumulative agent calls through this checkpoint")
    parser.add_argument("--ocr-pages", type=int)
    parser.add_argument("--source", action="append")
    parser.add_argument("--part", action="append")
    parser.add_argument("--base")
    parser.add_argument("--patch")
    parser.add_argument("--draft", action="store_true")
    parser.add_argument("--status", choices=["complete", "partial", "failed"])
    parser.add_argument("--out")
    try:
        return run(parser.parse_args(argv))
    except (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError) as exc:
        print(json.dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
