---
id: EG-DEV-30
title: Every pull request references an issue
enforcement: pipeline
binding: SHOULD
last-change: 2.0.0
---

<!-- SPDX-License-Identifier: MIT -->

<!-- SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors -->

# Every pull request references an issue

## Purpose

Every change is bound to a discussed issue, which keeps it traceable.

## Rule

Every pull request references the issue or issues it resolves, for example `Closes #42`:

- A pull request may resolve more than one issue
- Few exceptions exist for trivial fixes that cannot reasonably be discussed first (for example typos)
- Such a pull request is marked as trivial in the pull request (label or note in body) and the reason is stated

## Examples

### ✅ Good

```text
Title: feat(api): add user registration endpoint
Body: Closes #42
```

```text
Title: fix: correct typo in README
Body: Trivial fix — typo correction. No issue needed.
Label: trivial
```

### ❌ Bad

```text
Title: feat: new feature
Body: (no issue reference)
```

## Enforcement

- **Pipeline**: `.github/workflows/tools/check_pr_issue_ref.py` checks pull-request body
- The body must contain an issue reference
- Pull requests opened by dependabot are exempt
- Violations are blocking

## References

- Tool: `.github/workflows/tools/check_pr_issue_ref.py`
- Related: EG-DEV-31 (Issues carry type and area metadata)
