> Language: English · [Deutsche Version](OPERATIONS.de.md)

# Operations

Deployment and operating rules for `mistralai-workflows`. Workflow usage: [README.md](README.md) and [WORKFLOWS.md](WORKFLOWS.md); architecture: [ARCHITECTURE.md](ARCHITECTURE.md).

## Deployment

One repository, one managed deployment. The concrete parameters of the `mistralai-workflows` deployment:

| Parameter | Value |
|---|---|
| Deployment name | `mistralai-workflows` |
| GitHub repository | `https://github.com/johkoenig/mistralai-workflows` |
| Build context | `.` |
| Dockerfile | `deploy/docker/Dockerfile.worker` |
| Hardened | `true` (mandatory, because all workflows use `on_behalf_of=True`) |
| Secrets | `scan_inbox_folder` bound as environment variable `SCAN_INBOX_FOLDER`; optional environment variables `MAX_CONCURRENT_OCR` (parallel OCR/scan activities, default `2` — raise to 3-4 only on stronger hardware, it is the OOM guard), `MAX_CONCURRENT_COMPRESS` (parallel Ghostscript activities of pdf-compress, default `2`), `OCR_QUALITY_MIN_CONFIDENCE` (low_confidence threshold of the OCR quality heuristic, default `0.6`), `PDF_VISION_MODEL` (vision model of the pdf-vision step, default `mistral-small-latest`), `PDF_VISION_THRESHOLD` (default `0.6`), `MAX_VISION_PAGES` (page cap per vision pass, default `8`), `MAX_DOWNLOAD_BYTES` (download cap per file, default 500 MiB), `MAX_PAGES` (page cap per parsed PDF, default `2000`), `MAX_TOTAL_TEXT_CHARS` (extracted-text cap per PDF, default 20M chars), `PDF_PARSE_TIMEOUT_S` (parse deadline per file, default `120` s); `file_connector_names` bound as `FILE_CONNECTOR_NAMES` (comma-separated connector names, e.g. `<your-connector-name>`; default `nextcloud`) ; optional `FILE_CONNECTOR_URL_HOSTS` (comma-separated allowlist of hosts for the connector-returned download/upload URLs; unset = https scheme required, host unrestricted) |

The worker image system-installs `ghostscript`, `tesseract-ocr` with the `deu` and `eng` language packs plus `osd`, `jbig2dec`, and `libreoffice-writer` for ODF-to-PDF conversion (package list: `deploy/docker/worker-packages/workflows.txt`). The base images and the build frontend are digest-pinned in the Dockerfile; Dependabot keeps the digests current.

Discovery after every start: the worker automatically registers all workflow modules from `apps/worker/src/worker/workflows/` (recursively, including the area subpackages `pdf/`, `odf/`, their `steps/`, and the shared `util/`) via `discover_all_workflows_in_package("worker.workflows")`. In normal operation, all workflows from [WORKFLOWS.md](WORKFLOWS.md) (`pdf-scanner-processor`, the `pdf-*` steps, `odf-text-to-pdf`) and all activities must appear in the logs, without OOM or import errors.

## Quality gates (CI)

[`.github/workflows/ci.yml`](.github/workflows/ci.yml) is the single gate. It runs on every PR and on every push to `main`, and every check is **blocking**: `uv sync --all-packages --frozen`, ruff lint, ruff format, semgrep (capability workflow rules), strict mypy, the worker/cli/utils test suites, and a worker-coverage floor of **75%** (`--cov-fail-under=75`; current level ~76%, to be ratcheted upward deliberately). Tool versions are pinned in the workflow (ruff 0.17.6, mypy 2.4.1, semgrep 1.176.0) so runs are reproducible. The outcome of every step lands as one upserted PR comment (marker `<!--ci-quality-report-->`) and, on main, in the job summary.

## Update process

1. Create a branch from `main`, push the changes (code with tests, keep the docs up to date).
2. Create a pull request; the CI gate must be green before the merge - also for self-approved PRs (AGENTS.md). Merge into `main`.
3. Restart the deployment with the merge commit SHA (parameters as above).
4. Wait for readiness, then check the worker logs: all activities registered, no errors.
5. Verification run: recommended a dry run (`apply_changes: false`) on a real document; only then a real run.

## Releases and SBOM

Release tagging itself is defined in AGENTS.md (annotated tag `vX.Y.Z` on the merge commit). The release pipeline is fully automated (issue #95) and event-driven in three stages:

1. **Start** `.github/workflows/release.yml` via `workflow_dispatch` (Run workflow; inputs optional: `bump` defaults to `auto`). The `main_ci_green` guard always applies and cannot be overridden: if the latest CI run on `main` is still running, the guard **waits for it** (up to 10 min, `MAX_CI_WAIT_S`) and only releases on green — dispatching right after a merge is fine; a red main CI still blocks. `force=true` overrides only the monthly cadence guard (hotfixes/security releases outside the 30-day cadence). Job `prepare` runs the guards (monthly cadence: last tag >= 30 days old; `Unreleased` section of `CHANGELOG.md` non-empty; latest `ci.yml` run on `main` green; computed tag not yet existing; `RELEASE_TOKEN` secret present), computes the next version from the merged PR titles since the last tag (`feat:*` -> minor, `breaking` -> major, otherwise patch), runs `.github/scripts/prepare_release.py` (version in all 5 pyprojects - root + 4 members - plus changelog rollover), enforces a diff whitelist (only the 6 release files may change), and opens the release PR: branch `release/vX.Y.Z`, live PR labeled `release`, body with the merged PRs and the new changelog section. Auto-merge is queued by `pr-enable-autocomplete.yaml`.
2. **Approve** the release PR (the only human gate besides starting; the main ruleset additionally requires green CI + CodeQL). Job `tag` fires on the merged PR and pushes the annotated tag `vX.Y.Z` via the `RELEASE_TOKEN` repo secret (one-time setup: fine-grained PAT of the repo owner with `Contents: write` and `Workflows: read and write` on this repo (the Workflows permission is required because a tag push that references commits containing `.github/workflows/` files is otherwise rejected with GH013), stored as repo secret `RELEASE_TOKEN`; passed as `http.extraHeader`, never in the URL) because the tag ruleset blocks the default `GITHUB_TOKEN` from creating tags.
Permission model (deliberately least-privilege): the repo setting Settings → Actions → "Allow GitHub Actions to create and approve pull requests" stays **off**, so workflows can never create or approve PRs. The release PR is therefore created by `RELEASE_TOKEN` (PAT permissions: `Metadata: read`, `Contents: write`, `Workflows: read and write`, `Pull requests: write`, `Issues: write`), and the tag push also uses `RELEASE_TOKEN` because the tag ruleset blocks `GITHUB_TOKEN`. Everything else — release-branch push, GitHub release + SBOM asset, bump commit on `main`, milestone close — uses the ephemeral per-job `GITHUB_TOKEN` (`contents: write` / `issues: write` per job). Alternative, if you prefer the setting over PAT scopes: enable the checkbox and let `prepare` create the PR with `GITHUB_TOKEN` (job permission `pull-requests: write`).

3. `.github/workflows/post_release.yaml` runs on the tag push `v*.*.*`: job `sbom` creates the GitHub release with generated notes and attaches `sbom.spdx.json` (SPDX JSON via pinned, sha256-verified syft; the Python lock `uv.lock` is cataloged by syft's python cataloger, JS deps from `bun.lock` where supported); job `bump` pushes the "Bump to Next Version" commit to `main` (`.github/scripts/bump_unreleased.py`, idempotent); job `milestone` closes the milestone named like the tag without `v` (e.g. `0.5.1`) and appends still-open issues to the release notes; job `health` verifies annotated tag, release + SBOM asset, bump commit on main and closed milestone, and fails loudly on any gap.

Manual steps per release: start the pipeline, approve the release PR — nothing else. If a stage fails, re-run that workflow run (each stage is idempotent: existing tag or open release PR is detected and skipped). If the `tag` job failed after the release PR already merged (and the bug is fixed meanwhile), re-run only the tag job: dispatch "Release pipeline" with `retag_pr=<PR-number>` (e.g. `retag_pr=111`) — `prepare` is skipped, only `tag` runs for that PR, then post-release fires as usual. Hotfix/security release: branch `hotfix/vX.Y.(Z+1)` from the tag, PR labeled `release`, or dispatch with `force=true` + `bump=patch`; rollback is always a new patch release — tags are locked by the tag ruleset and never rewritten. The worker image itself is scanned in CI (trivy gate); an image SBOM attached to releases is a possible follow-up. Signing/provenance attestation of the SBOM is out of scope for now.

## Logs

- Runtime logs in the Studio (Deployment → Logs) or via MCP `get_workflow_deployment_logs`.
- `worker/workflows/util/ocr.py` logs start, end, duration, and errors of every OCR run; progress of long runs is visible there.
- Heartbeats (every 30 s on OCR/download/upload) detect worker crashes within 2 minutes and trigger activity retries (2 attempts per activity).

## Operating conventions

- **Dry run first**: always check new or changed workflows with `apply_changes: false` against a real document first.
- **Manual starts only**: no schedule, no webhook; rationale in ARCHITECTURE.md. Heavy processing only after a completed scan job.
- **Backup strategy** (rules: see ARCHITECTURE.md "Backup strategy"): the orchestrator parks every raw scan under `.originals/pdf-scanner-processor/` - the only automatic backup in the scanner-inbox flow. Step workflows back up only on explicit opt-in (`keep_original: true`, default `false`; alternating merge then uses a `<target name>/` subfolder, the other steps park the file directly); intermediate states are covered by Nextcloud file versioning. Clean up `.originals` by hand once the results are verified; the workflows never delete.

## Known limitations

- **No moves between team stores**: the Nextcloud connector supports `files_move` only within one file area. Files that need to be sorted from the scanner inbox into another area are copied via `files_copy`; the originals in the scanner inbox have to be deleted by hand afterwards. A later step (an extension of pdf-scanner-processor) can move the sorting into the worker directly.
- **No deletion via the connector**: `files_delete` does not exist. Whatever must be removed for good (duplicate parts, consumed originals) is cleaned up by the user by hand.
- **OCR limits**: `ocrmypdf -j 1` per file and `MAX_CONCURRENT_OCR = 2` in parallel (memory protection of the managed instance); at most 200 files per pdf-ocr run. Large batches are better processed locally.
- **Compression limits**: Ghostscript per file with `MAX_CONCURRENT_COMPRESS = 2` in parallel; at most 200 files per pdf-compress run. Hard rule: no image is downsampled below 300 dpi by any profile (OCR-safe floor).
- **Per-file input limits** (issue #87): downloads are capped at `MAX_DOWNLOAD_BYTES` (default 500 MiB), parsing at `MAX_PAGES` (2000) pages, `MAX_TOTAL_TEXT_CHARS` (20M chars) extracted text and a `PDF_PARSE_TIMEOUT_S` (120 s) deadline; over-limit files are reported as `error` per file instead of stalling or OOM-killing the worker.
- **OCR on handwritten content** (e.g. handwritten numbers on receipts) is unreliable; the vision fallback (step 2.6) catches such cases in the orchestrator.
