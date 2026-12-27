<!-- SPDX-License-Identifier: AGPL-3.0-only -->

<!-- SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors -->

# Release process (two-PR mainline flow)

This document describes how releases of this repository are made. It is the normative description for issue #311 and supersedes release flow v2 (issue #95):
there is no `release/*` branch, no RC commit and no `maint/*` branch anymore. The implementation lives in `.github/workflows/release-tag.yml` and
`.github/scripts/` (`prepare_release.py`, `bump_unreleased.py`, `release_tag.py`).

## The idea

A release consists of **two pull requests into `main`**, both carrying only version and changelog changes:

1. **The release PR** carries the final version `X.Y.Z` in all five `pyproject.toml` files and the changelog rollover (`## Unreleased` becomes
   `## [X.Y.Z] - YYYY-MM-DD` in the changelog). It is prepared locally with `prepare_release.py` and merged after green CI. The merge commit on `main` is the
   only commit that ever carries a final version.
2. **The release-tag workflow** fires on that merge and waits for the exact-head CI aggregates (`ci-gate` and `DEV-50: all checks are green before merge`). Only
   then does it create the annotated tag `vX.Y.Z` and the GitHub release, including the `sbom.spdx.json` SBOM asset, close the milestone and run a health check.
   All writes use the `RELEASE_TOKEN` owner PAT; `GITHUB_TOKEN` stays read-only.
3. **The next-dev PR** bumps all five `pyproject.toml` files to `X.Y.(Z+1).dev0` and creates a fresh empty `## Unreleased` section in the changelog. The
   release-tag workflow skips development versions and unchanged versions, so it never tags the bump.
4. **Hotfixes and rollback are new patch releases on `main`**. Tags are never rewritten or deleted, and no release branches are kept.

## The flow at a glance

```mermaid
flowchart TD
    A["prepare locally: prepare_release.py X.Y.Z - 5 pyprojects final + changelog rollover"] --> B["push a short-lived branch and open the release PR into main (label release)"]
    B --> C["CI green + human approval; auto-merge queued; merge into main"]
    C --> D["release-tag workflow: wait for ci-gate + EG aggregate on the exact merge commit"]
    D --> E["annotated tag vX.Y.Z + GitHub release with sbom.spdx.json + milestone close + health check"]
    E --> F["next-dev PR: bump_unreleased.py - X.Y.(Z+1).dev0 + fresh Unreleased into main"]
    F --> G["main carries the next .dev0 version; release-tag skips dev versions"]
```

## Preparing the release PR (local)

1. Fetch and branch from the current `origin/main` (for example `chore/release-v0-10-1`).
2. Run `python .github/scripts/prepare_release.py X.Y.Z`. It fails closed when the five pyprojects disagree on the current version, when the argument is not a
   plain `X.Y.Z`, when a changelog has no `## Unreleased` section, or when the released heading already exists. It sets the final version in all five pyprojects
   and rolls the changelog (empty categories stripped, link definition inserted in sorted order).
3. Commit **only** the five pyprojects and the changelog, push the branch, and open the PR into `main` with the label `release` (release PRs are exempt from the
   issue-reference rule, EG-DEV-30). Suggested title: `chore(release): prepare release vX.Y.Z`.
4. The full CI runs on the PR; `pr-enable-autocomplete.yaml` queues auto-merge. You still approve the PR - that approval plus green CI is the effective gate.

## The `release-tag` workflow (automatic after the merge)

Workflow `.github/workflows/release-tag.yml`, triggered by pushes to `main` that touch any of the five pyprojects or the changelog, plus `workflow_dispatch` for
manual recovery (inputs `tag` and `commit`).

- **Detect** reads the project version at the exact commit through the API. A development version (`.devN`) or a version unchanged against the previous main
  commit is skipped; a disagreeing workspace fails the run.
- **Wait for CI** polls the commit's check runs every 10 seconds (timeout 600 seconds) until the aggregate checks `ci-gate` and
  `DEV-50: all checks are green before merge` are `completed`/`success` on that exact commit. Any other conclusion aborts the release. The metadata aggregate
  `DEV-50: metadata checks are green before merge` runs only on pull-request events and is therefore not part of the push wait.
- **Finalize** (with `RELEASE_TOKEN`) validates: the same final version in all five pyprojects, exactly one dated `## [X.Y.Z]` heading in each changelog,
  non-empty release notes, and a version strictly newer than every other `vX.Y.Z` tag. An existing tag pointing at a different commit is an error - tags are
  never rewritten. It then creates the **annotated** tag, builds the SPDX SBOM with the pinned, sha256-verified `syft` binary, and creates the GitHub release
  **with the `sbom.spdx.json` asset in the same release-create call** (immutable releases reject later uploads). Finally it closes the milestone titled `X.Y.Z`
  and runs a health check (tag target, release asset, milestone state).
- The run is idempotent: an existing tag on the same commit and an existing release with its asset are verified and skipped, so a re-run from the Actions UI is
  safe.

## The next-dev PR (local)

After the release PR merged and the tag exists, branch from `main` again and run `python .github/scripts/bump_unreleased.py` (optionally with
`RELEASE_VERSION=X.Y.Z`). It inserts the fresh empty `## Unreleased` block (all six Keep a Changelog categories) above the released heading in the changelog and
sets `X.Y.(Z+1).dev0` in all five pyprojects. It is idempotent. Commit only those six files and open the PR into `main` with the label `release`. Merging it
puts the next development version on `main`; the release-tag workflow skips it.

## A release, step by step (the human part)

1. Make sure `main` is green. Choose the version from the dev base and the merged PRs: `feat` → minor, `breaking` → major, otherwise patch (the dev version
   `X.Y.(Z+1).dev0` suggests the patch `X.Y.(Z+1)`).
2. Prepare the release PR as described above, approve it after green CI, and merge it.
3. Watch the `release-tag` workflow: it waits for the merge commit's CI and then tags and publishes. The health check must pass.
4. Prepare and merge the next-dev PR. Done - `main` carries the next `.dev0` version.

## Hotfixes and rollback

- **Hotfix**: a normal patch release on `main` - the fix goes into the release PR together with `prepare_release.py X.Y.(Z+1)`. No `hotfix/*` branch and no tag
  of the old release is touched.
- **Rollback**: revert the unwanted change and ship it as a new patch release. Tags are never rewritten or deleted (tag ruleset).
- **Failed workflow run**: re-run it from the Actions UI (every stage is idempotent), or use **Run workflow** (`workflow_dispatch`) with an explicit `tag` and
  `commit` for a manual recovery run.

## One-time setup (work through this list once)

### 1. Repository settings

- [ ] **Settings → General → Pull requests**:
  - [ ] **Allow merge commits** — ON (exact wording; the `pr-enable-autocomplete.yaml` workflow merges with `--merge`)
  - [ ] **Allow auto-merge** — ON (the `pr-enable-autocomplete.yaml` workflow queues it)
  - [ ] **Automatically delete head branches** — ON (deletes the short-lived release and bump branches after their PRs merge)
- [ ] **Settings → Actions → General**:
  - [ ] "Allow GitHub Actions to create and approve pull requests" — **OFF** (least privilege; the release and bump PRs are opened by you)

### 2. Secret `RELEASE_TOKEN` (Settings → Secrets and variables → Actions)

- [ ] Create a **fine-grained PAT** for your user account, restricted to this repository. Under "Repository permissions" set:
  - [ ] **Metadata** — Read-only (required, cannot be changed)
  - [ ] **Contents** — Read and write (tags and releases)
  - [ ] **Issues** — Read and write (milestone close)
  - [ ] **Workflows** — Read and write (mandatory: tag pushes reference commits containing `.github/workflows/` files and are otherwise rejected with GH013)
  - [ ] **Pull requests** — not required anymore (no automated PR creation since flow v2 is replaced)
- [ ] Add it as a **repository secret** named `RELEASE_TOKEN`.
- [ ] The token belongs to the repo owner, so it matches the **admin bypass** of the tag ruleset below.

### 3. Rule sets (Settings → Rules → Rule sets)

- [ ] **Main branch** (unchanged): bypass **Repository admin**, target `main`, restrict deletions, require a pull request with 1 approval and Code-Owner review,
  require status checks `ci-gate`, `DEV-50: all checks are green before merge`, and `DEV-50: metadata checks are green before merge`, block force pushes.
- [ ] **Release tags** (unchanged): bypass **Repository admin**, target tags `v*`, restrict creations, updates and deletions, block force pushes - so only
  `RELEASE_TOKEN` can create tags and tags are immutable.
- [ ] **Release branches `release/*` and maint branches `maint/*`**: these rulesets are **removed** with this flow - no such branches exist anymore. The old
  `release/vX.Y.Z` branches can be deleted once the new flow is live.

### 4. CI wiring

- [ ] The productive area pipelines (`ci-pdf.yml`, `ci-odf.yml`, `ci-email.yml`, `ci-http.yml`, `ci-util.yml`, `ci-worker.yml`, `ci-packages.yml`,
  `ci-deployment.yml`, aggregated by `ci.yml` into `ci-gate`) and `eg.yml`
  (Engineering Guidelines pipeline) trigger on `pull_request` (all bases) and on pushes to `main`; `eg-pr-metadata.yml` triggers on pull-request metadata
  events, and `eg-issue-metadata.yaml` assists issue triage on `issues` events.
- [ ] The required status checks named in the main ruleset exist as check names: `ci-gate` (ci.yml), `DEV-50: all checks are green before merge` (eg.yml), and
  `DEV-50: metadata checks are green before merge` (eg-pr-metadata.yml) - each aggregate job needs every other job in its workflow and fails when any is not
  green. After every workflow change with aggregate jobs, compare the ruleset contexts against the actual check-run names via the API.
- [ ] `codeql.yml` runs the CodeQL analysis on every pull request and on pushes to `main`; the blocking alert gate is the `CodeQL alerts on the PR head` step
  inside `static-security` (eg.yml), which feeds the required `DEV-50: all checks are green before merge` aggregate, so the `Analyze (python)` check itself is
  informational unless the owner adds it to the main ruleset's required checks.

## Scripts (`.github/scripts/`)

| Script                     | Used by                   | Purpose                                                                 |
|--------------------------|-------------------------|-----------------------------------------------------------------------|
| `prepare_release.py X.Y.Z` | local, release PR branch  | final version in 5 pyprojects + changelog rollover                      |
| `bump_unreleased.py`       | local, next-dev PR branch | next dev version + fresh Unreleased (idempotent)                        |
| `release_tag.py`           | release-tag workflow      | `detect`, `wait-ci`, `finalize` (tag, release, SBOM, milestone, health) |

## Versioning rules

- One project version everywhere: root `pyproject.toml` + the four member pyprojects are only ever changed together.
- Between releases, `main` carries `X.Y.(Z+1).dev0` (PEP 440). The release merge commit is the only commit on `main` with a final `X.Y.Z`, and it is exactly the
  commit the annotated tag `vX.Y.Z` points to.
- The next release version is chosen by the human from the dev base plus the merged PR titles; `release_tag.py` validates the final version, the changelog
  rollover, and the tag precedence (a release is strictly newer than every other tag). Development versions are never tagged.
