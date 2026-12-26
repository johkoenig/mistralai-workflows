---
id: EG-COD-52
title: Every test asserts a defined expectation
enforcement: review
binding: MUST
last-change: 2.0.0
---

<!-- SPDX-License-Identifier: MIT -->

<!-- SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors -->

# Every test asserts a defined expectation

## Purpose

A test without a defined expectation proves nothing; each test checks one thing, focused. Tests must verify specific behavior, not just execute code.

## Rule

Each test focuses on one behavior and asserts it concretely:

- Expected results, statuses, and content are asserted
- Tests do **not** merely execute code and check for absence of obvious errors
- A test without a defined expectation is not a test

## Examples

### ✅ Good

````python
def test_calculate_total():
    result = calculate_total([10.0, 20.0], 0.19)
    assert result == 35.70  # concrete expected value
```text
### ❌ Bad

```python
def test_calculate_total():
    result = calculate_total([10.0, 20.0], 0.19)
    assert result is not None  # weak — just checks it's not NaN
    # or worse: no assertion at all
````

## Enforcement

- **Review**: Human review checks that tests assert concrete expectations
- No automated pipeline check (semantic, context-dependent)

## References

- Related: EG-COD-50 (Tests are scoped to their own unit's responsibility)
- Related: EG-COD-51 (Code coverage is at least 80 percent)
