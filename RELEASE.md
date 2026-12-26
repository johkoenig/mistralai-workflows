<!-- SPDX-License-Identifier: AGPL-3.0-only -->

<!-- SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors -->

# Release process (release flow v2)

This document describes how releases of this repository are made. Read it if you are triggering a release for the first time, or if you want to understand what
the `release-invoke` / `release-finalize` workflows do. It is the normative description for issue #95; the implementation lives in
`.github/workflows/release-invoke.yml`, `.github/workflows/release-finalize.yml` and `.github/scripts/`.

## The idea

A release is **not** a commit on `main`. Instead:

1. **main always carries only a development version** (`X.Y.(Z+1).dev0` in all five `pyproject.toml` files). The `## Unreleased` section in both changelogs is
   empty only right after the bump to the next dev version; afterwards it collects the entries until the next release. A final or release-candidate version
   never lands on main.
2. **A finished release lives on its own branch `release/vX.Y.Z`** (kept forever): the pyprojects there carry the final version `X.Y.Z`, the branch is locked by
   a ruleset, the annotated tag `vX.Y.Z` points at its final commit, and the GitHub release (with the `sbom.spdx.json` SBOM asset) is linked from the tag.
3. **Starting a release opens two PRs in parallel**: PR #A finalizes the release branch, PR #B bumps main to the next dev version. You approve both; everything
   else is automatic.
4. **While a release is in its RC phase** (pyproject version `X.Y.ZrcN`), the release branch accepts no direct commits. Fixes go in as PRs against
   `release/vX.Y.Z` and are automatically rebased into both PRs (see below) - so main gets them via PR #B and no separate cherry-pick is needed.
5. **There is no rollback.** An initiated release can never be withdrawn. If it is never finalized, the release branch is simply discarded; if the bump PR
   already merged, that version becomes a "ghost version" and is never released. Rollback is always a new patch release; tags are never rewritten or deleted.

## The flow at a glance

Colors/shapes in the diagram: **blue stadium = pipeline step**, **green = branch**, **yellow stadium = pull request**, **red = automatic follow-up action**,
**purple = result**.

```mermaid
flowchart TD
    classDef pipeline fill:#dbeafe,stroke:#2563eb,stroke-width:2px,color:#1e3a8a
    classDef branch fill:#dcfce7,stroke:#16a34a,color:#14532d
    classDef pr fill:#fef9c3,stroke:#ca8a04,color:#713f12
    classDef action fill:#ffe4e6,stroke:#e11d48,color:#881337
    classDef result fill:#ede9fe,stroke:#7c3aed,color:#4c1d95

    D(["release-invoke: manual dispatch (bump=auto)"]):::pipeline --> G{"guards pass? commits on main since last bump, main CI green, tag absent, RELEASE_TOKEN present, no open release PR/branch"}:::pipeline
    G -->|yes| V["compute vX.Y.Z from the pyproject dev version + merged PR titles since the last bump"]:::pipeline
    G -->|no| STOP(["abort with reasons - nothing happens"]):::pipeline
    V --> R["branch release/vX.Y.Z - commit 1: changelog to [X.Y.Z], 5 pyprojects to X.Y.Zrc1"]:::branch
    R --> F["branch maint/finalize-vX.Y.Z - commit 2: pyprojects rc1 to X.Y.Z"]:::branch
    F --> PRA(["PR #A: finalize -> release/vX.Y.Z (you approve; auto-merge queued)"]):::pr
    F --> B["branch maint/bump-to-vX.Y.Z - commit 3: pyprojects to X.Y.(Z+1).dev0, fresh Unreleased"]:::branch
    B --> PRB(["PR #B: bump -> main (you approve; auto-merge queued; head branch auto-deleted)"]):::pr
    R -->|"push while rc: RC fix merged via PR"| REB["release-finalize / rebase-chain: finalize rebased onto release tip, bump onto new finalize tip (only while PR #B is open; otherwise the fix must be cherry-picked to main manually)"]:::action
    REB --> PRA
    REB --> PRB
    PRA -->|"merge pushes the final-version commit"| FIN["release-finalize / finalize: annotated tag vX.Y.Z + GitHub release WITH sbom.spdx.json in the same create call + milestone close + health check"]:::action
    PRB -->|"merge"| MAIN(["main: X.Y.(Z+1).dev0 + empty Unreleased"]):::result
```

## The two pipelines

### `release-invoke` — the manual start

Workflow `.github/workflows/release-invoke.yml`, triggered only by **workflow_dispatch** (Run workflow). One short job (no polling, no waiting): it runs the
guards, computes the version, creates the three branches with their commits, and opens the two PRs. Then it exits. Details:

- **Guards** (`.github/scripts/release_guards.py`, fail-closed, each with a clear reason):
  - there are commits on `main` since the last bump (nothing to release otherwise; the `## Unreleased` section is deliberately not the criterion - a release can
    also consist only of dependency updates, which never land in the changelog)
  - the latest `ci.yml` run on `main` is green - if it is still running, the guard waits (bounded, `MAX_CI_WAIT_S` = 600 s), so dispatching right after a merge
    is fine
  - tag `v<computed>` does not exist yet
  - repo secret `RELEASE_TOKEN` is set (presence only, never printed)
  - no open PR labeled `release` and no existing `release/v<computed>` branch (idempotent: re-dispatching just reports what to approve)
- **Version**: computed from the dev version in the five `pyproject.toml` files on main (`X.Y.(Z+1).dev0` → patch `X.Y.(Z+1)`, minor `X.(Y+1).0`, major
  `(X+1).0.0`), with the bump type taken from the merged PR titles since the last bump commit (`feat` with or without a scope → minor, `breaking` → major,
  otherwise patch); the `bump` input overrides. An aborted (ghost) release is skipped automatically because its bump PR already moved the dev version past the
  never-released number. The merged PR titles are collected after the last `chore(release): bump to vX.Y.(Z+1).dev0` commit on main (the commit PR #B leaves
  right after a release; older bump commits without the scope are still recognized); before the first v2 release, after the last tag reachable from main. Tags
  are NOT the version source - release tags point at `release/vX.Y.Z`, which is never merged into main, so `git describe` from main cannot see the newest tag
  (issue #142); the highest repo-wide tag is only used for a fail-closed consistency check (computed next must be newer) and for the "already exists" guards.
- **Branches + commits**, each with a diff whitelist so a pipeline bug cannot smuggle code into a release:
  - `release/vX.Y.Z` — commit 1 `chore(release): prepare release vX.Y.Z (rc1)`: `prepare_release.py X.Y.Z --rc 1` → changelog `## Unreleased` becomes
    `## [X.Y.Z] - <date>` in both changelogs (empty categories stripped, link definition added), all 5 pyprojects → `X.Y.Zrc1`. Allowed files: 5 pyprojects + 2
    changelogs.
  - `maint/finalize-vX.Y.Z` — commit 2 `chore(release): finalize release vX.Y.Z`: `finalize_release.py X.Y.Z` → pyprojects rc1 → `X.Y.Z`. Allowed: 5 pyprojects
    only. Opens **PR #A** (base `release/vX.Y.Z`, label `release`).
  - `maint/bump-to-vX.Y.Z` (from the finalize tip) — commit 3 `chore(release): bump to vX.Y.(Z+1).dev0`: `bump_unreleased.py` → pyprojects → next dev version,
    fresh empty `## Unreleased` (all six categories) in both changelogs. Allowed: 5 pyprojects + 2 changelogs. Opens **PR #B** (base `main`, label `release`).
- All git pushes and both PR creations authenticate with `RELEASE_TOKEN` via an `http.extraHeader` `Authorization: Basic …` header - the token is never embedded
  in a URL, never printed.

### `release-finalize` — the automatic follow-up

Workflow `.github/workflows/release-finalize.yml`, triggered by **every push to `release/*`**. No polling anywhere; the push event is the trigger.

- Job `detect` reads the project version from the root `pyproject.toml` at the pushed commit and classifies the phase: `X.Y.ZrcN` → **rc**, plain `X.Y.Z` →
  **final**.
- Job `rebase-chain` (rc phase): an RC fix was merged onto `release/vX.Y.Z` via PR. `release_rebase.py` rebases `maint/finalize-vX.Y.Z` onto the new release tip
  and pushes with `--force-with-lease` (PR #A updates itself), then rebases `maint/bump-to-vX.Y.Z` onto the new finalize tip - **but only while PR #B is still
  open**; if #B is already merged, the script logs that the fix must be cherry-picked to main manually. Rebase conflicts abort cleanly with an error (RC fixes
  must not touch the pyproject version lines).
- Job `finalize` (final phase - arrives via the merge of PR #A): idempotent.
  1. Push the annotated tag `vX.Y.Z` (`git tag -a`, git identity set, `RELEASE_TOKEN` via `http.extraHeader`; skipped if the tag already exists). The tag
     ruleset allows this only through the admin bypass, which is why the token must belong to the repo owner.
  2. Generate the SPDX SBOM with a pinned, sha256-verified `syft` binary.
  3. Extract the release notes from the `## [X.Y.Z]` changelog section.
  4. Create the GitHub release **with the `sbom.spdx.json` asset in the same `gh release create` call** - immutable releases reject later asset uploads, so the
     asset must be attached at creation time.
  5. Close the milestone titled `X.Y.Z`.
  6. Health check: tag exists, release has the SBOM asset, milestone closed; fails loudly (`::error::` + non-zero exit) on any gap, so a re-run is visible and
     safe.

Both PRs (#A and #B) run the full CI quality gate (`ci.yml` fires on every `pull_request`), and `pr-enable-autocomplete.yaml` queues auto-merge automatically
for bases `main` and `release/*`. Auto-merge is only a queue: it cannot approve, so **you still approve each PR** - that approval plus green CI is the effective
gate.

## Branches and PRs

| Name                    | Purpose                                                                                             | Lifecycle                                       |
|-----------------------|---------------------------------------------------------------------------------------------------|-----------------------------------------------|
| `main`                  | development; always a `.dev0` version                                                               | protected by the main ruleset (PR required)     |
| `release/vX.Y.Z`        | the release: rc1 after commit 1, final `X.Y.Z` after PR #A merges; tag + GitHub release hang off it | kept forever, locked by the `release/*` ruleset |
| `maint/finalize-vX.Y.Z` | technical branch for commit 2 / PR #A                                                               | auto-deleted after PR #A merges (repo setting)  |
| `maint/bump-to-vX.Y.Z`  | technical branch for commit 3 / PR #B                                                               | auto-deleted after PR #B merges (repo setting)  |

## A release, step by step (the human part)

1. Make sure main is green and has commits since the last bump.
2. Run workflow **release-invoke** (Actions → release-invoke → Run workflow; `bump` defaults to `auto`).
3. The run creates the three branches and opens **PR #A** and **PR #B**. Review them (the diffs are whitelisted to version/changelog files only).
4. Approve **PR #A** and **PR #B**. Auto-merge (queued automatically) merges them once CI is green.
5. Merging PR #A triggers `release-finalize`: tag, GitHub release + SBOM, milestone, health. Merging PR #B puts the next `.dev0` on main.

That is all. If a workflow run fails, re-run it from the Actions UI - every stage is idempotent (existing branch / open PR / tag / release are detected and
skipped).

## RC fixes, hotfixes, ghost versions

- **RC fix** (release started, not yet finalized): open a PR against `release/vX.Y.Z`. Its merge triggers the rebase chain, which carries the fix into PR #A and
  (while open) PR #B - main gets it via PR #B, no manual cherry-pick. If PR #B is already merged, cherry-pick the fix to main yourself.
- **Hotfix after a release**: branch `hotfix/X.Y.(Z+1)` from tag `vX.Y.Z`, fix, PR to main; or start a new release via release-invoke with `bump=patch`.
- **Ghost version**: a release that was initiated but never finalized - discard the release branch; the version stays unreleased because main was already bumped
  past it.

## One-time setup (work through this list once)

### 1. Repository settings

- [ ] **Settings → General → Pull requests**:
  - [ ] **Allow merge commits** — ON (exact wording; the `pr-enable-autocomplete.yaml` workflow merges with `--merge`)
  - [ ] **Allow auto-merge** — ON (the `pr-enable-autocomplete.yaml` workflow queues it)
  - [ ] **Automatically delete head branches** — ON (deletes `maint/*` after their PRs merge; `release/*` branches are base branches and are never auto-deleted)
- [ ] **Settings → Actions → General**:
  - [ ] "Allow GitHub Actions to create and approve pull requests" — **OFF** (least privilege; PRs and tags are created with `RELEASE_TOKEN`)

### 2. Secret `RELEASE_TOKEN` (Settings → Secrets and variables → Actions)

- [ ] Create a **fine-grained PAT** for your user account, restricted to this repository. Under "Repository permissions" set (order and wording as listed in the
  backend):
  - [ ] **Metadata** — Read-only (required, cannot be changed)
  - [ ] **Contents** — Read and write
  - [ ] **Issues** — Read and write
  - [ ] **Pull requests** — Read and write
  - [ ] **Workflows** — Read and write (mandatory: tag pushes reference commits containing `.github/workflows/` files and are otherwise rejected with GH013)
- [ ] Add it as a **repository secret** named `RELEASE_TOKEN`.
- [ ] The token belongs to the repo owner, so it matches the **admin bypass** of the tag/branch rulesets below.

### 3. Rule sets (Settings → Rules → Rule sets — "New ruleset"; rule names and order as listed in the backend)

- [ ] **Main branch**:
  - [ ] bypass list: **Repository admin**, "Always allow"
  - [ ] target branches: `main`
  - [ ] **Restrict deletions** — ON
  - [ ] **Require a pull request before merging** — ON:
    - [ ] **Required approvals**: 1
    - [ ] **Require review from Code Owners** — ON (`CODEOWNERS` = repo owner; direct pushes to main are rejected: "Changes must be made through a pull
      request")
  - [ ] **Require status checks to pass before merging** — ON:
    - [ ] **Require branches to be up to date before merging** — ON (open decision on `main`, tracked in issue #276)
    - [ ] required checks: exactly three — `ci-gate` (ci.yml, productive pipeline), `eg` (eg.yml, Engineering Guidelines pipeline), and
      `DEV-50: metadata checks are green before merge` (eg-pr-metadata.yml), each the aggregate job that fails when any other job in its workflow is not green;
      all other jobs are informational
  - [ ] **Block force pushes** — ON
- [ ] **Release tags**:
  - [ ] bypass list: **Repository admin**, "Always allow" (so `RELEASE_TOKEN` can create tags, `GITHUB_TOKEN` cannot)
  - [ ] target tags: `v*` (without the `refs/tags/` prefix)
  - [ ] **Restrict creations** — ON
  - [ ] **Restrict updates** — ON
  - [ ] **Restrict deletions** — ON
  - [ ] **Block force pushes** — ON
- [ ] **Release branches**:
  - [ ] bypass list: **Repository admin**, "Always allow" (lets the pipeline create the branch and push commit 1 and the RC fixes' merge commits)
  - [ ] target branches: `release/*` (without the `refs/heads/` prefix)
  - [ ] **Restrict updates** — ON (pipeline via admin bypass, humans via PRs)
  - [ ] **Restrict deletions** — ON
  - [ ] **Require a pull request before merging** — ON:
    - [ ] **Required approvals**: 1
    - [ ] **Require review from Code Owners** — ON
    - [ ] **Allowed merge methods**: only **Allow merge commits** (the autocomplete workflow merges with `--merge`)
  - [ ] **Require status checks to pass before merging** — ON, exactly three checks:
    - [ ] `ci-gate` (ci.yml), `eg` (eg.yml), and `DEV-50: metadata checks are green before merge` (eg-pr-metadata.yml) — the aggregate jobs that fail when any
      other job in their workflow is not green; all other jobs are informational
  - [ ] **Block force pushes** — ON
- [ ] **Maint branches**:
  - [ ] bypass list: **Repository admin**, "Always allow" (the pipeline pushes/force-pushes these)
  - [ ] target branches: `maint/*` (without the `refs/heads/` prefix)
  - [ ] **Restrict updates** — ON
  - [ ] **Restrict deletions** — ON
  - [ ] **Block force pushes** — ON

### 4. CI wiring

- [ ] `ci.yml` (productive pipeline) and `eg.yml` (Engineering Guidelines pipeline) trigger on `pull_request` (all bases) and on pushes to `main`;
  `eg-pr-metadata.yml` triggers on pull-request metadata events, and `eg-issue-metadata.yaml` assists issue triage on `issues` events
- [ ] `codeql.yml` triggers on `pull_request` for bases `main` and `release/*` and on pushes to `main`
- [ ] the required status checks named in the rule sets above exist as check names:
  - [ ] `ci-gate` (ci.yml), `eg` (eg.yml), and `DEV-50: metadata checks are green before merge` (eg-pr-metadata.yml) — each aggregate job needs every other job
    in its workflow and fails when any is not green
- [ ] `codeql.yml` still runs the CodeQL analysis on every pull request; the blocking alert gate is the `CodeQL alerts on the PR head` step inside
  `static-security` (eg.yml), so the `Analyze (python)` check itself is informational

## Scripts (`.github/scripts/`)

| Script                            | Used by                         | Purpose                                                                 |
|---------------------------------|-------------------------------|-----------------------------------------------------------------------|
| `release_guards.py`               | release-invoke                  | preflight guards (pure functions where possible)                        |
| `prepare_release.py X.Y.Z --rc N` | release-invoke, commit 1        | changelog rollover to final heading + pyprojects to `X.Y.ZrcN`          |
| `finalize_release.py X.Y.Z`       | release-invoke, commit 2        | pyprojects rc → final (idempotent)                                      |
| `bump_unreleased.py`              | release-invoke, commit 3        | next dev version + fresh Unreleased (idempotent)                        |
| `release_finalize.py`             | release-finalize                | `detect` (rc/final), `notes` (changelog section), `milestone`, `health` |
| `release_rebase.py`               | release-finalize (rebase-chain) | rebases the flow branches onto RC fixes                                 |

## Versioning rules

- One project version everywhere: root `pyproject.toml` + the four member pyprojects are only ever changed together.
- Between releases, main carries `X.Y.(Z+1).dev0` (PEP 440).
- The release branch goes `X.Y.Zrc1` (commit 1) → `X.Y.Z` (commit 2, via PR #A); main never leaves `.dev0` (PR #B bumps it).
- The next release version is always read from the pyproject dev version on main (`X.Y.(Z+1).dev0`), combined with the bump type from the merged PR titles since
  the last bump commit on main. Afterwards the existence of tag `v<next>` and branch `release/v<next>` is checked (guards), so an already-existing release is
  never re-created. `git describe` is never used: release tags are not reachable from main.
