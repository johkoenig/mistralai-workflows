---
id: EG-DOC-40
title: Architecture decisions are recorded as ADRs
enforcement: review
binding: MUST
last-change: 2.0.0
---

<!-- SPDX-License-Identifier: MIT -->

<!-- SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors -->

# Architecture decisions are recorded as ADRs

## Purpose

This raises documentation quality: decisions remain traceably documented. ADRs are specifications, not documentation in the classical sense.

## Rule

Architecture decisions are recorded as ADRs at a defined location:

- Location: `docs/adr/`
- ADRs follow the [MADR](https://adr.github.io/madr/) template standard
- The template variant is pinned per repository
- Each ADR has a sequential number (e.g., `0001-rule-catalog-v2.md`)

## Examples

### ✅ Good

```text
docs/adr/
├── 0001-rule-catalog-v2.md
├── 0002-rule-metadata-last-change.md
└── 0003-eg-yaml-deviations.md
```

## Enforcement

- **Review**: Human review checks that significant decisions are recorded as ADRs
- No automated pipeline check for ADR creation (process-oriented)

## References

- External: [MADR template](https://adr.github.io/madr/)
- Related: EG-DOC-10 (Documentation has exactly one authoritative location)
