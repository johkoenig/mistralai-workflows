---
id: EG-SEC-11
title: Only synthetic data is used
enforcement: review
binding: SHOULD
last-change: 2.0.0
---

<!-- SPDX-License-Identifier: MIT -->

<!-- SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors -->

# Only synthetic data is used

## Purpose

No real data enters the project; privacy by design, including AI-generated content.

## Rule

Only **synthetic data** is used:

- No real **personal data**, real names, real email addresses, or real file names
- Applies at **any level**: code, tests, logs, configuration, documentation, commit messages, or issue and pull request texts
- This applies in particular to **AI-generated content**
- **Exempt**: Authorship information and AI-attribution trailers (EG-SEC-12, EG-DEV-40)

## Examples

### ✅ Good

````python
# Synthetic test data
user = {"name": "Test User", "email": "test@example.com"}
```text
### ❌ Bad

```python
# Real personal data
user = {"name": "John Doe", "email": "john.doe@company.com"}
````

## Enforcement

- **Review**: Human review checks for real data
- No automated pipeline check (semantic, context-dependent)

## References

- Related: EG-SEC-10 (Secrets are provided only via secured channels)
- Related: EG-SEC-12 (Authorship appears only in allowed places)
