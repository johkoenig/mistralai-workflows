---
id: EG-DOC-41
title: Changelog entries are short and contain a link
enforcement: pipeline
binding: MUST
last-change: 2.0.0
---

<!-- SPDX-License-Identifier: MIT -->

<!-- SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors -->

# Changelog entries are short and contain a link

## Purpose

A standardized changelog raises readability; the changelog is user-facing, so only user-visible functional changes belong in it.

## Rule

The changelog is mandatory and follows [Keep a Changelog](https://keepachangelog.com/):

- Entries are **short** — at most two lines, without the 72-character commit limit
- Entries contain a **link**: to the ticket in which the content stands, or to the pull request when no ticket exists
- Internal changes without user-visible effect — for example refactorings or typo fixes — are **omitted**
- A release adds a new version heading rather than an entry
- Entry checks apply to the Unreleased section and to releases newer than the documented baseline version; older history is grandfathered

## Examples

### ✅ Good

````markdown
## [Unreleased]
### Added
- User registration endpoint ([#42](https://github.com/owner/repo/issues/42))
```text
### ❌ Bad

````

## [Unreleased]

### Changed

- Refactored internal API structure # no link, internal change
- Fixed typo in variable name # trivial, should be omitted

```text
## Enforcement

- **Pipeline**: `.github/workflows/tools/check_changelog.py` checks format and line count
- Violations are blocking

## References

- External: [Keep a Changelog](https://keepachangelog.com/)
- Tool: `.github/workflows/tools/check_changelog.py`
```
