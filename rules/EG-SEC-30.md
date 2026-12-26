---
id: EG-SEC-30
title: Vulnerabilities have a confidential reporting channel
enforcement: pipeline
binding: MUST
last-change: 2.0.0
---

<!-- SPDX-License-Identifier: MIT -->

<!-- SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors -->

# Vulnerabilities have a confidential reporting channel

## Purpose

Reporters find a confidential way to report vulnerabilities, without public pressure.

## Rule

Every repository has a `SECURITY.md` that describes a **confidential channel** for vulnerability reports:

- The channel form (platform-private reporting, security mailbox, or equivalent) is pinned per platform by the project owner
- Existence is enforced by the repository-contract check

## Enforcement

- **Pipeline**: Repository-contract check (`tests/test_repository_contracts.py`) verifies existence
- Violations are blocking

## References

- Related: EG-SEC-20 (State-of-the-art security scanning runs in the pipeline)
