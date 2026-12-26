<!-- SPDX-License-Identifier: AGPL-3.0-only -->

<!-- SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors -->

# ⚙️✨ Workflows for Mistral AI

> Language: English · [Deutsche Version](README.de.md)

**`mistralai-workflows`** — ready-made workflows for Mistral AI that run on the files in **your own storage**: PDF scan automation end to end, ODF-to-PDF
conversion, server-side HTTP requests and plain-text status mails.

[![CI](https://img.shields.io/github/actions/workflow/status/johkoenig/mistralai-workflows/ci.yml?branch=main&label=CI)](https://github.com/johkoenig/mistralai-workflows/actions/workflows/ci.yml)
[![CodeQL](https://img.shields.io/github/actions/workflow/status/johkoenig/mistralai-workflows/codeql.yml?branch=main&label=CodeQL)](https://github.com/johkoenig/mistralai-workflows/actions/workflows/codeql.yml)
[![Release](https://img.shields.io/github/v/release/johkoenig/mistralai-workflows)](https://github.com/johkoenig/mistralai-workflows/releases)
[![License](https://img.shields.io/badge/license-AGPL--3.0--only-blue.svg)](LICENSE)
[![Last commit](https://img.shields.io/github/last-commit/johkoenig/mistralai-workflows)](https://github.com/johkoenig/mistralai-workflows/commits/main)
[![Top language](https://img.shields.io/github/languages/top/johkoenig/mistralai-workflows)](https://github.com/johkoenig/mistralai-workflows)

One repository, one managed deployment (`mistralai-workflows`) in your Mistral workspace, organized in **areas** (overview in
[ARCHITECTURE.md](ARCHITECTURE.md)): **Email** (status mails), **HTTP** (server-side URL retrieval), **Open Document** (ODF conversion) and **PDF** (scan
automation). Within an area, one **orchestrator** drives a process end to end and calls the single-purpose **steps** as child workflows — every step can also be
started on its own. Nothing leaves your connected storage except the Mistral API calls for vision reading and the LLM-based duplex-pair detection and split
planning.

## ✉️ Email Workflows (`email-*`)

Currently one **step** — no orchestrator yet (registered only with at least one configured mail profile, see [OPERATIONS.md](OPERATIONS.md#deployment)):

| Step                 | What it does                                                                                                                                                 |
|--------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------|
| ✉️ `email-smtp-send` | Sends one plain-text status mail per run over SMTP (TLS enforced) to server-defined allowed recipients only, profile-based via `EMAIL__<PROFILE>__*` secrets |

Start input and result shape: [WORKFLOWS.md](WORKFLOWS.md#email-workflows-email---step).

## 🌐 HTTP Workflows (`http-*`)

Currently one **step** — no orchestrator yet:

| Step              | What it does                                                                                                                                                                                                      |
|-----------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| 🌍 `http-request` | Stateless Request: executes one HTTP(S) request server-side (configurable method/headers/text or binary-safe body, Basic or form-login auth) and returns the response exactly as delivered or writes it to a file |

Start input and result shape: [WORKFLOWS.md](WORKFLOWS.md#http-workflows-http---step).

## 🧾 Open Document Workflows (`odf-*`)

Currently three **steps** — no orchestrator yet:

| Step                         | What it does                                                        |
|----------------------------|-------------------------------------------------------------------|
| 🧾 `odf-presentation-to-pdf` | Converts ODF presentations (ODP/OTP) to PDF (LibreOffice headless)  |
| 🧾 `odf-spreadsheet-to-pdf`  | Converts ODF spreadsheets (ODS/OTS) to PDF (LibreOffice headless)   |
| 🧾 `odf-text-to-pdf`         | Converts ODF text documents (ODT/OTT) to PDF (LibreOffice headless) |

Start input and result shape: [WORKFLOWS.md](WORKFLOWS.md#open-document-workflows-odf---step).

## 📄 PDF Workflows (`pdf-*`)

**Orchestrator** — drives the whole scanner-inbox process end to end on a folder, a single PDF, or `"|"`-separated PDF files (`target_path`, required start
input):

| Orchestrator               | What it does                                                                                                       |
|--------------------------|------------------------------------------------------------------------------------------------------------------|
| 🧠 `pdf-scanner-processor` | The complete scan-inbox pipeline — backup, OCR, compression, vision fallback, duplex-pair detection + merge, split |

**Steps** — each also runs standalone on a single PDF (or any folder) in your storage:

| Step                  | What it does                                                                |
|---------------------|---------------------------------------------------------------------------|
| 🗜️ `pdf-compress`     | Shrinks scans (300 dpi floor, optional PDF/A)                               |
| 📄 `pdf-duplex-merge` | Interleaves duplex front/back pairs into one PDF                            |
| ➕ `pdf-merge`        | Concatenates an ordered list of PDFs into one new PDF                       |
| 📝 `pdf-ocr`          | Adds a searchable text layer to PDFs                                        |
| 🖼️ `pdf-resize`       | Resizes pages to a target frame and scales content (A3/A4/A5/Letter/custom) |
| 🔄 `pdf-rotate`       | Rotates all or selected pages by 90/180/270 degrees                         |
| ✂️ `pdf-split`        | Splits a PDF into parts (explicit or AI-planned split points)               |
| 👁️ `pdf-vision`       | Vision fallback for weak OCR results (sidecar text, PDF untouched)          |

Start input and result shape: [WORKFLOWS.md](WORKFLOWS.md#pdf-workflows-pdf---steps).

All workflows are started **manually** (Studio, chat, or MCP `execute_workflow`) — never by schedule or webhook, so a run never tears apart an incomplete scan
job. Every workflow supports a full **dry run** (`apply_changes: false`).

## 🚀 Quick start

1. **Deploy** the managed workflow deployment from this repository (Dockerfile `deploy/docker/Dockerfile.worker`, `hardened=true`) — details and required
   workspace secrets in [OPERATIONS.md](OPERATIONS.md).
2. **Point it at your storage**: your file connector plus the scanner-inbox folder, configured via workspace secrets.
3. **Run a workflow** in Studio/chat or via MCP — the complete reference with all start inputs, JSON examples and result shapes is in
   [WORKFLOWS.md](WORKFLOWS.md) (including the backup strategy and the naming conventions).

## 📚 Documentation

| File                               | Contents                                                                       |
|----------------------------------|------------------------------------------------------------------------------|
| File                               | Contents                                                                       |
| [WORKFLOWS.md](WORKFLOWS.md)       | Reference of all workflows: inputs, results, pipeline diagram, backup strategy |
| [ARCHITECTURE.md](ARCHITECTURE.md) | How the areas, orchestrators and steps are built and why                       |
| [OPERATIONS.md](OPERATIONS.md)     | Deployment, secrets, day-to-day operations, limits                             |
| [SECURITY.md](SECURITY.md)         | Security model and reporting                                                   |
| [CHANGELOG.md](CHANGELOG.md)       | Change history                                                                 |

## 🔒 Privacy

All file operations run through your workspace's file connector **on behalf of you** (`on_behalf_of=True`). Documents are read and written only in your own
storage; the only external calls are Mistral API calls for vision reading and the LLM-based duplex-pair detection and split planning. Secrets live as workspace
secrets, never in the repository or the image.

## 🛡️ Security

Report vulnerabilities **privately** via GitHub Security Advisories (Security → Advisories → "Report a vulnerability") — never as a public issue. The full
policy (scope, supported versions, coordinated disclosure) is in [SECURITY.md](SECURITY.md). In short: the repository contains no secrets or personal data
(enforced by CI, push protection and secret scanning), and only the newest release cut from `main` is supported and served (releases are markers on `main`, not
branches — see SECURITY.md).

## ⚖️ License

GNU Affero General Public License v3.0 only (AGPL-3.0-only), see [LICENSE](LICENSE). The AGPL §13 network-use clause applies: if you offer this software as a
network service, you must make the corresponding source available to its users — a link to this repository suffices, the complete source is public here.

## 👩‍💻 For developers

Contributing, local setup, tests and the CI gates are described in [CONTRIBUTING.md](CONTRIBUTING.md); the binding working rules for humans and AI agents are in
[AGENTS.md](AGENTS.md), and architecture decisions are recorded as ADRs in `docs/adr/`. In short: `bash tools/uv.sh sync --all-packages --frozen`, then run the
gates listed in CONTRIBUTING.md before pushing — CI runs exactly those.
