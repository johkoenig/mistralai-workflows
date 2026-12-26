---
id: EG-DEV-50
title: Every pull request runs the pipeline gates
enforcement: pipeline
binding: MUST
last-change: 2.0.0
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

## Enforcement

- **Pipeline**: `.github/workflows/eg.yml` runs all quality gates on every pull request
- Gates include: lint, format, SPDX headers, tool tests, coverage, metadata checks
- Violations are blocking

## References

- Related: EG-DEV-20 (main is protected and changes go through pull requests)
- Workflow: `.github/workflows/eg.yml`
