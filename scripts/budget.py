"""Monotonic wall-clock and request/token/OCR budget tracking and Harbor run-record validation."""

from __future__ import annotations

import time
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

try:
    from .normalize import VerificationReport
except ImportError:
    from normalize import VerificationReport

HARD_MAX_SECONDS = 900.0
HARD_MAX_REQUESTS = 64
HARD_MAX_RESPONSE_TOKENS = 16384
DEFAULT_SOFT_SECONDS = 840.0
DEFAULT_SOFT_REQUESTS = 48
DEFAULT_SOFT_OCR_PAGES = 12


@dataclass
class BudgetTracker:
    """Monotonic-clock budget enforcer with soft internal reserves and Harbor hard caps."""

    soft_max_seconds: float = DEFAULT_SOFT_SECONDS
    soft_max_requests: int = DEFAULT_SOFT_REQUESTS
    soft_max_ocr_pages: int = DEFAULT_SOFT_OCR_PAGES
    max_response_tokens: int = HARD_MAX_RESPONSE_TOKENS
    _start_monotonic: float = field(default_factory=time.monotonic)
    model_requests: int = 0
    ocr_pages: int = 0

    def elapsed_seconds(self) -> float:
        return max(0.0, time.monotonic() - self._start_monotonic)

    def can_request(self, *, use_hard_cap: bool = False) -> bool:
        limit_sec = HARD_MAX_SECONDS if use_hard_cap else self.soft_max_seconds
        limit_req = HARD_MAX_REQUESTS if use_hard_cap else self.soft_max_requests
        return self.elapsed_seconds() < limit_sec and self.model_requests < limit_req

    def record_request(self, count: int = 1) -> None:
        self.model_requests += count

    def can_ocr_pages(self, pages: int = 1) -> bool:
        return (self.ocr_pages + pages) <= self.soft_max_ocr_pages and self.elapsed_seconds() < self.soft_max_seconds

    def record_ocr_pages(self, pages: int) -> None:
        self.ocr_pages += pages

    def to_run_dict(self, status: str) -> dict[str, Any]:
        return {
            "elapsed_seconds": round(self.elapsed_seconds(), 3),
            "model_requests": self.model_requests,
            "max_response_tokens": self.max_response_tokens,
            "ocr_pages": self.ocr_pages,
            "status": status,
        }


def verify_run_budget(
    run_obj: Any,
    root_status: Any,
    report: VerificationReport,
) -> None:
    """Verify Harbor runtime budget ceilings and status consistency."""
    if not isinstance(run_obj, Mapping):
        report.add_error("INVALID_RUN_METADATA", "run", "'run' must be an object.")
        return

    elapsed = run_obj.get("elapsed_seconds")
    requests = run_obj.get("model_requests")
    max_tokens = run_obj.get("max_response_tokens")
    ocr_pages = run_obj.get("ocr_pages")
    run_status = run_obj.get("status")

    if isinstance(elapsed, bool) or not isinstance(elapsed, (int, float)) or elapsed < 0 or elapsed > HARD_MAX_SECONDS:
        report.add_error(
            "BUDGET_TIME_EXCEEDED",
            "run.elapsed_seconds",
            f"elapsed_seconds must be within [0, {HARD_MAX_SECONDS}], got {elapsed!r}.",
        )
    if isinstance(requests, bool) or not isinstance(requests, int) or requests < 0 or requests > HARD_MAX_REQUESTS:
        report.add_error(
            "BUDGET_REQUESTS_EXCEEDED",
            "run.model_requests",
            f"model_requests must be within [0, {HARD_MAX_REQUESTS}], got {requests!r}.",
        )
    if (
        isinstance(max_tokens, bool)
        or not isinstance(max_tokens, int)
        or max_tokens < 1
        or max_tokens > HARD_MAX_RESPONSE_TOKENS
    ):
        report.add_error(
            "BUDGET_TOKENS_EXCEEDED",
            "run.max_response_tokens",
            f"max_response_tokens must be within [1, {HARD_MAX_RESPONSE_TOKENS}], got {max_tokens!r}.",
        )
    if isinstance(ocr_pages, bool) or not isinstance(ocr_pages, int) or ocr_pages < 0:
        report.add_error("INVALID_OCR_PAGES", "run.ocr_pages", f"ocr_pages must be >= 0, got {ocr_pages!r}.")

    if run_status != root_status and not (run_status == "budget_exceeded" and root_status in ("failed", "partial")):
        report.add_error(
            "STATUS_BUDGET_INCONSISTENT",
            "status",
            f"Root status {root_status!r} disagrees with run.status {run_status!r}.",
            suggested_action="DISCLOSE_UNCERTAINTY",
        )

    report.metrics["elapsed_seconds"] = elapsed
    report.metrics["model_requests"] = requests
    report.metrics["ocr_pages"] = ocr_pages
