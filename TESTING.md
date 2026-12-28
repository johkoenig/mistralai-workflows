<!-- SPDX-License-Identifier: AGPL-3.0-only -->

<!-- SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors -->

# Testing

> Language: English

How this repository tests its worker workflows and packages, and what each CI check proves. The CI pipelines (`.github/workflows/ci-pdf.yml`, `ci-odf.yml`,
`ci-email.yml`, `ci-http.yml`, `ci-util.yml`, `ci-worker.yml`, `ci-packages.yml`, `ci-deployment.yml`, aggregated by `ci.yml`) run one named job per gate
category; every gate is blocking and a failing gate shows as its own red check on the PR. Each pipeline is named `MAIW: <Area>` and carries one aggregate gate
`<area>-gate`.

## Test layout and naming

- `apps/worker/tests/` — the worker suite, one directory per workflow area (areas listed in [ARCHITECTURE.md](ARCHITECTURE.md)) plus top-level entrypoint and
  repository-automation tests. The test directories mirror the productive source layout: `tests/pdf/`, `tests/odf/`, `tests/email/`, `tests/http/`,
  `tests/util/` (shared util modules), `tests/support/` (shared fakes), and top-level `test_*.py` files for worker-core tests.
- Naming convention: `test_<step-name>.py` per workflow step (e.g. `test_pdf_ocr.py` for `pdf-ocr`), `test_<module>_helpers.py` for util-module tests (e.g.
  `test_ocr_helpers.py` for `apps/worker/src/worker/workflows/util/ocr.py`), `test_<area>_functional.py` for tests that run real binaries against real fixtures
  (e.g. `test_pdf_content_functional.py`, `test_odf_convert_functional.py`), and `support/` for shared fakes.
- `packages/py/cli/tests/`, `packages/py/utils/tests/`, `packages/py/env/tests/` — the package suites.

## Pipeline map

Every test file runs in exactly one pipeline. The assignment mirrors the productive area layout and is enforced by a contract test
(`apps/worker/tests/test_ci_pipeline_contract.py`):

| Pipeline file       | Workflow name                   | Gate              | Test scope                                                                     |
|-------------------|-------------------------------|-----------------|------------------------------------------------------------------------------|
| `ci-pdf.yml`        | `MAIW: PDF`                     | `pdf-gate`        | `apps/worker/tests/pdf/` (unit, integration, functional)                       |
| `ci-odf.yml`        | `MAIW: ODF`                     | `odf-gate`        | `apps/worker/tests/odf/` (unit, integration, functional)                       |
| `ci-email.yml`      | `MAIW: Email`                   | `email-gate`      | `apps/worker/tests/email/` (unit, integration)                                 |
| `ci-http.yml`       | `MAIW: HTTP`                    | `http-gate`       | `apps/worker/tests/http/` (unit, integration) + protocol matrix                |
| `ci-util.yml`       | `MAIW: Util`                    | `util-gate`       | `apps/worker/tests/util/` + `apps/worker/tests/support/`                       |
| `ci-worker.yml`     | `MAIW: Worker`                  | `worker-gate`     | Top-level `test_*.py` + `apps/worker/tests/env/`                               |
| `ci-packages.yml`   | `MAIW: Packages`                | `packages-gate`   | `packages/py/cli/tests/`, `packages/py/utils/tests/`, `packages/py/env/tests/` |
| `ci-deployment.yml` | `Mistral Workflows: Deployment` | `deployment-gate` | Deployment and supply-chain gates (unchanged)                                  |

## Test categories (worker suite)

Every worker test file declares its category with a module-level `pytestmark`:

- `unit` — pure logic with faked subprocess/connector I/O (helpers, command builders, validation, parsers).
- `integration` — multiple modules together (full workflow runs via the SDK's test worker, functional tests with real fixtures), still no network.
- `protocol` — real loopback HTTP protocol tests against the exact checkout, repeated on every supported Python major.

All markers are registered in `apps/worker/pyproject.toml`, and `addopts = "--strict-markers"` makes an unmarked test fail collection. CI runs the three
categories as separate pytest invocations so the log shows the failing category immediately:

```bash
cd apps/worker
uv run --frozen --with pytest-cov python -m pytest -m unit -q
uv run --frozen --with pytest-cov python -m pytest -m integration -q
uv run --all-packages --frozen python -m pytest tests/http/test_http_protocol.py -q
```

Failures are annotated inline on the PR (JUnit XML plus `pytest-github-actions-annotate-failures`, active when `GITHUB_ACTIONS=true`).

## Coverage

Coverage measures **productive code only**: first-party runtime and package source under `apps/worker/src` and `packages/py/*/src`. Accompanying code — tests,
documentation, configuration, `.github/`, `tools/`, and vendored `.agents/` — is excluded from measurement (owner decision 2026-12-27, EG-COD-51 deviation
recorded in `.eg.yaml`, tracking issue #343).

- Each area pipeline runs `--cov=worker` per invocation, combined with `--cov-append` within the pipeline. Coverage XML reports are uploaded as CI artifacts
  (`coverage-<area>-<category>.xml`). The worker area pipelines (pdf, odf, email, http, util, worker) produce coverage artifacts without enforcing a floor; the
  floor check over the combined coverage across all area pipelines is implemented in #343 (productive-only coverage scope and the required EG-COD-51 deviation).
  The single `COVERAGE_FLOOR` source is preserved in each area workflow; this document prescribes 80% and points there. `term-missing` is in the log.
- CLI package: floor **80%** (baseline 100% with the entrypoint tests), enforced via `COVERAGE_FLOOR` in `ci-packages.yml`.
- Utils package: floor **80%** (baseline 98% with the telemetry and logging tests), enforced via `COVERAGE_FLOOR` in `ci-packages.yml`.
- Env package: floor **80%**, enforced via `COVERAGE_FLOOR` in `ci-packages.yml` (focused suite added in #343).
- Per-module floors are a deliberate follow-up, not part of the baseline.

## Test data and licenses

Tests fake all I/O (connector calls, subprocesses, HTTP); no workflow test touches Nextcloud or the internet. Functional tests that need real documents use
vendored fixtures under `apps/worker/tests/<area>/fixtures/`, all **CC0-1.0** (compatible with this repository's AGPL-3.0-only license) with per-file provenance
(source, pinned commit, sha256) in the fixtures' `README.md`; the license inventory lives in [THIRD-PARTY-LICENSES.md](THIRD-PARTY-LICENSES.md). Fixtures
contain placeholder content only (lorem ipsum / CC0 dedication text) — never personal data. Functional tests that need a binary (soffice, ocrmypdf/tesseract)
skip on runners without it and run in CI, which installs them via apt.

## Local invocations

```bash
# whole worker suite (from the repo root)
bash tools/uv.sh run --directory apps/worker --frozen --with pytest-cov \
  python -m pytest --cov=worker --cov-fail-under=80

# package suites
bash tools/uv.sh run --directory packages/py/cli --frozen pytest -q
bash tools/uv.sh run --directory packages/py/utils --frozen pytest -q
bash tools/uv.sh run --directory packages/py/env --frozen pytest -q
```

## CI checks

| Check (job)                            | What it proves                                                                                                                                    |
|--------------------------------------|-------------------------------------------------------------------------------------------------------------------------------------------------|
| `dependencies`                         | `uv.lock`/`bun.lock` sync frozen and free of known vulnerabilities (`uv audit`, `bun audit`)                                                      |
| `repo-contract`                        | required files, issue/PR templates, CODEOWNERS, `src` layouts, `py.typed` markers, and the EG-SEC-31 dependabot schedule and grouping are present |
| `lint`                                 | ruff check, ruff format, and generic SPDX headers are clean                                                                                       |
| `markdown-lint`                        | Markdown lint/format pass; an MD033 negative control rejects inline HTML while allowing comments                                                  |
| `type-check`                           | `mypy --strict` passes on all src trees                                                                                                           |
| `workflow-lints`                       | actionlint + zizmor accept `.github/workflows`                                                                                                    |
| `static-security`                      | semgrep (capability rules + repo-wide), gitleaks, vendored-skill drift, CodeQL alerts                                                             |
| `docker`                               | base image matches `requires-python`, hadolint clean, image builds, trivy image + config scans pass                                               |
| `test-pdf` / `pdf-gate`                | PDF area unit + integration suites pass, combined coverage ≥ 80%, JUnit + annotations + coverage artifacts                                        |
| `test-odf` / `odf-gate`                | ODF area unit + integration suites pass, combined coverage ≥ 80%, JUnit + annotations + coverage artifacts                                        |
| `test-email` / `email-gate`            | Email area unit + integration suites pass, combined coverage ≥ 80%, JUnit + annotations + coverage artifacts                                      |
| `test-http` / `http-gate`              | HTTP area unit + integration suites pass, combined coverage ≥ 80%, JUnit + annotations + coverage artifacts                                       |
| `http-protocol`                        | real loopback origin tests pass on Python 3.12-3.15 against the exact head SHA                                                                    |
| `test-util` / `util-gate`              | Shared util module tests + support fakes pass, combined coverage ≥ 80%, JUnit + annotations + coverage artifacts                                  |
| `test-worker` / `worker-gate`          | Worker-core top-level + env tests pass, combined coverage ≥ 80%, JUnit + annotations + coverage artifacts                                         |
| `test-cli` / `test-utils` / `test-env` | package suites pass with their coverage floors (`packages-gate`)                                                                                  |

### CodeQL alert gate (static-security)

The `CodeQL alerts on the PR head` step in `static-security` (eg.yml) is the blocking CodeQL gate on pull requests; it feeds the required
`DEV-50: all checks are green before merge` aggregate. `codeql.yml` analyzes the PR test-merge commit (`refs/pull/<n>/merge`, the event's `merge_commit_sha`)
and uploads the analysis to the Security tab; the gate step wires `REPOSITORY`, `GITHUB_TOKEN`, `PR_NUMBER`, `MERGE_SHA` and `HEAD_REPOSITORY` into
`.github/scripts/check_codeql_alerts.py` and passes the head SHA as argument.

- **Fail closed:** missing input exits non-zero instead of skipping. On same-repository PRs the gate polls the analyses of the merge ref until the completed
  analysis of the current merge commit exists (wait budget `CODEQL_GATE_TIMEOUT_SECONDS`, default 600 s, poll interval `CODEQL_GATE_POLL_SECONDS`, default 15 s)
  and fails when the budget expires - this absorbs the race with `codeql.yml`, which starts on the same event. The analysis is matched by its `commit_sha`
  because GitHub keys pull-request analyses by the merge ref and merge-commit SHA, not the head SHA.
- **Fork PRs:** CodeQL cannot upload code-scanning analyses from fork PRs (`security-events: write` is not granted to fork tokens), so no analysis can exist for
  the head; the gate passes with an explicit note. Fork PRs remain covered by the semgrep and gitleaks gates in the same job; additionally requiring the
  `Analyze (python)` check is an owner ruleset action.
- **Blocking alerts:** open alerts on the merge ref with severity `critical`/`high` or a security score >= 9.0 fail the gate; clean analyses pass. Alerts
  inherited from the base branch count (the merge commit contains it); dismissed alerts are excluded by the `state=open` filter.
- **Negative controls:** `tests/test_check_codeql_alerts.py` fakes the GitHub API and covers missing input, missing or stale analyses, fork PRs, and blocking
  versus clean alerts. Run them with `python -m unittest discover -s tests -p 'test_check_codeql_alerts.py'` from the repo root.

## Aggregate gate evaluation

Each area workflow aggregates its jobs into one gate job — `pdf-gate` (`ci-pdf.yml`), `odf-gate` (`ci-odf.yml`), `email-gate` (`ci-email.yml`), `http-gate`
(`ci-http.yml`), `util-gate` (`ci-util.yml`), `worker-gate` (`ci-worker.yml`), `packages-gate` (`ci-packages.yml`), `deployment-gate` (`ci-deployment.yml`) —
and `ci.yml` aggregates all eight area gates into the required `ci-gate` check by polling the check-runs API (`.github/workflows/tools/check_ci_gate.py`). The
gate list has exactly one authoritative source: the `EXPECTED_GATES` set in `check_ci_gate.py`. All aggregates evaluate fail-closed and event-aware; the area
gates share the same helper as `eg.yml` (`.github/workflows/tools/check_aggregate_gate.py`, EG-COD-13):

- `pull_request` events: every needed job must report `success`; `failure`, `cancelled`, `skipped`, and `timed_out` all fail the gate.
- `push` events (push to `main`): `skipped` is tolerated only for job IDs allowlisted via `PR_ONLY_JOB_IDS`. The allowlist is empty in all area workflows and in
  `eg.yml` (no job is guarded by `if: github.event_name == 'pull_request'`), so every needed job must report `success` on push too.
- `ci-gate`: only `success` is green. A pending area gate keeps polling, a missing one fails at the poll timeout, and any other conclusion — including `skipped`
  — fails immediately.

The negative controls for these semantics (synthetic needs and check-run fixtures per gate) live in `apps/worker/tests/test_repo_contract.py`. The
pipeline-to-test assignment contract (exactly-once, complete, disjoint, mirrors the productive area layout) and the naming contract (`ci-<area>.yml`,
`"MAIW: <Area>"`, `<area>-gate`) are enforced by `apps/worker/tests/test_ci_pipeline_contract.py` with synthetic negative controls.
