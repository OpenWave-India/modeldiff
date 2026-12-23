"""Compare a baseline run with a candidate run.

Terminology used throughout reports:

* **regression** - the case passed in the baseline and fails (or errors) in
  the candidate. Only these count as regressions.
* **fixed** - failed or errored in the baseline, passes in the candidate.
* **output changed** - the output text differs. This is a behavioral
  difference, not a regression: if both runs pass, the case's criterion is
  still met, so the change is reported for review only.
"""

from __future__ import annotations

import statistics
from dataclasses import asdict, dataclass, field
from typing import Any

from modeldiff.errors import ValidationError
from modeldiff.results import CaseResult, RunResult, normalize_to_v2

CATEGORIES = (
    "regression",
    "fixed",
    "flaky",
    "still_failing",
    "unchanged_pass",
    "missing_in_candidate",
    "missing_in_baseline",
)


@dataclass
class CaseComparison:
    case_id: str
    type: str
    category: str
    baseline_status: str | None
    candidate_status: str | None
    baseline_reason: str | None = None
    candidate_reason: str | None = None
    output_changed: bool | None = None  # None: not knowable (output not captured)
    label_change: tuple[str, str] | None = None
    baseline_duration_ms: float | None = None
    candidate_duration_ms: float | None = None
    slowdown: bool = False
    baseline_warnings: list[str] = field(default_factory=list)
    candidate_warnings: list[str] = field(default_factory=list)
    must_pass: bool = False
    baseline_pass_count: int | None = None
    baseline_total_attempts: int | None = None
    candidate_pass_count: int | None = None
    candidate_total_attempts: int | None = None
    baseline_distinct_outputs: int | None = None
    candidate_distinct_outputs: int | None = None
    flaky: bool = False

    @property
    def blocking_reason(self) -> str | None:
        """Why this required case blocks release, independently of aggregate improvement."""
        if not self.must_pass or self.candidate_status == "pass":
            return None
        if self.candidate_status is None:
            return "missing"
        if self.candidate_status == "error":
            return "error"
        return "regression" if self.category == "regression" else "still failing"

    @property
    def duration_delta_ms(self) -> float | None:
        if self.baseline_duration_ms is None or self.candidate_duration_ms is None:
            return None
        return self.candidate_duration_ms - self.baseline_duration_ms


@dataclass
class LatencySummary:
    cases: int
    baseline_median_ms: float
    candidate_median_ms: float
    baseline_sources: list[str]
    candidate_sources: list[str]

    @property
    def change_pct(self) -> float | None:
        if self.baseline_median_ms == 0:
            return None
        return (self.candidate_median_ms - self.baseline_median_ms) / self.baseline_median_ms * 100


@dataclass
class Comparison:
    suite: str
    baseline_id: str
    candidate_id: str
    cases: list[CaseComparison]
    latency: LatencySummary | None = None
    latency_threshold_pct: float | None = None
    suite_mismatch: bool = False
    notes: list[str] = field(default_factory=list)

    @property
    def must_pass_blockers(self) -> list[CaseComparison]:
        """Required cases that do not pass in the candidate, including absent results."""
        return [case for case in self.cases if case.blocking_reason is not None]

    def by_category(self, category: str) -> list[CaseComparison]:
        return [c for c in self.cases if c.category == category]

    @property
    def regressions(self) -> list[CaseComparison]:
        return self.by_category("regression")

    @property
    def behavior_changes(self) -> list[CaseComparison]:
        """Cases passing in both runs whose output nevertheless changed."""
        return [c for c in self.cases if c.category == "unchanged_pass" and c.output_changed]

    @property
    def label_changes(self) -> list[CaseComparison]:
        return [c for c in self.cases if c.label_change is not None]

    @property
    def flaky_cases(self) -> list[CaseComparison]:
        """Cases that passed in some attempts and failed in others."""
        return [c for c in self.cases if c.flaky]

    @property
    def slowdowns(self) -> list[CaseComparison]:
        return [c for c in self.cases if c.slowdown]

    def counts(self) -> dict[str, int]:
        return {cat: len(self.by_category(cat)) for cat in CATEGORIES}

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["format"] = "modeldiff.comparison/v1"
        data["summary"] = {
            **self.counts(),
            "output_changed": sum(1 for c in self.cases if c.output_changed),
            "behavior_changes": len(self.behavior_changes),
            "label_changes": len(self.label_changes),
            "flaky_cases": len(self.flaky_cases),
            "slowdowns": len(self.slowdowns),
        }
        for case_dict, case in zip(data["cases"], self.cases, strict=True):
            if not case.must_pass:
                del case_dict["must_pass"]
            if not case.flaky:
                del case_dict["flaky"]
            repeated = (case.baseline_total_attempts or 1) > 1 or (
                case.candidate_total_attempts or 1
            ) > 1
            if not repeated:
                for key in (
                    "baseline_pass_count",
                    "baseline_total_attempts",
                    "candidate_pass_count",
                    "candidate_total_attempts",
                    "baseline_distinct_outputs",
                    "candidate_distinct_outputs",
                ):
                    del case_dict[key]
            case_dict["duration_delta_ms"] = case.duration_delta_ms
            if case.label_change is not None:
                case_dict["label_change"] = {
                    "from": case.label_change[0],
                    "to": case.label_change[1],
                }
        if self.must_pass_blockers:
            data = {
                "blocked_by_must_pass": [
                    {
                        "case_id": case.case_id,
                        "reason": case.blocking_reason,
                        "candidate_reason": case.candidate_reason,
                    }
                    for case in self.must_pass_blockers
                ],
                **data,
            }
            blocking_ids = {case.case_id for case in self.must_pass_blockers}
            data["cases"].sort(key=lambda case: case["case_id"] not in blocking_ids)
        if self.latency is not None:
            data["latency"]["change_pct"] = self.latency.change_pct
        return data


def _is_flaky(result: CaseResult | None) -> bool:
    if result is None or result.summary is None:
        return False
    return 0 < result.summary.pass_count < result.summary.total_attempts


def _category(base: CaseResult | None, cand: CaseResult | None) -> str:
    if cand is None:
        return "missing_in_candidate"
    if base is None:
        return "missing_in_baseline"
    base_s, cand_s = base.summary, cand.summary
    if base_s is None or cand_s is None:
        if base.status == "pass":
            return "unchanged_pass" if cand.status == "pass" else "regression"
        return "fixed" if cand.status == "pass" else "still_failing"
    if cand_s.pass_count == cand_s.total_attempts:
        return "unchanged_pass" if base_s.pass_count == base_s.total_attempts else "fixed"
    if base_s.pass_count > 0 and cand_s.pass_rate < base_s.pass_rate:
        return "regression"
    if cand_s.pass_count > 0:
        return "flaky"
    return "still_failing"


def _output_changed(base: CaseResult, cand: CaseResult) -> bool | None:
    base_hashes = set(base.summary.distinct_output_hashes) if base.summary else set()
    cand_hashes = set(cand.summary.distinct_output_hashes) if cand.summary else set()
    if base_hashes and cand_hashes:
        return base_hashes != cand_hashes or len(cand_hashes) > 1 or len(base_hashes) > 1
    if base.output_sha256 and cand.output_sha256:
        return base.output_sha256 != cand.output_sha256
    if base.output is not None and cand.output is not None:
        return base.output != cand.output
    return None


def compare_runs(
    baseline: RunResult,
    candidate: RunResult,
    latency_threshold_pct: float | None = None,
    min_latency_delta_ms: float = 0.0,
    allow_suite_mismatch: bool = False,
) -> Comparison:
    """Compare two runs of the same suite.

    ``latency_threshold_pct`` flags cases whose candidate latency exceeds
    the baseline by more than that percentage *and* by at least
    ``min_latency_delta_ms``. Flagged cases are reported, not counted as
    regressions.
    """
    baseline = normalize_to_v2(baseline)
    candidate = normalize_to_v2(candidate)
    problems = []
    if baseline.suite != candidate.suite:
        problems.append(f"suite names differ: {baseline.suite!r} vs {candidate.suite!r}")
    base_by_id, cand_by_id = baseline.by_id(), candidate.by_id()
    per_case_hashes = bool(baseline.results or candidate.results) and all(
        r.case_sha256 is not None for r in [*baseline.results, *candidate.results]
    )
    changed_cases = (
        [
            case_id
            for case_id, base in base_by_id.items()
            if case_id in cand_by_id and base.case_sha256 != cand_by_id[case_id].case_sha256
        ]
        if per_case_hashes
        else []
    )
    mismatch = (
        bool(changed_cases) if per_case_hashes else baseline.suite_sha256 != candidate.suite_sha256
    )
    mismatch_message = (
        "the runs used different case definitions for case(s): " + ", ".join(changed_cases)
        if per_case_hashes
        else "the runs used different case definitions (suite_sha256 differs)"
    )
    if mismatch and not allow_suite_mismatch:
        problems.append(
            mismatch_message
            + "; re-run both with the same suite file or pass --allow-suite-mismatch"
        )
    if problems:
        raise ValidationError("comparison", problems)

    ordered_ids = list(base_by_id) + [i for i in cand_by_id if i not in base_by_id]

    type_conflicts = [
        f"{i}: {base_by_id[i].type!r} vs {cand_by_id[i].type!r}"
        for i in ordered_ids
        if i in base_by_id and i in cand_by_id and base_by_id[i].type != cand_by_id[i].type
    ]
    if type_conflicts:
        raise ValidationError(
            "comparison", ["case types differ between runs: " + "; ".join(type_conflicts)]
        )

    cases = []
    for case_id in ordered_ids:
        base, cand = base_by_id.get(case_id), cand_by_id.get(case_id)
        ref = base or cand
        base_s = base.summary if base else None
        cand_s = cand.summary if cand else None
        base_lat = base_s.latency_median_ms if base_s else (base.duration_ms if base else None)
        cand_lat = cand_s.latency_median_ms if cand_s else (cand.duration_ms if cand else None)
        comp = CaseComparison(
            case_id=case_id,
            type=ref.type,
            must_pass=bool((base and base.must_pass) or (cand and cand.must_pass)),
            category=_category(base, cand),
            baseline_status=base.status if base else None,
            candidate_status=cand.status if cand else None,
            baseline_reason=(base.reason or base.error) if base else None,
            candidate_reason=(cand.reason or cand.error) if cand else None,
            baseline_warnings=list(base.warnings) if base else [],
            candidate_warnings=list(cand.warnings) if cand else [],
            baseline_duration_ms=base_lat,
            candidate_duration_ms=cand_lat,
            baseline_pass_count=base_s.pass_count if base_s else None,
            baseline_total_attempts=base_s.total_attempts if base_s else None,
            candidate_pass_count=cand_s.pass_count if cand_s else None,
            candidate_total_attempts=cand_s.total_attempts if cand_s else None,
            baseline_distinct_outputs=len(base_s.distinct_output_hashes) if base_s else None,
            candidate_distinct_outputs=len(cand_s.distinct_output_hashes) if cand_s else None,
            flaky=_is_flaky(base) or _is_flaky(cand),
        )
        if base and cand:
            comp.output_changed = _output_changed(base, cand)
            old = base.details.get("predicted_label")
            new = cand.details.get("predicted_label")
            if old is not None and new is not None and old != new:
                comp.label_change = (old, new)
            delta = comp.duration_delta_ms
            if (
                latency_threshold_pct is not None
                and delta is not None
                and comp.baseline_duration_ms
            ):
                pct = delta / comp.baseline_duration_ms * 100
                comp.slowdown = pct > latency_threshold_pct and delta >= min_latency_delta_ms
        cases.append(comp)

    timed = [c for c in cases if c.duration_delta_ms is not None]
    latency = None
    if timed:
        latency = LatencySummary(
            cases=len(timed),
            baseline_median_ms=statistics.median(c.baseline_duration_ms for c in timed),
            candidate_median_ms=statistics.median(c.candidate_duration_ms for c in timed),
            baseline_sources=sorted(
                {r.duration_source for r in baseline.results if r.duration_source}
            ),
            candidate_sources=sorted(
                {r.duration_source for r in candidate.results if r.duration_source}
            ),
        )

    notes = []
    if mismatch:
        notes.append(mismatch_message + "; results may not be comparable.")
    if "none" in (baseline.capture_output, candidate.capture_output):
        notes.append(
            "Output capture was disabled for at least one run; output changes are unknown."
        )
    if latency and (set(latency.baseline_sources) != set(latency.candidate_sources)):
        notes.append("Latency sources differ between runs (measured vs recorded).")

    return Comparison(
        suite=baseline.suite,
        baseline_id=baseline.config_id,
        candidate_id=candidate.config_id,
        cases=cases,
        latency=latency,
        latency_threshold_pct=latency_threshold_pct,
        suite_mismatch=mismatch,
        notes=notes,
    )
