"""Multi-granularity SourceAnchor verification against extracted text, physical pages, bboxes, tables, and offsets."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any

try:
    from .normalize import (
        VerificationReport,
        compact_match_text,
        find_graph_cycles,
        normalize_text,
        slice_codepoints,
    )
except ImportError:
    from normalize import (
        VerificationReport,
        compact_match_text,
        find_graph_cycles,
        normalize_text,
        slice_codepoints,
    )

ALLOWED_ANCHOR_STATUSES: frozenset[str] = frozenset({"unique", "ambiguous", "unbound"})


def excerpt_matches_text(excerpt: str, target_text: str) -> int:
    """Count normalized occurrences of excerpt in target_text (with ASCII boundary and CJK compact fallback)."""
    norm_excerpt = normalize_text(excerpt)
    norm_target = normalize_text(target_text)
    if not norm_excerpt or not norm_target:
        return 0
    def count(needle: str, haystack: str) -> int:
        left = right = ""
        if needle.isascii() and len(needle) < 12:
            left, right = r"(?<![a-z0-9])", r"(?![a-z0-9])"
        if needle[0].isdigit():
            left += r"(?<![\d.+-])"
        if needle[-1].isdigit():
            right += r"(?!\d|\.\d)"
        return len(re.findall(left + re.escape(needle) + right, haystack))

    hits = count(norm_excerpt, norm_target)
    if hits:
        return hits
    comp_excerpt = compact_match_text(excerpt)
    if len(comp_excerpt) < (12 if comp_excerpt.isascii() else 6):
        return 0
    hits = count(comp_excerpt, compact_match_text(target_text))
    if hits:
        return hits

    # Only retry real line wraps. Never strip numeric signs.
    def wrapped(text: str) -> str:
        return compact_match_text(re.sub(r"(?<=[a-zA-Z])-\s*\n\s*(?=[a-zA-Z])", "-", text))

    return count(wrapped(excerpt), wrapped(target_text)) if "\n" in excerpt + target_text else 0


class SourceTextIndex:
    """Normalized lookup index over one or more parsed source documents."""

    def __init__(self, source_corpus: Any = None) -> None:
        self._by_source_pages: dict[str, dict[str, str]] = {}
        self._by_source_full: dict[str, str] = {}
        self._default_pages: dict[str, str] = {}
        self._default_full: str = ""
        self._supplied = source_corpus is not None
        self._load(source_corpus)

    @property
    def has_corpus(self) -> bool:
        return self._supplied

    @staticmethod
    def _coerce_pages(raw: Any) -> tuple[dict[str, str], str]:
        if isinstance(raw, str):
            return {}, raw
        if isinstance(raw, Sequence) and not isinstance(raw, (bytes, bytearray)):
            pages = {str(idx): str(txt) for idx, txt in enumerate(raw, start=1)}
            return pages, "\n".join(pages.values())
        if isinstance(raw, Mapping):
            if "pages" in raw and isinstance(raw["pages"], (Mapping, list, str)):
                return SourceTextIndex._coerce_pages(raw["pages"])
            pages = {str(k): str(v) for k, v in raw.items()}
            return pages, "\n".join(pages.values())
        return {}, ""

    def _load(self, source_corpus: Any) -> None:
        if source_corpus is None:
            return
        if isinstance(source_corpus, Sequence) and not isinstance(source_corpus, (str, bytes, bytearray)):
            if source_corpus and all(isinstance(item, Mapping) and "pages" in item and "source" in item for item in source_corpus):
                for bundle in source_corpus:
                    sid = str((bundle.get("source") or {}).get("source_id") or "")
                    pages, full = self._coerce_pages(bundle["pages"])
                    if not sid or sid in self._by_source_pages:
                        raise ValueError(f"Missing or duplicate source_id {sid!r}")
                    self._by_source_pages[sid] = pages
                    self._by_source_full[sid] = full
                return
        if isinstance(source_corpus, Mapping) and "pages" in source_corpus and isinstance(source_corpus.get("source"), Mapping):
            sid = str(source_corpus["source"].get("source_id") or "")
            pages, full = self._coerce_pages(source_corpus["pages"])
            if sid:
                self._by_source_pages[sid] = pages
                self._by_source_full[sid] = full
            if not sid:
                raise ValueError("Missing source_id in bundle")
            return
        if isinstance(source_corpus, Mapping) and "pages" not in source_corpus and any(
            isinstance(v, (Mapping, list, str)) for v in source_corpus.values()
        ):
            # Distinguish {source_id: pages_or_text} vs {"1": page1, "2": page2}
            keys = list(source_corpus.keys())
            if keys and all(str(k).isdigit() for k in keys):
                self._default_pages, self._default_full = self._coerce_pages(source_corpus)
            else:
                for sid, payload in source_corpus.items():
                    pages, full = self._coerce_pages(payload)
                    self._by_source_pages[str(sid)] = pages
                    self._by_source_full[str(sid)] = full
                return
        self._default_pages, self._default_full = self._coerce_pages(source_corpus)

    def get_pages(self, source_id: str | None) -> dict[str, str]:
        if source_id and source_id in self._by_source_pages:
            return self._by_source_pages[source_id]
        return self._default_pages

    def get_full_text(self, source_id: str | None) -> str:
        if source_id and source_id in self._by_source_full:
            return self._by_source_full[source_id]
        return self._default_full


def _has_location_coordinate(anchor: Mapping[str, Any]) -> bool:
    if anchor.get("section_path"):
        return True
    for key in ("paragraph_index", "physical_page", "printed_page", "bbox", "figure_label", "table_ref", "equation_label"):
        val = anchor.get(key)
        if val is not None and val != "":
            return True
    return False


def verify_anchor_against_source(anchor: Mapping[str, Any], source_index: SourceTextIndex) -> tuple[str, str | None]:
    """Deterministically verify an anchor's status ('unique'|'ambiguous'|'unbound') against SourceTextIndex."""
    excerpt = str(anchor.get("excerpt") or "").strip()
    if not excerpt or not _has_location_coordinate(anchor):
        return "unbound", "missing_coordinate_or_excerpt"

    source_id = str(anchor.get("source_id") or "")
    pages = source_index.get_pages(source_id)
    full_text = source_index.get_full_text(source_id)
    if not pages and not full_text:
        return "unbound", "source_missing_or_empty"

    phys_page = anchor.get("physical_page")
    char_start = anchor.get("char_start")
    char_end = anchor.get("char_end")

    if char_start is not None or char_end is not None:
        if not isinstance(char_start, int) or not isinstance(char_end, int) or not 0 <= char_start < char_end:
            return "unbound", "offset_out_of_range"

    if phys_page is not None and pages:
        page_key = str(phys_page)
        if page_key in pages:
            hits = excerpt_matches_text(excerpt, pages[page_key])
            if hits == 0:
                other_pages = [p for p, ptext in pages.items() if p != page_key and excerpt_matches_text(excerpt, ptext) > 0]
                if other_pages:
                    return "unbound", f"page_mismatch:found_on_{','.join(other_pages)}"
                return "unbound", "excerpt_not_found_on_page"
            if isinstance(char_start, int) and isinstance(char_end, int):
                page_txt = pages[page_key]
                if char_end > len(page_txt):
                    return "unbound", "offset_out_of_range"
                sliced = slice_codepoints(page_txt, char_start, char_end)
                if normalize_text(sliced) != normalize_text(excerpt) and compact_match_text(excerpt) != compact_match_text(sliced):
                    return "unbound", "offset_excerpt_mismatch"
                if hits > 1 and sliced == excerpt:
                    return "unique", None
            return ("unique", None) if hits == 1 else ("ambiguous", "multiple_hits_on_page")
        other_pages = [p for p, ptext in pages.items() if excerpt_matches_text(excerpt, ptext) > 0]
        if other_pages:
            return "unbound", f"page_mismatch:found_on_{','.join(other_pages)}"
        return "unbound", "excerpt_not_found_on_page"

    # Full-text check when physical_page is not page-indexed
    if isinstance(char_start, int) and isinstance(char_end, int) and full_text:
        if char_end > len(full_text):
            return "unbound", "offset_out_of_range"
        sliced = slice_codepoints(full_text, char_start, char_end)
        if normalize_text(sliced) != normalize_text(excerpt) and compact_match_text(excerpt) != compact_match_text(sliced):
            return "unbound", "offset_excerpt_mismatch"

    hits = excerpt_matches_text(excerpt, full_text)
    if hits == 1 or (hits > 1 and char_start is not None and full_text[char_start:char_end] == excerpt):
        return "unique", None
    if hits > 1:
        return "ambiguous", "multiple_hits_in_source"
    return "unbound", "excerpt_not_found_in_source"


def verify_anchors(
    record: Mapping[str, Any],
    source_index: SourceTextIndex,
    source_ids: frozenset[str],
    report: VerificationReport,
) -> dict[str, Mapping[str, Any]]:
    """Validate all SourceAnchors, coordinates, bbox/offset geometry, excerpt_normalized, and corpus hits."""
    anchors = record.get("anchors") or []
    anchor_map: dict[str, Mapping[str, Any]] = {}
    if source_index.has_corpus and len(source_ids) > 1 and not source_index._by_source_pages:
        report.add_error("UNSCOPED_SOURCES", "sources", "Multiple sources require individually named bundles.")
    corpus_checked = 0
    corpus_unique_hits = 0

    for idx, anc in enumerate(anchors):
        if not isinstance(anc, Mapping):
            continue
        aid = str(anc.get("anchor_id") or "")
        loc = f"anchor:{aid or idx}"
        if aid in anchor_map:
            report.add_error("DUPLICATE_ID", loc, f"Duplicate anchor_id '{aid}'.")
            continue
        if aid:
            anchor_map[aid] = anc

        sid = anc.get("source_id")
        if sid not in source_ids:
            report.add_error("DANGLING_REFERENCE", loc, f"Anchor references unknown source_id '{sid}'.")

        if not _has_location_coordinate(anc):
            report.add_error(
                "ANCHOR_MISSING_COORDINATE",
                loc,
                "Anchor must specify at least one coordinate (section_path, page, bbox, figure, table, equation, or paragraph_index).",
                suggested_action="REANCHOR",
            )

        # Validate excerpt_normalized consistency
        excerpt = str(anc.get("excerpt") or "")
        excerpt_norm = str(anc.get("excerpt_normalized") or "")
        if excerpt and excerpt_norm and normalize_text(excerpt) != normalize_text(excerpt_norm):
            report.add_error(
                "ANCHOR_NORMALIZATION_MISMATCH",
                loc,
                "excerpt_normalized does not match normalized(excerpt).",
                suggested_action="REANCHOR",
            )

        # Validate bbox geometry
        bbox = anc.get("bbox")
        if isinstance(bbox, Mapping):
            x0, y0, x1, y1 = bbox.get("x0", 0), bbox.get("y0", 0), bbox.get("x1", 0), bbox.get("y1", 0)
            if not (x0 < x1 and y0 < y1):
                report.add_error("INVALID_BBOX_GEOMETRY", loc, f"bbox requires x0 < x1 and y0 < y1, got {dict(bbox)}.")

        # Validate char offsets
        c_start = anc.get("char_start")
        c_end = anc.get("char_end")
        if (c_start is None) != (c_end is None):
            report.add_error("INCOMPLETE_CHAR_OFFSET", loc, "char_start and char_end must both be set or both be null.")
        elif isinstance(c_start, int) and isinstance(c_end, int):
            if c_start < 0 or c_end <= c_start:
                report.add_error("INVALID_CHAR_OFFSET", loc, f"Invalid Unicode offsets [{c_start}, {c_end}).")

        # Validate against live source corpus if provided
        if source_index.has_corpus and excerpt:
            corpus_checked += 1
            computed_status, diag = verify_anchor_against_source(anc, source_index)
            if aid and computed_status != "unique":
                anchor_map[aid] = dict(anc, anchor_status=computed_status)
            if computed_status == "unbound" and anc.get("anchor_status") == "unbound":
                report.add_warning("UNBOUND_ANCHOR", loc, f"Unverified excerpt ({diag}).")
            elif diag and diag.startswith("page_mismatch:"):
                report.add_error("ANCHOR_PAGE_MISMATCH", loc, f"Anchor page mismatch ({diag}).", suggested_action="REANCHOR")
            elif diag == "offset_excerpt_mismatch" or diag == "offset_out_of_range":
                report.add_error("ANCHOR_OFFSET_MISMATCH", loc, f"Offset verification failed ({diag}).", suggested_action="REANCHOR")
            elif computed_status == "unbound":
                report.add_error("ANCHOR_EXCERPT_NOT_FOUND", loc, f"Excerpt did not match source corpus ({diag}).", suggested_action="DISCLOSE_UNCERTAINTY")
            else:
                corpus_unique_hits += 1 if computed_status == "unique" else 0
                if anc.get("anchor_status") == "unique" and computed_status == "ambiguous":
                    report.add_error(
                        "ANCHOR_AMBIGUOUS_IN_CORPUS",
                        loc,
                        "Anchor marked 'unique' matched multiple locations in source text; refine page or span.",
                    )

    # Validate table continuation_of references (supports multi-hop cycle detection per source)
    table_ids_by_source: dict[str, set[str]] = {}
    continuation_edges_by_source: dict[str, dict[str, set[str]]] = {}
    for anc in anchor_map.values():
        tref = anc.get("table_ref")
        if isinstance(tref, Mapping) and tref.get("table_id"):
            sid = str(anc.get("source_id"))
            tid = str(tref["table_id"])
            table_ids_by_source.setdefault(sid, set()).add(tid)
            if tref.get("continuation_of"):
                continuation_edges_by_source.setdefault(sid, {}).setdefault(tid, set()).add(str(tref["continuation_of"]))

    reported_cycles: set[tuple[str, tuple[str, ...]]] = set()
    for sid, edges in continuation_edges_by_source.items():
        for cyc in find_graph_cycles(edges):
            key = (sid, tuple(cyc))
            if key not in reported_cycles:
                reported_cycles.add(key)
                report.add_error(
                    "TABLE_CONTINUATION_CYCLE",
                    f"source:{sid}",
                    f"Cycle detected in table_ref.continuation_of chain: {' -> '.join(cyc)}.",
                )

    for aid, anc in anchor_map.items():
        tref = anc.get("table_ref")
        if isinstance(tref, Mapping) and tref.get("continuation_of"):
            parent_tbl = str(tref["continuation_of"])
            sid = str(anc.get("source_id"))
            if parent_tbl not in table_ids_by_source.get(sid, set()):
                report.add_warning("MISSING_PARENT_TABLE", f"anchor:{aid}", f"continuation_of='{parent_tbl}' not seen in anchors.")

    report.metrics["anchor_corpus_checked"] = corpus_checked
    report.metrics["anchor_count"] = len(anchor_map)
    report.metrics["anchor_corpus_unique_rate"] = round(corpus_unique_hits / corpus_checked, 4) if corpus_checked else None
    return anchor_map
