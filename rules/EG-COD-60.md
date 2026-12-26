---
id: EG-COD-60
title: Code is fully documented at every level
enforcement: pipeline
binding: MUST
last-change: 2.0.0
---

<!-- SPDX-License-Identifier: MIT -->

<!-- SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors -->

# Code is fully documented at every level

## Purpose

Every level is understandable without reading the implementation. Documentation describes what the code does — behavior, signatures, constraints.

## Rule

Every package, class, method, and field carries a documentation block, and the block is complete:

- **Methods** document all input parameters, the return value, and every exception that can be thrown
- Documentation describes **what** the code does (behavior, signatures, constraints)
- Uses the **idiomatic form** of the language (Javadoc, docstrings, etc.)
- Information is useful to a developer, not filler
- **No author or AI attribution** in documentation blocks (see EG-SEC-12, EG-LAW-11)
- **No TODOs** allowed in code

## Examples

### ✅ Good (Python)

````python
def calculate_total(prices: list[float], tax_rate: float) -> float:
    """Calculate the total price including tax.

    Args:
        prices: List of individual item prices.
        tax_rate: Tax rate as a decimal (e.g., 0.19 for 19%).

    Returns:
        Total price including tax.

    Raises:
        ValueError: If tax_rate is negative.
    """
    if tax_rate < 0:
        raise ValueError("tax_rate must be non-negative")
    return sum(prices) * (1 + tax_rate)
```text
### ❌ Bad (Python)

```python
def calculate_total(prices, tax_rate):
    # TODO: add tests
    return sum(prices) * (1 + tax_rate)  # no docstring, no types
````

## Enforcement

- **Pipeline**: `.github/workflows/tools/check_docstrings.py` enforces this with two pinned scanners:
  - `ruff` with `pydocstyle` rules — checks presence and format
  - `pydoclint` in Google style — checks completeness against function signature
- Test methods are exempt from presence rule (descriptive names carry the information)
- Violations are blocking

## References

- Related: EG-SEC-12 (Authorship appears only in allowed places)
- Related: EG-LAW-11 (Commentable files carry SPDX headers)
- Tool: `.github/workflows/tools/check_docstrings.py`
