---
id: EG-LAW-11
title: Commentable files carry SPDX headers
enforcement: pipeline
binding: SHOULD
last-change: 2.1.0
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

Both tags must appear inside valid comments in the **leading comment block** — the first comment block after optional format metadata (shebang, encoding cookie,
frontmatter) and before any code, instruction or content. The license header precedes the copyright header; the two lines may be contiguous or separated by a
single blank line.

### Format matrix

| Format | Accepted comment syntax | Optional metadata before the leading comment block |
|---|---|---|
| `.py` | `#` line comments | Shebang and encoding cookie |
| `.sh`, `.bash` | `#` line comments | Shebang |
| `.yaml`, `.yml`, `.toml` | `#` line comments | None |
| `.mjs`, `.js`, `.cjs`, `.ts`, `.tsx` | `//` line comments or `/* ... */` block comments | Shebang where applicable |
| `Dockerfile`, `*.dockerfile`, `.gitignore`, `.dockerignore`, `.trivyignore`, `CODEOWNERS` | `#` line comments | None |
| `.editorconfig` | `#` or `;` line comments | None |
| `.md` | `<!-- ... -->` HTML comments | Optional frontmatter |
| `.mdx` | `<!-- ... -->` HTML comments or `{/* ... */}` MDX expression comments | Optional frontmatter |
| `.txt` | Exempt — plain text has no comment syntax | Not applicable |

Formats without comment syntax (for example `.json`, `.txt`) and the `LICENSE` file itself are exempt.

## Examples

### ✅ Good (Python)

```python
# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors
```

### ✅ Good (with blank line)

```python
# SPDX-License-Identifier: MIT

# SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors
```

### ✅ Good (Python with shebang and encoding cookie)

```python
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors
```

### ✅ Good (Markdown with frontmatter)

```markdown
---
id: EG-LAW-11
---

<!-- SPDX-License-Identifier: MIT -->

<!-- SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors -->
```

### ❌ Bad

```python
# Copyright 2026 John Doe  # missing SPDX format
# Licensed under MIT       # missing SPDX format
```

### ❌ Bad (headers after code)

```python
x = 1
# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors
```

### ❌ Bad (wrong comment style for the format)

```python
// SPDX-License-Identifier: MIT
// SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors
```

## Enforcement

- **Pipeline**: `.github/workflows/tools/check_spdx_headers.py` in CI
- Violations are blocking

## References

- Tool: `.github/workflows/tools/check_spdx_headers.py`
- Related: EG-LAW-10 (Every repository carries a LICENSE file)
- Related: EG-SEC-12 (Authorship appears only in allowed places)
