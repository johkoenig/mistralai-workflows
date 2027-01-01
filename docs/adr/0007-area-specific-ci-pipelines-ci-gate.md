<!-- SPDX-License-Identifier: AGPL-3.0-only -->

<!-- SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors -->

# Area-specific CI pipelines aggregated into the ci-gate required check

- Status: accepted
- Deciders: Johannes König (project owner)
- Date: 2026-12-27
- Technical Story: [#325](https://github.com/johkoenig/mistralai-workflows/issues/325)

## Context and Problem Statement

A single monolithic CI pipeline gave slow feedback and made it hard to see which area of the repository caused a failure. The CI needed to be split into
area-specific pipelines while still providing a single required gate for merge decisions.

## Decision Outcome

The productive checks run as four area-specific pipelines on every PR and on every push to `main`:

- [`.github/workflows/ci-worker.yml`](../../.github/workflows/ci-worker.yml) (worker tests)
- [`.github/workflows/ci-http.yml`](../../.github/workflows/ci-http.yml) (HTTP protocol)
- [`.github/workflows/ci-packages.yml`](../../.github/workflows/ci-packages.yml) (shared packages)
- [`.github/workflows/ci-deployment.yml`](../../.github/workflows/ci-deployment.yml) (deployment and supply-chain gates)

[`.github/workflows/ci.yml`](../../.github/workflows/ci.yml) aggregates the four area gates into the required `ci-gate` check by polling the check-runs API. The
Engineering Guidelines pipeline runs separately in [`.github/workflows/eg-pipeline.yml`](../../.github/workflows/eg-pipeline.yml), aggregated into
`DEV-50: all checks are green before merge`. The metadata aggregate `DEV-50: metadata checks are green before merge` runs in `eg-pr-metadata.yml`. All three
aggregates are required status checks on `main`.

## Consequences

- Each area pipeline reports its own gate job (`worker-gate`, `http-gate`, `packages-gate`, `deployment-gate`), giving fast, area-specific feedback.
- All aggregates evaluate fail-closed: a pending area gate keeps polling, a missing one fails at the poll timeout, and any non-success conclusion fails
  immediately.
- Every CI step is a gate whose outcome is visible in the Actions check runs; there are no report-only steps.

## More Information

- Normative reference: [TESTING.md](../../TESTING.md#aggregate-gate-evaluation), [CONTRIBUTING.md](../../CONTRIBUTING.md#quality-gates-run-before-pushing).
