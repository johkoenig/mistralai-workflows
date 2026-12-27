<!-- SPDX-License-Identifier: AGPL-3.0-only -->

<!-- SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors -->

# Trunk-based two-PR release flow with annotated tags

- Status: accepted
- Deciders: Johannes König (project owner)
- Date: 2026-12-27
- Technical Story: [#311](https://github.com/johkoenig/mistralai-workflows/issues/311)

## Context and Problem Statement

The previous release flow (issue #95) used `release/*` branches, RC commits and `maint/*` branches, which complicated the release process and created parallel
release lines. A simpler, trunk-based flow was needed where `main` is always releasable.

## Decision Outcome

Releases follow a trunk-based two-PR flow into `main`:

1. **The release PR** bumps the version in all five `pyproject.toml` files to the final `X.Y.Z`, turns `## Unreleased` into `## [X.Y.Z] - YYYY-MM-DD` in the
   changelog (stripping empty categories), and adds the version's link definition. It is prepared locally with `prepare_release.py X.Y.Z` and merged after green
   CI. The merge commit is the only commit carrying a final version.
2. The `release-tag` workflow waits for the exact-head `ci-gate` and `DEV-50: all checks are green before merge` checks on the merge commit and creates the
   annotated tag `vX.Y.Z` via `RELEASE_TOKEN`, the GitHub release with the `sbom.spdx.json` asset in the same release-create call (immutable releases),
   milestone close, and health check.
3. **The next-dev PR** bumps all five pyprojects to `X.Y.(Z+1).dev0` and creates a fresh `Unreleased` section via `bump_unreleased.py`.

Hotfixes and rollback are new patch releases on `main`. Tags are never rewritten and no release branches are kept.

## Consequences

- `main` is always releasable; between releases it carries a PEP 440 development version (`X.Y.(Z+1).dev0`).
- One project version everywhere: root `pyproject.toml` and the four member pyprojects are only ever updated together in one commit.
- No `release/*` branch, no RC commit and no `maint/*` branch exists.
- The normative description lives in [RELEASE.md](../../RELEASE.md).

## More Information

- Normative reference: [RELEASE.md](../../RELEASE.md), scripts in `.github/scripts/` (`prepare_release.py`, `bump_unreleased.py`, `release_tag.py`).
