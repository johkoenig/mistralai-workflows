---
id: EG-DEV-23
title: Pull request branches run on the latest main
enforcement: pipeline
binding: MUST
last-change: 2.1.0
---

<!-- SPDX-License-Identifier: MIT -->

<!-- SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors -->

# Pull request branches run on the latest main

## Purpose

Pull requests always run on the latest main, so there are no surprises at merge time.

## Rule

Pull request branches always run on the latest main:

- When `main` advances, the branch is **rebased** or `main` is **merged** into the branch
- This ensures the pull request can be merged cleanly
- Prevents merge conflicts at merge time

## Enforcement

- **Pipeline**: CI checks that the branch is up-to-date with main before merge
- Merge is blocked if the branch is behind main

## References

- Related: EG-DEV-20 (Protected branches require pull requests and reject history rewrites)
