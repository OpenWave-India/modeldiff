# Changelog

All notable changes to ModelDiff are listed here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses [semantic versioning](https://semver.org/).

## [Unreleased]

### Added

- `modeldiff init DIRECTORY` creates a ready-to-run starter project: a two-case suite, two replay configurations and labelled placeholder outputs that compare cleanly offline. It refuses a non-empty directory unless `--force` is given, and never deletes existing files (#47, @Aaqibhafeezkhan, fixes #42).
- `must_pass: true` on a case makes it a release blocker: if it regresses, keeps failing, errors or is missing in the candidate, `compare` reports it first and exits 1 even when other cases improve. Existing suites and results are unchanged (#51, @jwalith4418-Mj, fixes #49).
- `modeldiff run --repeat N` runs each case `N` times, and `compare` then uses pass rates and median latency, so flaky cases are reported separately from regressions. Repeated runs are saved as `modeldiff.run/v2`; single runs still write `modeldiff.run/v1` (#54, @PrachiBhardwaj808, fixes #11).
- `openai_compatible` provider runs cases against local servers that expose `/chat/completions`, such as llama.cpp, vLLM and LM Studio. An optional API key is read from the environment variable named in `api_key_env` and kept out of results and error messages (#55, @SanishDalvi, fixes #10).
- `exact` failure reasons now show a short excerpt of the expected and actual text around the first difference, for example `expected '...total is 1250 USD.', got '...total is 1520 USD.'`. The excerpt is bounded, so long outputs stay readable (#52, @Smitpvt, fixes #41).
- `required_fields` paths can address keys that contain dots: `\.` is a literal dot and `\\` a literal backslash, for example `metadata.app\.version` (#46, @Mrun25, fixes #31).
- `examples/multilingual`, a Hindi and Tamil example suite with hand-written replay fixtures, three regressions and one passing output change. The Tamil wording still needs a native speaker's review (#48) (#45, @tnalbant, fixes #28).

### Fixed

- The latency summary no longer shows a percentage for differences below 0.1 ms, such as replay runs that take microseconds, where `0.0 ms -> 0.0 ms (-50.0%)` looked like a real change.

### Documentation

- "Try it in two minutes" in the README shows a complete example that works after `pip install`, without cloning the repository, and the installation section explains `python -m modeldiff` for when the command is not on `PATH`.
- The README starts with a one-line summary, the install command and a demo GIF recorded from real output. The GIF uses an absolute link so it also shows on PyPI. `docs/social-preview.png` is the image for the GitHub social preview.
- `docs/file-formats.md` is valid UTF-8 again (three dashes showed as "�" on GitHub), and the issue links in CONTRIBUTING.md are absolute so they work outside GitHub too.

## [0.2.0] - 2026-11-02

First release with community contributions, and the first release published on PyPI as `openwave-modeldiff`.

### Added

- `normalize_whitespace` option for `exact` checks: collapses runs of whitespace, including newlines, before comparing ([#16](https://github.com/OpenWave-India/modeldiff/pull/16), by [@anant-rajj](https://github.com/anant-rajj), fixes [#4](https://github.com/OpenWave-India/modeldiff/issues/4)).
- `extract: code_fence` option for `json`, `required_fields` and `tool_call` checks: parses the content of a single Markdown code fence ([#17](https://github.com/OpenWave-India/modeldiff/pull/17), by [@chiragjangiir](https://github.com/chiragjangiir), fixes [#3](https://github.com/OpenWave-India/modeldiff/issues/3)).
- `modeldiff run` warns when a replay file has outputs for case IDs that are not in the suite ([#20](https://github.com/OpenWave-India/modeldiff/pull/20), by [@Mrun25](https://github.com/Mrun25), fixes [#5](https://github.com/OpenWave-India/modeldiff/issues/5)).
- `modeldiff schema {suite,config,result}` prints the JSON Schema for each file format, for editor validation ([#18](https://github.com/OpenWave-India/modeldiff/pull/18), by [@faisalorakzai-lab](https://github.com/faisalorakzai-lab), fixes [#6](https://github.com/OpenWave-India/modeldiff/issues/6)).
- Second example suite, `examples/extraction`, for structured invoice and address extraction ([#19](https://github.com/OpenWave-India/modeldiff/pull/19), by [@faisalorakzai-lab](https://github.com/faisalorakzai-lab), fixes [#7](https://github.com/OpenWave-India/modeldiff/issues/7)).
- File format reference in `docs/file-formats.md` ([#21](https://github.com/OpenWave-India/modeldiff/pull/21), by [@SwetaKumari7](https://github.com/SwetaKumari7), fixes [#8](https://github.com/OpenWave-India/modeldiff/issues/8)).
- Comparison reports show per-case warnings from the candidate run, such as an exceeded latency limit, and mark the ones that are new compared with the baseline ([#23](https://github.com/OpenWave-India/modeldiff/pull/23), by [@Mrun25](https://github.com/Mrun25), fixes [#2](https://github.com/OpenWave-India/modeldiff/issues/2)).
- `modeldiff validate` accepts several suite files, reports every invalid one, and exits 2 if any is invalid ([#33](https://github.com/OpenWave-India/modeldiff/pull/33), by [@Doomguy-BFG9000](https://github.com/Doomguy-BFG9000), fixes [#29](https://github.com/OpenWave-India/modeldiff/issues/29)).
- `modeldiff compare --format junit` writes JUnit XML for CI systems: regressions and still-failing cases are failures, execution errors are errors, and missing cases are skipped ([#22](https://github.com/OpenWave-India/modeldiff/pull/22), by [@siddardh-core](https://github.com/siddardh-core)).
- Classification failures for outputs outside `labels` list the allowed labels, up to ten ([#44](https://github.com/OpenWave-India/modeldiff/pull/44), by [@awais-ur-rehman](https://github.com/awais-ur-rehman), fixes [#40](https://github.com/OpenWave-India/modeldiff/issues/40)).

### Fixed

- A `--tag`-filtered run can be compared with a full run of the same suite. Result files now store a `case_sha256` per case, and changed definitions are reported by case ID ([#38](https://github.com/OpenWave-India/modeldiff/pull/38), by [@Mrun25](https://github.com/Mrun25), fixes [#12](https://github.com/OpenWave-India/modeldiff/issues/12)).
- Reports with non-ASCII text, such as Hindi or emoji, no longer crash on Windows when stdout is redirected to a file or pipe. The CLI now writes UTF-8 ([#32](https://github.com/OpenWave-India/modeldiff/pull/32), by [@hamid-digitalmarketer](https://github.com/hamid-digitalmarketer), fixes [#24](https://github.com/OpenWave-India/modeldiff/issues/24)).

## [0.1.0] - 2026-10-29

First public release.

### Added

- Test suites in YAML or JSON, validated with JSON Schema, with error messages that name the case and field.
- Six check types: `exact`, `json` (with optional JSON Schema), `classification`, `required_fields`, `tool_call`, and `custom` checks registered from Python with `--plugin`.
- `modeldiff run`, `validate`, `compare` and `report` commands, with exit codes for CI (0 no regressions, 1 regressions, 2 invalid input).
- Baseline vs candidate comparison that separates regressions, fixes, cases still failing, behavior changes, classification label changes, and missing cases.
- `modeldiff.run/v1` result files with configurable output capture (`full`, `hash`, `none`) and redaction of secret-looking config keys.
- Reports in text, Markdown and JSON.
- Latency comparison with an opt-in threshold, and optional process memory measurement via `psutil`.
- `replay` provider for recorded outputs, and an optional `ollama` provider for local models.
- An offline quickstart example with recorded fixtures.

### Fixed

- `required_fields` values and `tool_call` arguments now compare by JSON type, so `true` no longer matches `1` ([#14](https://github.com/OpenWave-India/modeldiff/pull/14), by [@bfs2021](https://github.com/bfs2021), fixes [#1](https://github.com/OpenWave-India/modeldiff/issues/1)).

[Unreleased]: https://github.com/OpenWave-India/modeldiff/compare/v0.2.0...HEAD
[0.2.0]: https://github.com/OpenWave-India/modeldiff/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/OpenWave-India/modeldiff/releases/tag/v0.1.0
