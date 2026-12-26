---
id: EG-COD-13
title: Existing code is reused whenever possible
enforcement: review
binding: SHOULD
last-change: 2.0.0
---

<!-- SPDX-License-Identifier: MIT -->

<!-- SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors -->

# Existing code is reused whenever possible

## Purpose

Reused code is already tested and understood; new code carries risk. Reuse reduces duplication and maintenance burden.

## Rule

Before writing new code, existing code is reused whenever possible, in this priority order:

1. **Existing internal code** — code within the same repository or module
2. **Existing framework/library code** — code from the underlying framework or library
3. **Base library code** — standard library of the programming language

Only when none of these options fits, new code is written.

## Examples

### ✅ Good

````python
# Reuse existing internal utility
from myproject.utils import format_date
```text
```java
// Reuse framework code
import org.apache.commons.lang3.StringUtils;
````

### ❌ Bad

````python
# Reinventing the wheel
def format_date(date):
    return date.strftime("%Y-%m-%d")  # why not use existing utility?
```text
## Enforcement

- **Review**: Human review checks whether existing code could be reused
- No automated pipeline check (context-dependent)

## References

- Related: EG-COD-12 (Names are descriptive and consistent)
````
