---
id: EG-DEV-31
title: Issues carry type and area metadata
enforcement: pipeline
binding: MUST
last-change: 2.0.0
---

<!-- SPDX-License-Identifier: MIT -->

<!-- SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors -->

# Issues carry type and area metadata

## Purpose

Metadata makes issues triageable and findable.

## Rule

Every issue has exactly one native type (Bug, Feature, or Task) and carries:

- At least one **type label** (bug, feature, task)
- Where applicable, **area labels** (e.g., `area/api`, `area/docs`)
- Type and area are independent metadata layers and are never inferred from each other
- Pull requests carry at least one type label from the same set
- Automated dependency updates carry the `dependencies` label

## Examples

### ✅ Good

```text
Issue labels: bug, area/api
Issue labels: feature, area/ui
PR labels: bug
Dependabot PR labels: dependencies
```

### ❌ Bad

```text
Issue labels: (none)
Issue labels: bug, feature  # exactly one type allowed
```

## Enforcement

- **Pipeline**: Issue metadata checked in CI via triage workflow
- Details live in the pinned issue templates and the triage workflow
- Violations are blocking

## References

- Related: EG-DEV-30 (Every pull request references an issue)
- Related: EG-DEV-51 (Issue and pull request templates are provided)
