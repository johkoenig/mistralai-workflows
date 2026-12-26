---
id: EG-SEC-21
title: Workflow actions are pinned to commit SHAs
enforcement: pipeline
binding: MUST
last-change: 2.0.0
---

<!-- SPDX-License-Identifier: MIT -->

<!-- SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors -->

# Workflow actions are pinned to commit SHAs

## Purpose

Pinned commits prevent compromised action repositories from silently changing pipeline code.

## Rule

Every `uses:` reference in workflow files is pinned to a **full commit SHA**:

- Mutable tags and branches are **forbidden**
- Local actions (`./…`) are **exempt**
- A release version in a trailing comment is allowed and encouraged

## Examples

### ✅ Good

````yaml
- uses: actions/checkout@8e5e7e5ab8b370d6c329ec480221332ada57f0ab  # v4.1.1
- uses: actions/setup-python@a26af69be951a213d495a4c3e4e4022e16d87065  # v5
```text
### ❌ Bad

```yaml
- uses: actions/checkout@v4  # mutable tag
- uses: actions/checkout@main  # mutable branch
````

## Enforcement

- **Pipeline**: `.github/workflows/tools/check_action_pins.py` checks action pinning
- Violations are blocking

## References

- Tool: `.github/workflows/tools/check_action_pins.py`
- Related: EG-COD-21 (Builds are deterministic)
- Related: EG-SEC-22 (Workflow permissions are least privilege)
