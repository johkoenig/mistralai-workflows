---
id: EG-DEV-50
title: Every pull request runs the pipeline gates
enforcement: pipeline
binding: MUST
last-change: 2.1.0
---

<!-- SPDX-License-Identifier: MIT -->

<!-- SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors -->

# Every pull request runs the pipeline gates

## Purpose

Every pull request runs all pipeline rules; the gate secures main, and after the merge the build suffices.

## Rule

- Every rule with enforcement `pipeline` is checked by a pipeline that runs on **every pull request**
- Merging before a green run is **forbidden**
- After merging to main, only the build must pass — the full test suite does not re-run on main
- Pull request metadata gates (EG-DEV-30, EG-DEV-31) run in a dedicated `EG PR Metadata` workflow so that late label changes revalidate the metadata without
  rerunning the full EG pipeline; both workflows have their own required aggregate check

## Enforcement

- **Pipeline**: `.github/workflows/eg.yml` runs the quality gates on every pull request; the dedicated `.github/workflows/eg-pr-metadata.yml` (`EG PR Metadata`)
  runs the pull request metadata gates on every pull request, including label events
- Each workflow pins exactly one aggregate job as its required check; the ruleset context is the job name without the workflow prefix:
  `DEV-50: all checks are green before merge` and `DEV-50: metadata checks are green before merge`
- Gates include: lint, format, SPDX headers, tool tests, coverage, metadata checks
- Violations are blocking

## References

- Related: EG-DEV-20 (Protected branches require pull requests and reject history rewrites)
- Workflows: `.github/workflows/eg.yml`, `.github/workflows/eg-pr-metadata.yml`
- Rollout: `docs/eg-metadata-rollout.md` (required labels, required checks, cutover and consumer migration order)
