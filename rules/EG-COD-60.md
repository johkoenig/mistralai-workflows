---
id: EG-COD-60
title: Code is fully documented at every level
enforcement: pipeline
binding: MUST
last-change: 2.1.0
---

<!-- SPDX-License-Identifier: MIT -->

<!-- SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors -->

# Code is fully documented at every level

## Purpose

Every level is understandable without reading the implementation. Documentation describes what the code does — behavior, signatures, constraints.

## Rule

Every package, class, method, and field carries a documentation block, and the block is complete:

- **Methods** document all input parameters, the return value, and every exception that can be thrown
- **Python docstrings** carry type hints that match the signature (Google style, for example `prices (list[float]): ...` in `Args` and `float: ...` in
  `Returns`)
- Documentation describes **what** the code does (behavior, signatures, constraints)
- Uses the **idiomatic form** of the language (Javadoc, docstrings, etc.)
- Information is useful to a developer, not filler
- **No author or AI attribution** in documentation blocks (see EG-SEC-12, EG-LAW-11)
- **No TODOs** allowed in code

## Examples

### ✅ Good (Python)

```python
def calculate_total(prices: list[float], tax_rate: float) -> float:
    """Calculate the total price including tax.

    Args:
        prices (list[float]): List of individual item prices.
        tax_rate (float): Tax rate as a decimal (e.g., 0.19 for 19%).

    Returns:
        float: Total price including tax.

    Raises:
        ValueError: If tax_rate is negative.
    """
    if tax_rate < 0:
        raise ValueError("tax_rate must be non-negative")
    return sum(prices) * (1 + tax_rate)
```

### ❌ Bad (Python)

```python
def calculate_total(prices, tax_rate):
    # TODO: add tests
    return sum(prices) * (1 + tax_rate)  # no docstring, no types
```

### ✅ Good (Java)

```java
/** Calculates order totals including tax. */
public class TotalCalculator {

    /** Tax rate as a decimal (e.g., 0.19 for 19%). */
    private final double taxRate;

    /**
     * Creates a calculator for the given tax rate.
     *
     * @param taxRate tax rate as a decimal (e.g., 0.19 for 19%)
     * @throws IllegalArgumentException if taxRate is negative
     */
    public TotalCalculator(double taxRate) {
        if (taxRate < 0) {
            throw new IllegalArgumentException("taxRate must be non-negative");
        }
        this.taxRate = taxRate;
    }

    /**
     * Calculates the total price including tax.
     *
     * @param prices individual item prices
     * @return total price including tax
     */
    public double calculateTotal(List<Double> prices) {
        double total = 0.0;
        for (double price : prices) {
            total += price;
        }
        return total * (1 + taxRate);
    }
}
```

### ❌ Bad (Java)

```java
public class TotalCalculator {
    private double taxRate;

    // TODO: document and test
    public double calculateTotal(List<Double> prices) {
        double total = 0.0;
        for (double price : prices) {
            total += price;
        }
        return total * (1 + taxRate);
    }
}
```

## Enforcement

- **Pipeline**: `.github/workflows/tools/check_docstrings.py` enforces this with two pinned scanners:
  - `ruff` with `pydocstyle` rules — checks presence and format
  - `pydoclint` in Google style — checks completeness against the function signature, including docstring type hints
- The good Python example above is extracted from this file and checked with the same pydoclint configuration in `tests/test_check_docstrings.py`, so the
  example cannot drift from the gate
- Test methods are exempt from presence rule (descriptive names carry the information)
- Violations are blocking

## References

- Related: EG-SEC-12 (Authorship appears only in allowed places)
- Related: EG-LAW-11 (Commentable files carry SPDX headers)
- Tool: `.github/workflows/tools/check_docstrings.py`
