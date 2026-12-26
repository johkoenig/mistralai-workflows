---
id: EG-COD-50
title: Tests are scoped to their own unit's responsibility
enforcement: review
binding: MUST
last-change: 2.0.0
---

<!-- SPDX-License-Identifier: MIT -->

<!-- SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors -->

# Tests are scoped to their own unit's responsibility

## Purpose

Layer-scoped tests stay fast and localize failures in the causing layer. They provide quick feedback and clear failure signals.

## Rule

Every layer has tests. Each test is scoped to the responsibility of the unit it tests:

- **Function tests** verify that function's own correctness
- **Aggregating layer tests** verify only that the run flows through as intended
- **Topmost layer** (main/entry point) is covered by a large integration test
- Tests **never re-check** correctness that belongs to another unit or layer
- Tests are restricted to what happens in the code of their own unit

## Examples

### ✅ Good

```text
Function A tests → test only function A's logic
function B tests → test only function B's logic
Integration test → tests the full flow through all layers
```

### ❌ Bad

```text
Function A tests → also test function B's edge cases (belongs to B's tests)
```

## Enforcement

- **Review**: Human review checks test scoping
- No automated pipeline check (architectural, context-dependent)

## References

- Related: EG-COD-10 (Code is organized in clear layers)
- Related: EG-COD-51 (Code coverage is at least 80 percent)
- Related: EG-COD-52 (Every test asserts a defined expectation)
