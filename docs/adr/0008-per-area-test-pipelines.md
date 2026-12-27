<!-- SPDX-License-Identifier: AGPL-3.0-only -->

<!-- SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors -->

# Per-area test pipelines mirroring the production areas

- Status: accepted
- Deciders: Johannes König (project owner)
- Date: 2026-12-27
- Technical Story: [#341](https://github.com/johkoenig/mistralai-workflows/issues/341)

## Context and Problem Statement

The area-specific CI pipelines introduced in #325 split the productive checks into four workflows (worker, HTTP, packages, deployment). The test
landscape, however, still ran all worker tests through a single `test-worker` job in `ci-worker.yml`, making it hard to attribute a test failure to one
productive area immediately. The owner requested that every productive area gets its own testing pipeline named after the area, running on every pull
request, with shared utilities getting their own pipelines. The pipeline-file count stays small with clear aggregation. No duplicate testing is allowed
(EG-COD-50). The test landscape should mirror the production landscape so a failure is attributable to one area check immediately.

## Decision Outcome

The worker test suite is split into per-area pipelines that mirror the productive area layout under `apps/worker/src/worker/workflows/`:

- [`.github/workflows/ci-pdf.yml`](../../.github/workflows/ci-pdf.yml) (`MAIW: PDF`, `pdf-gate`): all tests under `apps/worker/tests/pdf`.
- [`.github/workflows/ci-odf.yml`](../../.github/workflows/ci-odf.yml) (`MAIW: ODF`, `odf-gate`): all tests under `apps/worker/tests/odf`.
- [`.github/workflows/ci-email.yml`](../../.github/workflows/ci-email.yml) (`MAIW: Email`, `email-gate`): all tests under `apps/worker/tests/email`.
- [`.github/workflows/ci-http.yml`](../../.github/workflows/ci-http.yml) (`MAIW: HTTP`, `http-gate`): HTTP area tests plus the existing protocol matrix.
- [`.github/workflows/ci-util.yml`](../../.github/workflows/ci-util.yml) (`MAIW: Util`, `util-gate`): tests of the shared `util/` modules and `support/`.
- [`.github/workflows/ci-worker.yml`](../../.github/workflows/ci-worker.yml) (`MAIW: Worker`, `worker-gate`): worker-core tests (entrypoint, discovery,
  shutdown, layer architecture, repo automation) plus the env suite.
- [`.github/workflows/ci-packages.yml`](../../.github/workflows/ci-packages.yml) (`MAIW: Packages`, `packages-gate`): the cli and utils suites.
- [`.github/workflows/ci-deployment.yml`](../../.github/workflows/ci-deployment.yml) remains unchanged in scope.

[`ci.yml`](../../.github/workflows/ci.yml) aggregates all eight area gates into the required `ci-gate` check by polling the check-runs API via
`.github/workflows/tools/check_ci_gate.py`. The gate list has exactly one authoritative source: the `EXPECTED_GATES` set in that script.

The test directories mirror the source layout: util-module tests moved from `tests/pdf/` to `tests/util/`, and `tests/support/` holds shared fakes.
Every test file runs in exactly one pipeline; a contract test (`apps/worker/tests/test_ci_pipeline_contract.py`) proves the assignment is complete,
disjoint, and mirrors the productive area layout, deriving the assignment from the test and source trees instead of a duplicated hand-maintained list.

Per-area coverage artifacts combine without double counting over productive code only. Each area pipeline produces coverage XML artifacts via
`--cov=worker` with `--cov-append` within the pipeline. The worker area pipelines (pdf, odf, email, http, util, worker) produce coverage artifacts
without enforcing a floor; the floor check over the combined coverage across all area pipelines is implemented in #343 (productive-only coverage scope
and the required EG-COD-51 deviation). The single `COVERAGE_FLOOR` source (80%) is preserved in each area workflow. Accompanying code (`.github/`,
`tools/`) is excluded from coverage measurement.

New pipeline display names use the short prefix `MAIW` (owner decision 2026-12-27), not the written-out form `Mistral Workflows`. File names and gate IDs
keep the existing short area form (`ci-<area>.yml`, `<area>-gate`).

## Consequences

- Each productive area reports its own named check (`pdf-gate`, `odf-gate`, `email-gate`, `http-gate`, `util-gate`, `worker-gate`, `packages-gate`,
  `deployment-gate`), giving fast, area-specific feedback on every PR.
- All aggregates evaluate fail-closed: a pending area gate keeps polling, a missing one fails at the poll timeout, and any non-success conclusion —
  including `skipped` — fails immediately.
- Exactly-once test assignment is enforced by a contract test with synthetic negative controls for duplicate and missing assignments.
- The required `ci-gate` context is unchanged, so no ruleset changes are needed for the aggregate.

## More Information

- Normative reference: [TESTING.md](../../TESTING.md#pipeline-map), [CONTRIBUTING.md](../../CONTRIBUTING.md#quality-gates-run-before-pushing).
- Related issues: #325 (area-specific CI pipelines), #333 (fail-closed aggregate gates), #336 (assertion-less tests), #343 (coverage extension).
