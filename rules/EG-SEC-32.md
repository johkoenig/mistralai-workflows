---
id: EG-SEC-32
title: Known dependency vulnerabilities are handled by state
enforcement: pipeline
binding: MUST
last-change: 2.0.0
---

<!-- SPDX-License-Identifier: MIT -->

<!-- SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors -->

# Known dependency vulnerabilities are handled by state

## Purpose

Two states instead of a permanent blockade: fixable vulnerabilities go through the updater, unfixable ones are tracked as issues.

## Rule

Dependency audits run in the pipeline with the dependency-management system of the language in use:

- **Java**: Maven or Gradle
- **Python**: pip
- **PHP**: Composer
- The most common ecosystems are covered first; the concrete gate implementation happens consumer-side

**State handling**:

- A known vulnerability **with an available update** is handled by the dependency updater
- A known vulnerability **without an available update** — including transitive vulnerabilities — gets:
  - An open **security-labeled issue**
  - Carried on the **known-unfixed list** at the repository root (`known-unfixed.json`)
  - The gate **re-evaluates fix availability** on every run
- When a fix ships: the lock is bumped, the list entry is removed, and the issue is closed
- The gate fails on:
  - Unhandled vulnerabilities
  - Allowlisted vulnerabilities that now have a fix available

## Enforcement

- **Pipeline**: Dependency audit gate with state tracking via `known-unfixed.json`
- Violations are blocking

## References

- Related: EG-SEC-31 (Dependency updates are automated)
- Related: EG-SEC-20 (State-of-the-art security scanning runs in the pipeline)
