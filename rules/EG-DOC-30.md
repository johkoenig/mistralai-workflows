---
id: EG-DOC-30
title: Markdown documents are formatted and uniform
enforcement: pipeline
binding: MUST
last-change: 2.0.0
---

<!-- SPDX-License-Identifier: MIT -->

<!-- SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors -->

# Markdown documents are formatted and uniform

## Purpose

This keeps changes atomic because formatting is always enforced. Uniform formatting reduces diff noise.

## Rule

Markdown documents in the repository are formatted and uniform:

- Ordered lists are numbered **sequentially** (1, 2, 3, …), not with every item numbered 1
- It does not matter whether a deterministic formatter or the AI formats them — what matters is that formatted documents land in the repo
- The style is defined precisely enough that rendering a document repeatably produces the same document

## Enforcement

- **Pipeline**: Pinned formatter `mdformat` and linter `markdownlint-cli2` check the result in CI
- Configuration: `.mdformat.toml` and `.markdownlint.yaml`
- Violations are blocking

## References

- Related: EG-DOC-31 (Tables are compact)
- Config: `.mdformat.toml`, `.markdownlint.yaml`
