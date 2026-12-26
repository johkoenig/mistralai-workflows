---
id: EG-LAW-20
title: AUTHORS.md names every contributor
enforcement: pipeline
binding: MUST
last-change: 2.0.0
---

<!-- SPDX-License-Identifier: MIT -->

<!-- SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors -->

# AUTHORS.md names every contributor

## Purpose

Credit where credit is due; all contributors are cleanly attributed.

## Rule

Every contributor is named in `AUTHORS.md` at the repository root:

- A pipeline check compares the git author history against `AUTHORS.md`
- Every **human contributor** must be named there
- **Bot accounts** and **AI tool authors** are filtered out as tools, not persons
- Full git history is required (CI: `actions/checkout` with `fetch-depth: 0`)

## Enforcement

- **Pipeline**: `.github/workflows/tools/check_authors.py` (full history via `fetch-depth: 0`)
- Violations are blocking

## References

- Tool: `.github/workflows/tools/check_authors.py`
- Related: EG-SEC-12 (Authorship appears only in allowed places)
