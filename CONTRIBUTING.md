<!-- SPDX-License-Identifier: AGPL-3.0-only -->

<!-- SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors -->

# Contributing / Development

> English only. Dev-facing files (this file, `AGENTS.md`, code, comments, docstrings) are English; only the `*.de.md` user docs have German mirrors. See
> [AGENTS.md](AGENTS.md) for the binding working rules.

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

CI (`.github/workflows/ci.yml`) is the gate and runs on every PR and every push to `main`; replicate it locally via `bash tools/uv.sh ...`:

| Gate                | Command                                                                                                                                                                                                                                                 |
|-------------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Repository contract | `run --frozen python .github/scripts/check_repo_contract.py` *(blocking)*                                                                                                                                                                               |
| Lock integrity      | `sync --all-packages --frozen`                                                                                                                                                                                                                          |
| Lint                | `tool run ruff check .`                                                                                                                                                                                                                                 |
| Formatting          | `tool run ruff@0.17.6 format --check .`                                                                                                                                                                                                                 |
| SPDX headers        | `python3 .github/workflows/tools/check_spdx_headers.py` *(blocking)*                                                                                                                                                                                    |
| Workflow lint       | `ulimit -Hs 2929688 && tool run semgrep@1.176.0 --config .agents/skills/capability-workflows/scripts/linting/rules --metrics=off apps/worker/src/worker/workflows` (the workflows package tree; ulimit cap required on Python 3.15, see AGENTS.md)      |
| Type-check          | `run --all-packages --frozen --with mypy==2.4.1 mypy apps/worker/src packages/py/cli/src packages/py/env/src packages/py/utils/src --strict --namespace-packages --show-error-codes`                                                                    |
| HTTP protocol       | `run --all-packages --python <major> --directory apps/worker --frozen python -m pytest tests/http/test_http_protocol.py -q` on Python 3.12-3.15 against the exact head SHA *(blocking)*                                                                 |
| Tests               | worker: `run --directory apps/worker --frozen --with pytest-cov python -m pytest --cov=worker --cov-fail-under=80` (floor SSOT: `COVERAGE_FLOOR` in `.github/workflows/ci.yml`), plus the `packages/py/cli` and `packages/py/utils` suites (same floor) |

Rules that CI cannot enforce are in [AGENTS.md](AGENTS.md): no `type: ignore` (mypy strict), no per-line `noqa`, docstrings English (ruff `D`, google
convention), every behavior change ships its test, content PRs update the required docs (EN + DE mirrors) and both CHANGELOG files, and CI is green before
merge. Branch names, PR labels and AI-assisted commit authorship follow [AGENTS.md](AGENTS.md#branching-and-prs).

## Issues and pull requests

Every issue defines observable acceptance criteria. The bug and feature templates provide the section; task issues add it explicitly. Every pull request body
references its governing issue (for example `Refs #42` or `Closes #42`, EG-DEV-30). Review implements those acceptance criteria and nothing more or less.

Few exceptions exist for trivial fixes that cannot reasonably be discussed first (for example typos): they are marked as trivial in the pull request (label or
note in the body) and state the reason; pull requests opened by dependabot are exempt (EG-DEV-30). CI validates the reference with the adopted EG
`check_pr_issue_ref.py` on pull-request events, and the aggregate quality gate blocks an invalid body.

## Update process (deployment)

1. Branch from `main`, push, open a PR; merge only with green CI.
2. Restart the managed deployment with the merge commit SHA; wait for readiness and check the worker logs (all workflows registered, no errors).
3. Verify with a dry run (`apply_changes: false`) on a real document before a real run.

Details in [OPERATIONS.md](OPERATIONS.md).
