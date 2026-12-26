---
id: EG-DEV-22
title: History is rewritten only outside protected branches
enforcement: pipeline
binding: MUST
last-change: 2.0.0
---

<!-- SPDX-License-Identifier: MIT -->

<!-- SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors -->

# History is rewritten only outside protected branches

## Purpose

Freedom during creation, control at the gate; history cosmetics are not the goal. What counts is the result at the gate: the pull request with passing CI.

## Rule

History rewrites (rebase, force push) are confined to branches that are **not protected**:

- Rebase and force push are allowed on feature branches
- Protected branches (`main`) reject history rewrites
- What counts is the result at the gate: the pull request with passing CI

## Enforcement

- **Pipeline**: Branch-protection ruleset
- Repository-contract check (`tests/test_repository_contracts.py`) verifies branch protection
- Violations are blocking

## References

- Related: EG-DEV-20 (main is protected and changes go through pull requests)
- Related: EG-DEV-23 (Pull request branches run on the latest main)
