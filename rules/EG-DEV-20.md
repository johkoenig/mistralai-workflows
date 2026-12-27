---
id: EG-DEV-20
title: Protected branches require pull requests and reject history rewrites
enforcement: pipeline
binding: MUST
last-change: 2.1.0
---

<!-- SPDX-License-Identifier: MIT -->

<!-- SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors -->

# Protected branches require pull requests and reject history rewrites

## Purpose

main is the gate; nothing unchecked reaches main. This ensures main is never broken.

## Rule

- Protected branches, including `main`, reject direct pushes, force pushes, and other history rewrites
- Every change to a protected branch goes through a **pull request** with passing CI
- Merging before a green run is **forbidden**
- Rebase and force push are allowed on unprotected feature branches; what counts is the result at the gate: the pull request with passing CI
- After merging to main, only the build must pass — the full test suite does not re-run on main

## Enforcement

- **Pipeline**: Branch-protection rulesets on the protected branches enforce the prohibitions
- Violations are blocking

## References

- Related: EG-DEV-23 (Pull request branches run on the latest main)
- Related: EG-DEV-50 (Every pull request runs the pipeline gates)
