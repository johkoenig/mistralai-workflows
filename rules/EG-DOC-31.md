---
id: EG-DOC-31
title: Tables are compact
enforcement: pipeline
binding: MUST
last-change: 2.1.0
---

<!-- SPDX-License-Identifier: MIT -->

<!-- SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors -->

# Tables are compact

## Purpose

Classic Markdown cannot handle tables properly, so dedicated formats and linters are used; that is why tables have their own rule.

## Rule

- Table separator rows contain **no spaces**
- Table rows are **not aligned** — each row is only as long as necessary, so adding a row with long content does not require reflowing the other rows
- **Fenced examples are literals** — tables inside fenced code blocks are exempt from compaction and keep their authored form (see the bad example below)
- The desired behavior is produced by the pinned tooling, which runs in CI

## Examples

### ✅ Good

```markdown
| Name | Value |
|---|---|
| foo | bar |
| longer-name | even-longer-value |
```

### ❌ Bad

```markdown
| Name        | Value             |
|-------------|-------------------|
| foo         | bar               |
| longer-name | even-longer-value |
```

## Enforcement

- **Pipeline**: Pinned tooling runs in CI:

```bash
mdformat --wrap 160 --number <files>
python3 .github/workflows/tools/compact_tables.py <files>
npx --yes markdownlint-cli2@0.25.0 --config .markdownlint.yaml "**/*.md"
```

- Violations are blocking

## References

- Related: EG-DOC-30 (Markdown documents are formatted and uniform)
- Tool: `.github/workflows/tools/compact_tables.py`
