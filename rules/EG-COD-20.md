---
id: EG-COD-20
title: Strict typing is enforced
enforcement: pipeline
binding: MUST
last-change: 2.0.0
---

<!-- SPDX-License-Identifier: MIT -->

<!-- SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors -->

# Strict typing is enforced

## Purpose

Strict typing surfaces as many errors as possible in the IDE or at compile time instead of at runtime. It catches bugs early and improves code clarity.

## Rule

All code is strictly typed, as strict as the language and tooling allow:

- **No weak typing** — no `any`, `Object`, `dynamic` (unless unavoidable)
- **No untyped signatures** — all function/method parameters and return values are typed
- **Explicit type annotations** — variables carry explicit types wherever inference is not unambiguous
- **Packages ship type information** — for example `py.typed` for Python
- **Strictest settings** — static checks run with the strictest available settings in IDE and CI

## Examples

### ✅ Good (Python)

````python
def calculate_total(prices: list[float], tax_rate: float) -> float:
    return sum(prices) * (1 + tax_rate)
```text
### ❌ Bad (Python)

```python
def calculate_total(prices, tax_rate):  # no type hints
    return sum(prices) * (1 + tax_rate)
````

### ✅ Good (Java)

````java
public double calculateTotal(List<Double> prices, double taxRate) {
    return prices.stream().mapToDouble(Double::doubleValue).sum() * (1 + taxRate);
}
```text
### ❌ Bad (Java)

```java
public Object calculateTotal(List prices, Object taxRate) {  // raw types, Object return
    // ...
}
````

## Enforcement

- **Pipeline**: `.github/workflows/tools/check_strict_typing.py` runs `mypy --strict` (pinned in `requirements-ci.txt`)
- For Python: checks `.github/workflows/tools/` and `tests/` directories
- For other languages: language-appropriate static type checker (e.g., `tsc --strict` for TypeScript)
- Violations are blocking

## References

- Related: EG-COD-31 (Return values use distinct types)
- Tool: `.github/workflows/tools/check_strict_typing.py`
