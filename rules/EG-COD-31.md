---
id: EG-COD-31
title: Return values use distinct types
enforcement: pipeline
binding: MUST
last-change: 2.0.0
---

<!-- SPDX-License-Identifier: MIT -->

<!-- SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors -->

# Return values use distinct types

## Purpose

Distinct return types make APIs predictable and machine-checkable. They improve type safety and self-documentation.

## Rule

Output sides use distinct, defined types rather than generic ones:

- Whenever a more specific datatype is available, it is used
- Generic types like `Object` (Java), `Any` (Python) are never return values (unless truly unavoidable)
- Return values are as specific as possible
- Exceptions are return values and must be distinct, specific exception classes

## Examples

### ✅ Good (Java)

````java
public String getUserName(Long id) {  // specific type
    // ...
}

public Optional<User> findUser(String email) {  // specific, expresses absence
    // ...
}
```text
### ❌ Bad (Java)

```java
public Object getUserData(String id) {  // too generic
    // ...
}
````

### ✅ Good (Python)

````python
def get_user(user_id: int) -> User | None:
    # ...
```text
### ❌ Bad (Python)

```python
def get_user(user_id: int) -> Any:  # too generic
    # ...
````

## Enforcement

- **Pipeline**: Language-specific check runs in CI in the opposite direction of EG-COD-30
- Looks for a more precise or narrowed type that fulfills the rule
- Violations are blocking

## References

- Related: EG-COD-30 (Input sides accept broad types)
- Related: EG-COD-20 (Strict typing is enforced)
