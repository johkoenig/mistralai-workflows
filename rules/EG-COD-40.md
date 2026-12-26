---
id: EG-COD-40
title: Exceptions are never swallowed
enforcement: pipeline
binding: MUST
last-change: 2.0.0
---

<!-- SPDX-License-Identifier: MIT -->

<!-- SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors -->

# Exceptions are never swallowed

## Purpose

Swallowed exceptions hide failures and corrupt diagnostics. They make debugging nearly impossible and can lead to silent data corruption.

## Rule

Exceptions are never swallowed:

- **Blind catches are forbidden** — catching `Exception` or `Throwable` without handling
- **Broad catches must not hide unexpected errors** — they must report or re-raise
- **Catch narrowly** at the relevant trust boundary
- Every caught exception is either handled appropriately or re-thrown

## Examples

### ✅ Good (Python)

````python
try:
    result = risky_operation()
except SpecificException as e:
    logger.error(f"Operation failed: {e}")
    raise  # re-raise after logging
```text
### ❌ Bad (Python)

```python
try:
    result = risky_operation()
except Exception:
    pass  # swallowed!
````

### ✅ Good (Java)

````java
try {
    result = riskyOperation();
} catch (SpecificException e) {
    logger.error("Operation failed", e);
    throw e;  // re-throw
}
```text
### ❌ Bad (Java)

```java
try {
    result = riskyOperation();
} catch (Exception e) {
    // empty catch block — swallowed!
}
````

## Enforcement

- **Pipeline**: Language-specific pattern linting in CI
  - Java: SonarQube rules
  - Python: pinned ruff rules `BLE001`, `S110`, `S112`
- Violations are blocking

## References

- Related: EG-COD-60 (Code is fully documented at every level)
