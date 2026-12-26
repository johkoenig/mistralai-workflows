---
id: EG-DEV-20
title: main is protected and changes go through pull requests
enforcement: pipeline
binding: MUST
last-change: 2.0.0
---

<!-- SPDX-License-Identifier: MIT -->

<!-- SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors -->

# main is protected and changes go through pull requests

## Purpose

main is the gate; nothing unchecked reaches main. This ensures main is never broken.

## Rule

- `main` is **protected**: no direct pushes, no force pushes
- Every change goes through a **pull request** with passing CI
- Merging before a green run is forbidden
- After merging to main, only the build must pass — the full test suite does not re-run on main

## Enforcement

- **Pipeline**: Branch protection ruleset on `main`
- Repository-contract check (`tests/test_repository_contracts.py`) verifies branch protection
- Violations are blocking

## References

- Related: EG-DEV-22 (History is rewritten only outside protected branches)
- Related: EG-DEV-23 (Pull request branches run on the latest main)
- Related: EG-DEV-50 (Every pull request runs the pipeline gates)
