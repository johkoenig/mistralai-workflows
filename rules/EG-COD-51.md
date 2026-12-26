---
id: EG-COD-51
title: Code coverage is at least 80 percent
enforcement: pipeline
binding: MUST
last-change: 2.0.0
---

<!-- SPDX-License-Identifier: MIT -->

<!-- SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors -->

# Code coverage is at least 80 percent

## Purpose

Uncovered code is untested code; the floor secures a minimum test density, earned through focused tests rather than repetition.

## Rule

CI enforces a minimum code coverage of **80 percent**:

- Below 80% coverage, the pipeline fails
- Coverage gains come from focused tests, not from repeated testing of the same behavior
- The 80% threshold applies to the entire codebase

## Enforcement

- **Pipeline**: Coverage report generated and checked in CI
- Violations are blocking — pipeline fails below 80%
- Coverage tool follows the language (e.g., `coverage.py` for Python, JaCoCo for Java)

## References

- Related: EG-COD-50 (Tests are scoped to their own unit's responsibility)
- Related: EG-COD-52 (Every test asserts a defined expectation)
