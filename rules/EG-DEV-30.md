---
id: EG-DEV-30
title: Pull requests reference issues unless explicitly exempt
enforcement: pipeline
binding: MUST
last-change: 2.1.0
---

<!-- SPDX-License-Identifier: MIT -->

<!-- SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors -->

# Pull requests reference issues unless explicitly exempt

## Purpose

Changes are bound to a discussed issue by default, which keeps them traceable.

## Rule

Pull requests reference the issue or issues they resolve, for example `Closes #42`, unless explicitly exempt. Issue traceability is the default; exemptions come
only from explicit metadata, never from body keywords:

- A pull request may resolve more than one issue.
- Pull requests opened by `dependabot[bot]` are exempt: their bodies link dependencies, not issues.
- A pull request carrying one of the labels `small-fix`, `release`, or `documentation` (case-insensitive) is exempt. The labels `trivial` and `docs` do not
  exempt a pull request.
- A note or reason in the pull request body is not an exemption mechanism; body keywords never exempt.

The exemption labels are declarations for the gate; the reviewer checks that they are used within their documented scope:

- `small-fix` is restricted to small, self-contained corrections such as typos, link repairs, and similarly limited fixes. It must not cover features,
  refactorings, dependency changes, or release mechanics.
- `release` is restricted to pull requests that exclusively bump versions or change release metadata such as changelog entries and generated release notes.
  Application code, tests, and workflow logic require an issue.
- `documentation` covers documentation-only changes.
- Misuse is corrected in review by adding an issue reference or removing the label.

## Examples

### ✅ Good

```text
Title: feat(api): add user registration endpoint
Body: Closes #42
```

```text
Title: fix: correct typo in README
Label: small-fix
```

```text
Title: chore(release): bump version to 2.0.1
Label: release
```

### ❌ Bad

```text
Title: feat: new feature
Body: (no issue reference)
```

```text
Title: fix: correct typo in README
Body: Trivial fix — typo correction. No issue needed.
(no issue reference, no exempt label: a body note does not exempt)
```

## Enforcement

- **Pipeline**: `.github/workflows/tools/check_pr_issue_ref.py` checks the pull request body in the `EG PR Metadata` workflow
  (`.github/workflows/eg-pr-metadata.yml`, job `pr-issue-ref`)
- The body must contain an issue reference unless the actor is `dependabot[bot]` or an exempt label is present
- Violations are blocking

## References

- Tool: `.github/workflows/tools/check_pr_issue_ref.py`
- Workflow: `.github/workflows/eg-pr-metadata.yml`
- Related: EG-DEV-31 (Issues and pull requests carry metadata)
