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
| Secrets | `scan_inbox_folder` bound as environment variable `SCAN_INBOX_FOLDER`; optional environment variables `MAX_CONCURRENT_OCR` (parallel OCR/scan activities, default `2` — raise to 3-4 only on stronger hardware, it is the OOM guard), `MAX_CONCURRENT_COMPRESS` (parallel Ghostscript activities of pdf-compress, default `2`), `OCR_QUALITY_MIN_CONFIDENCE` (low_confidence threshold of the OCR quality heuristic, default `0.6`), `PDF_VISION_MODEL` (vision model of the pdf-vision step, default `mistral-small-latest`), `PDF_VISION_THRESHOLD` (default `0.6`), `MAX_VISION_PAGES` (page cap per vision pass, default `8`), `MAX_DOWNLOAD_BYTES` (download cap per file, default 500 MiB), `MAX_PAGES` (page cap per parsed PDF, default `2000`), `MAX_TOTAL_TEXT_CHARS` (extracted-text cap per PDF, default 20M chars), `PDF_PARSE_TIMEOUT_S` (parse deadline per file, default `120` s); `file_connector_names` bound as `FILE_CONNECTOR_NAMES` (comma-separated connector names, e.g. `<your-connector-name>`; default `nextcloud`) |; optional `FILE_CONNECTOR_URL_HOSTS` (comma-separated allowlist of hosts for the connector-returned download/upload URLs; unset = https scheme required, host unrestricted) |

The worker image system-installs `ghostscript`, `tesseract-ocr-all`, and `jbig2dec` (package list: `deploy/docker/worker-packages/workflows.txt`).

Discovery after every start: the worker automatically registers all workflow modules from `apps/worker/src/worker/workflows/` (recursively, including `workflows/steps/`) via `discover_all_workflows_in_package`. In normal operation, the four workflows `pdf-scanner-processor`, `pdf-ocr`, `pdf-alternating-merge`, `pdf-split` and all activities from [WORKFLOWS.md](WORKFLOWS.md) must appear in the logs, without OOM or import errors.

## Quality gates (CI)

[`.github/workflows/ci.yml`](.github/workflows/ci.yml) is the single gate. It runs on every PR and on every push to `main`, and every check is **blocking**: `uv sync --all-packages --frozen`, ruff lint, ruff format, semgrep (capability workflow rules), strict mypy, the worker/cli/utils test suites, and a worker-coverage floor of **55%** (`--cov-fail-under=55`; current level 58%, to be ratcheted upward deliberately). Tool versions are pinned in the workflow (ruff 0.17.6, mypy 2.4.1, semgrep 1.176.0) so runs are reproducible. The outcome of every step lands as one upserted PR comment (marker `<!--ci-quality-report-->`) and, on main, in the job summary.

## Update process

1. Create a branch from `main`, push the changes (code with tests, keep the docs up to date).
2. Create a pull request; the CI gate must be green before the merge - also for self-approved PRs (AGENTS.md). Merge into `main`.
3. Restart the deployment with the merge commit SHA (parameters as above).
4. Wait for readiness, then check the worker logs: all activities registered, no errors.
5. Verification run: recommended a dry run (`apply_changes: false`) on a real document; only then a real run.

## Releases and SBOM

Release tagging itself is defined in AGENTS.md (annotated tag `vX.Y.Z` on the merge commit). The release pipeline is automated (issue #78): start `.github/workflows/release.yml` via `workflow_dispatch` (Run workflow). It computes the next version from the merged PR titles since the last tag, opens the release PR (`release/vX.Y.Z`, version bump + changelog via `.github/scripts/prepare_release.py`), waits for your approval + auto-merge, and then pushes the annotated tag itself. Cadence: monthly — it only proceeds when the last tag is at least 30 days old and at least one PR merged since then (override via the `force` input). The tag push needs the `RELEASE_TOKEN` repo secret (one-time setup: fine-grained PAT of the repo owner with `Contents: write` on this repo, stored as repo secret `RELEASE_TOKEN`) because the tag ruleset blocks the default `GITHUB_TOKEN` from creating tags. Manual steps per release: start the pipeline, approve the release PR — nothing else. Additionally, [`.github/workflows/post_release.yaml`](.github/workflows/post_release.yaml) runs on every tag push matching `v*.*.*` and does the whole post-merge bookkeeping automatically: job `sbom` generates an SPDX JSON SBOM of the source tree with a pinned syft release binary (the Python lock `uv.lock` is cataloged by syft's python cataloger; JS deps from `bun.lock` where supported) and attaches it to the GitHub release as `sbom.spdx.json`, creating the release with generated notes if it does not exist yet; job `bump` pushes the "Bump to Next Version" commit to `main` (`.github/scripts/bump_unreleased.py` re-creates the empty Unreleased section in both changelogs; idempotent, direct push allowed by the main ruleset). If the workflow fails, run both steps manually. The worker image itself is scanned in CI (trivy gate); an image SBOM attached to releases is a possible follow-up. Signing/provenance attestation of the SBOM is out of scope for now.

## Logs

- Runtime logs in the Studio (Deployment → Logs) or via MCP `get_workflow_deployment_logs`.
- `worker/ocr.py` logs start, end, duration, and errors of every OCR run; progress of long runs is visible there.
- Heartbeats (every 30 s on OCR/download/upload) detect worker crashes within 2 minutes and trigger activity retries (2 attempts per activity).

## Operating conventions

- **Dry run first**: always check new or changed workflows with `apply_changes: false` against a real document first.
- **Manual starts only**: no schedule, no webhook; rationale in ARCHITECTURE.md. Heavy processing only after a completed scan job.
- **Backup strategy** (rules: see ARCHITECTURE.md "Backup strategy"): the orchestrator parks every raw scan under `.originals/pdf-scanner-processor/` - the only automatic backup in the scanner-inbox flow. Step workflows back up only on explicit opt-in (`keep_original: true`, default `false`; alternating merge then uses a `<target name>/` subfolder, the other steps park the file directly); intermediate states are covered by Nextcloud file versioning. Clean up `.originals` by hand once the results are verified; the workflows never delete.

## Naming rules (AGENTS.md)

Folder-specific naming rules live as `AGENTS.md` in the respective folder or a parent folder — the nearest one wins (e.g. an AGENTS.md in the scanner inbox or above it). Only the standalone AI-naming steps (`pdf-alternating-merge` without an explicit `title`, `pdf-split` with `name_parts: true`) load them via the `load-naming-rules` activity (max. 4000 characters) and pass them to the model with priority over the base prompt. The orchestrator `pdf-scanner-processor` names deterministically (original name + ` processed` suffix) and never loads a folder AGENTS.md into a prompt — that was a prompt-injection vector (issue #88). AGENTS.md content is private — it is never reflected in this repository. Changes to AGENTS.md take effect from the next standalone-step run, without a redeploy.

## Known limitations

- **No moves between team stores**: the Nextcloud connector supports `files_move` only within one file area. Files that need to be sorted from the scanner inbox into another area are copied via `files_copy`; the originals in the scanner inbox have to be deleted by hand afterwards. A later step (an extension of pdf-scanner-processor) can move the sorting into the worker directly.
- **No deletion via the connector**: `files_delete` does not exist. Whatever must be removed for good (duplicate parts, consumed originals) is cleaned up by the user by hand.
- **OCR limits**: `ocrmypdf -j 1` per file and `MAX_CONCURRENT_OCR = 2` in parallel (memory protection of the managed instance); at most 200 files per pdf-ocr run. Large batches are better processed locally.
- **Compression limits**: Ghostscript per file with `MAX_CONCURRENT_COMPRESS = 2` in parallel; at most 200 files per pdf-compress run. Hard rule: no image is downsampled below 300 dpi by any profile (OCR-safe floor).
- **Per-file input limits** (issue #87): downloads are capped at `MAX_DOWNLOAD_BYTES` (default 500 MiB), parsing at `MAX_PAGES` (2000) pages, `MAX_TOTAL_TEXT_CHARS` (20M chars) extracted text and a `PDF_PARSE_TIMEOUT_S` (120 s) deadline; over-limit files are reported as `error` per file instead of stalling or OOM-killing the worker.
- **OCR on handwritten content** (e.g. handwritten numbers on receipts) is unreliable; the vision fallback (step 2.6) catches such cases in the orchestrator.
