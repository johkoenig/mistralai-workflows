---
id: EG-DOC-10
title: Documentation has exactly one authoritative location
enforcement: review
binding: MUST
last-change: 2.0.0
---

<!-- SPDX-License-Identifier: MIT -->

<!-- SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors -->

# Documentation has exactly one authoritative location

## Purpose

This is the Don't-Repeat-Yourself rule for documentation and prevents diverging documentation states at different locations.

## Rule

Every fact has exactly one authoritative location per language:

- Secondary documents **link to it** instead of restating it
- Documentation is **never replicated** — references connect the documentation locations
- New information is documented in **exactly one place**
- Changes resolve duplications by moving to the authoritative location and leaving a link
- Where documentation and implementation disagree: the **implementation is authoritative for behavior**; documentation is authoritative for decisions and
  processes

## Examples

### ✅ Good

```text
README.md → links to docs/installation.md for detailed instructions
docs/installation.md → authoritative source for installation steps
```

### ❌ Bad

```text
README.md → "Install with: pip install myproject"
docs/installation.md → "Install with: pip install myproject"  # duplicated!
```

## Enforcement

- **Review**: Human review checks for duplicated documentation
- No automated pipeline check (semantic, context-dependent)

## References

- Related: EG-DOC-20 (Each audience has its authoritative document)
