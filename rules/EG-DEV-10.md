---
id: EG-DEV-10
title: Commit messages follow Conventional Commits
enforcement: pipeline
binding: MUST
last-change: 2.0.0
---

<!-- SPDX-License-Identifier: MIT -->

<!-- SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors -->

# Commit messages follow Conventional Commits

## Purpose

A uniform commit format makes history machine-readable, the basis for version bumps and the changelog.

## Rule

Commit messages follow [Conventional Commits 1.0.0](https://www.conventionalcommits.org/):

```text
<type>[optional scope]: <description>

[optional body]

[optional footer(s)]
```

- **Type**: `feat`, `fix`, `docs`, `style`, `refactor`, `test`, `chore`, etc.
- **Scope**: Optional, describes the affected area (mandatory in this repository)
- **Description**: Short summary in imperative mood
- **Body**: Optional, longer explanation
- **Footer**: Breaking changes, issue references, etc.

Repository-specific details — mandatory scope, allowed types, subject and body form — are pinned in the commit-lint config.

## Examples

### ✅ Good

```text
feat(api): add user registration endpoint

fix(auth): resolve token expiration issue

docs(readme): update installation instructions
```

### ❌ Bad

```text
added new stuff
fix bug
WIP
```

## Enforcement

- **Pipeline**: Commit-lint check in CI (configuration pinned in repository)
- Violations are blocking

## References

- External: [Conventional Commits](https://www.conventionalcommits.org/)
- Related: EG-DEV-11 (Versions follow Semantic Versioning)
- Related: EG-DEV-40 (AI involvement is disclosed and has a human operator)
