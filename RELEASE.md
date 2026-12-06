# Release process (release flow v2)

Final concept for issue #95, agreed in chat on 2026-12-07. This file is the normative
description; the pipelines are `.github/workflows/release-invoke.yml` (manual start) and
`.github/workflows/release-finalize.yml` (push events on `release/*`).

## Invariants

1. **main always carries only a development version** (`X.Y.(Z+1).dev0` in all five
   `pyproject.toml` files + a fresh empty `## Unreleased` in both changelogs). A final or
   rc version never lands on main.
2. **A finished release lives exclusively on its release branch `release/vX.Y.Z`**: the
   pyprojects carry the final version `X.Y.Z`, the branch is locked by a ruleset (forever),
   the annotated tag `vX.Y.Z` points at its final commit, and the GitHub release (with
   `sbom.spdx.json`) is linked from it. Release branches are kept forever - they are the
   only place holding a final version.
3. **Each triggered release produces two parallel PRs**: #A `release-flow/finalize-vX.Y.Z`
   → `release/vX.Y.Z` and #B `release-flow/bump-to-vX.Y.Z` → main (next dev version).
   #B is usually approved quickly.
4. **RC phase**: from initiation, the release is frozen for new direct commits (the
   `release/*` ruleset forbids direct pushes anyway). Fixes go as PRs against
   `release/vX.Y.Z`; the rebase chain below carries them into both flow PRs, so main gets
   them via PR #B - as long as #B is not merged yet, no separate cherry-pick is needed. If
   #B is already merged, the fix must be cherry-picked to main manually.
5. **No rollback**: an initiated release can never be withdrawn. If it is never finalized,
   the release branch is discarded, but if the bump PR already merged, that version becomes
   a ghost version and is never released.

## The flow

```
dispatch release-invoke (bump=auto)
  │ guards: Unreleased non-empty, main CI green (waits while running),
  │         tag v<next> absent, RELEASE_TOKEN present, no open release PR/branch
  │ version vX.Y.Z from merged PR titles since the last tag (feat: -> minor, ...)
  ├─ release/vX.Y.Z                 commit 1: changelog Unreleased -> [X.Y.Z] - <date>,
  │                                  5 pyprojects -> X.Y.Zrc1        (prepare_release.py --rc 1)
  │   └─ release-flow/finalize-vX.Y.Z  commit 2: 5 pyprojects rc1 -> X.Y.Z  (finalize_release.py)
  │        └─ PR #A ──► release/vX.Y.Z     approve + auto-merge queued automatically
  │             └─ push (final version) ──► release-finalize / finalize job:
  │                  annotated tag vX.Y.Z (RELEASE_TOKEN, http.extraHeader)
  │                  + GitHub release WITH sbom.spdx.json in the same gh release create call
  │                  + milestone X.Y.Z closed + health check
  │   (RC phase: fix PR merged onto release/vX.Y.Z while version is rcN)
  │        └─ push (rc) ──► release-finalize / rebase-chain:
  │             finalize branch rebased onto release tip (PR #A updates itself),
  │             bump branch rebased onto new finalize tip while PR #B is open
  └─ release-flow/bump-to-vX.Y.Z     commit 3: 5 pyprojects -> X.Y.(Z+1).dev0,
  │                                  changelogs get a fresh empty Unreleased (bump_unreleased.py)
  │        └─ PR #B ──► main            approve + auto-merge queued; head branch auto-deleted
  └─ main push ──► ci.yml runs as usual (main health: all pyprojects carry .dev0)
```

PR #A and #B run the full CI quality gate (`ci.yml` fires on `pull_request`). Auto-merge is
queued automatically by `pr-enable-autocomplete.yaml` (main and `release/*` bases); the
owner still approves each PR - auto-merge can never approve by itself ("Allow GitHub
Actions to create and approve pull requests" stays OFF).

## Manual steps per release

1. Run workflow **release-invoke** (bump defaults to `auto`).
2. Approve **PR #A** and **PR #B** (auto-merge then fires when CI is green).

That is all. The tag/release/SBOM/milestone chain starts from the commit event on the
release branch - no polling, no waiting jobs.

## Rulesets and repo settings (owner, one-time setup)

- `refs/tags/v*.*.*`: locked, admin bypass only (exists already). RELEASE_TOKEN must be a
  fine-grained PAT **of the repo owner** with `Contents: write`, `Pull requests: write`,
  `Issues: write`, `Metadata: read` **and `Workflows: read and write`** (GH013: tag pushes
  reference workflow files).
- `release/*`: same protection as main - no direct pushes, no deletion, non-fast-forward
  blocked, PR required with 1 approval + code-owner review + required checks (CI + CodeQL).
  Bypass: RepositoryRole Admin (so the pipeline's RELEASE_TOKEN can create the branch and
  push commits; humans use PRs). Locked forever.
- `release-flow/*`: technical branches - no human pushes/PRs; direct-push blocked, admin
  bypass for the pipeline token.
- Repo setting **"Automatically delete head branches"** ON: deletes `release-flow/*`
  after their PRs merge. `release/*` branches are base branches and are never auto-deleted.
- Secret `RELEASE_TOKEN` (see above). Never printed; passed via `http.extraHeader`, never
  embedded in a push URL.

## Scripts (`.github/scripts/`)

- `release_guards.py` - preflight guards (pure functions where possible): Unreleased
  non-empty, main CI green (waits up to `MAX_CI_WAIT_S`), tag absent, token present,
  open-release-PR reuse. The former 30-day cadence guard is gone.
- `prepare_release.py X.Y.Z --rc N` - commit 1: changelog rollover to the final heading +
  pyprojects to `X.Y.ZrcN` (without `--rc`: plain final version).
- `finalize_release.py X.Y.Z` - commit 2: pyprojects rc → final (idempotent).
- `bump_unreleased.py` - commit 3: next dev version + fresh Unreleased (idempotent).
- `release_finalize.py` - `detect` (rc vs final from the root pyproject), `notes`
  (changelog section → release notes file), `milestone` (close), `health` (tag + release +
  SBOM asset + milestone; fails loudly).
- `release_rebase.py` - the rebase chain for RC fixes (force-with-lease, skips the bump
  branch once its PR is merged).

## Failure modes from the old pipeline that this design avoids

- **Polling job killed by a runner timeout lost the tag push** → no polling anywhere;
  everything is event-driven (`workflow_dispatch`, push events), short jobs.
- **SBOM upload 422 on immutable releases** → the SBOM asset is passed in the single
  `gh release create` call; later uploads are never attempted.
- **Bump as direct push on main (GH013 / "changes must be made through a PR")** → the bump
  is PR #B, never a direct push.
- **Tag push via GITHUB_TOKEN rejected by the tag ruleset** → RELEASE_TOKEN (owner PAT,
  admin bypass) with `Workflows: read and write`; token via `http.extraHeader`, never in
  the URL (process list / git error leakage).
- **`git tag -a` without a committer ident** → the job sets `user.name`/`user.email`.
- **PR creation via GITHUB_TOKEN rejected ("Actions may create/approve PRs" off)** → PRs are
  created with RELEASE_TOKEN.
- **Non-idempotent re-runs** → guards detect an existing release branch, open release PR
  or existing tag and skip with a hint; `finalize` skips existing tag/release.
- **Pipeline bug smuggling code into a release** → diff whitelist per commit (commit 1/3:
  5 pyprojects + 2 changelogs; commit 2: 5 pyprojects).
- **Releasing from a red main** → main-CI guard waits for a running CI (bounded) and
  requires green.
- **RC fixes getting lost** → rebase chain on every RC push to `release/*`.

## Hotfixes and RC fixes

- RC fix (release initiated, not finalized): PR against `release/vX.Y.Z`; the push triggers
  the rebase chain automatically.
- Hotfix after a release: branch from the tag `vX.Y.Z`, fix, PR to main (normal flow) -
  or start a new release via release-invoke with `bump=patch`. Rollback is always a new
  patch release; tags are never rewritten or deleted (tag ruleset).
- Ghost version (initiated but never finalized): discard the release branch; the version
  stays unreleased because the bump PR already moved main past it.
