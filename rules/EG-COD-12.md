---
id: EG-COD-12
title: Names are descriptive and consistent
enforcement: review
binding: SHOULD
last-change: 2.0.0
---

<!-- SPDX-License-Identifier: MIT -->

<!-- SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors -->

# Names are descriptive and consistent

## Purpose

Descriptive, consistent names replace additional documentation. They make code self-explanatory and reduce the need for comments.

## Rule

Names are descriptive and used consistently across the whole software:

- **Variables, methods, classes** carry descriptive names that express their purpose
- **Established domain abbreviations** may be used (for example `v` for velocity, `id` for identifier)
- **Consistency**: the same concept is named the same way everywhere
- **No abbreviations** unless they are established in the domain

## Examples

### ✅ Good

````python
# Descriptive and consistent
velocity = calculate_velocity(distance, time)
user_id = get_user_id(username)
```text
```java
// Established domain abbreviation
double v = calculateVelocity(double distance, double time);
````

### ❌ Bad

````python
# Unclear, inconsistent
d = calculate(x, y)  # what is d? what are x and y?
uid = get_uid(un)    # inconsistent with user_id elsewhere
```text
## Enforcement

- **Review**: Human review checks naming quality and consistency
- No automated pipeline check (subjective)

## References

- Related: EG-COD-60 (Code is fully documented at every level)
````
