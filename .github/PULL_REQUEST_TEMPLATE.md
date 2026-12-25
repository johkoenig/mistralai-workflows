<!-- SPDX-License-Identifier: AGPL-3.0-only -->

<!-- SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors -->

# Pull request

## Summary

Closes #ISSUE_NUMBER (replace ISSUE_NUMBER with the issue this pull request resolves, EG-GIT-16)

<!-- Write for human readers: state the problem this PR solves, what changed at a
     high level, and how to verify the change. A reviewer who has not read the
     diff yet must be able to tell all three from this section alone.
     Only typo and link repairs may instead state "Trivial fix exception: <reason>"
     with the reason. -->

## Acceptance criteria

<!-- Copy or link the linked issue's acceptance criteria. Review implements these and nothing more or less. -->

## Verification evidence

<!-- Verification evidence per EG-DEV-50 and the repository conventions;
     the applied Engineering Guidelines version (v2.0.0) is pinned in .eg.yaml
     and tracked in issue #276. -->

- Required CI run links (EG-DEV-50):
- Checks not run or skipped, with reason:
- Failure classification and comparable base-branch evidence, if applicable:

## AI disclosure

- [ ] This PR contains AI-assisted code, documentation, or tests
- [ ] If yes: AI usage is declared here and commit trailers follow EG-GIT-21

## Checklist

- [ ] Repository-wide pre-push gates ran with pinned tooling (EG-CI-07)
- [ ] Tests added or updated where applicable
- [ ] Final diff reviewed after iterative fixes, including discarded or replaced approaches (EG-REV-14)
- [ ] Every confirmed review finding produced a durable preventive artifact (EG-REV-13)
- [ ] Documentation updated (English source, plus the `.de.md` mirror when user-facing)
- [ ] CHANGELOG.md and CHANGELOG.de.md carry an entry for every content PR
- [ ] No secrets, tokens, or personal data included
- [ ] Diagnostics use structured field selection and synthetic data; no raw logs, request data, cookies, or unredacted stack traces (EG-COD-08, EG-PRV-10)
- [ ] Commit messages follow Conventional Commits with mandatory scope and EG-GIT-21 AI attribution
- [ ] PR description is written for human readers: problem, high-level change, and verification are clear without reading the diff
