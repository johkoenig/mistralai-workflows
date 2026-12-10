> Language: English · [Deutsche Version](README.de.md)

# ⚙️✨ Workflows for Mistral AI

**`mistralai-workflows`** — ready-made workflows for Mistral AI that run on the files in **your own storage**. Today: PDF scans — OCR, duplex merge, split and compression, end to end.

[![CI](https://img.shields.io/github/actions/workflow/status/johkoenig/mistralai-workflows/ci.yml?branch=main&label=CI)](https://github.com/johkoenig/mistralai-workflows/actions/workflows/ci.yml)
[![CodeQL](https://img.shields.io/github/actions/workflow/status/johkoenig/mistralai-workflows/codeql.yml?branch=main&label=CodeQL)](https://github.com/johkoenig/mistralai-workflows/actions/workflows/codeql.yml)
[![Release](https://img.shields.io/github/v/release/johkoenig/mistralai-workflows)](https://github.com/johkoenig/mistralai-workflows/releases)
[![License](https://img.shields.io/badge/license-AGPL--3.0--only-blue.svg)](LICENSE)
[![Last commit](https://img.shields.io/github/last-commit/johkoenig/mistralai-workflows)](https://github.com/johkoenig/mistralai-workflows/commits/main)
[![Top language](https://img.shields.io/github/languages/top/johkoenig/mistralai-workflows)](https://github.com/johkoenig/mistralai-workflows)

One repository, one managed deployment (`mistralai-workflows`) in your Mistral workspace, organized in **areas** (alphabetical by workflow identity): **Banking** (read-only FinTS account data), **Email** (status mails), **HTTP** (server-side URL retrieval), **Open Document** (ODF conversion) and **PDF** (scan automation). Within an area, one **orchestrator** drives a process end to end and calls the single-purpose **steps** as child workflows — every step can also be started on its own. Nothing leaves your connected storage except the Mistral API calls for vision reading and the LLM-based duplex-pair detection and split planning.

## 🏦 Banking Workflows (`banking-*`)

Steps `banking-fints-fetch-accounts` and `banking-fints-fetch-transactions` — read-only FinTS account data for one bank profile per run. Purpose, input and result: [WORKFLOWS.md](WORKFLOWS.md#banking-workflows-banking--steps). Registered only with at least one configured bank profile — see [OPERATIONS.md](OPERATIONS.md#deployment).

## ✉️ Email Workflows (`email-*`)

Step `email-smtp-send` — one plain-text status mail per run over SMTP (TLS enforced) to server-defined allowed recipients only. Purpose, input and result: [WORKFLOWS.md](WORKFLOWS.md#email-workflows-email--step). Registered only with at least one configured mail profile — see [OPERATIONS.md](OPERATIONS.md#deployment).

## 🌐 HTTP Workflows (`http-*`)

Step `http-fetch` — Stateless Fetch: one server-side URL retrieval per run, returned inline or written to a file. Purpose, input and result: [WORKFLOWS.md](WORKFLOWS.md#http-workflows-http--step).

## 🧾 Open Document Workflows (`odf-*`)

Steps `odf-presentation-to-pdf`, `odf-spreadsheet-to-pdf` and `odf-text-to-pdf` — ODF documents to PDF via LibreOffice headless. Purpose, input and result: [WORKFLOWS.md](WORKFLOWS.md#open-document-workflows-odf--step).

## 📄 PDF Workflows (`pdf-*`)

Orchestrator `pdf-scanner-processor` (the whole scanner-inbox pipeline) plus the steps `pdf-compress`, `pdf-duplex-merge`, `pdf-merge`, `pdf-ocr`, `pdf-split` and `pdf-vision` — each step also runs standalone on a single PDF or folder. Purpose, input and result: [WORKFLOWS.md](WORKFLOWS.md#pdf-workflows-pdf--steps).

All workflows are started **manually** (Studio, chat, or MCP `execute_workflow`) — never by schedule or webhook, so a run never tears apart an incomplete scan job. Every workflow supports a full **dry run** (`apply_changes: false`).

## 🚀 Quick start

1. **Deploy** the managed workflow deployment from this repository (Dockerfile `deploy/docker/Dockerfile.worker`, `hardened=true`) — details and required workspace secrets in [OPERATIONS.md](OPERATIONS.md).
2. **Point it at your storage**: your file connector plus the scanner-inbox folder, configured via workspace secrets.
3. **Run a workflow** in Studio/chat or via MCP — the complete reference with all start inputs, JSON examples and result shapes is in [WORKFLOWS.md](WORKFLOWS.md) (including the backup strategy and the naming conventions).

## 📚 Documentation

| File | Contents |
|---|---|
| File | Contents |
| [WORKFLOWS.md](WORKFLOWS.md) | Reference of all workflows: inputs, results, pipeline diagram, backup strategy |
| [ARCHITECTURE.md](ARCHITECTURE.md) | How the areas, orchestrators and steps are built and why |
| [OPERATIONS.md](OPERATIONS.md) | Deployment, secrets, day-to-day operations, limits |
| [SECURITY.md](SECURITY.md) | Security model and reporting |
| [CHANGELOG.md](CHANGELOG.md) | Change history |

## 🔒 Privacy

All file operations run through your workspace's file connector **on behalf of you** (`on_behalf_of=True`). Documents are read and written only in your own storage; the only external calls are Mistral API calls for vision reading and the LLM-based duplex-pair detection and split planning. Secrets live as workspace secrets, never in the repository or the image.

## 🛡️ Security

Report vulnerabilities **privately** via GitHub Security Advisories (Security → Advisories → "Report a vulnerability") — never as a public issue. The full policy (scope, supported versions, coordinated disclosure) is in [SECURITY.md](SECURITY.md). In short: the repository contains no secrets or personal data (enforced by CI, push protection and secret scanning), and only the newest release cut from `main` is supported and served (releases are markers on `main`, not branches — see SECURITY.md).

## ⚖️ License

GNU Affero General Public License v3.0 only (AGPL-3.0-only), see [LICENSE](LICENSE). The AGPL §13 network-use clause applies: if you offer this software as a network service, you must make the corresponding source available to its users — a link to this repository suffices, the complete source is public here.

## 👩‍💻 For developers

Contributing, local setup, tests and the CI gates are described in [CONTRIBUTING.md](CONTRIBUTING.md); the binding working rules for humans and AI agents are in [AGENTS.md](AGENTS.md). In short: `bash tools/uv.sh sync --all-packages --frozen`, then run the gates listed in AGENTS.md before pushing — CI runs exactly those.
