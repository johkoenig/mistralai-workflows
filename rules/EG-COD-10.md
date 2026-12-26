---
id: EG-COD-10
title: Code is organized in clear layers
enforcement: pipeline
binding: MUST
last-change: 2.0.0
---

<!-- SPDX-License-Identifier: MIT -->

<!-- SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors -->

# Code is organized in clear layers

## Purpose

Clear layers make responsibilities explicit and individually testable. They prevent circular dependencies and make the codebase navigable.

## Rule

Code is organized in clear layers:

- A **base layer** (for example calculation functions, data access) has no dependencies on upper layers
- Layers above aggregate the layers below them
- Each layer has a single, well-defined responsibility
- Dependencies flow only downward (upper layers depend on lower layers, never vice versa)

## Examples

### ✅ Good

```text
Presentation Layer → Business Logic Layer → Data Access Layer
```

Each layer depends only on the layer below it.

### ❌ Bad

```text
Layer A ↔ Layer B  (circular dependency)
```

Layers that depend on each other bidirectionally.

## Enforcement

- **Pipeline**: Language-specific architecture tests in CI (for Java: ArchUnit tests)
- The concrete test framework follows the language or framework in use
- Violations are blocking

## References

- Related: EG-COD-50 (Tests are scoped to their own unit's responsibility)
