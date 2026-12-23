"""Execute a suite against one provider and record the results."""

from __future__ import annotations

import hashlib
import platform
import statistics
import time
from datetime import UTC, datetime
from typing import Any

from modeldiff._version import __version__
from modeldiff.cases import Suite, TestCase
from modeldiff.checks import evaluate
from modeldiff.config import RunConfig
from modeldiff.errors import ProviderError
from modeldiff.providers import Provider
from modeldiff.results import (
    RESULT_FORMAT,
    RESULT_FORMAT_V2,
    CaseAttempt,
    CaseResult,
    CaseSummary,
    RunResult,
)

try:  # Optional: per-case process memory needs psutil (`pip install openwave-modeldiff[memory]`).
    import psutil
except ImportError:  # pragma: no cover - depends on the environment
    psutil = None


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


def _process_rss() -> int | None:
    if psutil is None:
        return None
    return psutil.Process().memory_info().rss


def _run_attempt(
    case: TestCase,
    provider: Provider,
    capture_output: str = "full",
    enforce_performance: bool = False,
) -> CaseAttempt:
    timestamp = _now()
    rss_before = _process_rss()
    start = time.perf_counter()
    try:
        response = provider.generate(case)
    except ProviderError as exc:
        return CaseAttempt(
            status="error",
            timestamp=timestamp,
            reason="provider error",
            error=str(exc),
        )
    elapsed_ms = (time.perf_counter() - start) * 1000
    rss_after = _process_rss()

    if response.recorded_latency_ms is not None:
        duration_ms, duration_source = float(response.recorded_latency_ms), "recorded"
    else:
        duration_ms, duration_source = round(elapsed_ms, 3), "measured"

    memory = None
    if rss_before is not None and rss_after is not None:
        # This is the ModelDiff process only. A model served by a separate
        # process (e.g. Ollama) or GPU memory is not included.
        memory = {"process_rss_bytes": rss_after, "process_rss_delta_bytes": rss_after - rss_before}

    status, reason, details, error = "pass", None, {}, None
    try:
        check = evaluate(case, response.output)
        status = "pass" if check.passed else "fail"
        reason, details = check.reason, check.details
    except Exception as exc:  # a broken custom check must not abort the whole run
        status, reason, error = "error", "check raised an exception", f"{type(exc).__name__}: {exc}"

    warnings: list[str] = []
    limit = case.performance.get("max_latency_ms")
    if limit is not None and duration_ms > limit:
        message = f"latency {duration_ms:.1f} ms exceeds max_latency_ms {limit}"
        warnings.append(message)
        if enforce_performance and status == "pass":
            status, reason = "fail", message

    return CaseAttempt(
        status=status,
        timestamp=timestamp,
        reason=reason,
        output=response.output if capture_output == "full" else None,
        output_sha256=(
            hashlib.sha256(response.output.encode("utf-8")).hexdigest()
            if capture_output in ("full", "hash")
            else None
        ),
        duration_ms=duration_ms,
        duration_source=duration_source,
        memory=memory,
        details=details,
        warnings=warnings,
        error=error,
        provider_metadata=response.metadata,
    )


def _summarize_attempts(attempts: list[CaseAttempt]) -> CaseSummary:
    total_attempts = len(attempts)
    pass_count = sum(1 for a in attempts if a.status == "pass")
    distinct_hashes = list(
        dict.fromkeys(a.output_sha256 for a in attempts if a.output_sha256 is not None)
    )
    latencies = [a.duration_ms for a in attempts if a.duration_ms is not None]
    if latencies:
        latency_min_ms = min(latencies)
        latency_median_ms = float(statistics.median(latencies))
        latency_max_ms = max(latencies)
    else:
        latency_min_ms = latency_median_ms = latency_max_ms = None
    return CaseSummary(
        pass_count=pass_count,
        total_attempts=total_attempts,
        pass_rate=pass_count / total_attempts,
        distinct_output_hashes=distinct_hashes,
        latency_min_ms=latency_min_ms,
        latency_median_ms=latency_median_ms,
        latency_max_ms=latency_max_ms,
    )


def run_case(
    case: TestCase,
    provider: Provider,
    capture_output: str = "full",
    enforce_performance: bool = False,
    repeat: int = 1,
) -> CaseResult:
    if repeat < 1:
        raise ValueError(f"repeat must be >= 1, got {repeat}")
    if repeat == 1:
        attempt = _run_attempt(case, provider, capture_output, enforce_performance)
        return CaseResult(
            case_id=case.id,
            type=case.type,
            status=attempt.status,
            timestamp=attempt.timestamp,
            reason=attempt.reason,
            output=attempt.output,
            output_sha256=attempt.output_sha256,
            duration_ms=attempt.duration_ms,
            duration_source=attempt.duration_source,
            memory=attempt.memory,
            details=attempt.details,
            warnings=attempt.warnings,
            error=attempt.error,
            provider_metadata=attempt.provider_metadata,
            tags=list(case.tags),
            must_pass=case.must_pass,
            case_sha256=case.sha256,
        )

    attempts = [
        _run_attempt(case, provider, capture_output, enforce_performance) for _ in range(repeat)
    ]
    summary = _summarize_attempts(attempts)
    if summary.pass_count == summary.total_attempts:
        status = "pass"
    elif all(a.status == "error" for a in attempts):
        status = "error"
    else:
        status = "fail"

    first = attempts[0]
    first_non_pass = next((a for a in attempts if a.status != "pass"), None)
    sources = {a.duration_source for a in attempts if a.duration_source is not None}
    if len(sources) == 1:
        duration_source: str | None = next(iter(sources))
    elif len(sources) > 1:
        duration_source = "mixed"
    else:
        duration_source = None

    warnings = list(dict.fromkeys(w for a in attempts for w in a.warnings))
    return CaseResult(
        case_id=case.id,
        type=case.type,
        status=status,
        timestamp=first.timestamp,
        reason=first_non_pass.reason if first_non_pass is not None else None,
        output=first.output,
        output_sha256=first.output_sha256,
        duration_ms=summary.latency_median_ms,
        duration_source=duration_source,
        memory=first.memory,
        details=dict(first.details),
        warnings=warnings,
        error=first_non_pass.error if first_non_pass is not None else None,
        provider_metadata=dict(first.provider_metadata),
        tags=list(case.tags),
        must_pass=case.must_pass,
        case_sha256=case.sha256,
        attempts=attempts,
        summary=summary,
    )


def runtime_info(provider: Provider) -> dict[str, Any]:
    return {
        "modeldiff_version": __version__,
        "python": platform.python_version(),
        "platform": platform.platform(terse=True),
        **provider.describe(),
    }


def run_suite(
    suite: Suite,
    config: RunConfig,
    provider: Provider,
    enforce_performance: bool = False,
    repeat: int = 1,
) -> RunResult:
    if repeat < 1:
        raise ValueError(f"repeat must be >= 1, got {repeat}")
    started = _now()
    results = [
        run_case(case, provider, config.capture_output, enforce_performance, repeat=repeat)
        for case in suite.cases
    ]
    return RunResult(
        suite=suite.name,
        suite_sha256=suite.sha256,
        config=config.public_dict(),
        capture_output=config.capture_output,
        runtime=runtime_info(provider),
        started_at=started,
        finished_at=_now(),
        results=results,
        unavailable_metrics=[] if psutil is not None else ["memory"],
        format=RESULT_FORMAT_V2 if repeat > 1 else RESULT_FORMAT,
        repeat=repeat if repeat > 1 else None,
    )
