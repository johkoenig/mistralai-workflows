---
id: EG-DEV-21
title: Branches are prefixed, lowercase, and deleted on merge
enforcement: pipeline
binding: MUST
last-change: 2.1.0
---

<!-- SPDX-License-Identifier: MIT -->

<!-- SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors -->

# Branches are prefixed, lowercase, and deleted on merge

## Purpose

Uniform names make branches findable; delete-on-merge keeps the repository clean.

## Rule

Branch names are lowercase and carry a prefix:

- **Allowed prefixes**: Any prefix except a small forbidden list
- **Forbidden**: `feat` (must be `feature`), `bugfix` (must be `fix`)
- **Dependabot branches** keep their native generated names (e.g., `dependabot/github_actions/actions/checkout-7.0.1`)
- **Delete-on-merge** is enabled as a repository setting: when a pull request is merged, its branch is deleted automatically

## Examples

### ✅ Good

```text
feature/user-authentication
fix/null-pointer-exception
docs/update-readme
chore/update-dependencies
```

### ❌ Bad

```text
feat/new-feature        # should be "feature/"
bugfix/login-issue      # should be "fix/"
Feature/uppercase       # must be lowercase
```

## Enforcement

- **Pipeline**: `.github/workflows/tools/check_branch_name.py` validates branch names only
- **Repository setting**: delete-on-merge is enabled and verified by the repository owner as a repository setting; the pipeline does not verify it
- Violations are blocking

## References

- Tool: `.github/workflows/tools/check_branch_name.py`
