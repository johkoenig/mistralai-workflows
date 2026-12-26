<!-- SPDX-License-Identifier: AGPL-3.0-only -->

<!-- SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors -->

# Operations

> Language: English · [Deutsche Version](OPERATIONS.de.md)

Deployment and operating rules for `mistralai-workflows`. Workflow usage: [README.md](README.md) and [WORKFLOWS.md](WORKFLOWS.md); architecture:
[ARCHITECTURE.md](ARCHITECTURE.md).

## Deployment

One repository, one managed deployment. The concrete parameters of the `mistralai-workflows` deployment:

| Parameter         | Value                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    |
|-----------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Deployment name   | `mistralai-workflows`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    |
| GitHub repository | `https://github.com/johkoenig/mistralai-workflows`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| Build context     | `.`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| Dockerfile        | `deploy/docker/Dockerfile.worker`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| Hardened          | `true` (mandatory, because all workflows use `on_behalf_of=True`)                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| Secrets           | `file_connectors_nextcloud_mcp` bound as environment variable `FILE_CONNECTORS_NEXTCLOUD_MCP` (comma-, semicolon- or whitespace-separated names of the file connectors, e.g. `<your-connector-name>`; the connectors must implement the MCP for Cloud (mcp-for-nextcloud) file tool interface - Nextcloud App Store: [mcp-for-nextcloud](https://apps.nextcloud.com/apps/mcp), version >= 1.0.0; no default: unset or empty mounts no file connector and every file workflow fails deterministically at its first file operation naming the variable); optional environment variables `MAX_CONCURRENT_OCR` (parallel OCR/scan activities, default `2` — raise to 3-4 only on stronger hardware, it is the OOM guard), `MAX_CONCURRENT_COMPRESS` (parallel Ghostscript activities of pdf-compress, default `2`), `OCR_QUALITY_MIN_CONFIDENCE` (low_confidence threshold of the OCR quality heuristic, default `0.6`), `PDF_VISION_MODEL` (vision model of the pdf-vision step, default `mistral-small-latest`), `PDF_VISION_THRESHOLD` (default `0.6`), `MAX_VISION_PAGES` (page cap per vision pass, default `8`), `MAX_DOWNLOAD_BYTES` (download cap per file, default 500 MiB), `MAX_PAGES` (page cap per parsed PDF, default `2000`), `MAX_TOTAL_TEXT_CHARS` (extracted-text cap per PDF, default 20M chars), `PDF_PARSE_TIMEOUT_S` (parse deadline per file, default `120` s); optional `FILE_CONNECTOR_URL_HOSTS` (comma-, semicolon- or whitespace-separated allowlist of hosts for the connector-returned download/upload URLs; unset = https scheme required, host unrestricted) |

The worker image system-installs `ghostscript`, `tesseract-ocr` with the `deu` and `eng` language packs plus `osd`, `jbig2dec`, and `libreoffice-writer` for
ODF-to-PDF conversion (package list: `deploy/docker/worker-packages/workflows.txt`). For font coverage in ODF-to-PDF (#197) the image also installs the free
Tier 1 font packages (Liberation, Carlito, Caladea, DejaVu, URW base35) plus Selawik via a sha256-pinned download
(`deploy/docker/worker-packages/install-fonts.sh`); the build flag `ACCEPT_MS_CORE_FONTS_EULA` (default `false`, fail-closed) additionally installs the MS Core
Fonts via `ttf-mscorefonts-installer`. Setting it to `true` is the operator's own declaration that they accept the MS Core Fonts EULA
([MS Core Fonts EULA](https://corefonts.sourceforge.net/eula.htm)) and take responsibility for its conditions — in particular no profitable or product
distribution of the fonts or of an image containing them, and no modification beyond document subsetting; flag-enabled images are private to that deployment and
must never be pushed to a public registry. The base images and the build frontend are digest-pinned in the Dockerfile; Dependabot keeps the digests current.

**Enabling the flag on a managed (Mistral Studio) deployment** — the build flag cannot be set directly on the deployment, a workspace secret is required first:

1. Create the workspace secret in the Mistral Studio secret manager. Secret names there are lowercase by design, e.g. `accept_ms_core_fonts_eula`, with the
   value `true` (the value is passed to the build verbatim; anything other than `true` keeps the build fail-closed).
2. Bind it on the deployment as the environment variable / Dockerfile build arg `ACCEPT_MS_CORE_FONTS_EULA` (uppercase, matching the `ARG` in
   `deploy/docker/Dockerfile.worker`). The deploy API exposes a bound workspace secret as both an env var and a build arg under that name.
3. Note the case convention: **secret-manager names are lowercase, deployment binding names are uppercase**. Referencing a secret name that does not exist in
   the workspace makes the deploy call fail with HTTP 424 before any build starts.
4. Redeploying without the binding silently returns to the default `false` (fail-closed) — and the flag-enabled image stays private to that deployment, as
   stated above.

Discovery after every start: the worker automatically registers all workflow modules from `apps/worker/src/worker/workflows/` (recursively, including the area
subpackages (listed in [ARCHITECTURE.md](ARCHITECTURE.md)), their `steps/`, and the shared `util/`) via `discover_all_workflows_in_package("worker.workflows")`.
In normal operation, all workflows from [WORKFLOWS.md](WORKFLOWS.md) (`email-smtp-send`, `http-request`, the `odf-*` and `pdf-*` steps) and all activities must
appear in the logs, without OOM or import errors. Exception: the profile-based step is registered only when at least one of its profiles is fully configured
(fail-closed): `email-smtp-send` needs a complete `EMAIL__<PROFILE>__*` mail profile. Without such a profile the step is absent from the logs by design, and
incomplete profiles are logged with their reason at startup.

## Quality gates (CI)

[`.github/workflows/ci.yml`](.github/workflows/ci.yml) (productive pipeline) and [`.github/workflows/eg.yml`](.github/workflows/eg.yml) (Engineering Guidelines
pipeline) are the two full pipelines. [`.github/workflows/eg-pr-metadata.yml`](.github/workflows/eg-pr-metadata.yml) is the dedicated PR metadata gate, and
[`.github/workflows/eg-issue-metadata.yaml`](.github/workflows/eg-issue-metadata.yaml) assists issue triage without failing. The full pipelines run on every PR
and on every push to `main`; the metadata workflow runs on pull-request metadata events, and every required check is **blocking**:
`uv sync --all-packages --frozen`, ruff lint, ruff format, semgrep (capability workflow rules), strict mypy, the worker/cli/utils test suites, and a
worker-coverage floor of **80%** (single source of truth: `COVERAGE_FLOOR` in `.github/workflows/ci.yml`; raise it further only with intent). Tool versions are
pinned in the workflow (ruff 0.17.6, mypy 2.4.1, semgrep 1.176.0) so runs are reproducible. The aggregate jobs `ci-gate` (ci.yml), `eg` (eg.yml), and
`DEV-50: metadata checks are green before merge` (eg-pr-metadata.yml) are the required status checks on `main` and `release/*` (see [RELEASE.md](RELEASE.md));
each fails when any other job in its workflow is not green, so a red or missing gate blocks the merge by itself, and the per-job outcome is visible in the
Actions check runs.

## Update process

1. Create a branch from `main`, push the changes (code with tests, keep the docs up to date).
2. Create a pull request; the CI gate must be green before the merge - also for self-approved PRs (AGENTS.md). Merge into `main`.
3. Restart the deployment with the merge commit SHA (parameters as above).
4. **Registry sync (mandatory):** apply the `WORKFLOW_META` (`display_name`, `description`) of every workflow module at this commit via the Update Workflow API.
   Never edit registry metadata manually in Studio; the modules are the only source (AGENTS.md, issue #151).
5. **Registry reconciliation (mandatory):** archive every registered workflow that no longer exists in the code at this commit — no fixed list, compare
   registrations against the modules; stop deployments that only serve archived names.
6. Wait for readiness, then check the worker logs: all activities registered, no errors.
7. Verification run: recommended a dry run (`apply_changes: false`) on a real document; only then a real run.

## Releases and SBOM

The release flow v2 (issue #95) is fully automated and event-driven; the normative description is [RELEASE.md](RELEASE.md) (German:
[RELEASE.de.md](RELEASE.de.md)).

In short: run workflow **release-invoke** (`workflow_dispatch`; `bump` defaults to `auto`). It guards (commits on main since the last bump, latest main CI green
\- waits while running, computed tag absent, `RELEASE_TOKEN` present), computes vX.Y.Z from the merged PR titles since the last tag, and creates `release/vX.Y.Z`
(commit 1: changelog `[X.Y.Z]` + 5 pyprojects `X.Y.Zrc1`), `maint/finalize-vX.Y.Z` (commit 2: final version) with PR #A into the release branch, and
`maint/bump-to-vX.Y.Z` (commit 3: next `.dev0` + fresh Unreleased) with PR #B into main. Approve both PRs - auto-merge is queued automatically
(`pr-enable-autocomplete.yaml` covers main and `release/*` bases); the only human steps are starting the pipeline and approving the two PRs.

Merging PR #A pushes the final-version commit onto `release/*`, which triggers **release-finalize**: annotated tag `vX.Y.Z` via the `RELEASE_TOKEN` repo secret
(one-time setup: fine-grained PAT of the repo owner with `Contents: write`, `Pull requests: write`, `Issues: write`, `Metadata: read` and
`Workflows: read and write` - the Workflows permission is mandatory because tag pushes referencing commits with `.github/workflows/` files are otherwise
rejected with GH013; passed as `http.extraHeader`, never in the URL; the tag ruleset blocks `GITHUB_TOKEN`), GitHub release with the `sbom.spdx.json` asset
(pinned, sha256-verified syft) in the **same** release-create call - immutable releases reject later uploads - plus milestone close and a health check. The repo
setting "Allow GitHub Actions to create and approve pull requests" stays **off** (least privilege): PRs and the tag are created/pushed with `RELEASE_TOKEN`.

Rulesets (owner, one-time): `release/*` like main (no direct pushes, PR + approval + code-owner review + the required `ci-gate`, `eg`, and metadata aggregate
checks; admin bypass for the token; locked forever) and `maint/*` (technical, no human pushes). Repo setting "Automatically delete head branches" on, so
`maint/*` is deleted after its PRs merge. Release branches are kept forever and are the only branches carrying a final version; main always carries only
`.dev0`. RC fixes: PR against `release/vX.Y.Z` - the rebase chain in `release-finalize` carries them into both flow PRs (no cherry-pick needed while PR #B is
open). Rollback is always a new patch release; tags are never rewritten (tag ruleset). The worker image is scanned in CI (trivy gate); an image SBOM on releases
is a possible follow-up; SBOM signing/provenance is out of scope for now.

## Logs

- Runtime logs in the Studio (Deployment → Logs) or via MCP `get_workflow_deployment_logs`.
- `apps/worker/src/worker/workflows/util/ocr.py` logs start, end, duration, and errors of every OCR run; progress of long runs is visible there.
- Heartbeats (every 30 s on OCR/download/upload) detect worker crashes within 2 minutes and trigger activity retries (2 attempts per activity).

## Operating conventions

- **Dry run first**: always check new or changed workflows with `apply_changes: false` against a real document first.
- **Manual starts only**: no schedule, no webhook; rationale in ARCHITECTURE.md. Heavy processing only after a completed scan job.
- **Backup strategy** (rules: see ARCHITECTURE.md "Backup strategy"): the orchestrator parks every raw scan under `.originals/pdf-scanner-processor/` - the only
  automatic backup in the scanner-inbox flow. Step workflows back up only on explicit opt-in (`keep_original: true`, default `false`; alternating merge then
  uses a `<target name>/` subfolder, the other steps park the file directly); intermediate states are covered by Nextcloud file versioning. Clean up
  `.originals` by hand once the results are verified; the workflows never delete.

## Known limitations

This section is the single authoritative reference (per language) for profile/secret key names, defaults and profile registration behavior; `.env.example`,
README, ARCHITECTURE and WORKFLOWS link here instead of restating them.

- **Mail profiles** (`email-smtp-send`, issue #81): each mail profile is a set of workspace secrets bound as `EMAIL__<PROFILE>__*` environment variables
  (`SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_SECURITY` = `starttls` (default) or `ssl`, `FROM_ADDRESS`, optional `FROM_NAME`/`REPLY_TO`,
  `ALLOWED_RECIPIENTS`, optional `SUBJECT_PREFIX` (default: profile name) and `MAX_MAILS_PER_HOUR` (default 20)). A new mailbox is a new profile in the secrets,
  no code change. Credentials are never logged, not even in structured log context. The hourly cap is in-memory per worker process: with the single-worker
  deployment it holds deployment-wide; with several workers it is per worker.
- **No moves between team stores**: the Nextcloud connector supports `files_move` only within one file area. Files that need to be sorted from the scanner inbox
  into another area are copied via `files_copy`; the originals in the scanner inbox have to be deleted by hand afterwards. A later step (an extension of
  pdf-scanner-processor) can move the sorting into the worker directly.
- **No deletion via the connector**: `files_delete` does not exist. Whatever must be removed for good (duplicate parts, consumed originals) is cleaned up by the
  user by hand.
- **OCR limits**: `ocrmypdf -j 1` per file and `MAX_CONCURRENT_OCR = 2` in parallel (memory protection of the managed instance); at most 200 files per pdf-ocr
  run. Large batches are better processed locally.
- **Compression limits**: Ghostscript per file with `MAX_CONCURRENT_COMPRESS = 2` in parallel; at most 200 files per pdf-compress run. Hard rule: no image is
  downsampled below 300 dpi by any profile (OCR-safe floor).
- **Per-file input limits** (issue #87): downloads are capped at `MAX_DOWNLOAD_BYTES` (default 500 MiB), parsing at `MAX_PAGES` (2000) pages,
  `MAX_TOTAL_TEXT_CHARS` (20M chars) extracted text and a `PDF_PARSE_TIMEOUT_S` (120 s) deadline; over-limit files are reported as `error` per file instead of
  stalling or OOM-killing the worker.
- **OCR on handwritten content** (e.g. handwritten numbers on receipts) is unreliable; the vision fallback (step 2.6) catches such cases in the orchestrator.
