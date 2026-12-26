---
id: EG-COD-11
title: Projects follow the standard layout of their framework or language
enforcement: pipeline
binding: MUST
last-change: 2.0.0
---

<!-- SPDX-License-Identifier: MIT -->

<!-- SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors -->

# Projects follow the standard layout of their framework or language

## Purpose

Standard layouts are understood by tools and humans without convention overhead. They reduce onboarding time and make projects predictable.

## Rule

The project layout follows the standard structure of the framework or programming language in use:

- **Python**: `src/` or flat layout, `tests/` at root, `pyproject.toml` or `setup.py`
- **Java**: `src/main/java/`, `src/test/java/`, Maven or Gradle standard layout
- **JavaScript/TypeScript**: `src/`, `test/` or `__tests__/`, `package.json`
- **Go**: Flat layout with `cmd/`, `internal/`, `pkg/`

Deviations from the standard layout require a documented rationale.

## Examples

### ✅ Good (Python)

```text
myproject/
├── src/
│   └── mymodule/
├── tests/
├── pyproject.toml
└── README.md
```

### ✅ Good (Java/Maven)

```text
myproject/
├── src/
│   ├── main/java/
│   └── test/java/
├── pom.xml
└── README.md
```

### ❌ Bad

```text
myproject/
├── code/
│   └── stuff/
├── my_tests/
└── config.xml  # wrong build file for the ecosystem
```

## Enforcement

- **Pipeline**: Repository-contract check (`tests/test_repository_contracts.py`)
- For this repository: verifies the pipeline-tools layout (`.github/workflows/tools/` exists, tool modules have matching tests in `tests/`)
- Violations are blocking

## References

- Related: EG-COD-10 (Code is organized in clear layers)
