<!-- SPDX-License-Identifier: AGPL-3.0-only -->

<!-- SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors -->

# AGENTS.md — Working rules for this repository

> Language: English. User-facing documentation has German mirrors next to the English files (`README.de.md` etc.); code, commits and these rules are
> English-only.

## Who this is for

The audience documents follow EG-DOC-20 and reference each other instead of replicating content: [README.md](README.md) addresses users,
[CONTRIBUTING.md](CONTRIBUTING.md) addresses developers — how we work is identical for humans and AI agents and lives there —, this file addresses AI agents
(above all how far an agent may act autonomously and the rules that steer automation), and the ADRs in `docs/adr/` address both (EG-DOC-40). Read this file
before pushing anything; it is the contract that CI enforces where a machine can and you enforce where it cannot.

## Non-negotiables

- **CI is the gate.** Two pipelines run on every PR and on every push to `main`: [`.github/workflows/ci.yml`](.github/workflows/ci.yml) (productive checks) and
  [`.github/workflows/eg.yml`](.github/workflows/eg.yml) (Engineering Guidelines checks).
- **Never merge before the PR's CI run is green.** Merging with a red or still-running CI is a rule violation, not a style choice.
- **Never commit secrets, tokens, API keys**, and never commit personal data that the disclosure rules in `OPERATIONS.md` neutralize (real scan-folder names,
  health-insurance details, personal paths).
- **Never push placeholder content** (`__CONTENT__`, `TODO-fill-me`, stub bodies). A push contains final file content, always. A half-done change stays on a
  local branch, not on the remote.

## Autonomy of AI agents

An AI agent may branch, push, and open pull requests. Merging and approving may be delegated by the repository owner to an AI agent (owner decision 2026-12-26,
EG issue #164): whoever holds the permission to merge or approve may delegate it, and the system-side approval remains with the owner. There is no "merging is
always a human decision" rule — the delegation is recorded here instead. Never merge before the PR's CI run is green (see Non-negotiables).

## Quality gates

Every change must pass the two pipelines that run on every PR and every push to `main`: [`.github/workflows/ci.yml`](.github/workflows/ci.yml) (productive
checks) and [`.github/workflows/eg.yml`](.github/workflows/eg.yml) (Engineering Guidelines checks). The binding gate commands with all annotations (blocking
markers, pins, coverage floor) live in [CONTRIBUTING.md](CONTRIBUTING.md#quality-gates-run-before-pushing) — how we work is identical for humans and AI agents
and is not duplicated here (EG-DOC-20). Run them locally before pushing; a red local run does not become a PR.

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
- **Architecture decisions** are recorded as ADRs in `docs/adr/` following the MADR template standard (EG-DOC-40), each with a sequential number, date, status,
  and governing issue; the normative conventions and their rationale live in [ARCHITECTURE.md](ARCHITECTURE.md). Do not create a parallel ADR tree elsewhere.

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
  convention, `Args:`/`Returns:`), as far as that aids readability. Args, Returns, Raises, and class Attributes carry type hints consistent with the code
  annotations (owner decision 2026-12-26, issue #301). Private functions and class fields carry documentation blocks too; the repo-own COD-60 gate
  (`.github/scripts/check_docstrings_productive.py`) enforces presence and completeness over `apps/worker/src`, `packages/py/cli/src`, `packages/py/env/src`,
  `packages/py/utils/src`, `.github/scripts`, and `tools` (scope extended in issue #298).
- **AI-generated code comments** name the engine or LLM on the comment line, for example `# AI: <model>` in Python or `// AI: <model>` in TypeScript. This
  applies to new comments only; existing comments are not rewritten.
- **Magic numbers carry a one-line explanation.** Every module-level constant (thresholds, limits, sizes, timeouts) gets a short comment saying what it is and
  why the value.
- **SPDX headers are generic.** Every first-party comment-capable file carries `SPDX-License-Identifier: AGPL-3.0-only` and
  `SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors`; every human contributor is named in [AUTHORS.md](AUTHORS.md) (EG-LAW-20, fail-closed
  identity resolution). Scripts adopted from engineering-guidelines keep their original SPDX headers (third-party content), like the vendored `.agents/` tree;
  generated lockfiles, JSON manifests, binary fixtures, `py.typed` markers, `.python-version`, and `LICENSE` are exempt. Enforcement runs the adopted EG
  `check_spdx_headers.py` (EG-LAW-11 format matrix: comment syntax, metadata, position, order, and spacing; the vendored `.agents/` tree is excluded as
  documented third-party content, owner decision 2026-12-25, issues #276/#308) in CI and through `.pre-commit-config.yaml`.

## Branching and PRs

- One PR per concern, small; branches are cut from `main` and merged back into `main`.

- **Final revision review:** after iterative fixes, the reviewer inspects the final diff again, including discarded or replaced approaches. Evidence from an
  earlier revision does not verify the final head SHA.

- **AI-assisted commits:** Our practice remains: human developer as Author, AI tool as `Co-Authored-By`, exact model on its own `AI: <model>` line. EG-DEV-40 is
  commit-only: commits disclose the responsible operator. The attribution format is flexible — a known AI tool as `Co-Authored-By` is sufficient attribution (an
  `AI: <model>` model line is optional but recommended); when the AI tool is the git author, a human co-author must be present, and that co-author is the
  operator (a `Co-Authored-By` trailer naming them is the operator proof). This applies to new commits only; existing history is not rewritten. CI checks
  attribution consistency per commit range with the adopted EG `check_ai_attribution.py` (`.github/workflows/tools/check_ai_attribution.py`, EG-DEV-40).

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

- The aggregate jobs `ci-gate` (ci.yml, productive pipeline) and `eg` (eg.yml, Engineering Guidelines pipeline) are required status checks on `main` and
  `release/*` (see [RELEASE.md](RELEASE.md)).

- The metadata aggregate `DEV-50: metadata checks are green before merge` (eg-pr-metadata.yml) is also required on those branches. Each aggregate needs every
  other job of its workflow and fails when any gate is red, so a PR is never merged while any gate is red or missing. PR metadata label events trigger only the
  dedicated metadata workflow; the issue triage assistant never fails and is not a merge gate. There are no report-only steps: every CI step is a gate whose
  outcome is visible in the Actions check runs.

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
