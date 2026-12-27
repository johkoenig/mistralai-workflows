---
id: EG-LAW-20
title: AUTHORS.md names every contributor
enforcement: pipeline
binding: MUST
last-change: 2.1.0
---

<!-- SPDX-License-Identifier: MIT -->

<!-- SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors -->

# AUTHORS.md names every contributor

## Purpose

Credit where credit is due; all contributors are cleanly attributed.

## Rule

Every human contributor is named in `AUTHORS.md` at the repository root. The pipeline check resolves each git identity through a deterministic, fail-closed
hierarchy:

1. **GitHub handle** — derived offline from either GitHub noreply email format (`{id}+{handle}@users.noreply.github.com` or
   `{handle}@users.noreply.github.com`), matched case-insensitively. An unknown or ambiguous handle fails immediately without name fallback.
2. **Exact name** — Unicode NFC full display name, case-sensitive. A unique candidate wins; multiple candidates are an ambiguity error.
3. **Case-insensitive name** — full display name after `casefold()`. A unique candidate wins; multiple candidates fail.
4. **Umlaut-normalized name** — trim and collapse whitespace, map `ä → ae`, `ö → oe`, `ü → ue`, then `casefold()`. `ß` remains unchanged. A unique candidate
   wins; multiple candidates fail.
5. **Unresolved** — fail closed with an actionable error naming the stage, author, and candidates. Email addresses are masked in output.

AUTHORS.md entries follow the format `- Display Name ([@handle](https://github.com/handle))` or `- Display Name` (without handle). The check parses entries into
display names and handles; it never searches raw file text with regular expressions.

Name fallbacks are a pragmatic textual correspondence, not proof of email ownership. No fuzzy matching, initials, email local-part matching, or network
resolution is used. Any uncertainty fails closed.

- Every **human contributor** must be named there
- **Bot accounts** and **AI tool authors** are filtered out as tools, not persons
- Full git history is required (CI: `actions/checkout` with `fetch-depth: 0`)

## Enforcement

- **Pipeline**: `.github/workflows/tools/check_authors.py` (full history via `fetch-depth: 0`)
- Violations are blocking

## References

- Tool: `.github/workflows/tools/check_authors.py`
- Related: EG-SEC-12 (Authorship appears only in allowed places)
