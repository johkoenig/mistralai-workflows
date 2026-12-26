---
id: EG-SEC-10
title: Secrets are provided only via secured channels
enforcement: pipeline
binding: MUST
last-change: 2.0.0
---

<!-- SPDX-License-Identifier: MIT -->

<!-- SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors -->

# Secrets are provided only via secured channels

## Purpose

Secrets stay outside the repository, so a leak into the repo is excluded.

## Rule

Secrets are stored as secrets on the code development platform and are only provided to the pipeline at runtime:

- Secrets are **never stored in the repository**
- A pipeline check scans every tracked text file for common secret material:
  - Private key blocks
  - Platform token forms
  - Credential assignments
- A documented pragma exempts synthetic test fixtures
- Matches are reported **without echoing the matched text**

## Enforcement

- **Pipeline**: `.github/workflows/tools/check_secrets.py` scans every tracked text file
- Violations are blocking

## References

- Tool: `.github/workflows/tools/check_secrets.py`
- Related: EG-SEC-11 (Only synthetic data is used)
