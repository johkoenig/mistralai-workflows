---
id: EG-SEC-20
title: State-of-the-art security scanning runs in the pipeline
enforcement: pipeline
binding: MUST
last-change: 2.0.0
---

<!-- SPDX-License-Identifier: MIT -->

<!-- SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors -->

# State-of-the-art security scanning runs in the pipeline

## Purpose

Known vulnerabilities are found automatically and blocking before code is merged.

## Rule

State-of-the-art static security scanning (for example **Semgrep** and **CodeQL**) runs in the pipeline:

- On **every pull request**
- Scanning is **blocking**: any finding fails the pipeline

## Enforcement

- **Pipeline**: Security scanning tools (Semgrep, CodeQL, etc.) run in CI
- Violations are blocking

## References

- Related: EG-SEC-31 (Dependency updates are automated)
- Related: EG-SEC-32 (Known dependency vulnerabilities are handled by state)
