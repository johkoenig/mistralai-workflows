---
id: EG-LAW-22
title: Third-party licenses are compatible with the repository license
enforcement: review
binding: MUST
last-change: 2.0.0
---

<!-- SPDX-License-Identifier: MIT -->

<!-- SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors -->

# Third-party licenses are compatible with the repository license

## Purpose

Only license-compatible third-party content enters the repository, so there is no legal risk.

## Rule

All third-party licenses listed in `THIRD-PARTY-LICENSES.md` are **compatible** with the repository license:

- Vendored third-party fixtures are only committed when their license is **verifiably compatible**
- Per-file **provenance** (source URL, upstream file, license) is recorded next to the fixtures

## Enforcement

- **Review**: Human review checks license compatibility
- No automated pipeline check (legal judgment required)

## References

- Related: EG-LAW-21 (THIRD-PARTY-LICENSES.md lists all third-party licenses)
