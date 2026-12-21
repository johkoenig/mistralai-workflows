<!-- SPDX-License-Identifier: AGPL-3.0-only -->

<!-- SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors -->

# Workflow Reference

> Language: English · [Deutsche Version](WORKFLOWS.de.md)

Complete reference of the fourteen workflows of the `mistralai-workflows` deployment: purpose, start input, result shape, and examples. The project is organized
in **areas** (the current areas are listed in [ARCHITECTURE.md](ARCHITECTURE.md)): **Email** (`email-*`), **HTTP** (`http-*`), **Open Document** (`odf-*`) and
**PDF** (`pdf-*`). Within an area, workflows come in two roles: the **orchestrator** (drives a process end to end and calls steps as child workflows) and
**steps** (single-purpose, each also startable on its own). The Email area currently has the single step `email-smtp-send` (fail-closed registration — see
[OPERATIONS.md](OPERATIONS.md#deployment)) — no orchestrator yet. The HTTP area currently has the single step `http-request` (Stateless Request) — no
orchestrator yet. The Open Document area currently has the three steps `odf-presentation-to-pdf`, `odf-spreadsheet-to-pdf` and `odf-text-to-pdf` — no
orchestrator yet. The PDF area has the orchestrator `pdf-scanner-processor`, which drives the steps `pdf-compress`, `pdf-duplex-merge`, `pdf-ocr`, `pdf-split`
and `pdf-vision` as child workflows; `pdf-merge`, `pdf-resize` and `pdf-rotate` are standalone manual steps. File naming follows fixed conventions (see the
Naming row below); the LLM steps (duplex-pair detection, split planning) follow the language of the document. Conventions and architecture are in
[ARCHITECTURE.md](ARCHITECTURE.md), usage and deployment operations in [README.md](README.md) and [OPERATIONS.md](OPERATIONS.md). Every start input also accepts
an optional `connector` field: the name of a file connector from `FILE_CONNECTORS_NEXTCLOUD_MCP` (empty = default), so one call can target any of the configured
connectors.

Areas and roles at a glance — each area has workflows in the roles orchestrator / steps:

| Area                    | Role         | Workflows                                                                                                                                                                   | Typical input                                                                                  |
|-----------------------|------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------|----------------------------------------------------------------------------------------------|
| Email (`email-*`)       | Step         | `email-smtp-send` (no orchestrator in this area yet; fail-closed registration, see [OPERATIONS.md](OPERATIONS.md#deployment))                                               | one profile name plus recipients from that profile's server-side allowlist                     |
| HTTP (`http-*`)         | Step         | `http-request` (no orchestrator in this area yet)                                                                                                                           | a single URL — returned inline or written to a Nextcloud file path                             |
| Open Document (`odf-*`) | Steps        | `odf-presentation-to-pdf`, `odf-spreadsheet-to-pdf`, `odf-text-to-pdf` (no orchestrator in this area yet)                                                                   | a single ODF file or a folder                                                                  |
| Open Document (`odf-*`) | Step         | `odf-text-to-pdf` (no orchestrator in this area yet)                                                                                                                        | a single ODT/OTT file or a folder                                                              |
| PDF (`pdf-*`)           | Orchestrator | `pdf-scanner-processor`                                                                                                                                                     | a scanner-inbox folder, a single PDF, or \`"                                                   |
| PDF (`pdf-*`)           | Steps        | `pdf-compress`, `pdf-duplex-merge`, `pdf-ocr`, `pdf-split`, `pdf-vision` (called by the orchestrator as children) and `pdf-merge`, `pdf-resize`, `pdf-rotate` (manual only) | also a single PDF anywhere in your storage — every step works standalone on a file or a folder |

Registry metadata: `display_name` and `description` live only in each workflow module as `WORKFLOW_META` (convention in [AGENTS.md](AGENTS.md), issue #151); the
mandatory deploy sync applies them via the Update Workflow API (procedure: [OPERATIONS.md](OPERATIONS.md), Update process). This reference deliberately does not
repeat them.

Conventions shared by all workflows — the normative rules (input keys, dry run, file-name suffixes, run-report schema, backups/disposal) are specified once in
the "Interface conventions" section of [ARCHITECTURE.md](ARCHITECTURE.md) and only referenced here:

| Convention   | Detail                                                                                                                                                                                                                                                                          |
|------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Start        | manually (Studio, chat, or MCP `execute_workflow`); the steps are additionally called by `pdf-scanner-processor` as child workflows                                                                                                                                             |
| Dry run      | `apply_changes: false` on every workflow — semantics in ARCHITECTURE.md (Interface conventions)                                                                                                                                                                                 |
| Naming       | file-name suffix convention (lowercase, underscore separator, split ranges with hyphen, collision suffixes) in ARCHITECTURE.md (Interface conventions)                                                                                                                          |
| Backups      | `.originals` opt-in via `keep_original: true`, trashbin disposal on `keep_original: false`, never delete — ARCHITECTURE.md (Interface conventions)                                                                                                                              |
| Input limits | per file: download capped at `MAX_DOWNLOAD_BYTES` (default 500 MiB), parse capped at `MAX_PAGES` (2000) pages, `MAX_TOTAL_TEXT_CHARS` (20M chars) extracted text and a `PDF_PARSE_TIMEOUT_S` (120 s) deadline; over-limit files are reported as `error`, never parsed unbounded |

## Result and action glossary

Every run result follows the uniform run-report schema (`target`, `kind`, `applied`, `actions[]`, `error`) defined in ARCHITECTURE.md (Interface conventions).
The orchestrator's `actions` entries additionally carry a `step` field (`backup`, `ocr`, `compress`, `vision`, `front-back`, `merge`, `name`, `split`). Unified
action vocabulary:

| Action             | Meaning                                                                                     | Workflow                                                         |
|------------------|-------------------------------------------------------------------------------------------|----------------------------------------------------------------|
| `sent`             | plain-text status mail sent over SMTP (TLS enforced) to allowed recipients only             | email-smtp-send                                                  |
| `fetched`          | URL retrieved server-side, body returned inline exactly as delivered (UTF-8 text or base64) | http-request                                                     |
| `written`          | URL retrieved server-side, body written to a Nextcloud file path (text and binary)          | http-request                                                     |
| `converted`        | ODF file converted to PDF, uploaded as `<stem>.pdf` next to the source                      | odf-presentation-to-pdf, odf-spreadsheet-to-pdf, odf-text-to-pdf |
| `converted`        | ODF text file converted to PDF, uploaded as `<stem>.pdf` next to the source                 | odf-text-to-pdf                                                  |
| `merged`           | duplex pair merged                                                                          | merge step (also orchestrator step `merge`)                      |
| `replaced`         | PDF was replaced (via OCR)                                                                  | ocr                                                              |
| `resized`          | pages resized to the target frame, content proportionally scaled per scale mode             | resize                                                           |
| `rotated`          | pages rotated by the given degrees (metadata-only `/Rotate`, fully reversible)              | rotate                                                           |
| `skipped`          | file skipped (text layer present, `force` not set)                                          | ocr                                                              |
| `renamed`          | file renamed to `<name>_processed.pdf`                                                      | orchestrator (step `name`)                                       |
| `renamed_parts`    | split parts renamed to `<stem>_processed.pdf`, `_2`, ... (`from`/`to` are lists)            | orchestrator (step `name`)                                       |
| `planned_parts`    | dry run: parts would get the processed names                                                | orchestrator (step `name`)                                       |
| `pair` / `no_pair` | front/back decision of the LLM check                                                        | orchestrator (step `front-back`)                                 |
| `deferred`         | dry run: merged file is only planned, split would run on it after a real merge              | orchestrator (step `split`)                                      |
| `split`            | PDF was split                                                                               | split                                                            |
| `no_split`         | everything is one coherent document, no split                                               | split                                                            |
| `clarification`    | uncertain, follow-up question with `question` and `proposal`, nothing written               | split                                                            |
| `vision_pass`      | vision OCR ran (Markdown sidecar, source PDF untouched)                                     | vision (also orchestrator step `vision`)                         |
| `planned`          | dry run: this would happen                                                                  | all                                                              |
| `error`            | failure with `error` message                                                                | all                                                              |

## Email Workflows (`email-*`) — step

### email-smtp-send

Sends **one plain-text status mail over SMTP** per run. The step is **profile-based**: each execution targets exactly one mail profile (`profile`, a single
name), and everything that steers the mail is **server-side and profile-scoped** in `EMAIL__<PROFILE>__*` environment variables (bound as workspace secrets on
the deployment host): SMTP mailbox and credentials, fixed sender (address + display name), optional reply-to, the **allowed recipients**, the subject prefix and
the per-profile hourly cap. The AI can never invent a recipient, sender or prefix — it can only select within server-defined circles. The step is registered
only when at least one profile is fully configured (fail-closed); requesting an unknown or incomplete profile at runtime fails cleanly. The authoritative
reference for profile keys, defaults and registration behavior is [OPERATIONS.md](OPERATIONS.md#known-limitations). Started manually (Studio, chat, MCP); not
called by any orchestrator.

**Allowed recipients** (`EMAIL__<PROFILE>__ALLOWED_RECIPIENTS`): entries separated by comma, semicolon or whitespace; an exact address (`name@example.com`)
matches only that address, a domain pattern (`@example.com`, equivalently `*@example.com`) matches any local part at that domain. Every `to` address must match,
otherwise the run fails **before any SMTP I/O**. A malformed entry disables the profile (fail-closed).

**Flow per run**: resolve the profile → validate all recipients against the allowlist → enforce the per-profile hourly cap
(`EMAIL__<PROFILE>__MAX_MAILS_PER_HOUR`, default 20; in-memory per worker, see OPERATIONS.md) → build the mail (`Subject: [{prefix}] {subject}`, brackets added
by code; plain text only, no HTML/attachments in v1) → send with TLS enforced (`starttls` default / `ssl`; plaintext refused, certificate verification always
on) → audit-log the attempt (timestamp, run id, profile, recipients, outcome — never credentials).

**Input**:

```json
{
  "profile": "status",
  "to": ["ops@example.com"],
  "subject": "Nightly scan done",
  "body": "12 files processed, 0 errors.",
  "apply_changes": true
}
```

- `to` accepts one address or a list; every address must be in the profile's allowed recipients.
- `subject` max 500 characters (after the prefix), `body` max 100 000 characters — overflow is an `error`, never truncated silently. Injected extra fields are
  rejected (`extra="forbid"`); there is no `from`, `reply_to`, `prefix` or `bcc` input — all server-side.
- `apply_changes: false` = dry run: validates and builds the mail, sends nothing, reports what would have been sent (`action: "planned"`).

**Result**: uniform run report `{target, kind, applied, actions[]}` with `kind` = `mail`, `target` = profile name and exactly one `actions` entry: `action` =
`sent` (plus `sent`, `message_id`, `subject` with prefix) / `planned` (dry run) / `error` (with a credential-free `error` message).

## HTTP Workflows (`http-*`) — step

### http-request

**Stateless Request**: one server-side request per run, complete in itself, holding nothing between runs. A possible future **Stateful Request** variant
(`http-request-stateful`, session cookie kept across a bounded sequence of requests on the same origin) is deliberately not part of this workflow; the naming
only reserves the concept. Started manually (Studio, chat, MCP); not called by any orchestrator.

Executes one request on the deployment host (which has general outbound network access) with configurable method, headers, body, timeout, maximum
request/response size and a bounded redirect count — the configurable method and bodies also cover plain REST calls, so no separate `rest-*` area is needed. The
response body is returned **exactly as delivered by the server**, without transformation (for ordinary web pages: the complete HTML document); post-processing
(text/link extraction) is not part of this workflow. Exactly one request per run (plus, for form login, one login POST) — no bulk requests, no automated retry
loop.

**Protocol scope**: the input requires an absolute http/https URL — a deliberate boundary; no other scheme (`ftp`, `file`, `smb`, ...) is ever accepted. A
non-HTTP transport would get its own workflow with its own threat model, not an extension of this one.

**Request body**: `body` is plain text sent as UTF-8 (only safe for payloads that are already valid UTF-8); `body_base64` is base64-decoded to raw bytes and
sent binary-safe, so PUT/POST of arbitrary binary (PDFs, images, Office files) arrives byte-identical. Exactly one of the two may be set; invalid base64 is
rejected before any request is sent, and the decoded body is capped at `max_request_bytes`.

**Egress guard (SSRF protection)**: because the host has general outbound access, the target is restricted to public, globally routable addresses. IP literals
are rejected directly; DNS names are resolved per request and rejected when any resolved address is not public (loopback, RFC1918, link-local incl. cloud
metadata `169.254.0.0/16`, multicast, reserved). Every redirect hop is re-validated the same way, so a redirect cannot lead to an internal target. On the first
hop to a different origin (scheme + host + port), the session cookie, `Authorization` header and basic auth are stripped — the request continues anonymously, so
credentials never reach a redirect target. The optional allowlist `HTTP_REQUEST_ALLOWED_HOSTS` (comma-, semicolon- or whitespace-separated host names, empty =
any public host) narrows the egress further.

**Output modes**:

- inline (default): the body comes back in the result — UTF-8 text as `body` with `body_encoding: "utf-8"`, anything else base64 with `body_encoding: "base64"`.
  Bodies above `HTTP_MAX_INLINE_BYTES` (default 5 MiB) are an `error` — use file mode for them.
- write-to-file (`output_path`): the body is written to a Nextcloud file path (text and binary), capped at `max_response_bytes`, never overwriting (collision
  suffix `_2`, `_3`, ...); nothing is written when the retrieval fails (no partial silent writes).

**Client identity**: the workflow runs as a regular HTTP client with the standard identification headers (`Accept`, `Accept-Language`, `User-Agent`). No curated
browser-string list exists in the repository: the identity is either given explicitly per request (`user_agent`, or a `User-Agent` entry in `headers`) or not
changed at all — then the underlying HTTP library identifies itself honestly (httpx sends `python-httpx/<version>`). An explicit identity is consistent per
request, never randomized.

**Authentication** (profile-based, origin-bound): every call carries `url` plus an optional `profile`; empty `profile` is an anonymous request (unchanged
behavior). Credentials live in **per-profile environment variables on the deployment host** (declared by name in `.env.example`, real values only on the host) —
never in workflow parameters, logs, results or errors: `HTTP__<PROFILE>__SCHEME` (`basic`, RFC 7617, in the first iteration), `HTTP__<PROFILE>__USERNAME`,
`HTTP__<PROFILE>__PASSWORD`, and either `HTTP__<PROFILE>__ALLOWED_ORIGINS` (comma-separated absolute HTTP(S) origins) or legacy `HTTP__<PROFILE>__ALLOWED_HOSTS`
(hostnames mapped to HTTPS port 443). One of the two keys is mandatory and fail-closed. The parsed scheme, host and effective port must all match an allowed
origin, otherwise the run fails with a credential-free error **before any request is sent** — credentials never reach an unrelated origin. Profiles are
validated at startup: incomplete profiles are logged with their reason and refused at call time; the workflow itself stays registered without any profile. No
origin configuration lives in the repository. Authentication failures name only the normalized origin, never credentials.

**Input**:

```json
{
  "url": "https://example.org/page",
  "method": "GET",
  "headers": {},
  "body": "",
  "body_base64": "",
  "user_agent": "",
  "timeout_s": 60,
  "max_request_bytes": 52428800,
  "max_response_bytes": 52428800,
  "max_redirects": 5,
  "profile": "",
  "apply_changes": true,
  "output_path": "",
  "connector": ""
}
```

- `body` / `body_base64`: mutually exclusive; `body_base64` must be valid base64 and is rejected before any request when invalid. Binary-safe upload example:
  `{"method": "PUT", "url": "https://files.example.org/inbox/report.pdf", "body_base64": "<base64 of the file>"}`.
- `timeout_s` is clamped to `HTTP_TIMEOUT_MAX_S` (default 300), `max_request_bytes` to `HTTP_MAX_REQUEST_BYTES_CAP` (default 500 MiB, default value
  `HTTP_MAX_REQUEST_BYTES` = 50 MiB), `max_response_bytes` to `HTTP_MAX_RESPONSE_BYTES_CAP` (default 500 MiB, default value `HTTP_MAX_RESPONSE_BYTES` = 50 MiB),
  `max_redirects` to 10 — over-limit bodies/responses are an `error`, never truncated silently. HTTP status >= 400 is an `error` (`HTTP <status>`). The allowed
  methods are the closed set `GET, POST, PUT, PATCH, DELETE, HEAD, OPTIONS` plus the RFC 4918 WebDAV methods
  `PROPFIND, PROPPATCH, MKCOL, COPY, MOVE, LOCK, UNLOCK` (no CONNECT, no TRACE). WebDAV requests pass their headers (`Depth`, `Destination`, `Overwrite`, `If`,
  `Timeout`) through unchanged and responses — including a 207 Multi-Status XML — are returned raw, never parsed; for `COPY`/`MOVE` the `Destination` URL is
  validated by the same public-egress rules as the request URL and a non-public destination fails before any request is sent.
- `output_path` empty = inline mode; set = write-to-file mode (`connector` then selects the file connector from `FILE_CONNECTORS_NEXTCLOUD_MCP`).

**Result**: uniform run report `{target, kind, applied, actions[]}` with `kind` = `request`, `target` = safe URL and exactly one `actions` entry: `action` =
`fetched` (inline: plus `body`, `body_encoding`) / `written` (file mode: plus `output`, the actual target path) / `planned` (dry run, nothing written) / `error`
(with a credential-free `error` message). Response headers are never returned (a form-login session cookie must not leak into results).

## Open Document Workflows (`odf-*`) — step

### odf-presentation-to-pdf

Same flow as `odf-text-to-pdf` for ODF presentations (`.odp`/`.otp`, case insensitive): converts them to PDF with LibreOffice headless in the worker image,
`target_path` a single presentation file or a folder (with `recursive: true` also subfolders, never `.originals`), at most 200 files per run, output
`<stem>.pdf` next to the source, collision-safe, sources read-only, dry run via `apply_changes: false`. Not called by the orchestrator; started manually
(Studio, chat, MCP).

**Input**: identical to `odf-text-to-pdf` (`target_path`, `recursive`, `apply_changes`, `connector`).

**Result**: identical to `odf-text-to-pdf`.

### odf-spreadsheet-to-pdf

Same flow as `odf-text-to-pdf` for ODF spreadsheets (`.ods`/`.ots`, case insensitive): converts them to PDF with LibreOffice headless in the worker image,
`target_path` a single spreadsheet file or a folder (with `recursive: true` also subfolders, never `.originals`), at most 200 files per run, output `<stem>.pdf`
next to the source, collision-safe, sources read-only, dry run via `apply_changes: false`. Not called by the orchestrator; started manually (Studio, chat, MCP).

**Input**: identical to `odf-text-to-pdf` (`target_path`, `recursive`, `apply_changes`, `connector`).

**Result**: identical to `odf-text-to-pdf`.

### odf-text-to-pdf

Converts ODF text documents (`.odt`/`.ott`, case insensitive) to PDF with LibreOffice headless (`soffice --headless --convert-to pdf`) in the worker image.
`target_path` is a single ODF text file or a folder (with `recursive: true` also subfolders, never `.originals`); at most 200 files per run. Per file the PDF is
written next to the source as `<stem>.pdf`; existing files are never overwritten (collision suffix `_2`, `_3`, ...). The sources are read-only: the step creates
a new file and never modifies, moves or deletes them. Not called by the orchestrator; started manually (Studio, chat, MCP).

**Input**:

```json
{
  "target_path": "/folder/Letter.odt",
  "recursive": false,
  "apply_changes": true,
  "connector": "",
  "substitute_missing_fonts": {},
  "replace_missing_glyphs": {},
  "expected_pages": null
}
```

`substitute_missing_fonts` is the caller-ordered font substitution map (requested font name -> replacement font name), used only when the document requests
fonts that are not installed in the worker image (#197). The workflow never substitutes on its own: before conversion it compares the font names requested by
the document (`content.xml`/`styles.xml`) against the installed inventory (`fc-list`). If all are installed, the file converts as authored. If fonts are missing
and no map is given, the file fails with `action: "error"` and a `missing_fonts` list, and no PDF is produced. A given map is validated strictly (installed key,
uninstalled value, self-substitution, duplicate or inapplicable key, malformed entry, or a missing font not covered: each is an error and rejects the run before
conversion) and then applied by rewriting a working copy of the downloaded file — the uploaded original is never modified.

`replace_missing_glyphs` is the caller-ordered glyph substitution map (character or `U+XXXX` codepoint -> replacement character or codepoint), used only when
the document contains characters that have no glyph in their effective font (#214). A font can be installed and still lack the glyph, in which case LibreOffice
would silently drop the character. After font resolution, every non-trivial character of the document (whitespace and control characters excluded) is checked
for glyph coverage in its effective font via `fc-list :charset=<codepoint>`. If all characters are covered, the file converts as authored. If characters lack a
glyph and no map is given, the file fails with `action: "error"` and a `missing_glyphs` list (`{character, codepoint, font}` per entry), and no PDF is produced.
A given map is validated strictly (malformed entry, key that is not a missing glyph of this document, self-substitution, replacement without a glyph in the same
effective font, or a missing glyph not covered: each is an error and rejects the run before conversion) and then applied by rewriting the working copy — the
uploaded original is never modified.

`expected_pages` is the optional page-count assertion (#215): a single positive integer (applied to the target file, or to every file in folder mode) or a map
of file basename -> positive integer (folder mode; map keys must be basenames of the targets of the run). Every converted file reports its PDF page count as
`pages`; when the actual count differs from the asserted one, the file fails closed with `action: "error"`, `error_kind: "page_count_mismatch"`,
`expected_pages` and `pages`, and no PDF is written. Page-sensitive documents (letters, one-pagers) should always be converted with `expected_pages`, because
same-name fonts do not guarantee identical metrics across environments and a small reflow can push content onto an extra page; callers who explicitly order font
substitutions via `substitute_missing_fonts` accept that drift risk and should assert `expected_pages`.

**Result**: `{target, kind, applied, actions[], errors}`; `action` per file from `converted` / `planned` / `error`, with `output` (target path) and
`size_after`. Successful per-file reports carry `pages` (the PDF page count), `substitutions` (a list of `{requested, replacement}`, empty when nothing was
substituted) and `glyph_substitutions` (a list of `{character, codepoint, replacement, replacement_codepoint}`, empty when nothing was replaced); missing-font
failures carry `missing_fonts`, missing-glyph failures carry `missing_glyphs`, page-count mismatches carry `error_kind: "page_count_mismatch"` with
`expected_pages` and `pages`. The top-level `errors` list aggregates all per-file deviations (empty list = every file converted faithfully, #216).

**Converter purity (#216)**: the three `odf-*-to-pdf` workflows are strict in/out converters. They contain no hardcoded alias, replacement or fallback tables;
every substitution (font or glyph) takes effect only through the caller-provided input maps and is fully reported. Any detected deviation from the source
document's declared properties — a referenced font not installed in the worker, a character without a glyph in its effective font, or a page count that differs
from `expected_pages` — aborts the file with an error instead of producing a best-effort PDF. Identical inputs produce identical outputs across runs; nothing
environment-dependent is decided implicitly.

## PDF Workflows (`pdf-*`) — orchestrator

### pdf-scanner-processor

Orchestrator over a scanner inbox folder (top folder level only) or over explicit PDF files anywhere in your storage: OCR, front/back detection + duplex merge,
and a confidence-checked split per file — end to end, built from the steps `pdf-ocr`, `pdf-duplex-merge`, `pdf-split` and `pdf-vision` (called as child
workflows with stable execution IDs `{run}-{step}-{item}`).

**Input**:

```json
{
  "target_path": "/<scanner inbox> or /<file>.pdf",
  "apply_changes": true,
  "keep_original": false,
  "model": "mistral-small-latest",
  "connector": "",
  "merge_front_back": true,
  "split_parts": true,
  "vision_fallback": true,
  "vision_model": "",
  "ocr_languages": "deu+eng"
}
```

`target_path` accepts a folder (scanner-inbox semantics: first level only, `Scan.pdf`/`ScanNNNN.pdf` name filter), a single PDF file, or several PDF files a
single PDF file anywhere in the storage. An explicit file target bypasses the name filter and runs the full pipeline with the backup under
`.originals/pdf-scanner-processor/` next to the file and the output `<stem>_processed.pdf` next to the source; a missing or non-PDF target is a clean error.
(`target_path` is a required start input; `model` selects the LLM for the checks; `compress: false` skips the compression step (2.5), `vision_fallback: false`
skips the vision fallback (step 2.6), `merge_front_back: false` skips the pair detection/merge, `split_parts: false` skips the split step; `quality`/`pdfa` are
passed to the pdf-compress child, `vision_model` overrides the `PDF_VISION_MODEL` env knob. `ocr_languages` sets the OCR languages for the pdf-ocr child
(default `deu+eng`; scanner-inbox runs can use `deu` to roughly halve OCR time).)

**Pipeline** (steps run in this order; `compress: false` skips 2.5, `vision_fallback: false` skips 2.6, `merge_front_back: false` skips 3-4,
`split_parts: false` skips 5):

```mermaid
flowchart TB
    subgraph row1["folder pass: every scan in the inbox"]
        direction LR
        S(["Scan.pdf / ScanNNNN.pdf in the inbox"]) --> B1["1 · backup: park each raw scan under .originals/pdf-scanner-processor/"]
        B1 --> B2["2 · child pdf-ocr on the folder (keep_original=false, with_pages_text=true)"]
        B2 --> B25["2.5 · child pdf-compress on the folder (300 dpi floor, min_savings)"]
        B25 --> B26["2.6 · child pdf-vision for low_confidence results (also skipped files with garbage text layer)"]
    end
    subgraph row2["per unit: detect, merge, split, name"]
        direction LR
        B3["3 · front/back candidate detection + LLM front-back-check (accept >= 0.7)"] --> B4["4 · child pdf-duplex-merge per confirmed pair (Scan_merged_<N>.pdf)"]
        B4 --> B5["5 · plan-split inline per unit (before naming); pdf-split child only when confirmed"]
        B5 --> B6["6 · renaming: <name>_processed.pdf (<name>_merged_processed.pdf for merged pairs; split parts get processed names)"]
    end
    B26 --> B3
```

Key details per step: the pdf-ocr result carries per-file page count, `has_text`, text snippet, per-page texts and the `ocr_quality` flag (`low_confidence` on
weak OCR), so nothing is downloaded again; vision text feeds detection/split only, never the PDF text layer; pair detection is name-independent (front and back
may look completely different); split planning is content-based and runs BEFORE naming, the split child gets placeholder part names which step 6 renames to
`..._processed.pdf` (`renamed_parts`).

**Result**: `{target, kind, applied, actions[]}`; each action carries `step` (`backup` / `ocr` / `compress` / `vision` / `front-back` / `merge` / `name` /
`split`) plus the step-specific fields (`files`, `action`, `to`, `backup`, `confidence`, `result`, ...).

## PDF Workflows (`pdf-*`) — steps

Every step also runs standalone on a single file or a folder anywhere in your storage (PDFs for the `pdf-*` steps, ODF files for the `odf-*-to-pdf` steps) — the
orchestrator only calls the `pdf-*` steps as children.

### pdf-compress

Compresses scanned PDFs with Ghostscript (single file or folder, `recursive` optional, never `.originals`; at most 200 files per run). Embedded images are
recompressed - downsampling, JPEG quality, PNG quantization - with a hard floor: **no image is ever downsampled below 300 dpi by any profile** (Tesseract works
at ~300 dpi, so every compressed PDF stays fully OCR- and vision-capable; images at or below 300 dpi keep their original resolution, only re-encoded). Profiles
differ only above the floor. The OCR text layer and the `/VisionOcrPass` metadata flag survive compression (the flag is re-applied after gs). `pdfa=true`
additionally converts to PDF/A-3 (separate flag, not a profile); a failed conversion leaves the original untouched and is reported as `error`. `min_savings`
(default `0.2`): the file is only replaced when the result is at least 20% smaller, otherwise `skipped` with both sizes. `keep_original` (default `false`):
replace in place (Nextcloud file versioning keeps the pre-compression state); `true` moves the original to `.originals/pdf-compress/<name>` first (opt-in, per
the backup strategy in ARCHITECTURE.md).

**Input**:

```json
{
  "target_path": "/folder",
  "recursive": false,
  "quality": "archive",
  "pdfa": false,
  "min_savings": 0.2,
  "keep_original": false,
  "apply_changes": true,
  "connector": ""
}
```

- `quality`: `archive` (default, high quality, CCITT for mono) or `web` (smaller, lower JPEG quality); both enforce the 300 dpi floor. (`profile` is reserved
  for server-side secret profiles, #223.)
- `pdfa`: PDF/A-3 conversion on top of compression.

**Result**: `{target, kind, applied, actions[]}`; `action` per file from `replaced` / `skipped` / `planned` / `error`, with `pages`, `has_text`, `size_before`,
`size_after`, `saved_pct`, `quality`, `pdfa` (and `original` when `keep_original=true`).

### pdf-duplex-merge

Duplex merge of front/back pairs via the `pairs` list in the start input (format: see ARCHITECTURE.md). Per entry: check that the page counts match, interleave
front/back pages alternately (back pages in reverse order), assign the target name, and upload next to the sources. `keep_original` (default `false`): with
`false` the sources move to the folder's `.trashbin` after a successful run - never deleted; with `true` they are archived under
`.originals/pdf-duplex-merge/<target name>/` (as `FrontPages.pdf` / `BackPages_reversed.pdf`). The orchestrator calls this step per detected pair with an
explicit intermediate `title` (`Scan_merged_<N>.pdf`).

Interleaving (front pages in scan order, back pages reversed, so each front page is followed by its back):

```mermaid
flowchart LR
    F["Front.pdf — pages 1..n (scan order)"] --> M["merged PDF"]
    B["Back.pdf — pages n..1 (reversed)"] --> M
    M --> O["page order: F1, Bn, F2, B(n-1), …"]
```

**Input**:

```json
{
  "pairs": [
    {
      "front": "/folder/Doc Front.pdf",
      "back": "/folder/Doc Back.pdf",
      "title": "2026-01-15 Invoice A"
    }
  ],
  "apply_changes": true,
  "keep_original": false,
  "connector": ""
}
```

An explicit `title` wins (`<title>.pdf`, sanitized); without it the merged file is named after the front file: `<front stem>_merged.pdf` (collision suffix `_2`,
`_3`, ...). A page-count mismatch between front and back reports the entry as `error` and writes nothing.

**Result**: uniform run report `{target, kind, applied, actions[]}` with `kind` = `pairs` and per entry `path` (front source), `output` (merged target),
`action` from `planned` / `merged` / `error`.

### pdf-merge

Ordered concatenation of several PDFs into one new PDF (plain concatenation - no interleaving, that is `pdf-duplex-merge`; no OCR, no compression). The order of
`target_paths` is the page order of the result; merge order is semantic, so there is deliberately no folder scan. The sources are never deleted: `pdf-merge`
creates a new file; with the default `keep_original=false` each source moves to the output folder's `.trashbin` after a successful merge, with
`keep_original=true` a copy of each is parked under `.originals/pdf-merge/`. `output_path` is optional (default: folder of the first input, name
`<stem>_merged.pdf`); an existing output file is never overwritten (collision suffix `_2`, `_3`, ...), and a missing parent folder is an error - folders are
never created implicitly. Fewer than 2 inputs, a non-PDF path, a missing/unreadable path or a corrupt PDF produce per-input `error` entries and nothing is
written (no partial merges). Not called by the orchestrator; started manually (Studio, chat, MCP).

**Input**:

```json
{
  "target_paths": [
    "/folder/Doc Teil 1.pdf",
    "/folder/Doc Teil 2.pdf"
  ],
  "output_path": "/folder/Doc.pdf",
  "apply_changes": true,
  "connector": ""
}
```

**Result**: uniform run report `{target, kind, applied, actions[]}` with `kind` = `file`, `target` = output path and exactly one `actions` entry with `output`,
`action` = `planned` (dry run, nothing written) / `merged` / `error`, `size`, `pages`, `inputs[]` (per-input `path`, `pages` and 1-based `range` in the result
for verification).

### pdf-ocr

Generic OCR processor for a single PDF or a folder (`recursive: true` also subfolders, but never `.originals`). PDFs without a text layer are processed with
OCRmyPDF (Tesseract `deu+eng`, deskew, automatic page rotation) and replaced; PDFs with a text layer are skipped (`force: true` uses OCRmyPDF force mode to
replace the existing text layer). `keep_original` (default `false`; with `true` the original is moved to `.originals/pdf-ocr/<name>` before replacing it -
opt-in, because the Nextcloud file versioning already keeps the pre-OCR state). With `keep_original=true`, a backup that already exists leaves the file with an
error message, and a backup without a target file resumes an interrupted run. At most 200 files per run.

- `with_pages_text` (default `false`): every result action also carries `has_text`, a `text` snippet (max 6000 chars) and `pages_text` (per page, capped) -
  pipeline callers (pdf-scanner-processor) then need no second download. Off by default to keep folder-run results small. Files that were OCRed (`replaced` /
  `planned` with text) additionally carry `ocr_quality` (`confidence`, `low_confidence`, `metrics`) from the `assess-ocr-quality` heuristic - `low_confidence`
  flags weak OCR results (threshold `OCR_QUALITY_MIN_CONFIDENCE`, default `0.6`). Skipped files with an existing text layer are assessed as well in pipeline
  mode, so a garbage text layer from an earlier bad OCR run is also flagged `low_confidence` and routed to the vision fallback by the orchestrator.

**Input**:

```json
{
  "target_path": "/folder",
  "recursive": false,
  "force": false,
  "keep_original": false,
  "apply_changes": true,
  "languages": "deu+eng",
  "connector": "",
  "with_pages_text": false
}
```

**Result**: `{target, kind, applied, actions[]}` with `action` per file from `planned` / `replaced` / `skipped` / `error`; `note` reports limits and empty
results.

### pdf-resize

Resizes the pages of a single PDF to a target frame and, depending on the scale mode, proportionally rescales the content — the single step for both frame
changes and proportional scaling (a separate `pdf-scale` step is deliberately not built; KISS: one step, three scale modes). Single file only (deliberately no
folder mode). `keep_original` (default `false`): with `false` the resized file replaces the original in place (Nextcloud file versioning keeps the pre-resize
state); with `true` the original is parked under `.originals/pdf-resize/<name>` before replacing (opt-in). Quality properties where scaling is relevant: text
and vectors stay sharp at any factor, embedded images keep their full pixel data (never re-rastered), text layers and OCR results survive, and the operation is
fully reversible in every mode by resizing to the original size (within floating-point rounding).

Scaling use cases as recipes:

- A3 scan -> A4 for uniform archiving: `target_size: "A4"`, `scale: "fit"` (exact fit, no margin)
- A4 -> A5 booklet: `target_size: "A5"`, `scale: "fit"`
- Upscale A5 -> A4: same logic, factor > 1 (the limit is print readability, not data integrity)
- Frame-only move without scaling: `scale: "none"`

**Input**:

```json
{
  "target_path": "/folder/document.pdf",
  "target_size": "A4",
  "orientation": "auto",
  "width_mm": 0,
  "height_mm": 0,
  "scale": "none",
  "keep_original": false,
  "apply_changes": true,
  "connector": ""
}
```

- `target_size`: `A3`, `A4`, `A5`, `Letter` or `custom` (case insensitive); any other value is rejected by the schema with a clear error. With `custom` the
  required `width_mm` / `height_mm` (positive numbers, one decimal max) define the page size.
- `orientation`: `auto` (default) applies the target size in the orientation of each page (effective visible size, MediaBox under consideration of `/Rotate`);
  `portrait` / `landscape` force the frame orientation in view coordinates regardless of the page. Ignored for `custom`.
- `scale` (default `none`): `none` leaves the content untouched in size and centers it on the new frame (symmetric margins; content extending beyond the frame
  stays physically in the file and is only cut off in presentation); `shrink` shrinks just enough to fit (factor \<= 1, only when the content would overflow);
  `fit` scales until the content fills the frame in one dimension (factor may be > 1; exact with no margin for the sqrt(2) pairs A3/A4/A5). One uniform factor
  per page — distortion is never applied.
- `apply_changes: false` (dry run) reports `action: "planned"` with the per-page preview and writes nothing.

**Result**: uniform run report `{target, kind, applied, actions[]}` with `kind` = `file` and exactly one `actions` entry with `path`, `action` from `resized` /
`planned` / `error`, `target_size`, `orientation`, `scale`, `pages`, per-page `page_details` (`size_before` / `size_after` in mm, `offset` in mm, and
`scale_factor` for `shrink` / `fit`) and `original?` (backup path when `keep_original`).

### pdf-rotate

Rotates all or selected pages of a single PDF by 90, 180 or 270 degrees. Single file only (deliberately no folder mode). `keep_original` (default `false`): with
`false` the rotated file replaces the original in place (Nextcloud file versioning keeps the pre-rotation state); with `true` the original is parked under
`.originals/pdf-rotate/<name>` before replacing (opt-in). Rotation is metadata-only (`/Rotate`): content streams, text layers and OCR results stay untouched, so
the operation is fully reversible by applying the inverse rotation (90 \<-> 270, 180 \<-> 180).

**Input**:

```json
{
  "target_path": "/folder/document.pdf",
  "pages": [],
  "rotation": 90,
  "keep_original": false,
  "apply_changes": true,
  "connector": ""
}
```

- `pages`: optional list of 1-based page numbers (consistent with `split_at` and `start_page`/`end_page` counting). Omitted or empty = all pages. Out-of-range
  page numbers are a hard `error`, never a silent no-op.
- `rotation`: integer from the closed set `{-90, 90, 180, 270}` (default `90`). The value is added to the existing per-page `/Rotate` value modulo 360
  (`((existing + rotation) % 360 + 360) % 360`), so the PDF dictionary always keeps the canonical positive range 0 to 270. `-90` is the accepted alias for `270`
  (rotate left). Any other value (0, 45, -180, ...) is rejected by the schema with a clear error.
- `apply_changes: false` (dry run) reports `action: "planned"` with the resulting rotation per page and writes nothing.

**Result**: uniform run report `{target, kind, applied, actions[]}` with `kind` = `file` and exactly one `actions` entry with `path`, `action` from `rotated` /
`planned` / `error`, `pages` (the selected list or `"all"`), `rotation`, per-page `page_details` (`rotate_before` / `rotate_after` in degrees) and `original?`
(backup path when `keep_original`).

### pdf-split

Splits a PDF into parts and names them; the parts stay in the folder of the original. `keep_original` (default `false`): with `false` the original moves to the
folder's `.trashbin` after a successful split (never deleted); with `true` it is secured under `.originals/pdf-split/<name>` (opt-in, because the Nextcloud file
versioning already keeps the pre-split state).

**Input**:

```json
{
  "target_path": "/folder/document.pdf",
  "split_at": [
    2,
    4
  ],
  "plan_splits": true,
  "titles": null,
  "name_parts": true,
  "model": "mistral-small-latest",
  "apply_changes": true,
  "keep_original": false,
  "connector": ""
}
```

- `split_at`: page numbers (1-based) AFTER which the PDF is cut — the given page stays in the previous part; always wins over planning. Example: `[2, 4]` on 8
  pages yields parts 1-2, 3-4, 5-8. The same semantics are stated in the input schema (field description of `split_at`) and in the workflow description. A dry
  run (`apply_changes: false`) returns `action: "planned"` with the exact `pages` range of every part before anything is written.
- `plan_splits` (default `true`): AI planning of the split points; `false` without `split_at` is an error.
- `titles`: explicit part names (count must match). Without titles the parts get names by convention: `<stem>_<start>-<end>.pdf`, page numbers zero-padded to 2
  digits (3 digits for >= 100 pages), e.g. `Scan_01-05.pdf`.

AI planning heuristics (in the split prompt): a NEW document is assumed when the date changes, when a (running) page number changes (e.g. a new 'Seite 1 von 2'
/ 'Page 1 of 2' run starts), or when a new company name / letterhead appears at the top of a page — a changed company or contract partner almost always means a
new document (e.g. invoice). Exception: a company name that appears only because a third-party service was billed or passed through on someone else's behalf
('Fremdleistung im Namen von XY' / 'on behalf of XY') is NOT a new document. The model also verifies every planned boundary before finalizing and removes
(merges back) boundaries that would cut through one coherent document.

**Result**: uniform run report `{target, kind, applied, actions[]}` with `kind` = `file` and exactly one `actions` entry with `path`, `action` from `planned` /
`split` / `no_split` / `clarification` / `error`, `pages`, `parts` (per part `pages` e.g. `"1-2"`, `count`, `output`) and `original?`.

### pdf-vision

Vision OCR for scanned PDFs (#218): renders pages (pypdfium2, 300 dpi JPEG by default - `VISION_RENDER_DPI`/`VISION_JPEG_QUALITY` env knobs - with the longest
edge capped at `VISION_MAX_RENDER_PX` = 4000 px for oversized pages) and reads them with a vision-capable chat model (base64 JPEG parts, max 3 images per
request). The transcription is returned as Markdown (tables as pipe tables); besides it the model classifies the document type and lists non-printed elements
(handwriting, stamps, signatures, checkboxes) with kind, position and verbatim content - these land in the sidecar and the run report only. The vision text
feeds duplex detection and split planning in the orchestrator - it never replaces the PDF's searchable text layer.

**Input**:

```json
{
  "target_path": "/folder",
  "recursive": false,
  "start_page": null,
  "end_page": null,
  "apply_changes": true,
  "model": "",
  "connector": ""
}
```

- `start_page` / `end_page`: optional inclusive 1-based page range to read; each may be set alone, both, or neither (unset = unbounded, i.e. the whole
  document). Validation: `1 <= start_page <= end_page <= page count`, otherwise the file fails with a clear error. Non-contiguous page sets are out of scope -
  use multiple calls. Purpose: keep large documents cost-efficient when only a section is of interest.
- All pages of the range are read - there is no "skip pages with an existing text layer" logic anymore: a present-but-broken text layer is exactly the case
  pdf-vision exists for (#218). Per file the page count is still capped by `MAX_VISION_PAGES` (default 8).
- `model`: empty = `PDF_VISION_MODEL` env knob (default `mistral-small-latest`, vision-capable).
- `apply_changes=false` (dry run) plans everything and writes nothing.

**Result storage** (`apply_changes=true`): a single Markdown sidecar `<name>.md` next to the PDF (never overwrites - collision gets a `_2` suffix) with a
metadata header (source file, model, confidence, run date, processed page range), one `## Page N` section per processed page (tables as Markdown tables) and a
trailing `## Detected elements` section. The source PDF is never modified - the sidecar is the only output.

**Result**: `{target, kind, applied, actions[]}`; `action` per file from `vision_pass` / `planned` / `error`, with `pages`, `page_range`, `model`, `confidence`,
`low_confidence`, `text`, `document_type`, `elements`, `sidecar`.
