from __future__ import annotations

import hashlib
import json
import xml.etree.ElementTree as ET

import pytest

from modeldiff.compare import compare_runs
from modeldiff.errors import ValidationError
from modeldiff.report import render_comparison, render_run
from modeldiff.results import RESULT_FORMAT_V2, CaseResult, CaseSummary, RunResult

SHA = "a" * 64


def case(
    case_id,
    status,
    output="out",
    type="exact",
    duration=100.0,
    label=None,
    capture=True,
    reason=None,
):
    return CaseResult(
        case_id=case_id,
        type=type,
        status=status,
        timestamp="2026-01-01T00:00:00Z",
        reason=reason,
        output=output if capture else None,
        output_sha256=hashlib.sha256(output.encode()).hexdigest() if capture else None,
        duration_ms=duration,
        duration_source="recorded",
        details={"predicted_label": label} if label else {},
    )


def make_run(config_id, *results, suite="s", sha=SHA, capture="full"):
    return RunResult(
        suite=suite,
        suite_sha256=sha,
        config={"id": config_id, "provider": "replay"},
        started_at="2026-01-01T00:00:00Z",
        results=list(results),
        capture_output=capture,
    )


def test_categories():
    base = make_run(
        "b",
        case("reg", "pass"),
        case("err", "pass"),
        case("fix", "fail"),
        case("still", "fail"),
        case("same", "pass"),
        case("gone", "pass"),
    )
    cand = make_run(
        "c",
        case("reg", "fail", reason="bad"),
        case("err", "error"),
        case("fix", "pass"),
        case("still", "error"),
        case("same", "pass"),
        case("new", "pass"),
    )
    comp = compare_runs(base, cand)
    cats = {c.case_id: c.category for c in comp.cases}
    assert cats == {
        "reg": "regression",
        "err": "regression",
        "fix": "fixed",
        "still": "still_failing",
        "same": "unchanged_pass",
        "gone": "missing_in_candidate",
        "new": "missing_in_baseline",
    }
    assert [c.case_id for c in comp.regressions] == ["reg", "err"]
    assert comp.by_category("fixed")[0].baseline_status == "fail"
    assert comp.regressions[0].candidate_reason == "bad"


def test_changed_output_on_passing_case_is_behavior_change_not_regression():
    comp = compare_runs(
        make_run("b", case("a", "pass", "x")), make_run("c", case("a", "pass", "y"))
    )
    assert comp.regressions == []
    assert [c.case_id for c in comp.behavior_changes] == ["a"]


def test_output_changed_unknown_without_capture():
    comp = compare_runs(
        make_run("b", case("a", "pass", capture=False), capture="none"),
        make_run("c", case("a", "pass", "z")),
    )
    assert comp.cases[0].output_changed is None
    assert any("Output capture was disabled" in n for n in comp.notes)


def test_hash_only_runs_still_detect_changes():
    base = case("a", "pass", "x")
    base.output = None
    comp = compare_runs(make_run("b", base, capture="hash"), make_run("c", case("a", "pass", "y")))
    assert comp.cases[0].output_changed is True


def test_classification_label_changes():
    comp = compare_runs(
        make_run("b", case("a", "pass", "billing", "classification", label="billing")),
        make_run("c", case("a", "fail", "technical", "classification", label="technical")),
    )
    assert comp.label_changes[0].label_change == ("billing", "technical")


def test_suite_name_mismatch_is_an_error():
    with pytest.raises(ValidationError, match="suite names differ"):
        compare_runs(
            make_run("b", case("a", "pass")), make_run("c", case("a", "pass"), suite="other")
        )


def test_suite_hash_mismatch_requires_opt_in():
    base, cand = make_run("b", case("a", "pass")), make_run("c", case("a", "pass"), sha="b" * 64)
    with pytest.raises(ValidationError, match="--allow-suite-mismatch"):
        compare_runs(base, cand)
    comp = compare_runs(base, cand, allow_suite_mismatch=True)
    assert comp.suite_mismatch and any("different case definitions" in n for n in comp.notes)


def test_case_type_conflict_is_an_error():
    with pytest.raises(ValidationError, match="case types differ"):
        compare_runs(
            make_run("b", case("a", "pass")), make_run("c", case("a", "pass", type="json"))
        )


def test_latency_summary_and_threshold():
    base = make_run(
        "b",
        case("a", "pass", duration=100),
        case("b", "pass", duration=1000),
        case("c", "pass", duration=10),
    )
    cand = make_run(
        "c",
        case("a", "pass", duration=130),
        case("b", "pass", duration=1100),
        case("c", "pass", duration=40),
    )
    assert compare_runs(base, cand).slowdowns == []  # no threshold -> nothing flagged
    comp = compare_runs(base, cand, latency_threshold_pct=20, min_latency_delta_ms=25)
    # a: +30% and +30 ms -> flagged; b: +10% -> no; c: +300% but only +30 ms ... also flagged
    assert [c.case_id for c in comp.slowdowns] == ["a", "c"]
    comp = compare_runs(base, cand, latency_threshold_pct=20, min_latency_delta_ms=31)
    assert comp.slowdowns == []
    assert comp.latency.baseline_median_ms == 100
    assert comp.latency.candidate_median_ms == 130
    assert comp.latency.change_pct == pytest.approx(30.0)


@pytest.mark.parametrize("fmt", ["text", "markdown"])
def test_latency_below_display_precision_has_no_percentage(fmt):
    # Replay runs take microseconds; 0.02 ms -> 0.01 ms must not read as -50%.
    comp = compare_runs(
        make_run("b", case("a", "pass", duration=0.02)),
        make_run("c", case("a", "pass", duration=0.01)),
    )
    report = render_comparison(comp, fmt)
    assert "0.0 ms -> 0.0 ms (no measurable change;" in report
    assert "%" not in report.split("Latency")[1].splitlines()[0]


@pytest.mark.parametrize(("candidate", "shown"), [(100.1, "+0.1%"), (90.0, "-10.0%")])
def test_latency_percentage_shown_for_measurable_change(candidate, shown):
    comp = compare_runs(
        make_run("b", case("a", "pass", duration=100.0)),
        make_run("c", case("a", "pass", duration=candidate)),
    )
    assert f"({shown};" in render_comparison(comp)


def test_latency_missing_durations_are_skipped():
    comp = compare_runs(
        make_run("b", case("a", "pass", duration=None)), make_run("c", case("a", "pass"))
    )
    assert comp.latency is None
    assert "Latency: no timing data" in render_comparison(comp)


def test_empty_runs_compare_cleanly():
    comp = compare_runs(make_run("b"), make_run("c"))
    assert comp.cases == [] and comp.regressions == []
    assert "NO REGRESSIONS" in render_comparison(comp)


# --- rendering ------------------------------------------------------------------


@pytest.fixture
def comparison():
    base = make_run("base", case("reg", "pass"), case("fix", "fail"), case("chg", "pass", "1|2"))
    cand = make_run(
        "cand",
        case("reg", "fail", reason="missing field(s): x|y"),
        case("fix", "pass"),
        case("chg", "pass", "3"),
    )
    return compare_runs(base, cand)


def test_text_report(comparison):
    text = render_comparison(comparison, "text")
    assert "REGRESSIONS FOUND (1)" in text
    assert "reg [exact] pass -> fail: missing field(s): x|y" in text
    assert "Passing with changed output (review, not a regression) (1):" in text


def test_markdown_report_escapes_pipes_and_orders_regressions_first(comparison):
    md = render_comparison(comparison, "markdown")
    rows = [line for line in md.splitlines() if line.startswith("| `")]
    assert rows[0].startswith("| `reg`")
    assert "missing field(s): x\\|y" in md
    assert "- Result: **REGRESSIONS FOUND (1)**" in md


def test_json_report_is_machine_readable(comparison):
    data = json.loads(render_comparison(comparison, "json"))
    assert data["format"] == "modeldiff.comparison/v1"
    assert data["summary"]["regression"] == 1
    assert data["summary"]["behavior_changes"] == 1
    assert data["cases"][0]["duration_delta_ms"] == 0.0


def test_run_report_formats():
    run = make_run("cfg", case("a", "pass"), case("b", "fail", reason="nope"))
    assert render_run(run).startswith("s @ cfg: 1/2 passed, 1 failed, 0 errors")
    assert "| `b` | exact | fail | nope |" in render_run(run, "markdown")
    assert json.loads(render_run(run, "json"))["config"]["id"] == "cfg"


def test_junit_report_is_valid_xml_and_classifies_cases():
    base = make_run(
        "b",
        case("reg", "pass"),
        case("err", "pass"),
        case("fix", "fail"),
        case("still", "fail"),
        case("same", "pass", "baseline output"),
        case("gone", "pass"),
    )
    cand = make_run(
        "c",
        case("reg", "fail", reason="bad <value> & more"),
        case("err", "error", reason="execution error"),
        case("fix", "pass"),
        case("still", "error", reason="still failing"),
        case("same", "pass", "candidate output"),
        case("new", "pass"),
        case("newerr", "error", reason="new execution error"),
    )

    comp = compare_runs(base, cand)
    root = ET.fromstring(render_comparison(comp, "junit"))

    cases = {item.attrib["name"]: item for item in root.findall("testcase")}

    assert root.tag == "testsuite"
    assert root.attrib["tests"] == "8"
    assert root.attrib["failures"] == "2"
    assert root.attrib["errors"] == "2"
    assert root.attrib["skipped"] == "1"

    assert cases["reg"].find("failure") is not None
    assert cases["err"].find("error") is not None
    assert cases["still"].find("failure") is not None
    assert cases["fix"].find("failure") is None
    assert cases["gone"].find("skipped") is not None
    assert cases["newerr"].find("error") is not None

    failure = cases["reg"].find("failure")
    assert failure is not None
    assert failure.text == "bad <value> & more"
    system_out = cases["same"].find("system-out")
    assert system_out is not None
    assert system_out.text == ("Output changed between baseline and candidate; both cases passed.")


@pytest.mark.parametrize("fmt", ["text", "markdown"])
def test_candidate_warnings_show_only_new_warnings_as_new(fmt):
    base, cand = case("warned", "pass"), case("warned", "pass")
    base.warnings = ["existing warning"]
    cand.warnings = ["existing warning", "latency limit exceeded"]
    report = render_comparison(compare_runs(make_run("b", base), make_run("c", cand)), fmt)
    assert "Warnings" in report
    assert "warned" in report
    assert "existing warning (new)" not in report
    assert "existing warning" in report
    assert "latency limit exceeded (new)" in report


def test_comparison_json_preserves_both_warning_lists():
    base, cand = case("warned", "pass"), case("warned", "pass")
    base.warnings = ["old warning"]
    cand.warnings = ["new warning"]
    data = json.loads(
        render_comparison(compare_runs(make_run("b", base), make_run("c", cand)), "json")
    )
    assert data["cases"][0]["baseline_warnings"] == ["old warning"]
    assert data["cases"][0]["candidate_warnings"] == ["new warning"]


@pytest.mark.parametrize("fmt", ["text", "markdown"])
def test_no_candidate_warnings_adds_no_warning_section(fmt):
    base, cand = case("clean", "pass"), case("clean", "pass")
    base.warnings = ["resolved warning"]
    assert "Warnings" not in render_comparison(
        compare_runs(make_run("b", base), make_run("c", cand)), fmt
    )


def test_warning_on_case_missing_from_baseline_is_new():
    cand = case("new-case", "pass")
    cand.warnings = ["latency limit exceeded"]
    comp = compare_runs(make_run("b"), make_run("c", cand))
    assert comp.cases[0].baseline_warnings == []
    assert "latency limit exceeded (new)" in render_comparison(comp)


@pytest.mark.parametrize("fmt", ["text", "markdown"])
def test_same_warning_in_both_runs_is_not_new(fmt):
    base, cand = case("same", "pass"), case("same", "pass")
    base.warnings = ["existing warning"]
    cand.warnings = ["existing warning"]
    report = render_comparison(compare_runs(make_run("b", base), make_run("c", cand)), fmt)
    assert "existing warning" in report
    assert "(new)" not in report


def test_warnings_on_missing_candidate_are_preserved_in_json():
    base = case("gone", "pass")
    base.warnings = ["old warning"]
    comp = compare_runs(make_run("b", base), make_run("c"))
    assert comp.to_dict()["cases"][0]["baseline_warnings"] == ["old warning"]
    assert comp.to_dict()["cases"][0]["candidate_warnings"] == []


def test_case_hashes_allow_subset_of_unchanged_suite():
    a, b, subset = case("a", "pass"), case("b", "pass"), case("a", "pass")
    a.case_sha256 = subset.case_sha256 = "a" * 64
    b.case_sha256 = "b" * 64
    comp = compare_runs(make_run("b", a, b), make_run("c", subset, sha="c" * 64))
    assert [c.case_id for c in comp.by_category("missing_in_candidate")] == ["b"]
    assert not comp.suite_mismatch
    assert not any("different case definitions" in note for note in comp.notes)


def test_changed_case_hash_names_the_case_even_when_suite_hash_matches():
    base, cand = case("changed-case", "pass"), case("changed-case", "pass")
    base.case_sha256, cand.case_sha256 = "a" * 64, "b" * 64
    with pytest.raises(ValidationError, match="changed-case"):
        compare_runs(make_run("b", base), make_run("c", cand))
    comp = compare_runs(make_run("b", base), make_run("c", cand), allow_suite_mismatch=True)
    assert comp.suite_mismatch and any("changed-case" in note for note in comp.notes)


def test_partial_case_hashes_retain_legacy_suite_check():
    base, cand = case("a", "pass"), case("a", "pass")
    base.case_sha256 = "a" * 64
    with pytest.raises(ValidationError, match="suite_sha256"):
        compare_runs(make_run("b", base), make_run("c", cand, sha="b" * 64))


def test_empty_legacy_runs_keep_suite_hash_check():
    with pytest.raises(ValidationError, match="suite_sha256"):
        compare_runs(make_run("b"), make_run("c", sha="b" * 64))


def test_case_hashes_allow_reordered_cases():
    a, b = case("a", "pass"), case("b", "pass")
    a.case_sha256, b.case_sha256 = "a" * 64, "b" * 64
    comp = compare_runs(make_run("b", a, b), make_run("c", b, a, sha="c" * 64))
    assert not comp.suite_mismatch
    assert comp.regressions == []


# --- repeated runs (modeldiff.run/v2) -------------------------------------------


def v2_case(
    case_id,
    pass_count,
    total_attempts,
    distinct_hashes,
    latencies=(10.0, 20.0, 30.0),
    type="exact",
    reason=None,
):
    status = "pass" if pass_count == total_attempts else ("error" if pass_count == 0 else "fail")
    if pass_count == 0 and reason:
        status = "fail"
    min_ms, med_ms, max_ms = latencies
    return CaseResult(
        case_id=case_id,
        type=type,
        status=status,
        timestamp="2026-01-01T00:00:00Z",
        reason=reason,
        output="first" if distinct_hashes else None,
        output_sha256=distinct_hashes[0] if distinct_hashes else None,
        duration_ms=med_ms,
        duration_source="recorded",
        summary=CaseSummary(
            pass_count=pass_count,
            total_attempts=total_attempts,
            pass_rate=pass_count / total_attempts,
            distinct_output_hashes=list(distinct_hashes),
            latency_min_ms=min_ms,
            latency_median_ms=med_ms,
            latency_max_ms=max_ms,
        ),
    )


def make_v2_run(config_id, *results, repeat=3, suite="s", sha=SHA):
    return RunResult(
        suite=suite,
        suite_sha256=sha,
        config={"id": config_id, "provider": "replay"},
        started_at="2026-01-01T00:00:00Z",
        results=list(results),
        format=RESULT_FORMAT_V2,
        repeat=repeat,
    )


def test_v2_regression_includes_flaky_baselines_and_stable_to_flaky():
    base = make_v2_run(
        "b",
        v2_case("stable-to-flaky", 3, 3, ["h1"]),
        v2_case("flaky-to-zero", 2, 3, ["h1", "h2"]),
        v2_case("flaky-to-pass", 2, 3, ["h1", "h2"]),
        v2_case("zero-to-zero", 0, 3, ["h1"], reason="still bad"),
    )
    cand = make_v2_run(
        "c",
        v2_case("stable-to-flaky", 2, 3, ["h1", "h2"], reason="missed once"),
        v2_case("flaky-to-zero", 0, 3, ["h3"], reason="all failed"),
        v2_case("flaky-to-pass", 3, 3, ["h1"]),
        v2_case("zero-to-zero", 0, 3, ["h1"], reason="still bad"),
    )
    comp = compare_runs(base, cand)
    cats = {c.case_id: c.category for c in comp.cases}
    assert cats == {
        "stable-to-flaky": "regression",
        "flaky-to-zero": "regression",
        "flaky-to-pass": "fixed",
        "zero-to-zero": "still_failing",
    }
    flaky_ids = [c.case_id for c in comp.flaky_cases]
    assert flaky_ids == ["stable-to-flaky", "flaky-to-zero", "flaky-to-pass"]

    text = render_comparison(comp, "text")
    assert "REGRESSIONS FOUND (2)" in text
    assert "Flaky (3):" in text
    assert "pass (3/3) -> fail (2/3)" in text
    assert "fail (2/3) -> fail (0/3)" in text

    md = render_comparison(comp, "markdown")
    assert "[flaky]" in md
    assert "pass (3/3) -> fail (2/3)" in md

    data = json.loads(render_comparison(comp, "json"))
    assert data["summary"]["flaky"] == 0
    assert data["summary"]["flaky_cases"] == 3
    by_id = {c["case_id"]: c for c in data["cases"]}
    assert by_id["stable-to-flaky"]["baseline_pass_count"] == 3
    assert by_id["stable-to-flaky"]["candidate_pass_count"] == 2
    assert by_id["stable-to-flaky"]["flaky"] is True


def test_v2_same_or_improved_partial_pass_is_categorized_flaky():
    base = make_v2_run(
        "b",
        v2_case("still-flaky", 2, 3, ["h1", "h2"]),
        v2_case("still-flaky-diff", 2, 3, ["h1", "h2"]),
        v2_case("zero-to-one", 0, 3, ["h1"], reason="all failed"),
    )
    cand = make_v2_run(
        "c",
        v2_case("still-flaky", 2, 3, ["h1", "h2"], reason="failed once"),
        v2_case("still-flaky-diff", 2, 3, ["h3", "h4"], reason="failed once"),
        v2_case("zero-to-one", 1, 3, ["h1", "h2"], reason="failed twice"),
    )
    comp = compare_runs(base, cand)
    cats = {c.case_id: c.category for c in comp.cases}
    assert cats == {
        "still-flaky": "flaky",
        "still-flaky-diff": "flaky",
        "zero-to-one": "flaky",
    }
    assert comp.counts()["unchanged_pass"] == 0
    assert comp.counts()["fixed"] == 0
    assert comp.counts()["flaky"] == 3
    assert comp.behavior_changes == []
    assert all(c.flaky for c in comp.cases)

    data = json.loads(render_comparison(comp, "json"))
    assert data["summary"]["flaky"] == 3
    assert data["summary"]["flaky_cases"] == 3
    assert data["summary"]["unchanged_pass"] == 0
    assert data["summary"]["fixed"] == 0
    assert data["summary"]["behavior_changes"] == 0

    text = render_comparison(comp, "text")
    assert "3 flaky" in text
    assert "Passing with changed output" not in text

    md = render_comparison(comp, "markdown")
    assert "flaky [flaky]" in md


def test_render_run_shows_pass_count_for_repeated_failures():
    run = make_v2_run(
        "cfg",
        v2_case("ok", 3, 3, ["h1"]),
        v2_case("flaky", 2, 3, ["h1", "h2"], reason="missed once"),
    )
    assert "FAIL (2/3) flaky [exact]: missed once" in render_run(run, "text")
    assert "| `flaky` | exact | fail (2/3) | missed once |" in render_run(run, "markdown")


def test_v2_all_passing_distinct_outputs_is_not_flaky():
    base = make_v2_run("b", v2_case("varied", 3, 3, ["h1"]))
    cand = make_v2_run("c", v2_case("varied", 3, 3, ["h1", "h2", "h3"]))
    comp = compare_runs(base, cand)
    assert comp.regressions == []
    assert comp.flaky_cases == []
    assert [c.case_id for c in comp.behavior_changes] == ["varied"]

    text = render_comparison(comp, "text")
    assert "Flaky" not in text
    assert "Passing with changed output (review, not a regression) (1):" in text
    assert "3 distinct outputs" in text

    md = render_comparison(comp, "markdown")
    assert "yes (3 distinct outputs)" in md
    assert "[flaky]" not in md

    root = ET.fromstring(render_comparison(comp, "junit"))
    system_out = root.find(".//system-out")
    assert system_out is not None
    assert "3 distinct outputs" in system_out.text


def test_v2_compares_using_median_latency():
    # Outlier max_ms is huge (5000 ms), but median is unchanged (20 -> 20 ms).
    base = make_v2_run("b", v2_case("a", 3, 3, ["h1"], latencies=(10.0, 20.0, 30.0)))
    cand = make_v2_run("c", v2_case("a", 3, 3, ["h1"], latencies=(15.0, 20.0, 5000.0)))
    comp = compare_runs(base, cand, latency_threshold_pct=50)
    assert comp.cases[0].baseline_duration_ms == 20.0
    assert comp.cases[0].candidate_duration_ms == 20.0
    assert comp.slowdowns == []


def test_compare_v1_baseline_with_v2_candidate():
    base = make_run("b", case("a", "pass", duration=100.0))
    cand = make_v2_run(
        "c", v2_case("a", 2, 3, ["h1", "h2"], latencies=(90.0, 110.0, 130.0), reason="flaked")
    )
    comp = compare_runs(base, cand)
    c = comp.cases[0]
    assert c.category == "regression"
    assert c.flaky is True
    assert c.baseline_duration_ms == 100.0
    assert c.candidate_duration_ms == 110.0
    assert c.baseline_pass_count == 1
    assert c.baseline_total_attempts == 1
    assert c.candidate_pass_count == 2
    assert c.candidate_total_attempts == 3
