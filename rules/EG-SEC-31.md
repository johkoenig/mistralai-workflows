---
id: EG-SEC-31
title: Dependency updates are automated
enforcement: pipeline
binding: MUST
last-change: 2.0.0
---

<!-- SPDX-License-Identifier: MIT -->

<!-- SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors -->

# Dependency updates are automated

## Purpose

Automated, grouped updates keep dependencies current without a flood of pull requests.

## Rule

An automatic dependency updater (for example **Dependabot**) is mandatory:

- Runs at **least weekly**, creating pull requests
- Updates are **grouped per ecosystem**:
  - Minor and patch updates of one ecosystem go into a **single pull request**
  - Major updates stay **separate**
- Schedule and grouping are pinned in the updater configuration (for example `.github/dependabot.yml`)
- Schedule and grouping are **checked in CI**

## Enforcement

- **Pipeline**: Updater configuration checked in CI
- Violations are blocking

## References

- Related: EG-SEC-32 (Known dependency vulnerabilities are handled by state)
- Related: EG-COD-21 (Builds are deterministic)
