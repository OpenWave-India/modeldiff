# ModelDiff

[![CI](https://github.com/OpenWave-India/modeldiff/actions/workflows/ci.yml/badge.svg)](https://github.com/OpenWave-India/modeldiff/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/openwave-modeldiff.svg)](https://pypi.org/project/openwave-modeldiff/)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](pyproject.toml)

**Regression testing for local AI: find out what broke before you swap a model, quantization or prompt.**

```bash
pip install openwave-modeldiff
```

![ModelDiff comparing an old and a new model and reporting two regressions](https://raw.githubusercontent.com/OpenWave-India/modeldiff/main/docs/demo.gif)

The demo above is the [two-minute example](#try-it-in-two-minutes) below, recorded from real output. It needs no model, no API key and no clone of this repository.

ModelDiff is a local-first testing framework for detecting behavioral regressions across AI model versions, inference configurations, prompt templates, and runtime changes. You describe test cases in a version-controlled YAML or JSON file, run them against a baseline and a candidate configuration, and get a report of what broke, what got fixed, and what merely changed.

No API keys are needed. The framework, its test suite, and the example workflow run fully offline. Running against a live model is optional and uses a local [Ollama](https://ollama.com) server.

## Why

Swapping a model version, quantization level, prompt template, inference runtime, or generation setting can silently break an application that depends on the model's output:

- JSON that used to parse now arrives wrapped in a Markdown code fence.
- A classifier starts returning a different label.
- A tool call passes `7730` where the schema expects `"7730"`.
- A required field disappears from a structured response.
- Responses get noticeably slower.

Ordinary unit tests do not cover these cases well, because the "code" that changed is a model. ModelDiff gives you repeatable test cases with explicit pass criteria, so a model or config change can be checked like any other change.

## Features

- **Test cases as data.** Suites in YAML or JSON, validated against a schema, with error messages that name the case and field at fault. Every problem in the file is reported at once.
- **Six check types.**
  | Type | Passes when |
  | --- | --- |
  | `exact` | output equals `expected` (whitespace-stripped by default; optional case-insensitive) |
  | `json` | output parses as JSON and, if `schema` is given, validates against that JSON Schema |
  | `classification` | the predicted label equals `expected` and is one of `labels` (if given) |
  | `required_fields` | the JSON output contains every dotted path in `required` and matches `values` |
  | `tool_call` | the output is a tool call with the expected `name`, and its arguments equal `arguments` and/or validate against `arguments_schema` |
  | `custom` | a Python function you register returns a pass |
- **Baseline vs candidate comparison** that separates *regressions* (pass to fail) from *fixes* (fail to pass), cases still failing, *behavior changes* (passing in both runs but with different output), classification label changes, and cases missing from one side.
- **Reproducible result files** (`modeldiff.run/v1` JSON) recording the output or its hash, status, failure reason, latency, timestamp, runtime and model metadata, and errors. Keys that look like secrets are redacted.
- **Reports** in text, Markdown, or JSON, written to stdout or a file.
- **Latency comparison** with an opt-in threshold. Slowdowns are reported but do not fail the build unless you ask them to.
- **Repeated runs (`--repeat N`).** Run each case `N` times to separate flakiness and latency noise from real changes. When `--repeat 1` (the default), ModelDiff keeps writing `modeldiff.run/v1` unchanged. When `--repeat > 1`, it writes `modeldiff.run/v2` with per-attempt `attempts` and a per-case `summary` (`pass_count`, `total_attempts`, `pass_rate`, `distinct_output_hashes`, `latency_min_ms`, `latency_median_ms`, `latency_max_ms`). `compare` loads both `v1` and `v2` seamlessly (upcasting `v1` runs in memory as 1-attempt `v2`), treats any drop in pass rate as a regression (including flaky baselines such as `2/3 -> 0/3` or `3/3 -> 2/3`), uses `"flaky"` only for cases that both pass and fail across attempts, keeps all-passing cases with differing outputs under `"Passing with changed output"` with a distinct-output count note, and compares **median latency**.
- **Optional process memory** measurement via `psutil`, clearly labelled as ModelDiff's own process.
- **Three providers.** `replay` serves recorded outputs and needs no model; `ollama` calls a local Ollama server; `openai_compatible` calls local OpenAI-compatible servers (llama.cpp, vLLM, LM Studio) — all using only the standard library.
- **CI-friendly CLI** with stable exit codes.

What ModelDiff does **not** do: it does not judge semantic correctness, factuality, or hallucination. A case passes or fails only according to its explicit criterion. When an output changes but the criterion is still met, ModelDiff reports a behavior change for you to review, not a regression.

## Installation

Requires Python 3.11 or newer.

```bash
pip install openwave-modeldiff
pip install "openwave-modeldiff[memory]"   # optional: per-case process memory via psutil
```

The package is named `openwave-modeldiff` on PyPI because `modeldiff` is taken by an unrelated project. The import name and the command are both `modeldiff`.

If your shell says `modeldiff` is not found (common on Windows, where pip warns that its `Scripts` folder is not on `PATH`), run `python -m modeldiff` instead. It accepts the same arguments.

To work from a clone instead, for example to contribute:

```bash
git clone https://github.com/OpenWave-India/modeldiff.git
cd modeldiff
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -e .
```

Optional extras:

```bash
pip install -e ".[memory]"   # per-case process memory via psutil
pip install -e ".[dev]"      # pytest and ruff for development
```

## Try it in two minutes

After `pip install openwave-modeldiff`, create these five files in an empty folder. They describe three test cases and the answers of two models, written by hand so that no model is needed.

`suite.yaml`, the test cases:

```yaml
suite: my-first-test
cases:
  - id: sentiment
    type: classification
    input: "Is this review positive or negative? 'I loved this phone!'"
    expected: positive
    labels: [positive, negative]
  - id: capital
    type: exact
    input: "What is the capital of India? Answer in one word."
    expected: New Delhi
  - id: order
    type: json
    input: "Return the order as JSON: order 42, amount 500"
    schema:
      type: object
      required: [order_id, amount]
```

`old.json` and `new.json`, the answers of an old and a new model:

```json
{"outputs": {"sentiment": "positive", "capital": "New Delhi", "order": "{\"order_id\": 42, \"amount\": 500}"}}
```

```json
{"outputs": {"sentiment": "negative", "capital": "New Delhi", "order": "Sure! Here is your order: 42"}}
```

`old.yaml` and `new.yaml`, one run configuration for each:

```yaml
id: old-model
provider: replay
outputs: old.json
```

```yaml
id: new-model
provider: replay
outputs: new.json
```

Then run both and compare:

```bash
modeldiff run suite.yaml --config old.yaml --output old-result.json
modeldiff run suite.yaml --config new.yaml --output new-result.json
modeldiff compare old-result.json new-result.json
```

The comparison reports two regressions: the sentiment label flipped, and the order is no longer valid JSON. To test a real model instead of saved answers, replace a configuration with an Ollama one (see [Using a local model](#using-a-local-model-optional)).

In the next release, `modeldiff init my-tests` will create a ready-to-edit
two-case suite, replay configs and clearly labelled placeholder outputs. The
generated baseline and candidate compare cleanly offline; replace the fixtures
with real model outputs when you are ready.

## Quick start

This walkthrough uses the example files in the repository, so clone it first (`git clone https://github.com/OpenWave-India/modeldiff.git` and `cd modeldiff`). The repository includes an example suite for a customer-support assistant, with two sets of recorded outputs. These outputs are hand-written fixtures that illustrate typical regressions. They are not real model outputs.

```bash
# 1. Check the suite file. The example uses a custom check defined in checks.py.
modeldiff validate examples/quickstart/suite.yaml --plugin examples/quickstart/checks.py

# 2. Produce a baseline and a candidate result file.
modeldiff run examples/quickstart/suite.yaml \
  --config examples/quickstart/configs/baseline.yaml \
  --plugin examples/quickstart/checks.py \
  --output out/baseline.json

modeldiff run examples/quickstart/suite.yaml \
  --config examples/quickstart/configs/candidate.yaml \
  --plugin examples/quickstart/checks.py \
  --output out/candidate.json

# 3. Compare them.
modeldiff compare out/baseline.json out/candidate.json --latency-threshold 25 --min-latency-delta 100
```

Output of step 3 (exit code 1 because regressions were found):

```text
ModelDiff comparison: support-assistant
Baseline: baseline-q8    Candidate: candidate-q4

REGRESSIONS FOUND (4)  -  9 cases: 4 regressed, 1 fixed, 0 still failing, 4 passing in both, 3 passing with changed output

Regressions (4):
  ticket-json [json] pass -> fail: output is not valid JSON (line 1, column 1: Expecting value)
  ticket-required-fields [required_fields] pass -> fail: missing field(s): shipping.city
  intent-billing [classification] pass -> fail: predicted 'technical', expected 'billing'
  tool-lookup [tool_call] pass -> fail: tool arguments differ: order_id=7730 (expected '7730')

Fixed (1):
  sentiment-positive [classification] fail -> pass

Passing with changed output (review, not a regression) (3):
  sentiment-negative [classification] pass -> pass
  tool-refund [tool_call] pass -> pass
  summary-length [custom] pass -> pass

Classification changes (2):
  sentiment-positive: 'neutral' -> 'positive'
  intent-billing: 'billing' -> 'technical'

Warnings:
  summary-length: latency 1720.0 ms exceeds max_latency_ms 1500 (new)

Latency (median over 9 cases): 420.0 ms -> 450.0 ms (+7.1%; baseline recorded, candidate recorded)
Slower than +25%:
  summary-length: 900.0 ms -> 1720.0 ms
```

For a Markdown report, for example to attach to a pull request:

```bash
modeldiff compare out/baseline.json out/candidate.json --format markdown --output report.md
```

```markdown
| Case | Type | Change | Output changed | Latency | Candidate reason |
| --- | --- | --- | --- | --- | --- |
| `ticket-json` | json | regression (pass -> fail) | yes | 820.0 ms -> 870.0 ms | output is not valid JSON (line 1, column 1: Expecting value) |
| `intent-billing` | classification | regression (pass -> fail) | yes (`billing` -> `technical`) | 148.0 ms -> 151.0 ms | predicted 'technical', expected 'billing' |
| `sentiment-positive` | classification | fixed (fail -> pass) | yes (`neutral` -> `positive`) | 155.0 ms -> 158.0 ms |  |
| `greeting-exact` | exact | unchanged pass (pass -> pass) | no | 310.0 ms -> 330.0 ms |  |
...
```

### Structured extraction example

The `examples/extraction` suite demonstrates invoice and address extraction with
JSON Schema and required-field checks. Its baseline and candidate outputs are
hand-written replay fixtures, so the workflow is deterministic and needs no
model or network access:

```bash
modeldiff validate examples/extraction/suite.yaml
modeldiff run examples/extraction/suite.yaml \
  --config examples/extraction/configs/baseline.yaml \
  --output out/extraction-baseline.json
modeldiff run examples/extraction/suite.yaml \
  --config examples/extraction/configs/candidate.yaml \
  --output out/extraction-candidate.json
modeldiff compare out/extraction-baseline.json out/extraction-candidate.json
```

The candidate intentionally removes the invoice total and changes the billing
city, producing regressions for `invoice-json` and `billing-address`. It also
adds a valid payment-method field to `payment-status`, which is reported as a
passing output change rather than a regression.

The `examples/multilingual` suite does the same for Hindi and Tamil: three
sentiment classifications, two JSON extractions and one exact answer, all with
non-ASCII input and output. Its fixtures are hand-written too, so the run stays
deterministic and offline:

```bash
modeldiff validate examples/multilingual/suite.yaml
modeldiff run examples/multilingual/suite.yaml \
  --config examples/multilingual/configs/baseline.yaml \
  --output out/multilingual-baseline.json
modeldiff run examples/multilingual/suite.yaml \
  --config examples/multilingual/configs/candidate.yaml \
  --output out/multilingual-candidate.json
modeldiff compare out/multilingual-baseline.json out/multilingual-candidate.json
```

The candidate flips one Hindi and one Tamil sentiment label and drops the
`currency` field from the Hindi order, producing regressions for
`hindi-sentiment-positive`, `tamil-sentiment-positive` and `hindi-order-json`.
It also adds a `notes` field to `tamil-event-json`, which is reported as a
passing output change rather than a regression.

## Writing test cases

```yaml
suite: support-assistant          # required; both runs must use the same suite
description: Optional free text.

cases:
  - id: ticket-json               # required, unique; letters, digits, . _ -
    type: json                    # required; one of the six types
    input: "Extract the ticket as JSON ..."   # required; the prompt
    schema:                       # type-specific fields
      type: object
      required: [customer, priority]
    tags: [structured]            # optional; select with `run --tag`
    metadata: {owner: support}    # optional; free-form, not interpreted
    generation: {temperature: 0}  # optional; passed to the provider (Ollama options)
    performance:
      max_latency_ms: 1500        # optional; warns by default, see --enforce-performance
```

Fields used by each type:

| Type | Fields | Options |
| --- | --- | --- |
| `exact` | `expected` (string) | `strip` (default `true`), `ignore_case` (default `false`), `normalize_whitespace` (default `false`: collapses runs of whitespace including newlines into a single space; reported mismatch position refers to the normalized text) |
| `json` | `schema` (JSON Schema, optional) | `extract` (`code_fence`, optional) |
| `classification` | `expected` (label), `labels` (optional allowed set) | `normalize` (default `true`: strip and case-fold) |
| `required_fields` | `required` (list of dotted paths), `values` (path: expected value) | `extract` (`code_fence`, optional) |
| `tool_call` | `expected.name`, `expected.arguments`, `expected.arguments_schema` | `extract` (`code_fence`, optional) |
| `custom` | `check` (registered name), `params` (any mapping) | none |


Classification failures for outputs outside `labels` list the allowed labels in
suite order, using the configured normalization. Lists longer than ten labels
show the first ten followed by `...`.

Dotted paths address nested objects and list items: `customer.name`, `items.0.sku`.

For `required_fields`, escape a literal dot in a key with `\.` and a literal
backslash with `\\`. For example, `metadata.app\.version` addresses the key
`app.version` inside `metadata`; `items.0.app\.version` combines a list index
with a dotted key. Other backslashes, including a trailing backslash, stay literal.
These rules apply to both `required` and `values`; failure reasons preserve the
path as written. In YAML, single-quote these paths (for example,
`'metadata.app\.version'`); in JSON strings, double each backslash.


`options: {extract: code_fence}` extracts content from a single Markdown code fence (e.g. ```` ```json ... ``` ````) before parsing. If the output does not contain exactly one fenced block, the whole output is parsed.

`values` and `expected.arguments` compare by JSON type: a boolean never equals a number, so `true` does not match `1`, while `1` and `1.0` are equal. Nested objects and lists compare the same way.


`tool_call` accepts these output shapes: `{"name", "arguments"}`, `{"function": {"name", "arguments"}}` (arguments may be a JSON string), and `{"tool_calls": [...]}` or a list containing exactly one call.

### Custom checks

```python
# my_checks.py
from modeldiff import CheckResult, register_check

@register_check("max_words")
def max_words(case, output):
    limit = case.params["limit"]
    words = len(output.split())
    if words > limit:
        return CheckResult(False, f"{words} words, limit is {limit}")
    return CheckResult(True)
```

```yaml
- id: summary-length
  type: custom
  check: max_words
  params: {limit: 25}
  input: "Summarize in under 25 words: ..."
```

Load the checks with `--plugin my_checks.py`, or with `--plugin package.module` for an importable module. A check can return a `bool` instead of a `CheckResult`. If a check raises an exception, the case is recorded with status `error` and the run continues.

## Run configurations

For a field-by-field reference to suite files, run configurations, recorded outputs, run results, and comparison JSON, see [File formats](docs/file-formats.md).

A config describes one side of a comparison.

```yaml
# Replay recorded outputs; no model needed.
id: baseline-q8
provider: replay
outputs: ../recorded/baseline.json   # relative to this config file
capture_output: full                 # full | hash | none
```

A recorded-output file maps case IDs to outputs. An entry can be a plain string or a mapping with `output` and optional `latency_ms` and `metadata`:

```json
{"outputs": {
  "greeting-exact": "Hello! How can I help you today?",
  "ticket-json": {"output": "{\"customer\": \"Priya\"}", "latency_ms": 820}
}}
```

Replay runs warn on stderr when a recorded-output file contains case IDs that are not in the suite. Cases that exist in the suite but are excluded by `--tag` do not trigger this warning. The warning does not change the exit code.

When `latency_ms` is present, ModelDiff uses it and marks the duration as `recorded`. Otherwise it measures the call and marks it `measured`. Reports state which source each run used.

## Using a local model (optional)

ModelDiff can generate outputs with a local [Ollama](https://ollama.com) server. Nothing in the core workflow or test suite requires it.

```bash
ollama pull llama3.1:8b
ollama serve
```

```yaml
# examples/ollama/llama3.1-8b.yaml
id: llama3.1-8b
provider: ollama
model: llama3.1:8b
base_url: http://localhost:11434
options: {temperature: 0, seed: 42}   # Ollama generation options; case `generation` overrides
timeout_s: 120
# format: json                        # optional, passed to Ollama
# system: "You are ..."               # optional system prompt
```

```bash
modeldiff run my-suite.yaml --config examples/ollama/llama3.1-8b.yaml --output out/llama.json
```

The adapter calls `POST /api/generate` with `stream: false`. Token counts and durations reported by Ollama are stored in each case's `provider_metadata`. If the server cannot be reached, the case is recorded with status `error` and a message saying so.

To compare two quantizations, point two configs at two model tags, run both, and compare the result files. Set a fixed `seed` and `temperature: 0` to reduce run-to-run variation. Even so, some runtimes are not bit-for-bit deterministic, so run a config against itself to see how much noise to expect.

### OpenAI-compatible servers (llama.cpp, vLLM, LM Studio)

Use `provider: openai_compatible` to test any local server that exposes `POST /chat/completions`:

| Server | Default `base_url` |
| --- | --- |
| [llama.cpp](https://github.com/ggml-org/llama.cpp) (`llama-server`) | `http://localhost:8080/v1` |
| [vLLM](https://github.com/vllm-project/vllm) | `http://localhost:8000/v1` |
| [LM Studio](https://lmstudio.ai) | `http://localhost:1234/v1` |

```yaml
# examples/openai_compatible/llamacpp-q4.yaml
id: llamacpp-q4
provider: openai_compatible
base_url: http://localhost:8080/v1
model: local-model
options:
  temperature: 0
  seed: 42
timeout_s: 120
# system: "You are ..."               # optional system prompt
# api_key_env: LOCAL_LLM_API_KEY      # optional env var for Bearer auth
```

```bash
modeldiff run my-suite.yaml --config examples/openai_compatible/llamacpp-q4.yaml --output out/llamacpp.json
```

The adapter calls `POST {base_url}/chat/completions` with `model`, `messages` (prepending a `system` message only when `system` is set), and unpacked `options` (case `generation` overrides config `options`, without overwriting `model` or `messages`). Token counts from `usage` (`prompt_tokens`, `completion_tokens`, `total_tokens`) and `model` are stored in each case's `provider_metadata` when reported. When `api_key_env` is omitted, no `Authorization` header is sent; when set, ModelDiff reads the key from that environment variable and never records its value in results, metadata, or error messages.

## Must-pass release cases

Mark a case with `must_pass: true` when passing it is a release promise:

```yaml
suite: release
cases:
  - id: required-json
    type: json
    input: Return valid JSON.
    must_pass: true
```

Run both configurations with the same marked suite. `compare` exits 1 if a must-pass case
regresses, is still failing, errors, or is missing from the candidate, even when other cases
improve. Text and Markdown start with a **Blocked by must-pass cases** section naming each
case and reason; JSON includes `blocked_by_must_pass`, and JUnit puts blocking cases first
with a named property and failure/error elements. A missing required candidate is a failure,
not a skipped JUnit case.

The flag is optional and defaults to false. Existing suites and result files remain valid;
ordinary still-failing and missing cases keep their previous CLI behavior. The flag is carried
in result files, and a baseline's requirement cannot be relaxed by an unmarked candidate.
`--exit-zero` remains an explicit report-only override. A false or omitted flag does not change
legacy definition hashes; marking a case true changes its definition hash like any other rule.

## CLI reference

```
modeldiff validate SUITE [SUITE ...] [--plugin P ...]
modeldiff run SUITE --config CFG --output OUT [--tag T ...] [--capture full|hash|none]
              [--repeat N] [--plugin P ...] [--enforce-performance] [--fail-on-failure]
modeldiff compare BASELINE CANDIDATE [--format text|markdown|json|junit] [--output FILE]
              [--latency-threshold PCT] [--min-latency-delta MS] [--fail-on-latency]
              [--allow-suite-mismatch] [--exit-zero]
modeldiff report RESULTS [--format text|markdown|json] [--output FILE]
modeldiff schema {suite,config,result} [--output FILE]
```

For CI integrations, `modeldiff compare --format junit` writes JUnit XML.
Each comparison case becomes a `<testcase>`: regressions and still-failing
cases are reported as `<failure>`, candidate execution errors as `<error>`,
and cases missing from the candidate as `<skipped>`. Passing cases with
changed output receive a `<system-out>` note; they are not counted as failures.
Fixed and unchanged passing cases have no failure element. JUnit is supported
by `compare`, not by the single-run `report` command.

`validate` checks every supplied suite file, prints an `OK:` line for each valid
file, and reports each invalid file on stderr. It checks the remaining files
after an error and exits with code 2 if any file is invalid; otherwise it exits
with code 0. Any `--plugin` options apply to all files:

```bash
modeldiff validate suites/support.yaml suites/billing.yaml --plugin checks.py
```

| Exit code | Meaning |
| --- | --- |
| 0 | Success. For `compare`, no regressions or must-pass blockers. |
| 1 | `compare` found regressions or must-pass blockers (or flagged slowdowns with `--fail-on-latency`); `run --fail-on-failure` saw a failing or erroring case. |
| 2 | Invalid input: malformed suite, config, or result file, or bad arguments. |

Comparison reports show candidate per-case warnings, with `(new)` marking warnings absent from the baseline. JSON comparisons include `baseline_warnings` and `candidate_warnings` for every case. Warnings do not change regression counts or exit codes.


`compare` refuses to compare runs of different suites. New result files store a `case_sha256` for each case, so a full run and a `--tag` subset can be compared: cases left out are reported as missing. Changed definitions are rejected with the affected case IDs unless you pass `--allow-suite-mismatch`. If either run lacks any per-case hashes, comparison keeps the older `suite_sha256` check instead. `python -m modeldiff` works the same as `modeldiff`.

### JSON Schemas and editor support

ModelDiff keeps the schemas used by the loader available through the CLI. Print one to
stdout or save it to a file:

```bash
modeldiff schema suite > suite.schema.json
modeldiff schema config -o config.schema.json
modeldiff schema result -o result.schema.json
```

The `suite` schema can be used with the VS Code YAML extension by putting this comment at
the top of a suite file (adjust the path as needed):

```yaml
# yaml-language-server: $schema=./suite.schema.json
suite: support-assistant
cases: []
```

Each emitted schema includes its JSON Schema draft identifier and a descriptive `title`.

### In CI

```yaml
- run: modeldiff run tests/llm/suite.yaml -c tests/llm/candidate.yaml -o out/candidate.json
- run: modeldiff compare tests/llm/baseline.json out/candidate.json --format markdown --output report.md
```

Commit a baseline result file and compare each candidate against it. Timing in shared CI runners is noisy, so latency is reported but does not fail the build unless you add `--fail-on-latency`.

## Result files and privacy

`run` writes a `modeldiff.run/v1` JSON file containing the suite name and hash, the config (with secret-looking keys such as `api_key`, `token`, `password` replaced by `<redacted>`), runtime metadata (ModelDiff and Python versions, OS name, provider details), and one record per case:

```json
{
  "case_id": "ticket-json",
  "type": "json",
  "status": "fail",
  "timestamp": "2026-10-29T03:53:20.887+00:00",
  "reason": "output is not valid JSON (line 1, column 1: Expecting value)",
  "output": "```json\n{\"customer\": \"Priya\", ...}\n```",
  "output_sha256": "243a96ab...",
  "duration_ms": 870.0,
  "duration_source": "recorded",
  "memory": {"process_rss_bytes": 33091584, "process_rss_delta_bytes": 0},
  "details": {},
  "warnings": [],
  "error": null,
  "provider_metadata": {},
  "tags": ["structured"]
}
```

Model outputs can contain personal or confidential data, especially when prompts are built from real records. Use `capture_output` to control what is stored:

| Mode | Stored | Change detection |
| --- | --- | --- |
| `full` (default) | output text and SHA-256 | yes |
| `hash` | SHA-256 only | yes (whether it changed, not how) |
| `none` | nothing | no; reported as unknown |

Pass/fail is always computed from the full output in memory, whatever the capture mode. Note that prompts (`input`) live in your suite file, and failure reasons can quote fragments of output, for example a wrong label or argument value. Review result files before you commit or share them.

## Measurements

| Metric | Measured | Notes |
| --- | --- | --- |
| Latency | Wall-clock time around the provider call (`time.perf_counter`), or the recorded value from a replay file | Includes HTTP overhead for Ollama. |
| Process memory | RSS of the ModelDiff process before and after each case, when `psutil` is installed | Does **not** include the Ollama server process, the model weights, or GPU memory. |
| Token counts and server timings | Whatever Ollama reports | Stored as-is in `provider_metadata`, not compared. |

When `psutil` is not installed, result files list `memory` under `unavailable_metrics`.

## Architecture

```
src/modeldiff/
  cases.py      load and validate suite files (YAML/JSON + JSON Schema)
  checks.py     the six check types and the custom check registry
  config.py     run config files, secret redaction
  providers.py  replay, Ollama, and OpenAI-compatible providers
  runner.py     run a suite with a provider; timing and memory
  results.py    result records and the modeldiff.run/v1 file format
  compare.py    baseline vs candidate comparison
  report.py     text / Markdown / JSON rendering
  cli.py        argparse CLI
```

Data flows in one direction: suite + config → runner → result file → compare → report. Each stage reads and writes plain data, so you can produce result files with your own tooling and still use `compare` and `report`. See [docs/architecture.md](docs/architecture.md) for design decisions and dependency choices.

## Development

```bash
pip install -e ".[dev,memory]"
pytest
ruff check src tests examples
ruff format --check src tests examples
```

The test suite uses fixtures and mocks only. It does not download models or make network calls.

## Limitations

- No semantic or similarity scoring. A changed output that still meets its criterion is reported for review, not judged.
- Live providers (`ollama` via `/api/generate` and `openai_compatible` via `/chat/completions`) send single-turn prompts. Chat-style message lists and native tool-call responses are not sent or parsed from the provider. `tool_call` checks evaluate the output text.
- Cases run sequentially. There is no parallelism across cases.
- Memory measurement covers the ModelDiff process only.
- Latency measurements from a single run are noisy; pass `--repeat N` to compare median latency across repeated attempts.

## Roadmap

These are ideas, not commitments. See the issue tracker for what is being worked on.

- Repeated runs per case, with variance reported, to separate noise from change.
- A chat/messages input format.

## Contributing

Contributions are welcome. Start with [CONTRIBUTING.md](CONTRIBUTING.md), and look for issues labelled `good first issue`. Please follow the [Code of Conduct](CODE_OF_CONDUCT.md). To report security issues, see [SECURITY.md](SECURITY.md).

### One issue at a time

To give everyone a chance, especially people making their first contribution:

- Work on **one issue at a time**. Claim the next one after your pull request is merged.
- Issues labelled `good first issue` are for **first-time contributors**. After your first merged pull request, please leave them for newcomers and pick `help wanted` or other issues instead.
- Pull requests for issues that weren't assigned to you, or beyond the one-at-a-time limit, may be closed so others can take the issue.
- If there's no update on an assigned issue for **7 days**, a maintainer may unassign it so someone else can take it. If you need more time, just comment on the issue.

If ModelDiff is useful to you, a star on the repository helps other people find it. For project news, follow [OpenWave India on LinkedIn](https://www.linkedin.com/company/openwave-india).

### Contributors

Thanks to everyone who has contributed to ModelDiff. Contributors are added here, following the [All Contributors](https://allcontributors.org) specification, once their first pull request is merged. See [CHANGELOG.md](CHANGELOG.md) for what each release includes.

<!-- ALL-CONTRIBUTORS-LIST:START - Do not remove or modify this section -->
<table>
  <tbody>
    <tr>
      <td align="center" valign="top" width="14.28%"><a href="https://github.com/bfs2021"><img src="https://avatars.githubusercontent.com/u/101915083?v=4?s=80" width="80px;" alt="bfs2021"/><br /><sub><b>bfs2021</b></sub></a><br /><a href="https://github.com/OpenWave-India/modeldiff/commits?author=bfs2021" title="Code">💻</a> <a href="https://github.com/OpenWave-India/modeldiff/commits?author=bfs2021" title="Tests">⚠️</a></td>
      <td align="center" valign="top" width="14.28%"><a href="https://github.com/anant-rajj"><img src="https://avatars.githubusercontent.com/u/317772335?v=4?s=80" width="80px;" alt="anant raj"/><br /><sub><b>anant raj</b></sub></a><br /><a href="https://github.com/OpenWave-India/modeldiff/commits?author=anant-rajj" title="Code">💻</a> <a href="https://github.com/OpenWave-India/modeldiff/commits?author=anant-rajj" title="Tests">⚠️</a> <a href="https://github.com/OpenWave-India/modeldiff/commits?author=anant-rajj" title="Documentation">📖</a></td>
      <td align="center" valign="top" width="14.28%"><a href="https://github.com/chiragjangiir"><img src="https://avatars.githubusercontent.com/u/184008125?v=4?s=80" width="80px;" alt="Chirag Jangir"/><br /><sub><b>Chirag Jangir</b></sub></a><br /><a href="https://github.com/OpenWave-India/modeldiff/commits?author=chiragjangiir" title="Code">💻</a> <a href="https://github.com/OpenWave-India/modeldiff/commits?author=chiragjangiir" title="Tests">⚠️</a> <a href="https://github.com/OpenWave-India/modeldiff/commits?author=chiragjangiir" title="Documentation">📖</a></td>
      <td align="center" valign="top" width="14.28%"><a href="https://github.com/Mrun25"><img src="https://avatars.githubusercontent.com/u/165297479?v=4?s=80" width="80px;" alt="Mrunmayee Daware"/><br /><sub><b>Mrunmayee Daware</b></sub></a><br /><a href="https://github.com/OpenWave-India/modeldiff/commits?author=Mrun25" title="Code">💻</a> <a href="https://github.com/OpenWave-India/modeldiff/commits?author=Mrun25" title="Tests">⚠️</a> <a href="https://github.com/OpenWave-India/modeldiff/commits?author=Mrun25" title="Documentation">📖</a></td>
      <td align="center" valign="top" width="14.28%"><a href="https://github.com/faisalorakzai-lab"><img src="https://avatars.githubusercontent.com/u/176455968?v=4?s=80" width="80px;" alt="Faisal Orakzai"/><br /><sub><b>Faisal Orakzai</b></sub></a><br /><a href="https://github.com/OpenWave-India/modeldiff/commits?author=faisalorakzai-lab" title="Code">💻</a> <a href="https://github.com/OpenWave-India/modeldiff/commits?author=faisalorakzai-lab" title="Tests">⚠️</a> <a href="https://github.com/OpenWave-India/modeldiff/commits?author=faisalorakzai-lab" title="Documentation">📖</a></td>
      <td align="center" valign="top" width="14.28%"><a href="https://github.com/SwetaKumari7"><img src="https://avatars.githubusercontent.com/u/210186755?v=4?s=80" width="80px;" alt="swetak"/><br /><sub><b>swetak</b></sub></a><br /><a href="https://github.com/OpenWave-India/modeldiff/commits?author=SwetaKumari7" title="Documentation">📖</a></td>
      <td align="center" valign="top" width="14.28%"><a href="https://github.com/Doomguy-BFG9000"><img src="https://avatars.githubusercontent.com/u/307901355?v=4?s=80" width="80px;" alt="Doomguy"/><br /><sub><b>Doomguy</b></sub></a><br /><a href="https://github.com/OpenWave-India/modeldiff/commits?author=Doomguy-BFG9000" title="Code">💻</a> <a href="https://github.com/OpenWave-India/modeldiff/commits?author=Doomguy-BFG9000" title="Tests">⚠️</a> <a href="https://github.com/OpenWave-India/modeldiff/commits?author=Doomguy-BFG9000" title="Documentation">📖</a></td>
    </tr>
    <tr>
      <td align="center" valign="top" width="14.28%"><a href="https://github.com/siddardh-core"><img src="https://avatars.githubusercontent.com/u/346924282?v=4?s=80" width="80px;" alt="Siddardha Darapureddy"/><br /><sub><b>Siddardha Darapureddy</b></sub></a><br /><a href="https://github.com/OpenWave-India/modeldiff/commits?author=siddardh-core" title="Code">💻</a> <a href="https://github.com/OpenWave-India/modeldiff/commits?author=siddardh-core" title="Tests">⚠️</a> <a href="https://github.com/OpenWave-India/modeldiff/commits?author=siddardh-core" title="Documentation">📖</a></td>
      <td align="center" valign="top" width="14.28%"><a href="https://github.com/awais-ur-rehman"><img src="https://avatars.githubusercontent.com/u/75811924?v=4?s=80" width="80px;" alt="Awais Ur Rehman"/><br /><sub><b>Awais Ur Rehman</b></sub></a><br /><a href="https://github.com/OpenWave-India/modeldiff/commits?author=awais-ur-rehman" title="Code">💻</a> <a href="https://github.com/OpenWave-India/modeldiff/commits?author=awais-ur-rehman" title="Tests">⚠️</a> <a href="https://github.com/OpenWave-India/modeldiff/commits?author=awais-ur-rehman" title="Documentation">📖</a></td>
      <td align="center" valign="top" width="14.28%"><a href="https://github.com/hamid-digitalmarketer"><img src="https://avatars.githubusercontent.com/u/341071524?v=4?s=80" width="80px;" alt="Muhammad Hamid"/><br /><sub><b>Muhammad Hamid</b></sub></a><br /><a href="https://github.com/OpenWave-India/modeldiff/commits?author=hamid-digitalmarketer" title="Code">💻</a> <a href="https://github.com/OpenWave-India/modeldiff/commits?author=hamid-digitalmarketer" title="Tests">⚠️</a></td>
      <td align="center" valign="top" width="14.28%"><a href="https://github.com/tnalbant"><img src="https://avatars.githubusercontent.com/u/182372382?v=4?s=80" width="80px;" alt="timtim"/><br /><sub><b>timtim</b></sub></a><br /><a href="#example-tnalbant" title="Examples">💡</a> <a href="https://github.com/OpenWave-India/modeldiff/commits?author=tnalbant" title="Tests">⚠️</a> <a href="https://github.com/OpenWave-India/modeldiff/commits?author=tnalbant" title="Documentation">📖</a></td>
      <td align="center" valign="top" width="14.28%"><a href="https://github.com/Aaqibhafeezkhan"><img src="https://avatars.githubusercontent.com/u/292322256?v=4?s=80" width="80px;" alt="Aaqibhafeez Khan"/><br /><sub><b>Aaqibhafeez Khan</b></sub></a><br /><a href="https://github.com/OpenWave-India/modeldiff/commits?author=Aaqibhafeezkhan" title="Code">💻</a> <a href="https://github.com/OpenWave-India/modeldiff/commits?author=Aaqibhafeezkhan" title="Tests">⚠️</a> <a href="https://github.com/OpenWave-India/modeldiff/commits?author=Aaqibhafeezkhan" title="Documentation">📖</a></td>
      <td align="center" valign="top" width="14.28%"><a href="https://github.com/jwalith4418-Mj"><img src="https://avatars.githubusercontent.com/u/232281058?v=4?s=80" width="80px;" alt="Jwalith"/><br /><sub><b>Jwalith</b></sub></a><br /><a href="https://github.com/OpenWave-India/modeldiff/commits?author=jwalith4418-Mj" title="Code">💻</a> <a href="https://github.com/OpenWave-India/modeldiff/commits?author=jwalith4418-Mj" title="Tests">⚠️</a> <a href="https://github.com/OpenWave-India/modeldiff/commits?author=jwalith4418-Mj" title="Documentation">📖</a></td>
      <td align="center" valign="top" width="14.28%"><a href="https://github.com/Smitpvt"><img src="https://avatars.githubusercontent.com/u/166059422?v=4?s=80" width="80px;" alt="Smit"/><br /><sub><b>Smit</b></sub></a><br /><a href="https://github.com/OpenWave-India/modeldiff/commits?author=Smitpvt" title="Code">💻</a> <a href="https://github.com/OpenWave-India/modeldiff/commits?author=Smitpvt" title="Tests">⚠️</a></td>
    </tr>
    <tr>
      <td align="center" valign="top" width="14.28%"><a href="https://github.com/PrachiBhardwaj808"><img src="https://avatars.githubusercontent.com/u/220292512?v=4?s=80" width="80px;" alt="Prachi Bhardwaj"/><br /><sub><b>Prachi Bhardwaj</b></sub></a><br /><a href="https://github.com/OpenWave-India/modeldiff/commits?author=PrachiBhardwaj808" title="Code">💻</a> <a href="https://github.com/OpenWave-India/modeldiff/commits?author=PrachiBhardwaj808" title="Tests">⚠️</a> <a href="https://github.com/OpenWave-India/modeldiff/commits?author=PrachiBhardwaj808" title="Documentation">📖</a></td>
      <td align="center" valign="top" width="14.28%"><a href="https://github.com/SanishDalvi"><img src="https://avatars.githubusercontent.com/u/308582731?v=4?s=80" width="80px;" alt="Sanish Santosh Dalvi"/><br /><sub><b>Sanish Santosh Dalvi</b></sub></a><br /><a href="https://github.com/OpenWave-India/modeldiff/commits?author=SanishDalvi" title="Code">💻</a> <a href="https://github.com/OpenWave-India/modeldiff/commits?author=SanishDalvi" title="Tests">⚠️</a> <a href="https://github.com/OpenWave-India/modeldiff/commits?author=SanishDalvi" title="Documentation">📖</a></td>
    </tr>
  </tbody>
</table>
<!-- ALL-CONTRIBUTORS-LIST:END -->

## License

ModelDiff is released under the [MIT License](LICENSE). Contributions are accepted under the same license.
