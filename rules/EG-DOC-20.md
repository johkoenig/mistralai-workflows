---
id: EG-DOC-20
title: Each audience has its authoritative document
enforcement: review
binding: MUST
last-change: 2.0.0
---

<!-- SPDX-License-Identifier: MIT -->

<!-- SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors -->

# Each audience has its authoritative document

## Purpose

This ensures everyone knows where to jump to. Different audiences need different documents.

## Rule

Each audience has its authoritative document:

| Audience | Document | Location |
|---|---|---|
| AI agents | `AGENTS.md` | Repository root |
| Developers | `CONTRIBUTING.md` | Repository root |
| AI agents & developers | ADRs | `docs/adr/` |
| Users | `README.md` | Repository root |

- A developer should know the developer and user documents
- An AI agent must know the AI, developer, and user documents
- The documents **reference each other** in a reference chain instead of replicating content
- `AGENTS.md` contains above all how far the AI may act autonomously (pushing, PR creation) and instructions that steer automation
- How to work is identical for humans and machines and therefore lives in `CONTRIBUTING.md` or the ADRs, not duplicated in `AGENTS.md`

## Enforcement

- **Pipeline**: Repository-contract check (`tests/test_repository_contracts.py`) verifies required files exist
- `AGENTS.md` lies at the repository root
- Violations are blocking

## References

- Related: EG-DOC-10 (Documentation has exactly one authoritative location)
