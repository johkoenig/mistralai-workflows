---
id: EG-SEC-22
title: Workflow permissions are least privilege
enforcement: pipeline
binding: MUST
last-change: 2.0.0
---

<!-- SPDX-License-Identifier: MIT -->

<!-- SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors -->

# Workflow permissions are least privilege

## Purpose

Minimal workflow permissions limit the damage of compromised pipelines.

## Rule

Workflow permissions are **least privilege**:

- Every workflow declares a top-level `permissions:` block
- `persist-credentials: false` is the **default** for `actions/checkout`
- Only explicitly needed permissions are granted

## Examples

### ✅ Good

````yaml
permissions:
  contents: read
  pull-requests: write

- uses: actions/checkout@...
  with:
    persist-credentials: false
```text
### ❌ Bad

```yaml
# No permissions block — defaults to broad permissions
- uses: actions/checkout@...
  # missing persist-credentials: false
````

## Enforcement

- **Pipeline**: `.github/workflows/tools/check_workflow_hygiene.py` checks permissions
- Violations are blocking

## References

- Tool: `.github/workflows/tools/check_workflow_hygiene.py`
- Related: EG-SEC-21 (Workflow actions are pinned to commit SHAs)
