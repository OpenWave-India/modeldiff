"""Run result records and their JSON file formats (``modeldiff.run/v1`` and ``v2``)."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import jsonschema

from modeldiff.errors import ValidationError

RESULT_FORMAT = "modeldiff.run/v1"
RESULT_FORMAT_V2 = "modeldiff.run/v2"
SUPPORTED_RESULT_FORMATS = (RESULT_FORMAT, RESULT_FORMAT_V2)
STATUSES = ("pass", "fail", "error")

ATTEMPT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["status", "timestamp"],
    "properties": {
        "status": {"enum": list(STATUSES)},
        "timestamp": {"type": "string"},
        "reason": {"type": ["string", "null"]},
        "output": {"type": ["string", "null"]},
        "output_sha256": {"type": ["string", "null"]},
        "duration_ms": {"type": ["number", "null"], "minimum": 0},
        "duration_source": {"enum": ["measured", "recorded", None]},
        "memory": {"type": ["object", "null"]},
        "details": {"type": "object"},
        "warnings": {"type": "array", "items": {"type": "string"}},
        "error": {"type": ["string", "null"]},
        "provider_metadata": {"type": "object"},
    },
}

SUMMARY_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": [
        "pass_count",
        "total_attempts",
        "pass_rate",
        "distinct_output_hashes",
        "latency_min_ms",
        "latency_median_ms",
        "latency_max_ms",
    ],
    "properties": {
        "pass_count": {"type": "integer", "minimum": 0},
        "total_attempts": {"type": "integer", "minimum": 1},
        "pass_rate": {"type": "number", "minimum": 0, "maximum": 1},
        "distinct_output_hashes": {"type": "array", "items": {"type": "string"}},
        "latency_min_ms": {"type": ["number", "null"], "minimum": 0},
        "latency_median_ms": {"type": ["number", "null"], "minimum": 0},
        "latency_max_ms": {"type": ["number", "null"], "minimum": 0},
    },
}

RESULT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["format", "suite", "suite_sha256", "config", "started_at", "results"],
    "properties": {
        "format": {"enum": list(SUPPORTED_RESULT_FORMATS)},
        "repeat": {"type": "integer", "minimum": 1},
        "suite": {"type": "string"},
        "suite_sha256": {"type": "string", "pattern": "^[0-9a-f]{64}$"},
        "config": {
            "type": "object",
            "required": ["id", "provider"],
            "properties": {"id": {"type": "string"}, "provider": {"type": "string"}},
        },
        "capture_output": {"enum": ["full", "hash", "none"]},
        "runtime": {"type": "object"},
        "started_at": {"type": "string"},
        "finished_at": {"type": ["string", "null"]},
        "unavailable_metrics": {"type": "array", "items": {"type": "string"}},
        "results": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["case_id", "type", "status", "timestamp"],
                "properties": {
                    "case_id": {"type": "string"},
                    "case_sha256": {"type": ["string", "null"], "pattern": "^[0-9a-f]{64}$"},
                    "type": {"type": "string"},
                    "status": {"enum": list(STATUSES)},
                    "reason": {"type": ["string", "null"]},
                    "output": {"type": ["string", "null"]},
                    "output_sha256": {"type": ["string", "null"]},
                    "duration_ms": {"type": ["number", "null"], "minimum": 0},
                    "duration_source": {"enum": ["measured", "recorded", "mixed", None]},
                    "memory": {"type": ["object", "null"]},
                    "details": {"type": "object"},
                    "warnings": {"type": "array", "items": {"type": "string"}},
                    "error": {"type": ["string", "null"]},
                    "timestamp": {"type": "string"},
                    "provider_metadata": {"type": "object"},
                    "tags": {"type": "array", "items": {"type": "string"}},
                    "must_pass": {"type": "boolean"},
                    "attempts": {"type": "array", "minItems": 1, "items": ATTEMPT_SCHEMA},
                    "summary": SUMMARY_SCHEMA,
                },
            },
        },
    },
}


@dataclass
class CaseAttempt:
    status: str  # "pass", "fail", or "error"
    timestamp: str
    reason: str | None = None
    output: str | None = None
    output_sha256: str | None = None
    duration_ms: float | None = None
    duration_source: str | None = None  # "measured" or "recorded"
    memory: dict[str, Any] | None = None
    details: dict[str, Any] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    error: str | None = None
    provider_metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class CaseSummary:
    pass_count: int
    total_attempts: int
    pass_rate: float
    distinct_output_hashes: list[str] = field(default_factory=list)
    latency_min_ms: float | None = None
    latency_median_ms: float | None = None
    latency_max_ms: float | None = None


@dataclass
class CaseResult:
    case_id: str
    type: str
    status: str  # "pass", "fail", or "error" (no output could be evaluated)
    timestamp: str
    reason: str | None = None
    output: str | None = None
    output_sha256: str | None = None
    duration_ms: float | None = None
    duration_source: str | None = None  # "measured", "recorded", or "mixed"
    memory: dict[str, Any] | None = None
    details: dict[str, Any] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    error: str | None = None
    provider_metadata: dict[str, Any] = field(default_factory=dict)
    tags: list[str] = field(default_factory=list)
    case_sha256: str | None = None
    must_pass: bool = False
    attempts: list[CaseAttempt] | None = None
    summary: CaseSummary | None = None


@dataclass
class RunResult:
    suite: str
    suite_sha256: str
    config: dict[str, Any]
    started_at: str
    results: list[CaseResult]
    capture_output: str = "full"
    runtime: dict[str, Any] = field(default_factory=dict)
    finished_at: str | None = None
    unavailable_metrics: list[str] = field(default_factory=list)
    format: str = RESULT_FORMAT
    repeat: int | None = None

    @property
    def config_id(self) -> str:
        return self.config["id"]

    def by_id(self) -> dict[str, CaseResult]:
        return {r.case_id: r for r in self.results}

    def counts(self) -> dict[str, int]:
        counts = dict.fromkeys(STATUSES, 0)
        for r in self.results:
            counts[r.status] += 1
        return counts

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        if data.get("repeat") is None:
            del data["repeat"]
        for record in data["results"]:
            if record["must_pass"] is False:
                del record["must_pass"]
            if record["attempts"] is None:
                del record["attempts"]
            if record["summary"] is None:
                del record["summary"]
        # Keep "format" first so the file identifies itself at a glance.
        return {"format": data.pop("format"), **data}

    @classmethod
    def from_dict(cls, data: dict[str, Any], source: str = "<memory>") -> RunResult:
        validator = jsonschema.Draft202012Validator(RESULT_SCHEMA)
        errors = sorted(validator.iter_errors(data), key=lambda e: list(map(str, e.absolute_path)))
        if errors:
            problems = []
            for e in errors[:20]:
                where = "/".join(str(p) for p in e.absolute_path) or "<root>"
                problems.append(f"{where}: {e.message}")
            raise ValidationError(source, problems)
        ids = [r["case_id"] for r in data["results"]]
        dupes = sorted({i for i in ids if ids.count(i) > 1})
        if dupes:
            raise ValidationError(source, [f"duplicate case_id(s): {', '.join(dupes)}"])
        fields = set(CaseResult.__dataclass_fields__) - {"attempts", "summary"}
        attempt_fields = set(CaseAttempt.__dataclass_fields__)
        summary_fields = set(CaseSummary.__dataclass_fields__)
        results = []
        for r in data["results"]:
            kwargs = {k: v for k, v in r.items() if k in fields}
            if r.get("attempts") is not None:
                kwargs["attempts"] = [
                    CaseAttempt(**{k: v for k, v in a.items() if k in attempt_fields})
                    for a in r["attempts"]
                ]
            if r.get("summary") is not None:
                kwargs["summary"] = CaseSummary(
                    **{k: v for k, v in r["summary"].items() if k in summary_fields}
                )
            results.append(CaseResult(**kwargs))
        run_fields = set(cls.__dataclass_fields__) - {"results"}
        kwargs = {k: v for k, v in data.items() if k in run_fields}
        return cls(results=results, **kwargs)


def normalize_to_v2(run: RunResult) -> RunResult:
    """Normalize a ``v1`` run in memory as a 1-attempt ``v2`` structure.

    Already-``v2`` runs are returned as-is.
    """
    if run.format == RESULT_FORMAT_V2:
        return run
    normalized_results = []
    for r in run.results:
        attempt = CaseAttempt(
            status=r.status,
            timestamp=r.timestamp,
            reason=r.reason,
            output=r.output,
            output_sha256=r.output_sha256,
            duration_ms=r.duration_ms,
            duration_source=r.duration_source,
            memory=dict(r.memory) if r.memory is not None else None,
            details=dict(r.details),
            warnings=list(r.warnings),
            error=r.error,
            provider_metadata=dict(r.provider_metadata),
        )
        pass_count = 1 if r.status == "pass" else 0
        distinct_hashes = [r.output_sha256] if r.output_sha256 is not None else []
        summary = CaseSummary(
            pass_count=pass_count,
            total_attempts=1,
            pass_rate=float(pass_count),
            distinct_output_hashes=distinct_hashes,
            latency_min_ms=r.duration_ms,
            latency_median_ms=r.duration_ms,
            latency_max_ms=r.duration_ms,
        )
        normalized_results.append(
            CaseResult(
                case_id=r.case_id,
                type=r.type,
                status=r.status,
                timestamp=r.timestamp,
                reason=r.reason,
                output=r.output,
                output_sha256=r.output_sha256,
                duration_ms=r.duration_ms,
                duration_source=r.duration_source,
                memory=dict(r.memory) if r.memory is not None else None,
                details=dict(r.details),
                warnings=list(r.warnings),
                error=r.error,
                provider_metadata=dict(r.provider_metadata),
                tags=list(r.tags),
                case_sha256=r.case_sha256,
                must_pass=r.must_pass,
                attempts=[attempt],
                summary=summary,
            )
        )
    return RunResult(
        suite=run.suite,
        suite_sha256=run.suite_sha256,
        config=dict(run.config),
        started_at=run.started_at,
        results=normalized_results,
        capture_output=run.capture_output,
        runtime=dict(run.runtime),
        finished_at=run.finished_at,
        unavailable_metrics=list(run.unavailable_metrics),
        format=RESULT_FORMAT_V2,
        repeat=1,
    )


def save_run(run: RunResult, path: str | Path) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(run.to_dict(), indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )


def load_run(path: str | Path) -> RunResult:
    path = Path(path)
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise ValidationError(str(path), ["file not found"]) from None
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValidationError(
            str(path), [f"malformed JSON at line {exc.lineno}, column {exc.colno}: {exc.msg}"]
        ) from None
    if not isinstance(data, dict):
        raise ValidationError(str(path), ["top level must be an object"])
    return RunResult.from_dict(data, str(path))
