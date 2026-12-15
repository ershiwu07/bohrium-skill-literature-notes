#!/usr/bin/env python3
"""Local source inspection, PDF two-column reading-order recovery, heading pre-scan, and exception diagnostics.

Pure Python 3.12 standard library core; opportunistically uses preinstalled pdfplumber, pypdf,
or pdftotext when extracting PDFs and degrades honestly on encrypted, corrupt, sparse, or
oversized inputs without bypassing permissions or fabricating missing content.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

try:
    from .normalize import atomic_write_json
    from .structure_mapper import route_document_type
except ImportError:
    from normalize import atomic_write_json
    from structure_mapper import route_document_type

EXTRACTION_VERSION = "2.6.0"

_MD_HEADING_RE = re.compile(r"^(#{1,4})\s+(.{2,90})$")
_ROMAN_HEADING_PART = r"(?:XII|XI|IX|X|VIII|VII|VI|IV|V|III|II|I)\."
_NUM_HEADING_RE = re.compile(
    rf"^((?:\d+(?:\.\d+){{0,3}}|{_ROMAN_HEADING_PART}|Appendix\s+[A-Z0-9]+))\.?\s+([A-Za-z\u4e00-\u9fff][^\n]{{1,80}})$"
)
_LETTER_APPENDIX_RE = re.compile(r"^([A-Z](?:\.\d{1,2}\.?|\.)\s+)([A-Z\u4e00-\u9fff][^\n]{1,65})$")
_BACKMATTER_CUE_RE = re.compile(r"^(?:references|bibliography|appendix|appendices|acknowledg(?:e)?ments?|参考文献|附录)\b", re.IGNORECASE)
_COMMON_STANDALONE_HEADINGS: frozenset[str] = frozenset({
    "abstract", "introduction", "background", "related work", "methods", "materials and methods",
    "methodology", "experimental setup", "experiments", "results", "discussion", "limitations",
    "conclusion", "conclusions", "acknowledgments", "acknowledgements", "references", "appendix",
    "摘要", "引言", "相关工作", "方法", "材料与方法", "实验设计", "实验结果", "结果", "讨论", "局限性", "结论", "参考文献", "附录",
})
_CONT_CAPTION_RE = re.compile(r"\b(?:cont(?:inued|\.)?)\b|（续）|\(续\)", re.IGNORECASE)
_TABLE_LABEL_RE = re.compile(r"(?:Table|表)\s*([A-Za-z0-9.-]+)", re.IGNORECASE)


@dataclass(frozen=True)
class TableSnapshot:
    """Discipline-agnostic extracted table snapshot with column geometry and continuation link."""

    table_id: str
    page: int
    bbox: tuple[float, float, float, float]
    page_height: float
    col_bounds: tuple[tuple[float, float], ...]
    headers: tuple[str, ...]
    rows: tuple[tuple[str, ...], ...]
    continuation_of: str | None = None
    caption: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "table_id": self.table_id,
            "page": self.page,
            "bbox": list(self.bbox),
            "col_bounds": [list(b) for b in self.col_bounds],
            "headers": list(self.headers),
            "rows": [list(r) for r in self.rows],
            "continuation_of": self.continuation_of,
            "caption": self.caption,
        }


def infer_column_bounds_from_words(
    words: Sequence[Mapping[str, Any]],
    page_width: float,
    *,
    min_gap: float = 8.0,
) -> tuple[tuple[float, float], ...]:
    """Infer vertical column intervals on unruled / LaTeX three-line tables via horizontal gutter projection."""
    if not words:
        return ()
    intervals = sorted((float(w["x0"]), float(w["x1"])) for w in words)
    merged: list[list[float]] = [[intervals[0][0], intervals[0][1]]]
    for x0, x1 in intervals[1:]:
        if x0 - merged[-1][1] < min_gap:
            merged[-1][1] = max(merged[-1][1], x1)
        else:
            merged.append([x0, x1])

    bounds: list[tuple[float, float]] = []
    for idx, (start, end) in enumerate(merged):
        left = 0.0 if idx == 0 else (merged[idx - 1][1] + start) / 2.0
        if idx + 1 < len(merged):
            right = (end + merged[idx + 1][0]) / 2.0
        else:
            right = max(end + 4.0, page_width) if page_width > 0 else end + 4.0
        bounds.append((round(left, 2), round(right, 2)))
    return tuple(bounds)


def extract_unruled_table_rows(
    words: Sequence[Mapping[str, Any]],
    col_bounds: Sequence[tuple[float, float]],
    top: float,
    bottom: float,
    *,
    line_tol: float = 3.0,
) -> list[tuple[str, ...]]:
    """Cluster words within [top, bottom] by y-line and assign each word into its column interval."""
    if not words or not col_bounds or bottom <= top:
        return []
    region_words = [
        w for w in words
        if top - 2.0 <= ((float(w["top"]) + float(w.get("bottom", w["top"]))) / 2.0) <= bottom + 2.0
    ]
    if not region_words:
        return []

    y_lines = _cluster_words_by_y(region_words, tolerance=line_tol)
    rows: list[tuple[str, ...]] = []
    for line in y_lines:
        cells: list[list[str]] = [[] for _ in col_bounds]
        for w in line:
            mid_x = (float(w["x0"]) + float(w["x1"])) / 2.0
            txt = str(w.get("text") or "").strip()
            if not txt:
                continue
            placed = False
            for c_idx, (c_left, c_right) in enumerate(col_bounds):
                if c_left <= mid_x < c_right:
                    cells[c_idx].append(txt)
                    placed = True
                    break
            if not placed:
                nearest = min(range(len(col_bounds)), key=lambda i: min(abs(mid_x - col_bounds[i][0]), abs(mid_x - col_bounds[i][1])))
                cells[nearest].append(txt)
        row_tuple = tuple(" ".join(tokens) for tokens in cells)
        if any(cell for cell in row_tuple):
            rows.append(row_tuple)
    return rows


def detect_table_continuations(
    tables: Sequence[TableSnapshot],
    *,
    col_tol: float = 6.0,
) -> tuple[list[TableSnapshot], list[dict[str, Any]]]:
    """Detect cross-page table continuations via geometry or caption and flag misaligned continuations."""
    ordered = sorted(tables, key=lambda t: (t.page, t.bbox[1]))
    resolved: list[TableSnapshot] = []
    uncertainties: list[dict[str, Any]] = []

    def _cols_aligned(a: Sequence[tuple[float, float]], b: Sequence[tuple[float, float]]) -> bool:
        return len(a) == len(b) and len(a) > 0 and all(
            abs(la - lb) <= col_tol and abs(ra - rb) <= col_tol
            for (la, ra), (lb, rb) in zip(a, b, strict=True)
        )

    for curr in ordered:
        caption = curr.caption or ""
        has_cont_caption = bool(_CONT_CAPTION_RE.search(caption))
        cap_label_m = _TABLE_LABEL_RE.search(caption)
        cap_label = cap_label_m.group(1).casefold() if cap_label_m else None

        prior_candidate: TableSnapshot | None = None
        if has_cont_caption:
            if cap_label:
                for prev in reversed(resolved):
                    prev_m = _TABLE_LABEL_RE.search(prev.caption or prev.table_id)
                    if prev_m and prev_m.group(1).casefold() == cap_label:
                        prior_candidate = prev
                        break
            if prior_candidate is None and not cap_label:
                prev_page_tables = [t for t in resolved if t.page == curr.page - 1]
                if prev_page_tables:
                    prior_candidate = prev_page_tables[-1]

            if prior_candidate is not None:
                aligned = _cols_aligned(prior_candidate.col_bounds, curr.col_bounds)
                inherited_headers = curr.headers or prior_candidate.headers
                if not aligned:
                    uncertainties.append({
                        "uncertainty_id": f"unc:table:{curr.table_id}:continuation_mismatch",
                        "scope": "source",
                        "code": "TABLE_CONTINUATION_MISMATCH",
                        "message": (
                            f"Continuation table '{curr.table_id}' (page {curr.page}) has mismatched column geometry "
                            f"({len(curr.col_bounds)} cols) vs '{prior_candidate.table_id}' ({len(prior_candidate.col_bounds)} cols)."
                        ),
                        "severity": "warning",
                        "affected_ids": [],
                    })
                resolved.append(replace(curr, continuation_of=prior_candidate.table_id, headers=inherited_headers))
                continue

        # Geometric continuation without explicit continuation caption
        prev_page_tables = [t for t in resolved if t.page == curr.page - 1]
        if prev_page_tables:
            prior = prev_page_tables[-1]
            # Similar publisher layout alone cannot override a different caption/header.
            if curr.caption or (curr.headers and prior.headers and curr.headers != prior.headers):
                resolved.append(curr)
                continue
            at_bottom = prior.page_height > 0 and prior.bbox[3] >= 0.72 * prior.page_height
            at_top = curr.page_height > 0 and curr.bbox[1] <= 0.28 * curr.page_height
            if at_bottom and at_top and _cols_aligned(prior.col_bounds, curr.col_bounds):
                inherited_headers = curr.headers if curr.headers == prior.headers else (prior.headers or curr.headers)
                resolved.append(replace(curr, continuation_of=prior.table_id, headers=inherited_headers))
                continue

        resolved.append(curr)

    return resolved, uncertainties


def _cluster_words_by_y(words: Sequence[Mapping[str, Any]], tolerance: float = 3.0) -> list[list[Mapping[str, Any]]]:
    """Group word boxes into left-to-right lines sharing a horizontal baseline band."""
    if not words:
        return []
    ordered = sorted(words, key=lambda w: (float(w["top"]), float(w["x0"])))
    lines: list[list[Mapping[str, Any]]] = []
    current: list[Mapping[str, Any]] = [ordered[0]]
    cur_top = float(ordered[0]["top"])
    for word in ordered[1:]:
        w_top = float(word["top"])
        if abs(w_top - cur_top) <= tolerance:
            current.append(word)
        else:
            lines.append(sorted(current, key=lambda w: float(w["x0"])))
            current = [word]
            cur_top = w_top
    if current:
        lines.append(sorted(current, key=lambda w: float(w["x0"])))
    return lines


def _group_words_into_lines(words: Sequence[Mapping[str, Any]], tolerance: float = 3.0) -> list[str]:
    lines = _cluster_words_by_y(words, tolerance=tolerance)
    return [" ".join(str(w.get("text") or "").strip() for w in line if str(w.get("text") or "").strip()) for line in lines]


def order_page_words(words: Sequence[Mapping[str, Any]], page_width: float) -> tuple[str, bool]:
    """Recover single-column or two-column reading order from word bounding boxes."""
    if not words:
        return "", False
    if page_width <= 0:
        return "\n".join(_group_words_into_lines(words)), False

    mid = page_width / 2.0
    margin = max(4.0, 0.015 * page_width)
    min_gutter = max(9.0, 0.015 * page_width)

    crossing: list[Mapping[str, Any]] = []
    left_words: list[Mapping[str, Any]] = []
    right_words: list[Mapping[str, Any]] = []

    for w in words:
        x0 = float(w["x0"])
        x1 = float(w["x1"])
        if (x0 < mid - margin and x1 > mid + margin) or (x1 - x0 > 0.55 * page_width):
            crossing.append(w)
        elif x1 <= mid + margin:
            left_words.append(w)
        else:
            right_words.append(w)

    # Distinguish true two-column layouts (sustained center gutter) from single-column prose lines
    gutter_lines = 0
    prose_bridges = 0
    for ln in _cluster_words_by_y(words, tolerance=3.0):
        ln_cross = any((float(w["x0"]) < mid - 2.0 and float(w["x1"]) > mid + 2.0) for w in ln)
        ln_left = [w for w in ln if float(w["x1"]) <= mid + 2.0]
        ln_right = [w for w in ln if float(w["x0"]) >= mid - 2.0]
        if ln_cross:
            if len(ln) >= 3:
                prose_bridges += 1
        elif ln_left and ln_right:
            gap = min(float(w["x0"]) for w in ln_right) - max(float(w["x1"]) for w in ln_left)
            if gap >= min_gutter:
                gutter_lines += 1
            elif len(ln) >= 3:
                prose_bridges += 1

    is_two_col = False
    if len(left_words) >= 6 and len(right_words) >= 6 and gutter_lines >= 2 and gutter_lines >= prose_bridges:
        l_tops = [float(w["top"]) for w in left_words]
        r_tops = [float(w["top"]) for w in right_words]
        overlap_top = max(min(l_tops), min(r_tops))
        overlap_bot = min(max(l_tops), max(r_tops))
        if overlap_bot > overlap_top + 20.0:
            is_two_col = True

    if not is_two_col:
        return "\n".join(_group_words_into_lines(words)), False

    l_tops = [float(w["top"]) for w in left_words]
    r_tops = [float(w["top"]) for w in right_words]
    col_top = max(min(l_tops), min(r_tops)) - 4.0
    col_bot = min(max(l_tops), max(r_tops)) + 4.0

    header_words = [w for w in words if float(w["top"]) < col_top]
    footer_words = [w for w in words if float(w["top"]) > col_bot]
    body_left = [w for w in left_words if col_top <= float(w["top"]) <= col_bot]
    body_right = [w for w in right_words if col_top <= float(w["top"]) <= col_bot]
    mid_crossing = [w for w in crossing if col_top <= float(w["top"]) <= col_bot]

    uncertain = len(mid_crossing) >= 4 or (len(mid_crossing) / max(1, len(words)) > 0.20)
    ordered_lines: list[str] = []
    ordered_lines.extend(_group_words_into_lines(header_words))
    ordered_lines.extend(_group_words_into_lines(body_left))
    ordered_lines.extend(_group_words_into_lines(body_right))
    if mid_crossing:
        ordered_lines.extend(_group_words_into_lines(mid_crossing))
    ordered_lines.extend(_group_words_into_lines(footer_words))
    return "\n".join(line for line in ordered_lines if line), uncertain


def extract_candidate_headings(pages: Mapping[str, str]) -> list[dict[str, Any]]:
    """Extract candidate native headings with level and physical page from extracted page text."""
    headings: list[dict[str, Any]] = []
    seen: set[tuple[str, int]] = set()
    order = 0
    seen_backmatter = False
    for page_key in sorted(pages, key=lambda k: int(k) if str(k).isdigit() else 0):
        page_num = int(page_key) if str(page_key).isdigit() else 1
        for raw_line in str(pages[page_key]).splitlines():
            line = raw_line.strip()
            if not line or len(line) > 95:
                continue
            level: int | None = None
            heading_text = line
            if md := _MD_HEADING_RE.match(line):
                level = len(md.group(1))
                heading_text = md.group(2).strip()
            elif num := _NUM_HEADING_RE.match(line):
                prefix = num.group(1)
                title_part = num.group(2)
                if line.endswith(("-", ",", ";", "(")) or "%" in line or "=" in line:
                    continue
                if re.search(r"\s\d+\.\d+$", line) or not re.search(r"[A-Za-z]{3,}|[\u4e00-\u9fff]{2,}", title_part):
                    continue
                if prefix[0].isdigit():
                    if prefix.startswith("0"):
                        continue
                    seg_nums = [int(seg) for seg in prefix.split(".") if seg.isdigit()]
                    if seg_nums and (seg_nums[0] < 1 or seg_nums[0] > 20 or any(s > 30 for s in seg_nums)):
                        continue
                if not line.endswith(".") or len(line) < 60:
                    level = min(4, prefix.rstrip(".").count(".") + 1)
                    heading_text = line
            elif line.casefold().rstrip(":：") in _COMMON_STANDALONE_HEADINGS:
                level = 1
                heading_text = line.rstrip(":：")
            elif seen_backmatter and (app := _LETTER_APPENDIX_RE.match(line)):
                prefix = app.group(1).strip().rstrip(".")
                title_part = app.group(2)
                if (
                    not any(ch in line for ch in (",", ";", "[", "=", "%"))
                    and not line.endswith((".", "-", "("))
                    and re.search(r"[A-Za-z]{3,}|[\u4e00-\u9fff]{2,}", title_part)
                ):
                    level = min(4, prefix.count(".") + 1)
                    heading_text = line

            if level is not None and (heading_text, page_num) not in seen:
                seen.add((heading_text, page_num))
                if _BACKMATTER_CUE_RE.match(heading_text) or heading_text.casefold().startswith("appendix"):
                    seen_backmatter = True
                headings.append({
                    "heading_original": heading_text,
                    "level": level,
                    "physical_page": page_num,
                    "order": order,
                })
                order += 1
    return headings


def detect_language(text: str) -> str:
    """Coarsely classify document text language into 'zh', 'en', 'mixed', or 'unknown'."""
    cjk = len(re.findall(r"[\u4e00-\u9fff]", text))
    latin = len(re.findall(r"[A-Za-z]", text))
    total = cjk + latin
    if total < 10:
        return "unknown"
    cjk_ratio = cjk / total
    if cjk_ratio >= 0.7:
        return "zh"
    if cjk_ratio <= 0.1:
        return "en"
    return "mixed"


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _detect_media_type(path: Path) -> str:
    ext = path.suffix.casefold()
    return {
        ".pdf": "application/pdf",
        ".md": "text/markdown",
        ".markdown": "text/markdown",
        ".json": "application/json",
        ".xml": "application/xml",
        ".tex": "application/x-tex",
    }.get(ext, "text/plain")


def _is_plausible_table(
    headers: Sequence[str],
    rows: Sequence[Sequence[str]],
    tbl_words: Sequence[Mapping[str, Any]],
) -> bool:
    """Reject empty frames, single-row plot legends, rotated axis boxes, and dense graphic grids."""
    if len(headers) < 2 or (len(rows) + (1 if any(headers) else 0)) < 2:
        return False
    all_rows = [headers, *rows]
    total_cells = sum(len(r) for r in all_rows)
    if total_cells == 0:
        return False
    filled = [c.strip() for r in all_rows for c in r if str(c).strip()]
    if not filled:
        return False
    if len(headers) >= 15:
        short_frags = sum(1 for c in filled if len(c) <= 2)
        if len(filled) / total_cells < 0.55 or short_frags / len(filled) > 0.35:
            return False
    if tbl_words:
        non_upright = sum(1 for w in tbl_words if w.get("upright") is False)
        if non_upright / len(tbl_words) > 0.35:
            return False
    return True


def _extract_pdf(path: Path, max_pages: int | None) -> tuple[dict[str, str], int, list[int], list[TableSnapshot], str, str, list[dict[str, Any]]]:
    """Extract PDF pages and tables cleanly using pypdf encryption check + pdfplumber or fallbacks."""
    uncertainties: list[dict[str, Any]] = []
    uncertain_pages: list[int] = []
    extracted_tables: list[TableSnapshot] = []

    try:
        from pypdf import PdfReader  # type: ignore[import-not-found]
    except ImportError:
        PdfReader = None

    if PdfReader is not None:
        try:
            reader = PdfReader(str(path))
            if getattr(reader, "is_encrypted", False):
                uncertainties.append({
                    "uncertainty_id": "unc:source:encrypted",
                    "scope": "source",
                    "code": "ENCRYPTED_SOURCE",
                    "message": "PDF is encrypted/permission-locked; refused to bypass permissions or fabricate body text.",
                    "severity": "blocking",
                    "affected_ids": [],
                })
                return {}, 0, [], [], "pypdf_probe", "encrypted", uncertainties
        except Exception as exc:
            uncertainties.append({
                "uncertainty_id": "unc:source:corrupt",
                "scope": "source",
                "code": "CORRUPT_SOURCE",
                "message": f"Structure probe failed ({type(exc).__name__}). Check alternate extraction.",
                "severity": "warning",
                "affected_ids": [],
            })

    try:
        import pdfplumber  # type: ignore[import-not-found]
    except ImportError:
        pdfplumber = None

    if pdfplumber is not None:
        try:
            pages: dict[str, str] = {}
            with pdfplumber.open(str(path)) as pdf:
                total_pages = len(pdf.pages)
                limit = min(total_pages, max_pages) if max_pages is not None else total_pages
                for idx in range(limit):
                    page = pdf.pages[idx]
                    raw_words = page.extract_words(x_tolerance=1.5, y_tolerance=3) or []
                    # Exclude rotated left/right margin watermarks (e.g., vertical repository/arXiv stamps)
                    # while keeping all text if an entire page happens to be rotated.
                    words = [w for w in raw_words if w.get("upright", True) is not False] or raw_words
                    if words:
                        txt, is_unc = order_page_words(words, float(page.width or 0.0))
                        if is_unc:
                            uncertain_pages.append(idx + 1)
                    else:
                        txt = page.extract_text() or ""
                    pages[str(idx + 1)] = txt

                    # Extract ruled/three-line tables via pdfplumber geometry + unruled column refinement
                    try:
                        found_tables = page.find_tables() or []
                        for t_idx, tbl in enumerate(found_tables):
                            bx0, by0, bx1, by1 = (float(v) for v in tbl.bbox)
                            tbl_words = [
                                w for w in words
                                if bx0 - 4.0 <= (float(w["x0"]) + float(w["x1"])) / 2.0 <= bx1 + 4.0
                                and by0 - 4.0 <= (float(w["top"]) + float(w.get("bottom", w["top"]))) / 2.0 <= by1 + 4.0
                            ]
                            raw_rows = tbl.extract() or []
                            clean_rows = [tuple(str(c or "").strip() for c in r) for r in raw_rows if any(c for c in r)]
                            col_bounds = tuple((round(float(c.bbox[0]), 2), round(float(c.bbox[2]), 2)) for c in (tbl.columns or []))

                            if len(col_bounds) <= 1 and tbl_words:
                                refined_cols = infer_column_bounds_from_words(tbl_words, bx1, min_gap=4.0)
                                if len(refined_cols) >= 2:
                                    col_bounds = refined_cols
                                    clean_rows = extract_unruled_table_rows(tbl_words, col_bounds, by0, by1)

                            headers = clean_rows[0] if clean_rows else ()
                            body_rows = clean_rows[1:] if len(clean_rows) > 1 else []
                            if len(clean_rows) == 1 and (by1 - by0) <= 45.0 and len(col_bounds) >= 2 and words:
                                next_top = float(found_tables[t_idx + 1].bbox[1]) if t_idx + 1 < len(found_tables) else float(page.height or 0.0)
                                below_words = [
                                    w for w in words
                                    if bx0 - 6.0 <= (float(w["x0"]) + float(w["x1"])) / 2.0 <= bx1 + 6.0
                                ]
                                body_rows = extract_unruled_table_rows(below_words, col_bounds, by1, next_top)

                            if not _is_plausible_table(headers, body_rows, tbl_words):
                                continue

                            nearby = [w for w in words if by0 - 40 <= float(w["top"]) < by0
                                      and bx0 - 8 <= float(w["x0"]) <= bx1]
                            caption = next((line for line in reversed(_group_words_into_lines(nearby))
                                            if re.match(r"^(?:Table|表)\s*[\w.-]*\d", line, re.I)), None)
                            extracted_tables.append(
                                TableSnapshot(
                                    table_id=f"tbl:p{idx + 1}:{t_idx + 1}",
                                    page=idx + 1,
                                    bbox=(bx0, by0, bx1, by1),
                                    page_height=float(page.height or 0.0),
                                    col_bounds=col_bounds,
                                    headers=headers,
                                    rows=tuple(body_rows),
                                    caption=caption,
                                )
                            )
                    except Exception as exc:
                        uncertainties.append({"uncertainty_id": f"unc:table:p{idx+1}", "scope": "source",
                                              "code": "TABLE_EXTRACTION_UNCERTAIN", "severity": "warning",
                                              "message": f"Check table on page {idx+1} ({type(exc).__name__}).", "affected_ids": []})

            resolved_tables, cont_uncs = detect_table_continuations(extracted_tables)
            uncertainties.extend(cont_uncs)
            return pages, total_pages, uncertain_pages, resolved_tables, "pdfplumber_column_ordered", "usable", uncertainties
        except Exception as exc:
            uncertainties.append({
                "uncertainty_id": "unc:source:corrupt",
                "scope": "source",
                "code": "CORRUPT_SOURCE",
                "message": f"pdfplumber extraction failed: {type(exc).__name__}: {exc}",
                "severity": "blocking",
                "affected_ids": [],
            })
            uncertainties[-1]["severity"] = "warning"

    if PdfReader is not None:
        try:
            reader = PdfReader(str(path))
            total_pages = len(reader.pages)
            limit = min(total_pages, max_pages) if max_pages is not None else total_pages
            pages = {str(i + 1): (reader.pages[i].extract_text() or "") for i in range(limit)}
            return pages, total_pages, [], [], "pypdf_text", "usable", uncertainties
        except Exception as exc:
            uncertainties.append({
                "uncertainty_id": "unc:source:corrupt",
                "scope": "source",
                "code": "CORRUPT_SOURCE",
                "message": f"pypdf extraction failed: {type(exc).__name__}: {exc}",
                "severity": "blocking",
                "affected_ids": [],
            })
            uncertainties[-1]["severity"] = "warning"

    pdftotext = shutil.which("pdftotext")
    if pdftotext:
        args = [pdftotext, "-enc", "UTF-8"]
        if max_pages:
            args.extend(["-l", str(max_pages + 1)])  # one look-ahead page detects truncation
        try:
            proc = subprocess.run([*args, str(path), "-"], capture_output=True, encoding="utf-8",
                                  errors="replace", timeout=90, check=False)
        except (OSError, subprocess.TimeoutExpired):
            proc = None
        if proc is not None and proc.returncode == 0:
            raw_pages = proc.stdout.split("\f")
            if raw_pages and not raw_pages[-1].strip():
                raw_pages = raw_pages[:-1]
            total_pages = len(raw_pages) or 1
            limit = min(total_pages, max_pages) if max_pages is not None else total_pages
            pages = {str(i + 1): raw_pages[i] for i in range(limit)}
            return pages, total_pages, [], [], "pdftotext", "usable", uncertainties

    uncertainties.append({
        "uncertainty_id": "unc:source:no_pdf_backend",
        "scope": "source",
        "code": "CORRUPT_SOURCE",
        "message": "No PDF backend succeeded. Check permissions, format and installed tools.",
        "severity": "blocking",
        "affected_ids": [],
    })
    return {}, 0, [], [], "none", "corrupt" if PdfReader or pdfplumber or pdftotext else "unknown", uncertainties


def inspect_and_extract_source(
    path: str | Path,
    *,
    source_id: str | None = None,
    max_pages: int | None = None,
) -> dict[str, Any]:
    """Inspect a local PDF/text document, recover column order, detect anomalies, and build a Source bundle."""
    fpath = Path(path)
    if max_pages is not None and max_pages < 1:
        raise ValueError("max_pages must be positive")
    sha = _sha256_file(fpath)
    stem = re.sub(r"[^A-Za-z0-9._:-]+", "_", fpath.stem)[:48]
    sid = source_id or f"src:{stem}:{sha[:12]}"
    media_type = _detect_media_type(fpath)
    uncertainties: list[dict[str, Any]] = []
    uncertain_pages: list[int] = []

    extracted_tables: list[TableSnapshot] = []
    if media_type == "application/pdf":
        pages, total_pages, uncertain_pages, extracted_tables, method, text_status, pdf_uncs = _extract_pdf(fpath, max_pages)
        uncertainties.extend(pdf_uncs)
    else:
        raw_text = fpath.read_text(encoding="utf-8")
        raw_pages = raw_text.split("\f") if "\f" in raw_text else [raw_text]
        total_pages = len(raw_pages)
        limit = min(total_pages, max_pages) if max_pages is not None else total_pages
        pages = {str(i + 1): raw_pages[i] for i in range(limit)}
        method = "utf8_text"
        text_status = "usable" if raw_text.strip() else "absent"

    for i, unc in enumerate(uncertainties):
        unc["uncertainty_id"] = f"unc:{sid}:{i}"
        if not unc.get("affected_ids"):
            unc["affected_ids"] = [sid]

    extracted_count = len(pages)
    total_chars = sum(len(re.sub(r"\s+", "", txt)) for txt in pages.values())
    avg_chars = (total_chars / extracted_count) if extracted_count else 0.0

    if media_type == "application/pdf" and text_status == "usable":
        if avg_chars < 10:
            text_status = "absent"
            uncertainties.append({
                "uncertainty_id": f"unc:{sid}:ocr_needed",
                "scope": "source",
                "code": "OCR_LOW_CONFIDENCE",
                "message": "PDF appears to lack a usable text layer; run ocr-tool within page budget.",
                "severity": "warning",
                "affected_ids": [sid],
            })
        elif avg_chars < 40:
            text_status = "sparse"
            uncertainties.append({
                "uncertainty_id": f"unc:{sid}:sparse_text",
                "scope": "source",
                "code": "OCR_LOW_CONFIDENCE",
                "message": f"Sparse text layer detected (avg {avg_chars:.1f} chars/page); inspect with ocr-tool.",
                "severity": "warning",
                "affected_ids": [sid],
            })

    if uncertain_pages:
        uncertainties.append({
            "uncertainty_id": f"unc:{sid}:reading_order",
            "scope": "source",
            "code": "READING_ORDER_UNCERTAIN",
            "message": f"Mixed wide/multi-column layout detected on page(s) {uncertain_pages}; verify reading order.",
            "severity": "warning",
            "affected_ids": [sid],
        })

    if max_pages is not None and total_pages > max_pages:
        skipped_range = f"{max_pages + 1}-{total_pages}" if method != "pdftotext" else f"{max_pages + 1} onward"
        if method == "pdftotext":
            total_pages = None
        uncertainties.append({
            "uncertainty_id": f"unc:{sid}:truncated",
            "scope": "source",
            "code": "TRUNCATED_INPUT",
            "message": f"Extracted first {max_pages} pages; skipped pages {skipped_range}.",
            "severity": "warning",
            "affected_ids": [sid],
        })

    full_sample = "\n".join(pages.values())
    headings = extract_candidate_headings(pages)
    doc_hint = route_document_type([h["heading_original"] for h in headings], full_sample)
    lang = detect_language(full_sample)

    source_record = {
        "source_id": sid,
        "media_type": media_type,
        "uri": None,
        "input_path": str(fpath),
        "sha256": sha,
        "language": lang if lang != "unknown" else None,
        "extraction_method": method,
        "extraction_version": EXTRACTION_VERSION,
        "text_layer_status": text_status,
    }
    return {
        "source": source_record,
        "pages": pages,
        "tables": [t.to_dict() for t in extracted_tables],
        "candidate_headings": headings,
        "document_type_hint": doc_hint,
        "uncertainties": uncertainties,
        "stats": {
            "total_pages": total_pages,
            "extracted_pages": extracted_count,
            "table_count": len(extracted_tables),
            "reading_order_uncertain_pages": uncertain_pages,
            "avg_chars_per_page": round(avg_chars, 1),
        },
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Inspect and extract PDF/text source into a column-ordered bundle.")
    parser.add_argument("--input", required=True, metavar="FILE", help="Input PDF or text document.")
    parser.add_argument("--out", metavar="FILE", help="Optional output JSON path (atomic UTF-8 write).")
    parser.add_argument("--source-id", metavar="ID", help="Override source_id (default derived from filename).")
    parser.add_argument("--max-pages", type=int, metavar="N", help="Page budget cap for oversized documents.")
    parser.add_argument("--json", action="store_true", help="Print extraction summary JSON to stdout.")

    args = parser.parse_args(argv)
    try:
        bundle = inspect_and_extract_source(args.input, source_id=args.source_id, max_pages=args.max_pages)
    except (OSError, ValueError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}))
        return 1
    if args.out:
        atomic_write_json(args.out, bundle)
    if args.json or not args.out:
        summary = {k: v for k, v in bundle.items() if k not in ("pages", "tables")} if args.out else bundle
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
