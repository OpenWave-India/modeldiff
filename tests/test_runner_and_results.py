from __future__ import annotations

import json

import pytest

from modeldiff.cases import parse_suite
from modeldiff.checks import register_check
from modeldiff.config import parse_config
from modeldiff.errors import ProviderError, ValidationError
from modeldiff.providers import ProviderResponse
from modeldiff.results import (
    RESULT_FORMAT,
    RESULT_FORMAT_V2,
    RunResult,
    load_run,
    normalize_to_v2,
    save_run,
)
from modeldiff.runner import run_suite


class DictProvider:
    """In-memory provider for tests."""

    name = "dict"

    def __init__(self, outputs, latency=None):
        self.outputs = outputs
        self.latency = latency or {}

    def generate(self, case):
        if case.id not in self.outputs:
            raise ProviderError(f"nothing for {case.id}")
        return ProviderResponse(self.outputs[case.id], {}, self.latency.get(case.id))

    def describe(self):
        return {"provider": "dict"}


SUITE = parse_suite(
    {
        "suite": "s",
        "cases": [
            {"id": "a", "type": "exact", "input": "x", "expected": "yes"},
            {"id": "b", "type": "classification", "input": "x", "expected": "pos"},
            {"id": "c", "type": "json", "input": "x", "performance": {"max_latency_ms": 100}},
        ],
    }
)


def config(**extra):
    return parse_config({"id": "cfg", "provider": "replay", "outputs": "unused.json", **extra})


def run(outputs, latency=None, enforce=False, **cfg):
    return run_suite(
        SUITE, config(**cfg), DictProvider(outputs, latency), enforce_performance=enforce
    )


def test_statuses_reasons_and_details():
    result = run({"a": "yes", "b": "neg", "c": "{}"})
    by_id = result.by_id()
    assert [r.status for r in result.results] == ["pass", "fail", "pass"]
    assert by_id["b"].details["predicted_label"] == "neg"
    assert result.counts() == {"pass": 2, "fail": 1, "error": 0}
    assert result.suite_sha256 == SUITE.sha256
    assert result.config["id"] == "cfg"
    assert result.runtime["provider"] == "dict"


def test_provider_error_becomes_error_status_and_run_continues():
    result = run({"a": "yes", "c": "{}"})
    b = result.by_id()["b"]
    assert b.status == "error" and b.error == "nothing for b" and b.output is None
    assert result.by_id()["c"].status == "pass"


def test_measured_vs_recorded_latency():
    result = run({"a": "yes", "b": "pos", "c": "{}"}, latency={"a": 42.0})
    a, b = result.by_id()["a"], result.by_id()["b"]
    assert (a.duration_ms, a.duration_source) == (42.0, "recorded")
    assert b.duration_source == "measured" and b.duration_ms >= 0


def test_latency_limit_warns_by_default_and_fails_when_enforced():
    outputs, latency = {"a": "yes", "b": "pos", "c": "{}"}, {"c": 250.0}
    c = run(outputs, latency).by_id()["c"]
    assert c.status == "pass"
    assert c.warnings == ["latency 250.0 ms exceeds max_latency_ms 100"]
    c = run(outputs, latency, enforce=True).by_id()["c"]
    assert c.status == "fail" and c.reason.startswith("latency 250.0 ms")


@pytest.mark.parametrize(
    ("mode", "has_output", "has_hash"),
    [("full", True, True), ("hash", False, True), ("none", False, False)],
)
def test_capture_modes(mode, has_output, has_hash):
    a = run({"a": "yes", "b": "pos", "c": "{}"}, capture_output=mode).by_id()["a"]
    assert (a.output is not None) == has_output
    assert (a.output_sha256 is not None) == has_hash


def test_custom_check_exception_is_recorded_not_raised():
    @register_check("boom")
    def boom(case, output):
        raise RuntimeError("kaput")

    suite = parse_suite(
        {"suite": "s", "cases": [{"id": "a", "type": "custom", "input": "x", "check": "boom"}]}
    )
    result = run_suite(suite, config(), DictProvider({"a": "x"}))
    a = result.results[0]
    assert a.status == "error" and a.error == "RuntimeError: kaput"


def test_memory_metric_is_process_rss_when_psutil_available():
    result = run({"a": "yes", "b": "pos", "c": "{}"})
    try:
        import psutil  # noqa: F401
    except ImportError:
        assert result.unavailable_metrics == ["memory"]
        assert result.results[0].memory is None
    else:
        assert result.unavailable_metrics == []
        assert set(result.results[0].memory) == {"process_rss_bytes", "process_rss_delta_bytes"}


# --- result files ---------------------------------------------------------------


def test_save_and_load_round_trip(tmp_path):
    original = run({"a": "yes", "b": "neg", "c": "{}"})
    path = tmp_path / "nested" / "run.json"
    save_run(original, path)
    loaded = load_run(path)
    assert loaded == original
    assert json.loads(path.read_text(encoding="utf-8"))["format"] == "modeldiff.run/v1"


def test_saved_results_contain_no_secrets(tmp_path):
    result = run({"a": "yes", "b": "pos", "c": "{}"}, metadata={"api_key": "sk-live-abc"})
    save_run(result, tmp_path / "r.json")
    assert "sk-live-abc" not in (tmp_path / "r.json").read_text(encoding="utf-8")


def test_load_rejects_wrong_format_and_missing_fields(tmp_path):
    data = run({"a": "yes", "b": "pos", "c": "{}"}).to_dict()
    data["format"] = "something/v9"
    del data["results"][0]["status"]
    path = tmp_path / "r.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValidationError) as exc:
        load_run(path)
    joined = "\n".join(exc.value.problems)
    assert "format" in joined and "results/0: 'status' is a required property" in joined


def test_load_rejects_invalid_status_and_duplicates():
    data = run({"a": "yes", "b": "pos", "c": "{}"}).to_dict()
    bad = json.loads(json.dumps(data))
    bad["results"][0]["status"] = "passed"
    with pytest.raises(ValidationError, match="status"):
        RunResult.from_dict(bad)
    dup = json.loads(json.dumps(data))
    dup["results"][1]["case_id"] = "a"
    with pytest.raises(ValidationError, match="duplicate case_id"):
        RunResult.from_dict(dup)


def test_load_malformed_and_missing_files(tmp_path):
    path = tmp_path / "r.json"
    path.write_text("{oops", encoding="utf-8")
    with pytest.raises(ValidationError, match="malformed JSON"):
        load_run(path)
    with pytest.raises(ValidationError, match="file not found"):
        load_run(tmp_path / "missing.json")


def test_load_ignores_unknown_fields_for_forward_compatibility():
    data = run({"a": "yes", "b": "pos", "c": "{}"}).to_dict()
    data["extra_run_field"] = 1
    data["results"][0]["extra_case_field"] = 2
    assert RunResult.from_dict(data).results[0].case_id == "a"


def test_case_hashes_survive_save_load_and_cover_provider_errors(tmp_path):
    result = run({"a": "yes", "c": "{}"})
    path = tmp_path / "run.json"
    save_run(result, path)
    loaded = load_run(path)
    assert [r.case_sha256 for r in loaded.results] == [c.sha256 for c in SUITE.cases]
    assert loaded.by_id()["b"].status == "error"


def test_case_hash_is_optional_for_older_files():
    data = run({"a": "yes", "b": "pos", "c": "{}"}).to_dict()
    for result in data["results"]:
        result.pop("case_sha256", None)
    assert all(result.case_sha256 is None for result in RunResult.from_dict(data).results)


class ScriptedProvider:
    """In-memory provider returning scripted outputs, latencies, or errors per attempt."""

    name = "scripted"

    def __init__(self, script):
        self.script = script
        self.calls: dict[str, int] = {}

    def generate(self, case):
        idx = self.calls.get(case.id, 0)
        self.calls[case.id] = idx + 1
        entry = self.script[case.id][idx]
        if isinstance(entry, Exception):
            raise entry
        if isinstance(entry, tuple):
            output, latency_ms = entry
            return ProviderResponse(output, {}, latency_ms)
        return ProviderResponse(entry, {}, None)

    def describe(self):
        return {"provider": "scripted"}


def test_repeat_one_stays_v1_without_attempts_or_summary(tmp_path):
    result = run_suite(
        SUITE,
        config(),
        ScriptedProvider({"a": ["yes"], "b": ["pos"], "c": ["{}"]}),
        repeat=1,
    )
    assert result.format == RESULT_FORMAT
    assert result.repeat is None
    path = tmp_path / "v1.json"
    save_run(result, path)
    raw = json.loads(path.read_text(encoding="utf-8"))
    assert raw["format"] == "modeldiff.run/v1"
    assert "repeat" not in raw
    for item in raw["results"]:
        assert "attempts" not in item
        assert "summary" not in item


def test_repeat_rejects_values_below_one():
    with pytest.raises(ValueError, match="repeat must be >= 1"):
        run_suite(SUITE, config(), DictProvider({"a": "yes", "b": "pos", "c": "{}"}), repeat=0)


def test_repeat_records_attempts_and_summary_for_stable_flaky_and_regressed_cases(tmp_path):
    provider = ScriptedProvider(
        {
            # Stable pass: identical outputs every attempt.
            "a": [("yes", 10.0), ("yes", 30.0), ("yes", 20.0)],
            # Flaky: alternates pass/fail/pass with different outputs.
            "b": [("pos", 100.0), ("neg", 40.0), ("pos", 70.0)],
            # Regressed / all-failing: 0/3 pass with 3 distinct outputs.
            "c": [("bad1", 5.0), ("bad2", 15.0), ("bad3", 25.0)],
        }
    )
    result = run_suite(SUITE, config(), provider, repeat=3)
    assert result.format == RESULT_FORMAT_V2
    assert result.repeat == 3
    by_id = result.by_id()

    a = by_id["a"]
    assert a.status == "pass"
    assert len(a.attempts) == 3
    assert a.summary.pass_count == 3
    assert a.summary.total_attempts == 3
    assert a.summary.pass_rate == 1.0
    assert len(a.summary.distinct_output_hashes) == 1
    assert a.summary.latency_min_ms == 10.0
    assert a.summary.latency_median_ms == 20.0
    assert a.summary.latency_max_ms == 30.0
    assert a.duration_ms == 20.0

    b = by_id["b"]
    assert b.status == "fail"
    assert [att.status for att in b.attempts] == ["pass", "fail", "pass"]
    assert b.summary.pass_count == 2
    assert b.summary.total_attempts == 3
    assert b.summary.pass_rate == pytest.approx(2 / 3)
    assert len(b.summary.distinct_output_hashes) == 2
    assert b.summary.latency_min_ms == 40.0
    assert b.summary.latency_median_ms == 70.0
    assert b.summary.latency_max_ms == 100.0
    assert b.duration_ms == 70.0
    assert b.reason is not None and "neg" in b.reason

    c = by_id["c"]
    assert c.status == "fail"
    assert c.summary.pass_count == 0
    assert c.summary.total_attempts == 3
    assert c.summary.pass_rate == 0.0
    assert len(c.summary.distinct_output_hashes) == 3
    assert c.summary.latency_median_ms == 15.0

    # Round-trip save & load preserves v2 structure exactly.
    path = tmp_path / "v2.json"
    save_run(result, path)
    loaded = load_run(path)
    assert loaded == result
    raw = json.loads(path.read_text(encoding="utf-8"))
    assert raw["format"] == "modeldiff.run/v2"
    assert raw["repeat"] == 3


def test_repeat_passing_with_distinct_outputs_stays_pass():
    suite = parse_suite({"suite": "s", "cases": [{"id": "j", "type": "json", "input": "x"}]})
    provider = ScriptedProvider({"j": ['{"a": 1}', '{"a": 2}', '{"a": 3}']})
    result = run_suite(suite, config(), provider, repeat=3)
    j = result.by_id()["j"]
    assert j.status == "pass"
    assert j.summary.pass_count == 3
    assert j.summary.total_attempts == 3
    assert len(j.summary.distinct_output_hashes) == 3


def test_repeat_provider_error_does_not_abort_remaining_attempts():
    suite = parse_suite(
        {"suite": "s", "cases": [{"id": "a", "type": "exact", "input": "x", "expected": "yes"}]}
    )
    provider = ScriptedProvider({"a": [("yes", 10.0), ProviderError("timeout"), ("yes", 30.0)]})
    result = run_suite(suite, config(), provider, repeat=3)
    a = result.by_id()["a"]
    assert [att.status for att in a.attempts] == ["pass", "error", "pass"]
    assert a.summary.pass_count == 2
    assert a.summary.total_attempts == 3
    assert a.summary.latency_min_ms == 10.0
    assert a.summary.latency_median_ms == 20.0
    assert a.summary.latency_max_ms == 30.0
    assert a.status == "fail"
    assert a.error == "timeout"


def test_repeat_all_provider_errors_sets_error_status_and_null_latency():
    suite = parse_suite(
        {"suite": "s", "cases": [{"id": "a", "type": "exact", "input": "x", "expected": "yes"}]}
    )
    provider = ScriptedProvider({"a": [ProviderError("down"), ProviderError("down")]})
    result = run_suite(suite, config(), provider, repeat=2)
    a = result.by_id()["a"]
    assert a.status == "error"
    assert a.summary.pass_count == 0
    assert a.summary.total_attempts == 2
    assert a.summary.latency_min_ms is None
    assert a.summary.latency_median_ms is None
    assert a.summary.latency_max_ms is None
    assert a.duration_ms is None
    assert a.duration_source is None


@pytest.mark.parametrize(
    ("mode", "has_output", "has_hash"),
    [("full", True, True), ("hash", False, True), ("none", False, False)],
)
def test_repeat_respects_capture_modes(mode, has_output, has_hash):
    suite = parse_suite(
        {"suite": "s", "cases": [{"id": "a", "type": "exact", "input": "x", "expected": "yes"}]}
    )
    provider = ScriptedProvider({"a": ["yes", "yes"]})
    result = run_suite(suite, config(capture_output=mode), provider, repeat=2)
    a = result.by_id()["a"]
    assert all((att.output is not None) == has_output for att in a.attempts)
    assert all((att.output_sha256 is not None) == has_hash for att in a.attempts)
    assert len(a.summary.distinct_output_hashes) == (1 if has_hash else 0)


def test_normalize_to_v2_upcasts_v1_run_in_memory():
    v1 = run({"a": "yes", "b": "neg", "c": "{}"}, latency={"a": 12.5, "b": 25.0})
    # Simulate an errored case with no latency.
    v1.results[2].status = "error"
    v1.results[2].duration_ms = None
    v1.results[2].output_sha256 = None

    v2 = normalize_to_v2(v1)
    assert v2.format == RESULT_FORMAT_V2
    assert v2.repeat == 1

    a = v2.by_id()["a"]
    assert len(a.attempts) == 1
    assert a.summary.total_attempts == 1
    assert a.summary.pass_count == 1
    assert a.summary.pass_rate == 1.0
    assert (a.summary.latency_min_ms, a.summary.latency_median_ms, a.summary.latency_max_ms) == (
        12.5,
        12.5,
        12.5,
    )

    b = v2.by_id()["b"]
    assert b.summary.total_attempts == 1
    assert b.summary.pass_count == 0
    assert b.summary.pass_rate == 0.0
    assert (b.summary.latency_min_ms, b.summary.latency_median_ms, b.summary.latency_max_ms) == (
        25.0,
        25.0,
        25.0,
    )

    c = v2.by_id()["c"]
    assert c.summary.pass_count == 0
    assert c.summary.distinct_output_hashes == []
    assert c.summary.latency_median_ms is None

    # Calling normalize_to_v2 on an already-v2 run returns it as-is.
    assert normalize_to_v2(v2) is v2


def test_v2_schema_rejects_invalid_repeat_and_summary():
    result = run_suite(
        SUITE,
        config(),
        ScriptedProvider({"a": ["yes", "yes"], "b": ["pos", "pos"], "c": ["{}", "{}"]}),
        repeat=2,
    )
    bad_repeat = result.to_dict()
    bad_repeat["repeat"] = 0
    with pytest.raises(ValidationError, match="repeat"):
        RunResult.from_dict(bad_repeat)

    bad_summary = result.to_dict()
    bad_summary["results"][0]["summary"]["pass_rate"] = 1.5
    with pytest.raises(ValidationError, match="pass_rate"):
        RunResult.from_dict(bad_summary)


def test_invalid_case_hash_is_rejected():
    data = run({"a": "yes", "b": "pos", "c": "{}"}).to_dict()
    data["results"][0]["case_sha256"] = "not-a-hash"
    with pytest.raises(ValidationError, match="case_sha256"):
        RunResult.from_dict(data)
