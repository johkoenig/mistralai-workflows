---
id: EG-DEV-51
title: Issue and pull request templates are provided
enforcement: pipeline
binding: MUST
last-change: 2.1.0
---

<!-- SPDX-License-Identifier: MIT -->

<!-- SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors -->

# Issue and pull request templates are provided

## Purpose

Uniform issue and pull request templates make submissions complete and triageable.

## Rule

Issue and pull request templates are provided:

- Issue templates in `.github/ISSUE_TEMPLATE/`
- Pull request template at `.github/PULL_REQUEST_TEMPLATE.md`
- Templates guide contributors to provide necessary information

## Enforcement

- **Pipeline**: Repository-contract check (`tests/test_repository_contracts.py`) verifies existence
- Violations are blocking

## References

- Related: EG-DEV-30 (Pull requests reference issues unless explicitly exempt)
- Related: EG-DEV-31 (Issues carry type and area metadata)
