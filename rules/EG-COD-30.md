---
id: EG-COD-30
title: Input sides accept broad types
enforcement: review
binding: SHOULD
last-change: 2.0.0
---

<!-- SPDX-License-Identifier: MIT -->

<!-- SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors -->

# Input sides accept broad types

## Purpose

Broad input types decouple callers from concrete implementations. This follows the "be tolerant in what you accept" principle and increases flexibility.

## Rule

Input sides — parameters, constructor arguments, configuration — tend toward broad classes or interfaces rather than concrete implementations:

- Accept supertypes or superinterfaces when they exist and support all calls made with the datatype
- Prefer interfaces/abstract classes over concrete implementations for input parameters
- Where a datatype is used as input, check whether a broader type exists that supports all calls

## Examples

### ✅ Good (Java)

````java
// Accept interface, not concrete implementation
public void processData(Collection<String> data) {
    // ...
}
```text
### ❌ Bad (Java)

```java
// Too specific — couples caller to ArrayList
public void processData(ArrayList<String> data) {
    // ...
}
````

### ✅ Good (Python)

````python
from typing import Sequence

def process_items(items: Sequence[str]) -> None:
    # ...
```text
### ❌ Bad (Python)

```python
def process_items(items: list[str]) -> None:  # too narrow
    # ...
````

## Enforcement

- **Review**: Human review checks whether broader types could be accepted
- No automated pipeline check (context-dependent)

## References

- Related: EG-COD-31 (Return values use distinct types — the opposite direction)
