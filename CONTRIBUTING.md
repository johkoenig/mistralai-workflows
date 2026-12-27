<!-- SPDX-License-Identifier: AGPL-3.0-only -->

<!-- SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors -->

# Contributing / Development

> English only. Dev-facing files (this file, `AGENTS.md`, code, comments, docstrings) are English; only `README.de.md` and `WORKFLOWS.de.md` are German user
> docs. Audience documents follow EG-DOC-20 and reference each other instead of replicating content: [README.md](README.md) for users, this file for developers,
> [AGENTS.md](AGENTS.md) for the repository's binding working rules, and the ADRs in `docs/adr/` for architecture decisions (EG-DOC-40).

User-facing documentation lives in [README.md](README.md) / [WORKFLOWS.md](WORKFLOWS.md) / [OPERATIONS.md](OPERATIONS.md) / [ARCHITECTURE.md](ARCHITECTURE.md);
this file covers the development side.

## Repository structure

The worker source is organized in feature areas under `apps/worker/src/worker/` - the current areas are listed in [ARCHITECTURE.md](ARCHITECTURE.md). Area
workflows live as modules in `apps/worker/src/worker/workflows/<area>/` (orchestrator) and its subpackage `steps/` (single-purpose step workflows); the shared
ops modules (pdf_ops, ocr, compress, convert) live in `apps/worker/src/worker/workflows/util/`. The worker discovers and registers them automatically and
recursively from the `worker.workflows` package (`discover_all_workflows_in_package`) - no registration list. Shared logic lives in
`apps/worker/src/worker/workflows/util/pdf_ops.py` (file-name sanitizing, duplex interleaving, front/back detection, file-connector transfer), the OCR pipeline
in `apps/worker/src/worker/workflows/util/ocr.py`. A new workflow is a new module file plus a test file in `apps/worker/tests/<area>/`:

```text
apps/worker/src/worker/workflows/util/pdf_ops.py                          # shared logic (sanitizing, interleaving, front/back detection, transfer)
apps/worker/src/worker/workflows/util/ocr.py                              # reusable OCR pipeline (OCRmyPDF, rotate, deskew)
apps/worker/src/worker/workflows/pdf/pdf_scanner_processor.py  # orchestrator + activities
apps/worker/src/worker/workflows/pdf/steps/pdf_ocr.py          # step: workflow + activities
apps/worker/src/worker/workflows/pdf/steps/pdf_duplex_merge.py # step: workflow + activities
apps/worker/src/worker/workflows/pdf/steps/pdf_split.py        # step: workflow + activities
apps/worker/tests/pdf/test_pdf_scanner_processor.py            # tests
apps/worker/tests/pdf/test_pdf_duplex_merge.py            # tests
apps/worker/tests/pdf/test_pdf_ocr.py                          # tests
apps/worker/tests/pdf/test_pdf_split.py                        # tests
deploy/docker/worker-packages/workflows.txt                     # apt packages of the worker image
```

Root `pyproject.toml` is a uv workspace (`package = false`, members `apps/*`, `packages/py/*`).

## Local setup

```bash
uv sync --all-packages
cd apps/worker && uv run --all-packages python -m pytest tests -q   # tests
bunx nx run worker:semgrep                                          # workflow lint
```

A local dev worker (`mistral apps dev`) needs `MISTRAL_API_KEY` in `.env` (see `.env.example`; `.env` is gitignored). After installing pre-commit in your
development environment, run `pre-commit install` to activate the repository's SPDX header hook.

## Quality gates (run before pushing)

The area-specific productive pipelines (`.github/workflows/ci-pdf.yml`, `ci-odf.yml`, `ci-email.yml`, `ci-http.yml`, `ci-util.yml`, `ci-worker.yml`,
`ci-packages.yml`, `ci-deployment.yml`, aggregated by `ci.yml` into `ci-gate`) and `.github/workflows/eg.yml` (Engineering Guidelines checks) run on every
PR and every push to `main`. `.github/workflows/eg-pr-metadata.yml` adds the dedicated PR metadata gate on pull-request metadata events, and
`.github/workflows/eg-issue-metadata.yaml` assists issue triage without failing. Replicate the full pipelines locally via `bash tools/uv.sh ...`:

| Gate                      | Command (run via `bash tools/uv.sh ...`)                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
|-------------------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Repository contract       | `run --frozen python .github/scripts/check_repo_contract.py` *(blocking)*                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| Lock integrity            | `sync --all-packages --frozen`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| Dependency audit (Python) | `audit --preview-features audit` against the committed `uv.lock` — fails on any known vulnerability (uv binary pinned via the `setup-uv` `version` input) *(blocking)*                                                                                                                                                                                                                                                                                                                                                    |
| Dependency audit (JS/TS)  | `bun audit` against the committed `bun.lock` — fails on any known vulnerability (bun pinned via `setup-bun` `bun-version`) *(blocking)*                                                                                                                                                                                                                                                                                                                                                                                   |
| Vendored skill drift      | `bun install --frozen`, then `diff -r .agents/skills/capability-workflows node_modules/@mistralai-capabilities/backend-workflows/template/.agents/skills/capability-workflows` must print nothing *(blocking)* — re-sync the whole vendored skill when the capability package is bumped (provenance note below)                                                                                                                                                                                                           |
| Workflow lint             | `actionlint` (pinned release binary) and `tool run zizmor==<pin> --no-online-audits .github/workflows` on `.github/workflows/*` *(blocking)*                                                                                                                                                                                                                                                                                                                                                                              |
| Commit message lint       | `bun x @commitlint/cli@19.8.1` with `commitlint.config.mjs` over every non-merge commit between the event base and HEAD (types, mandatory scope, subject rules) *(blocking)*                                                                                                                                                                                                                                                                                                                                              |
| Docker base image         | `run --frozen python .github/scripts/check_docker_base.py` (Dockerfile `FROM python:X.Y` must satisfy `requires-python` and match `.python-version`)                                                                                                                                                                                                                                                                                                                                                                      |
| Dockerfile lint           | `hadolint --failure-threshold warning deploy/docker/Dockerfile.worker` (pinned release binary) *(blocking)*                                                                                                                                                                                                                                                                                                                                                                                                               |
| Worker image scan         | `docker build --target workflows ...` then `trivy image --scanners vuln --pkg-types library --severity HIGH,CRITICAL --exit-code 1 --ignorefile .trivyignore` (pinned release binary, trivy-action deliberately not used; OS layer excluded, fixed via base bumps) *(blocking)*; accepted library CVEs live in `.trivyignore` with reasons                                                                                                                                                                                |
| Lint                      | `tool run ruff check .`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| Formatting                | `tool run ruff@0.17.6 format --check .` *(blocking)*                                                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| SPDX headers              | `python3 .github/workflows/tools/check_spdx_headers.py` *(blocking)*                                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| Markdown lint + format    | `bun x markdownlint-cli2@0.24.2 --config .markdownlint.yaml "**/*.md" "!node_modules/**" "!.agents/**"` and `tool run --from mdformat==1.0.0 --with mdformat-gfm==1.0.0 --with ./tools/mdformat_tight_table_sep mdformat --number --check` on all `*.md` except the vendored `.agents/` skill and the issue templates under `.github/ISSUE_TEMPLATE/` (YAML frontmatter, which mdformat cannot parse) (table separator rows are kept tight by the mdformat plugin) *(blocking)*                                           |
| Workflow-specific lint    | `ulimit -Hs 2929688 && tool run semgrep@1.176.0 --config .agents/skills/capability-workflows/scripts/linting/rules --metrics=off apps/worker/src/worker/workflows` (the workflows package tree, areas as subpackages; the ulimit cap is required on Python 3.15: semgrep otherwise derives a ~6 EiB stack limit from the unlimited RLIMIT_STACK and semgrep-core segfaults, semgrep#11979)                                                                                                                                |
| Repo-wide semgrep         | same semgrep + ulimit guard with `--config p/secrets --config p/security-audit --config p/owasp-top-ten` on `apps/worker/src packages/py`, excluding the two documented FP rules (logger-credential-leak, dynamic-urllib-use-detected — reasons in eg.yml) *(blocking)*                                                                                                                                                                                                                                                   |
| Secret scan               | pinned gitleaks release binary (sha256-verified): `gitleaks detect --source . --no-git --redact --exit-code 1` *(blocking)*; git history is covered by GitHub secret scanning/push protection (issue #70)                                                                                                                                                                                                                                                                                                                 |
| Dockerfile config scan    | `trivy config --severity HIGH,CRITICAL --exit-code 1 deploy/docker` (reuses the pinned trivy binary from the image scan) *(blocking)*                                                                                                                                                                                                                                                                                                                                                                                     |
| Type-check                | `run --all-packages --frozen --with mypy==2.5.0 mypy apps/worker/src apps/worker/tests packages/py/cli/src packages/py/env/src packages/py/utils/src .github/scripts tools --strict --namespace-packages --show-error-codes` *(blocking)* — covers all first-party Python code including `apps/worker/tests` since issue #298; the temporary EG-COD-20 deviation was removed from `.eg.yaml`                                                                                                                              |
| Docstrings (productive)   | `run --no-project --with ruff==0.17.8 --with pydoclint==0.12.0 python .github/scripts/check_docstrings_productive.py apps/worker/src packages/py/cli/src packages/py/env/src packages/py/utils/src .github/scripts tools` *(blocking)* — repo-own COD-60 gate (issues #301, #298): AST presence check for private constructs and class fields, plus pydoclint completeness with type hints in Args/Returns/Raises/Attributes over all first-party productive trees *(blocking)*                                           |
| Tests                     | `run --directory apps/worker --frozen --with pytest-cov python -m pytest --cov=worker --cov-fail-under=80` (coverage floor 80%, enforced via `COVERAGE_FLOOR` in the area workflows `ci-pdf.yml`, `ci-odf.yml`, `ci-email.yml`, `ci-http.yml`, `ci-util.yml`, `ci-worker.yml`, and `ci-packages.yml` as single source of truth; ratcheted up from 55% in #79 and 75% later; raise it further with intent; CI runs the `unit`/`integration` marker categories separately per area pipeline, see [TESTING.md](TESTING.md)), plus the `packages/py/cli` and `packages/py/utils` test suites with their own coverage floors |
| HTTP protocol             | `run --all-packages --python <major> --directory apps/worker --frozen python -m pytest tests/http/test_http_protocol.py -q` on Python 3.12-3.15 against the exact head SHA *(blocking)*                                                                                                                                                                                                                                                                                                                                   |
| CodeQL alerts             | on PRs, the `CodeQL alerts on the PR head` step in `static-security` (eg.yml) waits for the completed CodeQL analysis of the PR merge commit and fails on open high/critical alerts; same-repo PRs fail closed without an analysis in the wait budget, fork PRs pass with a documented note (details: [TESTING.md](TESTING.md#codeql-alert-gate-static-security)); negative controls in `tests/test_check_codeql_alerts.py` (CodeQL runs in `.github/workflows/codeql.yml`, actions pinned to commit SHAs)                |

Rules that CI cannot enforce are in [AGENTS.md](AGENTS.md): no `type: ignore` (mypy strict), docstrings English (ruff `D`, google convention), every behavior
change ships its test, content PRs update the required docs (including the `README.de.md`/`WORKFLOWS.de.md` mirrors where user-facing) and `CHANGELOG.md`, and
CI is green before merge. One owner-approved exception (2026-12-26, EG-COD-40): documented trust-boundary exception catches carry a per-line `# noqa: BLE001`
with a one-line reason. Branch names and PR labels follow [AGENTS.md](AGENTS.md#branching-and-prs). Every human contributor is named in [AUTHORS.md](AUTHORS.md)
(EG-LAW-20).

## Issues and pull requests

Every issue defines observable acceptance criteria. The bug and feature templates provide the section; task issues add it explicitly. Every pull request body
references its governing issue (for example `Refs #42` or `Closes #42`, EG-DEV-30). Review implements those acceptance criteria and nothing more or less.

Without an issue reference, only pull requests opened by `dependabot[bot]` or carrying one of the labels `small-fix`, `release`, or `documentation`
(case-insensitive) are exempt (EG-DEV-30). Body keywords and the `trivial`/`docs` labels do not exempt. CI validates the reference with `check_pr_issue_ref.py`
in the dedicated `EG PR Metadata` workflow as a blocking gate. Use `Refs #NN`, never `Closes #NN`, for tracking issues that must stay open.

## Update process (deployment)

1. Branch from `main`, push, open a PR; merge only with green CI.
2. Restart the managed deployment with the merge commit SHA; wait for readiness and check the worker logs (all workflows registered, no errors).
3. Verify with a dry run (`apply_changes: false`) on a real document before a real run.

Details in [OPERATIONS.md](OPERATIONS.md).
