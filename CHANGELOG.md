<!-- SPDX-License-Identifier: AGPL-3.0-only -->

<!-- SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors -->

# Changelog

> Language: English

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to
[Semantic Versioning](https://semver.org/spec/v2.0.0.html). License: AGPL-3.0-only, see [LICENSE](LICENSE).

Entries are one-liners; the ticket is linked manually in parentheses at the end (`.../issues/NN`) — the pull request (`.../pull/NN`) only when there is no
ticket. `Unreleased` carries no link definition (it would need updating on every push); released versions link to their tag or PR via the definitions at the
bottom.

## [Unreleased]

### Added

### Changed

### Deprecated

### Removed

### Fixed

- pdf-vision: workdir cleanup moved out of workflow code into the `vision-cleanup-workdir` activity (Temporal sandbox violation); failed vision runs now release
  the workdir and end in a terminal per-file error. ([#365](https://github.com/johkoenig/mistralai-workflows/issues/365))

### Security

## [0.10.1] - 2026-12-28

### Changed

- Architecture decisions are recorded as MADR ADRs in `docs/adr/` (EG-DOC-40) instead of the ARCHITECTURE.md section; the stale EG-DOC-05 references are
  removed. ([#276](https://github.com/johkoenig/mistralai-workflows/issues/276))
- The contributor docs follow the EG-DOC-20 reference chain (README.md, CONTRIBUTING.md, AGENTS.md, `docs/adr/`) without replicating content, the PR template
  adopts the EG structure with `Refs` instead of `Closes`, and AI-agent merge/approve delegation is recorded (owner decision 2026-12-26).
  ([#276](https://github.com/johkoenig/mistralai-workflows/issues/276))
- The attribution and SPDX gates adopt Engineering Guidelines 2.1.0: `check_authors.py` resolves git identities through the fail-closed hierarchy (handle,
  exact, case-insensitive, umlaut-normalized name), `check_spdx_headers.py` enforces the EG-LAW-11 format matrix with the documented `.agents/` exclusion,
  `AUTHORS.md` entries are consolidated, and the docs describe commit-only EG-DEV-40 operator attribution.
  ([#308](https://github.com/johkoenig/mistralai-workflows/issues/308))
- AI-specific autonomy and working-method mandates are removed from `AGENTS.md`, `CONTRIBUTING.md`, `README.md` (+ `.de.md` mirror), and the PR template; the
  documentation follows a role-based approach under EG 2.1.0 while EG-DEV-40 attribution and EG-LAW-20 author rules remain intact.
  ([#314](https://github.com/johkoenig/mistralai-workflows/issues/314))
- PR and issue metadata and aggregate gates are migrated to EG 2.1.0 with dedicated metadata workflows, event-aware required checks, and removal of the legacy
  metadata jobs. ([#307](https://github.com/johkoenig/mistralai-workflows/issues/307))
- Dynamic-boundary return types under EG-COD-31 are reviewed per boundary: `unwrap_child_result` now returns `dict[str, Any]` with runtime validation, the five
  genuinely dynamic boundaries keep allowlist entries with concrete reasons, and a ratchet test proves stale entries and new bare-top-type annotations fail.
  ([#300](https://github.com/johkoenig/mistralai-workflows/issues/300))
- The Engineering Guidelines pin advances to 2.1.0: the rule catalog is no longer vendored under `rules/` but linked from the upstream repository,
  `eg.schema.json` matches the 2.1.0 schema, the superseded `check_issue_metadata.py` and its tests are removed, and the productive mypy gate follows the
  catalog pin 2.5.0. ([#306](https://github.com/johkoenig/mistralai-workflows/issues/306))
- Releases use the two-PR mainline flow into `main` (release PR + next-dev bump PR) with an exact-head CI-gated `release-tag` workflow; `release/*` and
  `maint/*` branches, RC commits, and the `release-invoke`/`release-finalize` workflows are removed.
  ([#311](https://github.com/johkoenig/mistralai-workflows/issues/311))
- ci.yml and eg.yml adopt the EG 2.1.0 reference pipeline structure (ADR-0004): the eg.yml aggregate is now `DEV-50: all checks are green before merge` with the
  event-aware gate, ci.yml remains the documented productive repository extension, and the release-tag workflow and main ruleset use the new required-check
  context. ([#311](https://github.com/johkoenig/mistralai-workflows/issues/311))
- The third-party license inventory (`THIRD-PARTY-LICENSES.md`) now covers every package of `uv.lock` and `bun.lock` with license and provenance, documents the
  grouping and exclusion rules, and the new `third-party-licenses` CI gate validates the lockfile coverage.
  ([#335](https://github.com/johkoenig/mistralai-workflows/issues/335))

### Removed

- Removed the non-user-facing German Markdown mirrors `ARCHITECTURE.de.md`, `CHANGELOG.de.md`, `OPERATIONS.de.md`, `RELEASE.de.md`, and `TESTING.de.md`;
  `README.de.md` and `WORKFLOWS.de.md` remain as the German user-facing documentation. ([#326](https://github.com/johkoenig/mistralai-workflows/issues/326))

### Fixed

- The documented coverage floor is 80% everywhere; `COVERAGE_FLOOR` in `.github/workflows/ci.yml` is its single source of truth.
  ([#251](https://github.com/johkoenig/mistralai-workflows/issues/251))
- Fixed nine stale documentation anchor links, renamed the German operations heading to 'Bekannte Limits' for an ASCII anchor, and wired the EG doc-link check
  as a DOC-32 gate ([#276](https://github.com/johkoenig/mistralai-workflows/issues/276))
- The PR template adopts the Engineering Guidelines structure (verification evidence, AI disclosure, review-finding artifact) and AGENTS.md documents the
  AI-assisted commit authorship convention again. ([#251](https://github.com/johkoenig/mistralai-workflows/issues/251))
- `compact_tables.py` keeps tables inside fenced code blocks literal, a CommonMark contract test guards the EG-DOC-30/31 fence style, and the PR template uses
  role-neutral reviewer wording (EG 2.1.0 alignment). ([#309](https://github.com/johkoenig/mistralai-workflows/issues/309))
- Connector failures in `ensure_folder` and `list_names` are no longer silently swallowed; they propagate to activity-level broad catches that return structured
  error results. Activities that lacked broad exception handling (`pdf_resize`, `pdf_rotate`, `pdf_split`, `pdf_vision`, `pdf_merge`, `pdf_scanner_processor`)
  now carry them. ([#299](https://github.com/johkoenig/mistralai-workflows/issues/299))
- Added negative control test proving ruff BLE001 flags undocumented broad catches (EXC-01), and format tests for structured error results (EXC-04). Batch
  isolation is proven by existing workflow tests (EXC-05). ([#299](https://github.com/johkoenig/mistralai-workflows/issues/299))

### Security

- HTTP auth profiles bind credentials to parsed scheme, host and effective port; legacy host allowlists default to HTTPS port 443 and cross-origin redirects
  strip credentials. ([#251](https://github.com/johkoenig/mistralai-workflows/issues/251))

## [0.10.0] - 2026-12-19

### Added

- The `odf-*-to-pdf` steps report the PDF page count of every converted file as `pages` and support the optional `expected_pages` input (a positive integer, or
  a basename -> integer map in folder mode): on a page-count mismatch the file fails closed with `error_kind` `page_count_mismatch` (expected vs. actual) and no
  PDF is written, so silent layout drift between authoring and worker environments (e.g. font-substitution reflow pushing content onto an extra page) is
  detected instead of shipped. ([#215](https://github.com/johkoenig/mistralai-workflows/issues/215))
- Converter purity principle for the `odf-*-to-pdf` workflows, documented in WORKFLOWS.md and the workflow specs: strict in/out conversion, no hardcoded
  alias/fallback tables, substitutions only via the caller-provided input maps (`substitute_missing_fonts`, `replace_missing_glyphs`), fail closed on any
  deviation (missing font, missing glyph, page-count mismatch), and the run report carries a structured `errors` list aggregating all per-file deviations (empty
  = faithful conversion). ([#216](https://github.com/johkoenig/mistralai-workflows/issues/216))
- New step workflow `pdf-rotate`: rotates all or selected pages of a single PDF by `-90`/`90`/`180`/`270` degrees — metadata-only (`/Rotate`, canonical range
  0–270, `-90` as the alias for 270), so text layers and OCR results survive and the operation is fully reversible by the inverse rotation; out-of-range page
  numbers are a hard `error`; dry run, `keep_original` backup under `.originals/pdf-rotate/`, and the standard input limits apply.
  ([#229](https://github.com/johkoenig/mistralai-workflows/issues/229))
- New step workflow `pdf-resize`: resizes every page of a single PDF to a target frame (`A3`/`A4`/`A5`/`Letter`/`custom` with `width_mm`/`height_mm`,
  orientation `auto`/`portrait`/`landscape`) and scales the content per scale mode (`none` centered and untouched, `shrink` just enough to fit, `fit` filling
  the frame in one dimension) via one uniform transformation matrix per page, so text layers and OCR results survive and the operation is fully reversible; dry
  run, `keep_original` backup under `.originals/pdf-resize/`, and the standard input limits apply.
  ([#230](https://github.com/johkoenig/mistralai-workflows/issues/230), [#231](https://github.com/johkoenig/mistralai-workflows/issues/231))
- Blocking Markdown quality gate in CI (`markdown-lint` job): `markdownlint-cli2` and `mdformat --check` on all Markdown files with pinned configs
  (`.markdownlint.yaml`, `.mdformat.toml`) and pinned tool versions; table separator rows use the space-free `|----|` style (enforced via the repo-local
  `mdformat-tight-table-sep` plugin); the language banner in the ten bilingual docs moved below the H1 and all existing violations resolved.
  ([#213](https://github.com/johkoenig/mistralai-workflows/issues/213))
- The `odf-*-to-pdf` steps check every non-trivial document character for glyph coverage in its effective font (`fc-list :charset=...`), fail closed with a
  `missing_glyphs` list (character, codepoint, font) when a glyph is missing, and support a strictly validated `replace_missing_glyphs` escape hatch applied to
  a working copy and reported as `glyph_substitutions`. ([#214](https://github.com/johkoenig/mistralai-workflows/issues/214))
- `pdf-vision` writes a single Markdown sidecar `<stem>.md` (metadata header, one `## Page N` section per page, trailing detected-elements section), reads all
  pages of the optional inclusive `start_page`/`end_page` range by default (no more skipping of pages with a text layer, #218), and never modifies the source
  PDF. ([#218](https://github.com/johkoenig/mistralai-workflows/issues/218))
- ARCHITECTURE.md gains the single-source "Interface conventions" section (input keys, file-name suffixes, run-report schema, backup/disposal rules); AGENTS.md
  and WORKFLOWS.md reference it instead of restating it. ([#225](https://github.com/johkoenig/mistralai-workflows/issues/225)) — implementing issues:
  ([#221](https://github.com/johkoenig/mistralai-workflows/issues/221)), ([#222](https://github.com/johkoenig/mistralai-workflows/issues/222)),
  ([#223](https://github.com/johkoenig/mistralai-workflows/issues/223)), ([#224](https://github.com/johkoenig/mistralai-workflows/issues/224))

### Changed

- Uniform file-name suffix convention (lowercase, underscore separator): orchestrator rename `<stem>_processed.pdf`, merged pair `<stem>_merged_processed.pdf`,
  merge outputs `<stem>_merged.pdf`, split parts `<stem>_01-05.pdf`, intermediate merged-pair name `Scan_merged_<N>.pdf`; naming helpers centralized in
  `util/pdf_ops.py`. ([#221](https://github.com/johkoenig/mistralai-workflows/issues/221))
- Input-key cleanup: `http-request` renames `auth_profile` to `profile` and gains `apply_changes` (false = no write to `output_path`), `pdf-compress` renames
  `profile` to `quality`, `pdf-vision` drops the unused `languages` input, and `pdf-scanner-processor` accepts `target_path` as a single file or folder only (no
  `|`-separated list) and passes `quality`/`pdfa` to the compress child. ([#223](https://github.com/johkoenig/mistralai-workflows/issues/223))
- `keep_original` defaults to false everywhere including the orchestrator (step 1 parks raw scans under `.originals/pdf-scanner-processor/` only on opt-in);
  with `keep_original=false` the merge-like workflows (pdf-duplex-merge, pdf-merge, pdf-split) move their sources to the folder's `.trashbin` after a successful
  `apply_changes=true` run (flat layout, collision suffix, never deleted); folder listings skip all dot-directories.
  ([#222](https://github.com/johkoenig/mistralai-workflows/issues/222))
- Uniform run-report schema for all 12 workflows (`target`, `kind`, `applied`, `actions[]` with `path`/`output`/`action`, `error` on early abort; dry runs
  report `applied=false`, `action=planned`). ([#224](https://github.com/johkoenig/mistralai-workflows/issues/224))

### Security

- `http-request`: `_safe_url` now strips URL userinfo as well, so credentials embedded as `https://user:pass@host/` no longer appear in worker logs or run
  reports, and `validate_url` rejects such URLs outright (credentials come from server-side profiles only).
  ([#236](https://github.com/johkoenig/mistralai-workflows/issues/236))
- PDF/ODF downloads: connector-listed file names are reduced to their basename before joining the local workdir, so a name containing path segments can never
  write outside the per-run download directory (hardens the scan-probe, `pdf-vision` and ODF conversion sinks).
  ([#236](https://github.com/johkoenig/mistralai-workflows/issues/236))

## [0.9.0] - 2026-12-13

### Added

- `pdf-vision` reports the document type and non-printed elements (handwriting, stamps, signatures, checkboxes with position and verbatim content) in the
  `/VisionOcrPass` metadata flag and the run report. ([#195](https://github.com/johkoenig/mistralai-workflows/issues/195))
- The worker image ships free Tier 1 fonts (Liberation, Carlito, Caladea, DejaVu, URW base35, Selawik) for ODF-to-PDF, optional MS Core Fonts via the build flag
  `ACCEPT_MS_CORE_FONTS_EULA`, and the `odf-*-to-pdf` steps check requested fonts against the installed inventory, fail with a `missing_fonts` list, or apply a
  strictly validated caller-provided `substitute_missing_fonts` map to a working copy and report it as `substitutions`.
  ([#197](https://github.com/johkoenig/mistralai-workflows/issues/197))

### Changed

- `pdf-scanner-processor` start input `target_path` is now a required start input; there is no deployment-side default anymore (breaking in the 0.x phase).
  ([#196](https://github.com/johkoenig/mistralai-workflows/issues/196))
- The env var `FILE_CONNECTOR_NAMES` (deployment secret `file_connector_names`) is renamed to `FILE_CONNECTORS_NEXTCLOUD_MCP` (secret
  `file_connectors_nextcloud_mcp`) and the `nextcloud` fallback is removed: unset or empty mounts no file connector, and every file workflow then fails
  deterministically at its first file operation with an error naming the variable; the configured connectors must implement the MCP for Cloud
  (mcp-for-nextcloud) file tool interface (app store: [Nextcloud App Store](https://apps.nextcloud.com/apps/mcp), version >= 1.0.0).
  ([#196](https://github.com/johkoenig/mistralai-workflows/issues/196))
- `pdf-vision` renders pages at 300 dpi as JPEG (new env knobs `VISION_RENDER_DPI`, `VISION_JPEG_QUALITY`; render edge cap raised to 4000 px, max 3 images per
  request) and selects only pages with low per-page OCR confidence for the vision pass instead of whole files.
  ([#195](https://github.com/johkoenig/mistralai-workflows/issues/195))

### Removed

- The workspace secret `scan_inbox_folder` (env `SCAN_INBOX_FOLDER`) is removed from the deployment and the repo; `target_path` of `pdf-scanner-processor` is
  mandatory. ([#196](https://github.com/johkoenig/mistralai-workflows/issues/196))

### Fixed

- Connector-returned download/upload URLs are now also checked against non-public targets (IP literals and DNS results, incl. redirect hops), closing an SSRF
  gap towards internal/metadata addresses. ([#202](https://github.com/johkoenig/mistralai-workflows/issues/202))
- `http-request` pins connections to the validated public IP of a single DNS resolution, closing a DNS-rebinding (TOCTOU) bypass of the egress guard.
  ([#203](https://github.com/johkoenig/mistralai-workflows/issues/203))

## [0.8.1] - 2026-12-12

### Added

- `pdf-scanner-processor` accepts explicit PDF file targets via the new `target_path` start input: a single file anywhere in the storage or several files
  separated by `|` (folder, single file or file list; the list order defines duplex adjacency; per-target errors for missing or non-PDF targets never abort the
  remaining targets). ([#189](https://github.com/johkoenig/mistralai-workflows/issues/189))
- `http-request` gained profile-based, host-bound authentication: the new start input `auth_profile` resolves credentials from `HTTP__<PROFILE>__*` deployment
  secrets (`SCHEME` = `basic` in the first iteration, `USERNAME`, `PASSWORD`, mandatory fail-closed `ALLOWED_HOSTS`); a URL host outside `ALLOWED_HOSTS` fails
  before any request is sent, incomplete profiles are logged at startup and refused at call time, and empty `auth_profile` stays anonymous.
  ([#186](https://github.com/johkoenig/mistralai-workflows/issues/186))
- `http-request` accepts the full RFC 4918 WebDAV method set (`PROPFIND`, `PROPPATCH`, `MKCOL`, `COPY`, `MOVE`, `LOCK`, `UNLOCK`) with raw response passthrough
  (207 Multi-Status XML is returned unparsed); `COPY`/`MOVE` validate the `Destination` URL with the same public-egress rules as the request URL before anything
  is sent. ([#192](https://github.com/johkoenig/mistralai-workflows/issues/192))

### Changed

- `pdf-scanner-processor` start input `folder_path` renamed to `target_path` (breaking in the 0.x phase); empty still defaults to `SCAN_INBOX_FOLDER`, and a
  folder target keeps the exact scanner-inbox behavior. ([#189](https://github.com/johkoenig/mistralai-workflows/issues/189))
- All list-valued environment variables (`EMAIL__<PROFILE>__ALLOWED_RECIPIENTS`, `FILE_CONNECTOR_NAMES`, `FILE_CONNECTOR_URL_HOSTS`,
  `HTTP_REQUEST_ALLOWED_HOSTS`) now share one uniform parser that accepts comma, semicolon and whitespace (spaces, tabs, line breaks) as separators, strips
  entries and drops empties, replacing the email-only tolerance and the comma-only splitting elsewhere; every previously valid value parses identically.
  ([#187](https://github.com/johkoenig/mistralai-workflows/pull/187))

### Removed

- The versioned origin mapping `deploy/http-origins.yaml` and the `auth_alias` start input of `http-request` (plus the form-login scheme) are removed in favor
  of `HTTP__<PROFILE>__*` auth profiles; no origin configuration lives in the repository anymore.
  ([#186](https://github.com/johkoenig/mistralai-workflows/issues/186))

## [0.8.0] - 2026-12-12

### Added

- `http-request` (formerly `http-fetch`): new optional input `body_base64` sends a base64-decoded request body binary-safe as raw bytes (PUT/POST of PDFs,
  images, Office files now arrives byte-identical), mutually exclusive with the text `body`, with invalid base64 rejected before any request and the decoded
  body capped at `max_request_bytes` (clamped to `HTTP_MAX_REQUEST_BYTES_CAP`). ([#172](https://github.com/johkoenig/mistralai-workflows/issues/172))
- New workflow area `email` with the step `email-smtp-send`: sends one plain-text status mail per run over SMTP (TLS enforced, certificate verification always
  on) to server-defined allowed recipients only, profile-based via `EMAIL__<PROFILE>__*` workspace secrets/env vars, with bracketed subject prefix, per-profile
  hourly cap, dry run and credential-free audit log. ([#81](https://github.com/johkoenig/mistralai-workflows/issues/81))

### Changed

- Workflow `http-fetch` renamed to `http-request` (registration, activities, docs; display name `HTTP: Request`) to match its actual contract of arbitrary
  single HTTP requests; existing executions keep their historical workflow name, the old name is archived on deploy reconciliation.
  ([#172](https://github.com/johkoenig/mistralai-workflows/issues/172))
- Documentation deduplicated per #149: one canonical path notation (`apps/worker/src/worker/workflows/<area>/`) for the workflows tree in all docs, docstrings
  and comments; WORKFLOWS.md is the developer-facing per-workflow reference (README keeps its user-facing tables, ARCHITECTURE keeps area one-liners plus
  links), OPERATIONS.md is the single home for profile/secret keys, registration and discovery behavior, and ARCHITECTURE.md is the single list of areas (all
  other area enumerations just link there). ([#149](https://github.com/johkoenig/mistralai-workflows/issues/149))
- All documents that list workflows (WORKFLOWS, ARCHITECTURE, README, OPERATIONS, TESTING, AGENTS, worker entrypoint docstring, both language versions) now sort
  them alphabetically by workflow identity (`email-*` first). ([#157](https://github.com/johkoenig/mistralai-workflows/issues/157))
- Workflow identity `pdf-alternating-merge` renamed to `pdf-duplex-merge` (module, decorator, child workflow/activity names, `.originals` backup folder, caller
  and docs); display name `PDF: Duplex Merge` unchanged. ([#152](https://github.com/johkoenig/mistralai-workflows/issues/152))
- Adopted the workflow naming convention (#151): kebab-case technical names, `Area: Term` display names and one-sentence descriptions carried per module as
  `WORKFLOW_META` and applied via the Update Workflow API on deploy; registered workflows absent from the code are archived on reconciliation.
  ([#151](https://github.com/johkoenig/mistralai-workflows/issues/151))

### Fixed

- `http-request`: PUT/POST with a text `body` no longer corrupts arbitrary binary payloads (bytes above 0x7F were expanded to multi-byte UTF-8); use
  `body_base64` for binary-safe uploads. ([#172](https://github.com/johkoenig/mistralai-workflows/issues/172))
- `http-fetch` now restricts egress to public, globally routable addresses (SSRF protection): non-public IP literals are rejected directly, DNS names are
  resolved per request and rejected when any resolved address is not public (loopback, RFC1918, link-local incl. cloud metadata `169.254.0.0/16`), and every
  redirect hop is re-validated; optional host allowlist via `HTTP_FETCH_ALLOWED_HOSTS`. ([#160](https://github.com/johkoenig/mistralai-workflows/issues/160))
- `http-fetch`: an explicit `auth_alias` now only applies when the request URL belongs to that alias's origin (scheme + host + port of its `match`); otherwise
  the request is refused with a credential-free error before any credentials or session cookie can leave the host.
  ([#161](https://github.com/johkoenig/mistralai-workflows/issues/161))
- `http-fetch`: origin auto-match now compares scheme + host + port of the URL against each entry's `match` instead of a raw string prefix, so a mapping entry
  without trailing slash can no longer match lookalike hosts (e.g. `files.example.org.evil.tld`).
  ([#162](https://github.com/johkoenig/mistralai-workflows/issues/162))
- The `dependencies` CI gate now classifies audit findings via `tools/audit_gate.py` against the committed `known-unfixed-vulnerabilities.yaml`: an advisory
  with an available fix fails the gate (even when listed), an unlisted advisory without a fix fails, and a listed advisory without a fix only warns — fix
  availability is re-checked on every run, so the gate goes red again as soon as upstream ships a fix. Each list entry references an open security-labeled issue
  tracking the lock bump. ([#166](https://github.com/johkoenig/mistralai-workflows/issues/166))

### Security

- `http-request`: the `body_base64` decoded-size cap is now enforced on the encoded length before decoding, so an over-cap payload is rejected without
  allocating the decoded bytes. ([#176](https://github.com/johkoenig/mistralai-workflows/issues/176))
- `http-request`: on a redirect to a different origin (scheme + host + port), the session cookie, `Authorization` header and basic auth are now stripped and the
  request continues anonymously, so credentials can no longer leak to a redirect target; per-hop public-egress re-validation unchanged.
  ([#174](https://github.com/johkoenig/mistralai-workflows/issues/174))
- `http-request`: logs, run results and error messages now carry the request URL without query string and fragment (new `_safe_url` helper), so signed URLs
  (`?sig=...`) never appear in logs or results anymore. ([#175](https://github.com/johkoenig/mistralai-workflows/issues/175)) (fix(http): strip query string
  from URLs in logs, results and errors (#175))

## [0.7.0] - 2026-12-08

### Added

- New workflow area `http` with the step `http-fetch` (Stateless Fetch): one server-side URL retrieval per run with configurable
  method/headers/body/timeout/size cap, bounded redirects, explicit-or-library-default client identity, and HTTP Basic or form-login authentication resolved
  from host environment variables via the secret-free origin mapping `deploy/http-origins.yaml`; the response body is returned inline exactly as delivered or
  written to a Nextcloud file path (text and binary). ([#138](https://github.com/johkoenig/mistralai-workflows/issues/138))
- New step workflows `odf-spreadsheet-to-pdf` and `odf-presentation-to-pdf`: convert ODF spreadsheets (ODS/OTS) and presentations (ODP/OTP) to PDF with
  LibreOffice headless in the worker image (Calc/Impress components added), same guarantees as `odf-text-to-pdf` (output `<stem>.pdf` next to the source,
  collision-safe, sources read-only, dry run via `apply_changes=false`). ([#94](https://github.com/johkoenig/mistralai-workflows/issues/94))

### Changed

- CI and tests restructured per #140: `ci.yml` runs one named parallel job per gate (shared setup in a composite action), the worker suite runs as separate
  `unit`/`integration` marker passes with JUnit PR annotations and coverage artifacts (floor 75% unchanged), the CLI/utils suites got measured coverage floors
  (70%/55%), the test map follows `test_<step-name>.py` / `test_<module>_helpers.py`, and new content tests run real CC0-licensed PDF fixtures; see
  `TESTING.md`. ([#140](https://github.com/johkoenig/mistralai-workflows/issues/140))

## [0.6.0] - 2026-12-06

### Added

- Documentation: README/WORKFLOWS/ARCHITECTURE now structure the project by areas (PDF, Open Document) and roles (orchestrator, steps) consistently, EN+DE.
  ([#122](https://github.com/johkoenig/mistralai-workflows/pull/122))
- New step workflow `odf-text-to-pdf` (new `odf` area, standalone - not called by the orchestrator): converts ODF text documents (ODT/OTT) to PDF with
  LibreOffice headless in the worker image; output `<stem>.pdf` next to the source, collision-safe (`_2`, ...), sources read-only, dry run via
  `apply_changes=false`. ([#94](https://github.com/johkoenig/mistralai-workflows/issues/94))

### Fixed

- Documentation: README/WORKFLOWS/ARCHITECTURE now describe file naming and the external Mistral API calls consistently with the implemented behavior (no more
  LLM/folder-AGENTS.md naming claims). ([#117](https://github.com/johkoenig/mistralai-workflows/pull/117))

## [0.5.1] - 2026-12-06

### Changed

- Release automation: pushing the annotated tag `vX.Y.Z` now triggers `.github/workflows/post_release.yaml`, which creates the GitHub release with SBOM asset
  and pushes the "Bump to Next Version" commit to `main` automatically (AGENTS.md/OPERATIONS.md updated accordingly).
  ([#68](https://github.com/johkoenig/mistralai-workflows/pull/68))
- Worker image hardening: the base image, the build frontend and the uv image in `deploy/docker/Dockerfile.worker` are now digest-pinned (Dependabot's docker
  ecosystem keeps the digests current), and Tesseract ships only the default `deu`+`eng` packs plus `osd` instead of `tesseract-ocr-all` (~160 language packs);
  further languages can be added per deployment in `deploy/docker/worker-packages/workflows.txt`.
  ([#89](https://github.com/johkoenig/mistralai-workflows/issues/89))

### Removed

- `pdf-split` no longer names parts via LLM or folder `AGENTS.md`: parts get deterministic `<stem>_pages_<start>-<end>.pdf` names (zero-padded to 2 digits, 3
  for >= 100 pages); explicit `titles` still win. ([#99](https://github.com/johkoenig/mistralai-workflows/issues/99))
- `pdf-alternating-merge` no longer names via LLM or folder `AGENTS.md`: an explicit `title` becomes `<title>.pdf`, otherwise the merged file is
  `<front stem>_merged.pdf` (collision suffix `_2`, ...); the page-count check is now a pure page parse without text extraction. With this, no workflow reads a
  folder AGENTS.md into a prompt anymore - the last AI-naming path is gone. The `name-document`/`load-naming-rules` activities and the `model`/`naming_rules`
  inputs of the merge step were removed. ([#100](https://github.com/johkoenig/mistralai-workflows/issues/100))
- `pdf-scanner-processor` no longer renames via LLM or folder `AGENTS.md`: naming is deterministic (original name + ` processed` suffix; merged pairs
  `<stem> Merged processed.pdf`; split parts `<stem> processed.pdf`, `_2`, ...), so folder AGENTS.md content never reaches an orchestrator prompt anymore.
  ([#88](https://github.com/johkoenig/mistralai-workflows/issues/88))

### Security

- `pdf-compress` no longer disables the Ghostscript sandbox on untrusted downloads: `pdfa=true` keeps SAFER on (only the bundled ICC profiles are
  read-permitted) and a PDF header magic check rejects non-PDF input before gs runs. ([#86](https://github.com/johkoenig/mistralai-workflows/issues/86))
- Untrusted PDFs are now bounded per file: downloads capped at `MAX_DOWNLOAD_BYTES` (default 500 MiB), parsing at `MAX_PAGES` (2000) pages,
  `MAX_TOTAL_TEXT_CHARS` (20M chars) extracted text and a `PDF_PARSE_TIMEOUT_S` (120 s) deadline, offloaded to a thread so the worker event loop keeps
  heartbeating; over-limit files are reported as `error`. ([#87](https://github.com/johkoenig/mistralai-workflows/issues/87))
- Connector-returned download/upload URLs are now validated before fetching: https scheme required, and when `FILE_CONNECTOR_URL_HOSTS` is set the host must be
  allowlisted (`http_get`/`http_put` in `worker/pdf_ops.py`). ([#88](https://github.com/johkoenig/mistralai-workflows/issues/88))

## [0.5.0] - 2026-12-01

### Added

- New step workflow `pdf-merge`: concatenates an ordered list of PDFs into one new PDF (inputs stay read-only, collision suffix on the output, per-input page
  ranges in the result, dry run via `apply_changes: false`). ([#63](https://github.com/johkoenig/mistralai-workflows/issues/63))
- New step workflow `pdf-compress`: Ghostscript compression of scanned PDFs (single file or folder) with a hard 300 dpi downsampling floor, profiles
  `archive`/`web`, optional PDF/A-3, `min_savings` threshold, and `keep_original` (default `false`); the orchestrator runs it as step 2.5 right after OCR, so
  the vision fallback moves to step 2.6 (`compress: false` skips it). ([#59](https://github.com/johkoenig/mistralai-workflows/issues/59))

### Changed

- Documentation housekeeping: the README is now a human-friendly start page (badges, workflow overview, doc map) with the technical depth in
  WORKFLOWS/ARCHITECTURE/OPERATIONS; WORKFLOWS.md visualizes the pipeline and the duplex interleave with Mermaid; the changelog links tickets instead of PRs
  down to 0.2.0; AGENTS.md records the general documentation rules; worker docstrings now document all parameters and every module-level constant carries a
  one-line explanation. ([#66](https://github.com/johkoenig/mistralai-workflows/pull/66))
- README/WORKFLOWS separate the orchestrator (only workflow that needs a folder path) from the step workflows (standalone on any single PDF); input JSON
  examples are multi-line, the pipeline diagram flows left-to-right in two rows, and the README gets a real headline plus a Security section linking
  SECURITY.md. ([#66](https://github.com/johkoenig/mistralai-workflows/pull/66))
- README headline is now "Workflows for Mistral AI" (not PDF-specific, more document types can follow), plus CodeQL / last-commit / language badges; SECURITY.md
  clarifies that releases are version markers on `main` and only the newest release is supported and served — no contradiction with "latest main".
  ([#66](https://github.com/johkoenig/mistralai-workflows/pull/66))
- Consistent backup strategy: `pdf-ocr` now defaults to `keep_original: false` (replace in place; Nextcloud file versioning keeps the pre-OCR state), and
  `pdf-alternating-merge`/`pdf-split` gain `keep_original` (default `false`, opt-in archiving under `.originals/<workflow>/`); the orchestrator passes
  `keep_original=false` explicitly on every child call, so the raw-scan backup under `.originals/pdf-scanner-processor/` is the only automatic backup.
  ([#60](https://github.com/johkoenig/mistralai-workflows/issues/60))

### Removed

- `pdf-alternating-merge` no longer supports the JSON control-file variant (`control_file`, per-entry status write-back, resume-by-status); `pairs` in the start
  input is the only input shape. ([#62](https://github.com/johkoenig/mistralai-workflows/issues/62))

### Fixed

- CI quality report is published to the PR again: the comment body is now capped below GitHub's size limit (log tails shrink stepwise) instead of the upsert
  failing with HTTP 422. ([#66](https://github.com/johkoenig/mistralai-workflows/pull/66))
- `pdf-ocr` in pipeline mode (`with_pages_text=true`) now also quality-assesses skipped files with an existing text layer, so a garbage text layer is flagged
  `low_confidence` and routed to the `pdf-vision` fallback. ([#44](https://github.com/johkoenig/mistralai-workflows/issues/44))
- `pdf-ocr` now reprocesses PDFs with an existing text layer when `force: true` is set. ([#43](https://github.com/johkoenig/mistralai-workflows/issues/43))
- `pdf-vision` now runs `on_behalf_of=True` like all other workflows; without it the connector resolve failed with 404 on the managed deployment.
  ([#42](https://github.com/johkoenig/mistralai-workflows/pull/42))

## [0.4.0] - 2026-11-27

### Added

- New step workflow `pdf-vision`: vision OCR fallback (pages rendered via pypdfium2, read by a vision model), sidecar `<name>.txt` + `/VisionOcrPass` PDF
  metadata flag, text layer untouched; orchestrator step 2.5 routes `low_confidence` OCR results through it (`vision_fallback` / `vision_model` inputs).
  ([#35](https://github.com/johkoenig/mistralai-workflows/issues/35))

### Changed

- `pdf-ocr` results carry `ocr_quality` (`confidence` / `low_confidence` / `metrics`) from the new `assess-ocr-quality` heuristic; the orchestrator flags weak
  OCR results as `low_confidence` in the run report (env knob `OCR_QUALITY_MIN_CONFIDENCE`, default `0.6`).
  ([#34](https://github.com/johkoenig/mistralai-workflows/issues/34))

## [0.3.0] - 2026-11-27

### Changed

- Release and changelog process codified in `AGENTS.md`: content PRs, six standard categories, dedicated release PR, "Bump to Next Version" commit, annotated
  tags on `main`, no dev suffix. ([#37](https://github.com/johkoenig/mistralai-workflows/pull/37))
- Changelog entries are one-liners with the PR linked in parentheses; existing entries reworked accordingly.
  ([#37](https://github.com/johkoenig/mistralai-workflows/pull/37))
- Pipeline speed-up (roadmap point A): text metadata flows from the `pdf-ocr` result through the orchestrator (no re-download per scan), split planning runs
  inline and the `pdf-split` child is spawned only on a confirmed split. ([#29](https://github.com/johkoenig/mistralai-workflows/issues/29))
- Orchestrator backup loop and `name-document` LLM calls now run in parallel via the shared semaphore (roadmap point B).
  ([#30](https://github.com/johkoenig/mistralai-workflows/issues/30))
- Child workflows (`pdf-split`, `pdf-alternating-merge`) accept caller-provided `naming_rules`; the orchestrator passes its loaded rules down instead of
  re-downloading the AGENTS.md per child. ([#31](https://github.com/johkoenig/mistralai-workflows/issues/31))
- New orchestrator input `ocr_languages` (default `deu+eng`) is passed to the `pdf-ocr` child; scanner-inbox runs can use `deu`.
  ([#32](https://github.com/johkoenig/mistralai-workflows/issues/32))
- `MAX_CONCURRENT_OCR` is now an environment variable (default `2`, OOM guard). ([#33](https://github.com/johkoenig/mistralai-workflows/issues/33))

## [0.2.1] - 2026-11-24

### Changed

- `pdf-scanner-processor` runs `pdf-split` before naming; only units that were not split are renamed.
  ([#26](https://github.com/johkoenig/mistralai-workflows/issues/26))
- `pdf-split` parks the original directly under `.originals/pdf-split/<name>`. ([#27](https://github.com/johkoenig/mistralai-workflows/pull/27))
- Changelogs follow Keep a Changelog with versioned sections and link definitions. ([#25](https://github.com/johkoenig/mistralai-workflows/pull/25))
- Product packages (`workflows-app`, `cli`, `env`, `utils`) bumped to 0.2.1. ([#27](https://github.com/johkoenig/mistralai-workflows/pull/27))

### Fixed

- `pdf-split` AI planning prompt carries explicit document-boundary heuristics (date, running page number, letterhead; third-party billing names excepted).
  ([#28](https://github.com/johkoenig/mistralai-workflows/pull/28))

## [0.2.0] - 2026-11-24

Two-level architecture: three single-purpose step workflows plus one orchestrator for the whole scan-inbox process.

### Added

- `pdf-scanner-processor` orchestrator: backups, OCR, front/back detection, alternating merge, naming, split; child workflows with deterministic IDs; full dry
  run. ([#24](https://github.com/johkoenig/mistralai-workflows/pull/24))
- Step workflows under `workflows/steps/`: `pdf-ocr`, `pdf-split`, `pdf-alternating-merge`, single-purpose and standalone triggerable.
  ([#24](https://github.com/johkoenig/mistralai-workflows/pull/24))
- LLM activity `front-back-check`: name-independent content check for front/back candidates. ([#24](https://github.com/johkoenig/mistralai-workflows/pull/24))
- `load-naming-rules` reads the nearest `AGENTS.md`; without one, the LLM picks a suitable name.
  ([#24](https://github.com/johkoenig/mistralai-workflows/pull/24))
- Uniform originals backups under `.originals/<workflow>`. ([#23](https://github.com/johkoenig/mistralai-workflows/pull/23))

### Changed

- `pdf-merge-duplex` renamed to `pdf-alternating-merge`. ([#24](https://github.com/johkoenig/mistralai-workflows/pull/24))
- Naming conventions moved out of the project; AGENTS.md rules take precedence. ([#24](https://github.com/johkoenig/mistralai-workflows/pull/24))
- Studio-facing titles and descriptions no longer contain "manual". ([#24](https://github.com/johkoenig/mistralai-workflows/pull/24))
- README reworked: orchestrator/steps split, options table, conventions and AGPL §13 license note.
  ([#24](https://github.com/johkoenig/mistralai-workflows/pull/24))
- Product packages bumped to 0.2.0. ([#24](https://github.com/johkoenig/mistralai-workflows/pull/24))

### Removed

- `pdf-scan-inbox-triage`, replaced by `pdf-scanner-processor` (old Studio entries disappear on redeploy).
  ([#24](https://github.com/johkoenig/mistralai-workflows/pull/24))
- Lexical text-similarity pair detection and front/back name suffixes. ([#24](https://github.com/johkoenig/mistralai-workflows/pull/24))

## [0.1.0] - 2026-11-22

First public release of `mistralai-workflows` — Mistral workflows for scanner and PDF automation on Nextcloud: `pdf-scan-inbox-triage`, `pdf-merge-duplex`,
`pdf-ocr`, `pdf-split` in one managed deployment.

### Added

- Full dry run for every workflow via `apply_changes: false`.
- Originals always secured under `.originals/<workflow>/`, never overwritten; workflows never delete.
- Folder-specific naming via `AGENTS.md`, selectable file connector, LLM answers in the document's language.
- Heartbeats detect a crashed worker within ~2 minutes and retry automatically.
- Worker image on Python 3.15, one blocking CI gate per PR, Dependabot with auto-merge queue.
- AGPL §13: the source is available at this repository for network use.

The git history was squashed when the repository was recreated for publication; earlier PR references no longer resolve.

[0.1.0]: https://github.com/johkoenig/mistralai-workflows/releases/tag/v0.1.0
[0.10.0]: https://github.com/johkoenig/mistralai-workflows/releases/tag/v0.10.0
[0.10.1]: https://github.com/johkoenig/mistralai-workflows/releases/tag/v0.10.1
[0.2.0]: https://github.com/johkoenig/mistralai-workflows/releases/tag/v0.2.0
[0.2.1]: https://github.com/johkoenig/mistralai-workflows/releases/tag/v0.2.1
[0.3.0]: https://github.com/johkoenig/mistralai-workflows/releases/tag/v0.3.0
[0.4.0]: https://github.com/johkoenig/mistralai-workflows/releases/tag/v0.4.0
[0.5.0]: https://github.com/johkoenig/mistralai-workflows/releases/tag/v0.5.0
[0.5.1]: https://github.com/johkoenig/mistralai-workflows/releases/tag/v0.5.1
[0.6.0]: https://github.com/johkoenig/mistralai-workflows/releases/tag/v0.6.0
[0.7.0]: https://github.com/johkoenig/mistralai-workflows/releases/tag/v0.7.0
[0.8.0]: https://github.com/johkoenig/mistralai-workflows/releases/tag/v0.8.0
[0.8.1]: https://github.com/johkoenig/mistralai-workflows/releases/tag/v0.8.1
[0.9.0]: https://github.com/johkoenig/mistralai-workflows/releases/tag/v0.9.0
