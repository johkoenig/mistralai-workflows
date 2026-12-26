---
id: EG-DOC-11
title: Developer documentation defaults to English
enforcement: review
binding: MUST
last-change: 2.0.0
---

<!-- SPDX-License-Identifier: MIT -->

<!-- SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors -->

# Developer documentation defaults to English

## Purpose

This ensures everyone understands everything. English is the universal language for developer documentation.

## Rule

English is always the standard and the default for developer-facing documentation:

- The **README is always English**
- Other languages are allowed as **additions** (e.g., `README.de` may be German)
- The **authoritative version is English**
- Translations are supplementary, never authoritative

## Examples

### ✅ Good

```text
README.md          # English (authoritative)
README.de.md       # German (supplementary)
```

### ❌ Bad

```text
README.de.md       # German only, no English version
```

## Enforcement

- **Review**: Human review checks documentation language
- No automated pipeline check

## References

- Related: EG-DOC-10 (Documentation has exactly one authoritative location)
