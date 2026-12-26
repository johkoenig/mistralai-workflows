<!-- SPDX-License-Identifier: AGPL-3.0-only -->

<!-- SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors -->

# AGENTS.md — Working rules for this repository

> Language: English. User-facing documentation has German mirrors next to the English files (`README.de.md` etc.); code, commits and these rules are
> English-only.

## Who this is for

Every contributor — human or AI agent — that reads or changes this repository. Read this file before pushing anything. It is the contract that CI enforces where
a machine can and you enforce where it cannot.

## Non-negotiables

- **CI is the gate.** Two pipelines run on every PR and on every push to `main`: [`.github/workflows/ci.yml`](.github/workflows/ci.yml) (productive checks) and
  [`.github/workflows/eg.yml`](.github/workflows/eg.yml) (Engineering Guidelines checks).
- **Never merge before the PR's CI run is green.** Merging with a red or still-running CI is a rule violation, not a style choice.
- **Never commit secrets, tokens, API keys**, and never commit personal data that the disclosure rules in `OPERATIONS.md` neutralize (real scan-folder names,
  health-insurance details, personal paths).
- **Never push placeholder content** (`__CONTENT__`, `TODO-fill-me`, stub bodies). A push contains final file content, always. A half-done change stays on a
  local branch, not on the remote.

## Quality gates

Every change must pass (two pipelines run exactly these: `ci.yml` — productive checks — and `eg.yml` — Engineering Guidelines checks):

| Gate                      | Command (run via `bash tools/uv.sh ...`)                                                                                                                                                                                                                                                                                                                                                                                                                                                     |
|-------------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Repository contract       | `run --frozen python .github/scripts/check_repo_contract.py` *(blocking)*                                                                                                                                                                                                                                                                                                                                                                                                                    |
| Lock integrity            | `sync --all-packages --frozen`                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| Dependency audit (Python) | `audit --preview-features audit` against the committed `uv.lock` — fails on any known vulnerability (uv binary pinned via the `setup-uv` `version` input) *(blocking)*                                                                                                                                                                                                                                                                                                                       |
| Dependency audit (JS/TS)  | `bun audit` against the committed `bun.lock` — fails on any known vulnerability (bun pinned via `setup-bun` `bun-version`) *(blocking)*                                                                                                                                                                                                                                                                                                                                                      |
| Vendored skill drift      | `bun install --frozen`, then `diff -r .agents/skills/capability-workflows node_modules/@mistralai-capabilities/backend-workflows/template/.agents/skills/capability-workflows` must print nothing *(blocking)* — re-sync the whole vendored skill when the capability package is bumped (provenance note below)                                                                                                                                                                              |
| Workflow lint             | `actionlint` (pinned release binary) and `tool run zizmor==<pin> --no-online-audits .github/workflows` on `.github/workflows/*` *(blocking)*                                                                                                                                                                                                                                                                                                                                                 |
| Commit message lint       | `bun x @commitlint/cli@19.8.1` with `commitlint.config.mjs` over every non-merge commit between the event base and HEAD (types, mandatory scope, subject rules) *(blocking)*                                                                                                                                                                                                                                                                                                                 |
| Docker base image         | `run --frozen python .github/scripts/check_docker_base.py` (Dockerfile `FROM python:X.Y` must satisfy `requires-python` and match `.python-version`)                                                                                                                                                                                                                                                                                                                                         |
| Dockerfile lint           | `hadolint --failure-threshold warning deploy/docker/Dockerfile.worker` (pinned release binary) *(blocking)*                                                                                                                                                                                                                                                                                                                                                                                  |
| Worker image scan         | `docker build --target workflows ...` then `trivy image --scanners vuln --pkg-types library --severity HIGH,CRITICAL --exit-code 1 --ignorefile .trivyignore` (pinned release binary, trivy-action deliberately not used; OS layer excluded, fixed via base bumps) *(blocking)*; accepted library CVEs live in `.trivyignore` with reasons                                                                                                                                                   |
| Lint                      | `tool run ruff check .`                                                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| Formatting                | `tool run ruff@0.17.6 format --check .` *(blocking)*                                                                                                                                                                                                                                                                                                                                                                                                                                         |
| SPDX headers              | `python3 .github/workflows/tools/check_spdx_headers.py` *(blocking)*                                                                                                                                                                                                                                                                                                                                                                                                                         |
| Markdown lint + format    | `bun x markdownlint-cli2@0.24.2 --config .markdownlint.yaml "**/*.md" "!node_modules/**" "!.agents/**"` and `tool run --from mdformat==1.0.0 --with mdformat-gfm==1.0.0 --with ./tools/mdformat_tight_table_sep mdformat --number --check` on all `*.md` except the vendored `.agents/` skill and the issue templates under `.github/ISSUE_TEMPLATE/` (YAML frontmatter, which mdformat cannot parse) (table separator rows are \`                                                           |
| Workflow-specific lint    | `ulimit -Hs 2929688 && tool run semgrep@1.176.0 --config .agents/skills/capability-workflows/scripts/linting/rules --metrics=off apps/worker/src/worker/workflows` (the workflows package tree, areas as subpackages; the ulimit cap is required on Python 3.15: semgrep otherwise derives a ~6 EiB stack limit from the unlimited RLIMIT_STACK and semgrep-core segfaults, semgrep#11979)                                                                                                   |
| Repo-wide semgrep         | same semgrep + ulimit guard with `--config p/secrets --config p/security-audit --config p/owasp-top-ten` on `apps/worker/src packages/py`, excluding the two documented FP rules (logger-credential-leak, dynamic-urllib-use-detected — reasons in eg.yml) *(blocking)*                                                                                                                                                                                                                      |
| Secret scan               | pinned gitleaks release binary (sha256-verified): `gitleaks detect --source . --no-git --redact --exit-code 1` *(blocking)*; git history is covered by GitHub secret scanning/push protection (issue #70)                                                                                                                                                                                                                                                                                    |
| Dockerfile config scan    | `trivy config --severity HIGH,CRITICAL --exit-code 1 deploy/docker` (reuses the pinned trivy binary from the image scan) *(blocking)*                                                                                                                                                                                                                                                                                                                                                        |
| Type-check                | `run --all-packages --frozen --with mypy==2.4.1 mypy ...src dirs... --strict ...` *(blocking)*                                                                                                                                                                                                                                                                                                                                                                                               |
| Tests                     | `run --directory apps/worker --frozen --with pytest-cov python -m pytest --cov=worker --cov-fail-under=80` (coverage floor 80%, enforced via `COVERAGE_FLOOR` in `.github/workflows/ci.yml` as single source of truth; ratcheted up from 55% in #79 and 75% later; raise it further with intent; CI runs the `unit`/`integration` marker categories separately, see [TESTING.md](TESTING.md)), plus the `packages/py/cli` and `packages/py/utils` test suites with their own coverage floors |
| HTTP protocol             | `run --all-packages --python <major> --directory apps/worker --frozen python -m pytest tests/http/test_http_protocol.py -q` on Python 3.12-3.15 against the exact head SHA *(blocking)*                                                                                                                                                                                                                                                                                                      |
| CodeQL alerts             | on PRs, `python3 .github/scripts/check_codeql_alerts.py <head-sha>` fails on open high/critical alerts of the newest code-scanning analysis (CodeQL itself runs in `.github/workflows/codeql.yml`, actions pinned to commit SHAs)                                                                                                                                                                                                                                                            |

Run them locally before pushing. A red local run does not become a PR.

CI supply chain: every `uses:` in `.github/workflows/*` is pinned to a full 40-character commit SHA with the release version in a comment; Dependabot's
`github-actions` ecosystem keeps the pins updated. CodeQL runs as a separate workflow; the blocking alert gate is the `CodeQL alerts on the PR head` step inside
`static-security` (eg.yml), so the `Analyze (python)` check itself is informational.

## Typing rules

- `mypy --strict` passes with **no `# type: ignore` in repository code**. A genuinely unavoidable ignore carries the error code (`# type: ignore[code]`) and one
  comment line naming the reason; any such occurrence is a reviewed exception, not a habit.
- Third-party stub gaps are solved centrally in the `[tool.mypy]` overrides of the root `pyproject.toml`, never by sprinkling ignores through the code.
- Workflow start inputs are Pydantic models; LLM JSON responses are parsed and validated before they flow on (`apps/worker/src/worker/workflows/util/pdf_ops.py`
  sets the pattern).

## Lint policy

- Ruff enforces docstrings: `extend-select = ["D"]` with the pydocstyle google convention; tests are exempted and that exemption is documented in the
  `tool.ruff` config. Every module, class, activity and public function carries a docstring. Docstrings are English (matching the code comments), one first line
  naming the responsibility, behavior details below if needed; never a rephrased signature. The only German files are the `*.de.md` documentation mirrors; LLM
  prompts instruct the model to name and answer in the document's language.

- Ruff runs with its default rule set plus the documented `extend-select`. Exemptions are config, not code: the central `tool.ruff` section of the root
  `pyproject.toml` documents every exemption with its reason. Per-line `noqa` in code is out of style for the same reason as `# type: ignore` — with one
  owner-approved exception (2026-12-26, EG-COD-40): documented trust-boundary exception catches carry a per-line `# noqa: BLE001` with a one-line reason on the
  preceding line, the pattern EG's own `check_exception_handling.py` prescribes.

- `B008` (call in argument default) is exempt repo-wide: the workflows SDK injects tool clients through `Depends(...)` defaults, the established FastAPI idiom.

- `BLE001` (blind exception catch) plus `S110`/`S112` are enforced repo-wide via `extend-select` (EG-COD-40 strict interpretation, issues #276/#299). Workflow
  activities must not raise: opaque SDK/connector failures flow on as structured error results; each of the 19 documented trust-boundary catches carries a
  per-line `# noqa: BLE001` with a one-line justification. A broad catch still binds and logs or reports the exception, so nothing is swallowed silently.

- The Mistral capability scaffold under `.agents` is vendored from the template of the pinned npm package `@mistralai-capabilities/backend-workflows`
  (`template/.agents/skills/capability-workflows` inside the package; version pinned in `package.json`/`bun.lock`) and excluded from repo linting. The whole
  vendored skill must stay byte-identical to the installed package's template — CI gates this (the `skill-drift` job in `ci.yml`), so a Dependabot bump of the
  capability package re-syncs the entire skill in the same PR:
  `cp -r node_modules/@mistralai-capabilities/backend-workflows/template/.agents/skills/capability-workflows/. .agents/skills/capability-workflows/`. The
  skill's SDK floor note ("v3.17.1 and higher") covers our `mistralai-workflows >=4.0.0` pin; the v3-only API names were migrated in #77.

- The Engineering Guidelines rule catalog is vendored byte-identically under `rules/` (from the tag matching `guidelines_version` in `.eg.yaml`, original MIT
  headers kept) so that `check_eg_config.py` can validate deviation rule IDs (EG issue #165). Like `.agents/`, it is third-party content and excluded from the
  repo's markdown gates.

## Testing rules

- See [TESTING.md](TESTING.md) for the test map, the `unit`/`integration` markers, the naming convention, coverage floors, fixture licensing, and which CI job
  proves what.
- Every bug fix and every behavior change ships its test in the same PR. A deliberate exception is stated and justified in the PR description.
- Tests fake I/O (connector calls, subprocesses, HTTP); no workflow test touches Nextcloud or the internet.
- **Accepted testing deviation:** no live round trip against a deployed revision is required before merging. Hermetic tests remain the merge gate; operational
  dry runs against a deployment happen after deployment as described in [OPERATIONS.md](OPERATIONS.md).
- For a quick manual run of a single workflow against a deployment, the skill's quick-test runner is vendored at
  `.agents/skills/capability-workflows/scripts/test_workflow.py`:
  `cd apps/worker && uv run --all-packages python ../../.agents/skills/capability-workflows/scripts/test_workflow.py <workflow_file> --input '{"target_path": "/x.pdf"}'`
  (needs the app-root env with `MISTRAL_API_KEY` / `WORKFLOWS_BASE_URL`; CI stays on pytest).

## Documentation duties (doc drift is a defect)

- Any new or changed workflow behavior: update `WORKFLOWS.md` **and** `WORKFLOWS.de.md` in the same PR.
- New activities, start inputs, states or vocabulary: follow the `ARCHITECTURE.md` vocabulary from the consistency run (PR #15) and update both language
  versions.
- Every content PR (`feat`, `fix`, user-facing `docs`) adds its entry to `CHANGELOG.md` and `CHANGELOG.de.md` under `Unreleased`, in the same PR. The Unreleased
  section always carries the six Keep a Changelog categories (`Added`/`Changed`/`Deprecated`/`Removed`/`Fixed`/`Security`), empty ones included. Purely
  technical PRs (CI, dependency bumps, non-behavioral refactoring) add no entry. Entries are **one-liners**; the **ticket** is linked manually in parentheses at
  the end, e.g. `([#24](https://github.com/johkoenig/mistralai-workflows/issues/24))` — only when there is no ticket, the pull request is linked instead
  (`.../pull/NN`). Context and details belong in the PR description, not in the changelog.
- Operational procedures change: update `OPERATIONS.md` and `OPERATIONS.de.md`.
- English files are the source of truth; the `.de` mirror is updated in the same commit, not later.
- **Architecture decisions** are recorded as ADRs in the "Architecture decision records" section of
  [ARCHITECTURE.md](ARCHITECTURE.md#architecture-decision-records). The owner-approved project deviation from EG-DOC-05 keeps them there instead of in separate
  files under `docs/`; do not create a parallel ADR tree.

## General documentation rules (owner decisions, recorded 2026-11-30)

Owner instructions apply **repo-wide and generally** — when a rule is stated, record it here (or in the fitting resource) in the same change, so it holds for
every future PR, not just the current one.

- **Changelog links tickets, not PRs.** Entries link the ticket number (`.../issues/NN`); only when no ticket exists, the PR (`.../pull/NN`) is linked. This
  applies to the whole changelog history (reworked down to 0.2.0), not just new entries.
- **Every Markdown file is reviewed on every docs change.** Doc drift is a defect: when touching any `*.md`, sweep all Markdown files for stale references to
  removed/renamed behavior (e.g. the removed control-file variant of `pdf-duplex-merge`), wrong step numbers, or outdated defaults.
- **`README.md` is the human-friendly start page** — headline, badges, a few emojis, a short list of what the workflows do, and points to license, privacy and
  developer info. Technical depth (options tables, backup strategy, step internals) lives in the subpages (`WORKFLOWS.md`, `ARCHITECTURE.md`, `OPERATIONS.md`),
  never as wall-of-text on the start page.
- **`WORKFLOWS.md` works with structured representations**: headings, tables, lists — and Mermaid diagrams where a flow helps (e.g. the orchestrator pipeline).
  Not every step needs its own diagram, but processes should be visualized at least once, not only described as full text.
- **Docstrings document parameters.** Function and class docstrings describe not only what the function does but also its parameters and returns (Google
  convention, `Args:`/`Returns:`), as far as that aids readability.
- **AI-generated code comments** name the engine or LLM on the comment line, for example `# AI: <model>` in Python or `// AI: <model>` in TypeScript. This
  applies to new comments only; existing comments are not rewritten.
- **Magic numbers carry a one-line explanation.** Every module-level constant (thresholds, limits, sizes, timeouts) gets a short comment saying what it is and
  why the value.
- **SPDX headers are generic.** Every first-party comment-capable file carries `SPDX-License-Identifier: AGPL-3.0-only` and
  `SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors`; human contributors are listed in [AUTHORS.md](AUTHORS.md). Scripts adopted from
  engineering-guidelines keep their original SPDX headers (third-party content), like the vendored `.agents/` tree; generated lockfiles, JSON manifests, binary
  fixtures, `py.typed` markers, `.python-version`, and `LICENSE` are exempt. Enforcement runs the adopted EG `check_spdx_headers.py` (generic header presence
  per EG-LAW-11; the vendored `.agents/` tree is excluded as third-party content) in CI and through `.pre-commit-config.yaml`.

## Branching and PRs

- One PR per concern, small; branches are cut from `main` and merged back into `main`.

- **Final revision review:** after iterative fixes, the reviewer inspects the final diff again, including discarded or replaced approaches. Evidence from an
  earlier revision does not verify the final head SHA.

- **AI-assisted commits:** AI involvement is disclosed per EG-DEV-40 — the attribution format is flexible: a known AI tool as `Co-Authored-By` is sufficient
  attribution (an `AI: <model>` model line is optional but recommended); when the AI tool is the git author, a human co-author must be present. Our practice
  remains: human developer as Author, AI tool as `Co-Authored-By`, exact model on its own `AI: <model>` line. This applies to new commits only; existing history
  is not rewritten. CI checks attribution consistency per commit range with the adopted EG `check_ai_attribution.py`
  (`.github/workflows/tools/check_ai_attribution.py`, EG-DEV-40).

- **Work branches** use `<prefix>/<issue-number>-<short-description>` (or `<prefix>/<short-description>` without an issue), in lowercase kebab-case. Any
  lowercase prefix is allowed except the forbidden `feat` (use `feature`) and `bugfix` (use `fix`) (EG-DEV-21); the author's initials are the human convention.
  Dependabot branches keep their native generated names. Vibe sessions use their mandated `vibe/<slug>-<suffix>` branches. CI validates the branch name of every
  pull request with the adopted EG `check_branch_name.py` (`.github/workflows/tools/check_branch_name.py`, EG-DEV-21); release automation branches may carry
  dots (`release/v1.2.3`, `maint/finalize-v1.2.3` — documented repo adaptation of the EG script, owner decision 2026-12-25).

- **Issues and pull requests** carry at least one type label (`bug`, `enhancement`, `documentation`, `question`) and, where applicable, an area label.

- Worker source lives under `apps/worker/src/worker/workflows/`: one subpackage per feature area (the current areas are listed in
  [ARCHITECTURE.md](ARCHITECTURE.md)) with its workflows (orchestrator + `steps/`), plus the shared ops/util modules (pdf_ops, ocr, compress, convert, profiles)
  in `util/`. Workflows are discovered automatically and recursively from the `worker.workflows` package (`discover_all_workflows_in_package` in
  `worker/entrypoints/worker.py`) - no registration list to update. Workflow names carry the area as prefix, lowercase with hyphen: `<area>-<action>`
  (`email-smtp-send`, `http-request`, `odf-text-to-pdf`, `pdf-ocr`, ...).

- `.github/CODEOWNERS` requires the repo owner for every path (explicitly for `/.github/`, `/deploy/`, `/AGENTS.md`, `/uv.lock`); as a hard gate it pairs with
  "require code owner review" in the main ruleset (owner setting, issue #70).

- The aggregate jobs `ci-gate` (ci.yml, productive pipeline) and `eg` (eg.yml, Engineering Guidelines pipeline) are the required status checks on `main` and
  `release/*` (see [RELEASE.md](RELEASE.md)); each needs every other job of its workflow and fails when any gate is red, so a PR is never merged while any gate
  is red or missing. There are no report-only steps: every CI step is a gate whose outcome is visible in the Actions check runs.

- Every sub-job in `eg.yml` carries its EG rule ID in the job `name:` (EG style, e.g. `DOC-30: markdown formatting is canonical`); the two owner-approved
  `ci.yml` exceptions (coverage gate COD-51 in the test jobs, docker scans SEC-20/SEC-32 in the docker job) carry the ID in their step names. Contract tests
  assert the labeling (issue #276).

- The EG catalog scripts adopted 1:1 live in `.github/workflows/tools/` (original SPDX headers kept as third-party content; toolchain pins follow the EG
  catalog). The repo's ruff config excludes that directory (documented in `pyproject.toml`); their quality is enforced by the EG tool-quality checks
  (COD-20/31/40/60) wired as `eg.yml` sub-jobs. Scripts with open findings are wired only after remediation (PR-C backlog in issue #276).

## Releases and versioning

- Trunk-based releases: `main` is always releasable. A release is an annotated tag on `main` (`vX.Y.Z`), never a release branch.
- Changelog discipline: the Unreleased section in both changelogs always carries the six Keep a Changelog categories (**Added, Changed, Deprecated, Removed,
  Fixed, Security**); empty categories are expected and stay. Every content PR (`feat`, `fix`, user-facing `docs`) adds its entry under Unreleased **in the same
  PR**. Purely technical PRs (CI, dependency bumps, non-behavioral refactoring) add no entry. Content PRs never touch version numbers.
- Changelog entries are **one-liners** (what changed, one sentence at most); the **ticket** is linked manually in parentheses at the end, e.g.
  `([#24](https://github.com/johkoenig/mistralai-workflows/issues/24))`, and only without a ticket the pull request (`.../pull/NN`). Longer rationale and
  context belong in the PR description.
- The `Unreleased` headline carries **no link definition** (a compare link would need updating on every push); it is a plain `## Unreleased`. Link definitions
  exist only for released versions.
- **Blank lines around headings in the changelogs**: in `CHANGELOG.md` and `CHANGELOG.de.md`, every heading (`##`, `###`) has exactly one blank line before and
  after it (an entry never touches a heading). Between the list entries of one category there is **no** blank line - entries sit directly one under another, as
  in all released sections.
- Release commit (created by the pipeline, see [RELEASE.md](RELEASE.md)): a release does nothing but release — bump the version in all five `pyproject.toml`
  files (workspace root plus the four members `apps/worker`, `packages/py/utils`, `packages/py/cli`, `packages/py/env`), turn `## Unreleased` into
  `## [X.Y.Z] - YYYY-MM-DD` in both changelogs, **strip the empty categories** from the released section, and add the version's link definition pointing at the
  tag ref (`vX.Y.Z`). Feature content in a release PR is a rule violation.
- Automated release flow v2 (issue #95, normative description in [RELEASE.md](RELEASE.md)): `release-invoke` (`workflow_dispatch`) creates `release/vX.Y.Z`
  (commit 1: changelog rollover to `[X.Y.Z]` + 5 pyprojects to `X.Y.Zrc1` via `prepare_release.py --rc 1`), `maint/finalize-vX.Y.Z` (commit 2: final version via
  `finalize_release.py`) with PR #A into the release branch, and `maint/bump-to-vX.Y.Z` (commit 3: next `X.Y.(Z+1).dev0` + fresh Unreleased via
  `bump_unreleased.py`) with PR #B into main; each commit is diff-whitelisted. Merging PR #A pushes a final-version commit onto `release/*`, which triggers
  `release-finalize`: annotated tag `vX.Y.Z` via `RELEASE_TOKEN` (owner PAT, `http.extraHeader`, never in a URL), GitHub release with the `sbom.spdx.json` asset
  in the same release-create call (immutable releases), milestone close, health check. RC fixes go as PRs onto `release/vX.Y.Z` and are rebased into both flow
  PRs automatically (`release-finalize` / rebase-chain). main always carries only a `.dev0` version; release branches are locked by a ruleset and kept forever;
  `maint/*` branches are auto-deleted after their PRs merge; rollback is always a new patch release, never a tag rewrite (tag ruleset).
- **One project version, everywhere**: the root `pyproject.toml` and the four member pyprojects always carry the same version and are only ever updated together
  in one commit (maint-branch commits via `prepare_release.py` / `finalize_release.py` / `bump_unreleased.py`, see [RELEASE.md](RELEASE.md)). Between releases
  `main` carries a PEP 440 development version: after releasing `X.Y.Z` all five files say `X.Y.(Z+1).dev0`; the release branch goes `X.Y.Zrc1` (commit 1) then
  plain `X.Y.Z` (commit 2, the finalize PR), while main stays on `.dev0` via the bump PR. The next release version is computed from the last tag plus the merged
  PR titles, never read from a pyproject.
- Hotfix / RC fix (see [RELEASE.md](RELEASE.md)): an urgent fix branches off the tag `vX.Y.Z` (`hotfix/X.Y.(Z+1)`), gets a PR to main and its own patch tag, or
  is released via `release-invoke` with `bump=patch`; an RC fix during an open release goes as a PR onto `release/vX.Y.Z` and is rebased into the flow PRs
  automatically.

## Naming convention and registry metadata (#151)

- Input keys, file-name suffix conventions and the run-report schema are specified once in the "Interface conventions" section of
  [ARCHITECTURE.md](ARCHITECTURE.md); this file and WORKFLOWS.md only reference them, never restate them.
- **Technical name** (`name` in `@workflows.workflow.define`): `<domain>-<object>-<action>` or the short `<domain>-<action>`, kebab-case (`a-z`, `0-9`, `-`).
  The current areas are listed in [ARCHITECTURE.md](ARCHITECTURE.md); new areas are added there when introduced. One canonical workflow per function; no
  generation markers. Names are stable: renaming creates a new workflow object, so a name is chosen once and kept (a deliberate rename with migration is the
  exception, e.g. #152).
- **Display name** (`display_name`): `<Area>: <Term>`, e.g. `PDF: Merge`, `ODF: Text to PDF`, `HTTP: Fetch`. English, area in display form, 1-3 words for the
  function, no details.
- **Description** (`description`): one English sentence, what the workflow does plus the key input if useful, max ~140 characters.
- **Source of truth (single place):** every workflow module carries its metadata as `WORKFLOW_META = {"display_name": ..., "description": ...}` next to the
  workflow class; nothing else repeats it (WORKFLOWS.md deliberately does not). Since SDK v4 the decorator no longer accepts display name/description.
- **Mandatory on every deploy** (procedure in [OPERATIONS.md](OPERATIONS.md), Update process): apply all `WORKFLOW_META` via the Update Workflow API — never
  edit registry metadata manually in Studio — and archive every registered workflow that no longer exists in the code at the deployed commit. Standing rule, no
  fixed list; stop deployments serving only archived names.
