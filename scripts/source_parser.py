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
from pathlib import Path
from typing import Any

try:
    from .normalize import atomic_write_json
    from .structure_mapper import route_document_type
except ImportError:
    from normalize import atomic_write_json
    from structure_mapper import route_document_type

EXTRACTION_VERSION = "2.2.0"

_MD_HEADING_RE = re.compile(r"^(#{1,4})\s+(.{2,90})$")
_NUM_HEADING_RE = re.compile(r"^((?:\d+(?:\.\d+){0,3}|[IVXLCDM]+|Appendix\s+[A-Z0-9]+))\.?\s+([A-Za-z\u4e00-\u9fff][^\n]{1,80})$")
_COMMON_STANDALONE_HEADINGS: frozenset[str] = frozenset({
    "abstract", "introduction", "background", "related work", "methods", "materials and methods",
    "methodology", "experimental setup", "experiments", "results", "discussion", "limitations",
    "conclusion", "conclusions", "acknowledgments", "acknowledgements", "references", "appendix",
    "摘要", "引言", "相关工作", "方法", "材料与方法", "实验设计", "实验结果", "结果", "讨论", "局限性", "结论", "参考文献", "附录",
})


def _group_words_into_lines(words: Sequence[Mapping[str, Any]], tolerance: float = 3.0) -> list[str]:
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
    return [" ".join(str(w.get("text") or "").strip() for w in line if str(w.get("text") or "").strip()) for line in lines]


def order_page_words(words: Sequence[Mapping[str, Any]], page_width: float) -> tuple[str, bool]:
    """Recover single-column or two-column reading order from word bounding boxes."""
    if not words:
        return "", False
    if page_width <= 0:
        return "\n".join(_group_words_into_lines(words)), False

    mid = page_width / 2.0
    margin = max(4.0, 0.015 * page_width)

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

    # Check if both columns carry meaningful y-overlapping text (two-column layout)
    is_two_col = False
    if len(left_words) >= 6 and len(right_words) >= 6:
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
                if not line.endswith(".") or len(line) < 60:
                    level = min(4, prefix.count(".") + 1)
                    heading_text = line
            elif line.casefold().rstrip(":：") in _COMMON_STANDALONE_HEADINGS:
                level = 1
                heading_text = line.rstrip(":：")

            if level is not None and (heading_text, page_num) not in seen:
                seen.add((heading_text, page_num))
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


def _extract_pdf(path: Path, max_pages: int | None) -> tuple[dict[str, str], int, list[int], str, str, list[dict[str, Any]]]:
    """Extract PDF pages cleanly using pypdf encryption check + pdfplumber layout/word ordering or fallbacks."""
    uncertainties: list[dict[str, Any]] = []
    uncertain_pages: list[int] = []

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
                return {}, 0, [], "pypdf_probe", "encrypted", uncertainties
        except Exception as exc:
            uncertainties.append({
                "uncertainty_id": "unc:source:corrupt",
                "scope": "source",
                "code": "CORRUPT_SOURCE",
                "message": f"Failed to read PDF structure: {type(exc).__name__}: {exc}",
                "severity": "blocking",
                "affected_ids": [],
            })
            return {}, 0, [], "pypdf_probe", "corrupt", uncertainties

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
                    words = page.extract_words() or []
                    if words:
                        txt, is_unc = order_page_words(words, float(page.width or 0.0))
                        if is_unc:
                            uncertain_pages.append(idx + 1)
                    else:
                        txt = page.extract_text() or ""
                    pages[str(idx + 1)] = txt
            return pages, total_pages, uncertain_pages, "pdfplumber_column_ordered", "usable", uncertainties
        except Exception as exc:
            uncertainties.append({
                "uncertainty_id": "unc:source:corrupt",
                "scope": "source",
                "code": "CORRUPT_SOURCE",
                "message": f"pdfplumber extraction failed: {type(exc).__name__}: {exc}",
                "severity": "blocking",
                "affected_ids": [],
            })
            return {}, 0, [], "pdfplumber", "corrupt", uncertainties

    if PdfReader is not None:
        try:
            reader = PdfReader(str(path))
            total_pages = len(reader.pages)
            limit = min(total_pages, max_pages) if max_pages is not None else total_pages
            pages = {str(i + 1): (reader.pages[i].extract_text() or "") for i in range(limit)}
            return pages, total_pages, [], "pypdf_text", "usable", uncertainties
        except Exception as exc:
            uncertainties.append({
                "uncertainty_id": "unc:source:corrupt",
                "scope": "source",
                "code": "CORRUPT_SOURCE",
                "message": f"pypdf extraction failed: {type(exc).__name__}: {exc}",
                "severity": "blocking",
                "affected_ids": [],
            })
            return {}, 0, [], "pypdf_text", "corrupt", uncertainties

    pdftotext = shutil.which("pdftotext")
    if pdftotext:
        proc = subprocess.run([pdftotext, str(path), "-"], capture_output=True, text=True, check=False)
        if proc.returncode == 0:
            raw_pages = proc.stdout.split("\f")
            if raw_pages and not raw_pages[-1].strip():
                raw_pages = raw_pages[:-1]
            total_pages = len(raw_pages) or 1
            limit = min(total_pages, max_pages) if max_pages is not None else total_pages
            pages = {str(i + 1): raw_pages[i] for i in range(limit)}
            return pages, total_pages, [], "pdftotext", "usable", uncertainties

    uncertainties.append({
        "uncertainty_id": "unc:source:no_pdf_backend",
        "scope": "source",
        "code": "CORRUPT_SOURCE",
        "message": "No PDF extraction backend available (pdfplumber/pypdf/pdftotext not found).",
        "severity": "blocking",
        "affected_ids": [],
    })
    return {}, 0, [], "none", "unknown", uncertainties


def inspect_and_extract_source(
    path: str | Path,
    *,
    source_id: str | None = None,
    max_pages: int | None = None,
) -> dict[str, Any]:
    """Inspect a local PDF/text document, recover column order, detect anomalies, and build a Source bundle."""
    fpath = Path(path)
    sid = source_id or f"src:{re.sub(r'[^A-Za-z0-9._:-]+', '_', fpath.stem)}"
    sha = _sha256_file(fpath)
    media_type = _detect_media_type(fpath)
    uncertainties: list[dict[str, Any]] = []
    uncertain_pages: list[int] = []

    if media_type == "application/pdf":
        pages, total_pages, uncertain_pages, method, text_status, pdf_uncs = _extract_pdf(fpath, max_pages)
        uncertainties.extend(pdf_uncs)
    else:
        raw_text = fpath.read_text(encoding="utf-8")
        raw_pages = raw_text.split("\f") if "\f" in raw_text else [raw_text]
        total_pages = len(raw_pages)
        limit = min(total_pages, max_pages) if max_pages is not None else total_pages
        pages = {str(i + 1): raw_pages[i] for i in range(limit)}
        method = "utf8_text"
        text_status = "usable" if raw_text.strip() else "absent"

    for unc in uncertainties:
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
        skipped_range = f"{max_pages + 1}-{total_pages}"
        uncertainties.append({
            "uncertainty_id": f"unc:{sid}:truncated",
            "scope": "source",
            "code": "TRUNCATED_INPUT",
            "message": f"Extracted first {max_pages} of {total_pages} pages; skipped pages {skipped_range}.",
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
        "candidate_headings": headings,
        "document_type_hint": doc_hint,
        "uncertainties": uncertainties,
        "stats": {
            "total_pages": total_pages,
            "extracted_pages": extracted_count,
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
    bundle = inspect_and_extract_source(args.input, source_id=args.source_id, max_pages=args.max_pages)
    if args.out:
        atomic_write_json(args.out, bundle)
    if args.json or not args.out:
        summary = {k: v for k, v in bundle.items() if k != "pages"} if args.out else bundle
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
