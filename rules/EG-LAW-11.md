---
id: EG-LAW-11
title: Commentable files carry SPDX headers
enforcement: pipeline
binding: SHOULD
last-change: 2.0.0
---

<!-- SPDX-License-Identifier: MIT -->

<!-- SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors -->

# Commentable files carry SPDX headers

## Purpose

License and copyright holder are visible per file and machine-checkable.

## Rule

Every file whose format supports comments carries **two SPDX headers** naming:

1. The repository's license
2. The copyright holder

The two header lines may be contiguous or separated by a single blank line; both forms are accepted. Formats without comment syntax and the `LICENSE` file
itself are exempt.

## Examples

### ✅ Good (Python)

````python
# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors
```text
### ✅ Good (with blank line)

```python
# SPDX-License-Identifier: MIT

# SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors
````

### ❌ Bad

````python
# Copyright 2026 John Doe  # missing SPDX format
# Licensed under MIT       # missing SPDX format
```text
## Enforcement

- **Pipeline**: `.github/workflows/tools/check_spdx_headers.py` in CI
- Violations are blocking

## References

- Tool: `.github/workflows/tools/check_spdx_headers.py`
- Related: EG-LAW-10 (Every repository carries a LICENSE file)
- Related: EG-SEC-12 (Authorship appears only in allowed places)
````
