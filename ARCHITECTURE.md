<!-- SPDX-License-Identifier: AGPL-3.0-only -->

<!-- SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors -->

# Architecture

> Language: English

This repository contains the Mistral workflows for scan and PDF automation. One repository (`mistralai-workflows`), one managed deployment
(`mistralai-workflows`), several workflows. Usage details are in the README, the complete workflow reference including the result and action glossary in
WORKFLOWS.md, deployment operations in OPERATIONS.md. This file records conventions and the division of work.

## Architecture decision records

Architecture decisions are recorded as ADRs in `docs/adr/` following the MADR template standard (EG-DOC-40), e.g.
[0001-areas-orchestrator-step-model.md](docs/adr/0001-areas-orchestrator-step-model.md). Each ADR has a sequential number, a date, and records context,
decision, consequences, status, and the governing issue or pull request. The sections below hold the normative architecture conventions and their rationale.

| ADR                                                            | Title                                 | Governing issue |
|--------------------------------------------------------------|-------------------------------------|---------------|
| [0001](docs/adr/0001-areas-orchestrator-step-model.md)         | Areas with an orchestrator/step model | —               |
| [0002](docs/adr/0002-manual-only-triggering.md)                | Manual-only triggering                | —               |
| [0003](docs/adr/0003-interface-conventions-single-source.md)   | Interface conventions single source   | #225            |
| [0004](docs/adr/0004-opt-in-backups-trashbin-only-disposal.md) | Opt-in backups, trashbin disposal     | #60             |
| [0005](docs/adr/0005-rule-catalog-linked-not-vendored.md)      | Rule catalog linked, not vendored     | #306            |
| [0006](docs/adr/0006-trunk-based-two-pr-release-flow.md)       | Trunk-based two-PR release flow       | #311            |
| [0007](docs/adr/0007-area-specific-ci-pipelines-ci-gate.md)    | Area-specific CI pipelines            | #325            |

## Division of work

The project is organized in **areas** (code: `apps/worker/src/worker/workflows/` with area subpackages `<area>/` and shared `util/`; workflow names carry the
area prefix, e.g. `email-*`, `http-*`, `odf-*`, `pdf-*`). Today (alphabetical by workflow identity): **Email**, **HTTP**, **Open Document** and **PDF**. Within
an area, workflows come in two roles: the **orchestrator** (drives a process end to end and calls steps as child workflows) and **steps** (single-purpose, also
startable standalone). The PDF area has one orchestrator and eight steps; the Open Document area currently has three steps, the HTTP area one step and the Email
area one step — none of the four has an orchestrator yet.

| Area                    | Workflows                                                                                                                                                     | Area summary                                                            |
|-----------------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------|-----------------------------------------------------------------------|
| Email (`email-*`)       | `email-smtp-send`                                                                                                                                             | one plain-text status mail per run over SMTP to allowed recipients only |
| HTTP (`http-*`)         | `http-request`                                                                                                                                                | one server-side HTTP request per run (Stateless Request)                |
| Open Document (`odf-*`) | `odf-presentation-to-pdf`, `odf-spreadsheet-to-pdf`, `odf-text-to-pdf`                                                                                        | ODF to PDF via LibreOffice headless                                     |
| PDF (`pdf-*`)           | orchestrator `pdf-scanner-processor`; steps `pdf-compress`, `pdf-duplex-merge`, `pdf-merge`, `pdf-ocr`, `pdf-resize`, `pdf-rotate`, `pdf-split`, `pdf-vision` | scan-inbox automation                                                   |

Purpose, start input and result of every workflow: [WORKFLOWS.md](WORKFLOWS.md) (the reference); registration/discovery behavior:
[OPERATIONS.md](OPERATIONS.md#deployment).

## Trigger philosophy

All workflows are started manually only (Studio or chat, or MCP execute_workflow). There is deliberately no schedule and no webhook: an automatic start in the
middle of a scan job would tear apart incomplete duplex sets and cause repeated runs on the same files. Heavy processing only ever starts after a completed
scan. The only "automatic" triggering is inside one orchestrator run: pdf-scanner-processor starts the steps as child workflows with stable execution IDs.

## Interface conventions

Single source of truth for the interface conventions of all workflows: input keys, file-name suffixes, the run-report schema, and backup/disposal rules.
Everywhere else (AGENTS.md, WORKFLOWS.md, input schemas, PR descriptions) only references this section, no repetition. Standing rule: any PR that changes a key,
a suffix or the report schema updates this section in the same PR.

### Input keys

- `target_path`: exactly one file or one folder — never a list, never a "|"-separated multi-file string.
- `apply_changes` (bool, default true) on every workflow: `false` = dry run — reads, plans and checks everything, writes nothing.
- `connector` (string, default "") on every file-touching workflow: name of a file connector from `FILE_CONNECTORS_NEXTCLOUD_MCP` (empty = default).
- `keep_original` (bool, default false) wherever a workflow can replace or consume a source.
- `profile` is reserved for server-side secret profiles (`<PREFIX>__<PROFILE>__<KEY>` environment variables, e.g. `HTTP__<PROFILE>__*`, `EMAIL__<PROFILE>__*`).
  Everything else uses domain nouns: `quality` for the compression profiles, etc.

### File-name suffixes

- One separator everywhere: underscore, all lowercase. Derived names: `<stem>_processed.pdf` (orchestrator rename), `<stem>_merged.pdf` (merge outputs),
  `<stem>_merged_processed.pdf` (merged pair, orchestrator).
- Split parts keep the page range with a hyphen: `<stem>_01-05.pdf` (zero-padded to 2 digits, 3 digits for PDFs with >= 100 pages).
- Intermediate merged-pair name: `Scan_merged_0004.pdf` — it must not match the scan name pattern, so later orchestrator runs do not pick it up as a new scan.
- Collision suffix `_2`, `_3`, ... unchanged. Titles are sanitized technically only (ASCII, umlauts transliterated, max. 80 characters) and never overwritten.

### Run-report schema

Every workflow run returns the same report shape:

- `target`: string — echo of the run target (path, folder, URL, profile name).
- `kind`: string — one of `file` | `folder` | `pairs` | `request` | `mail`.
- `applied`: bool — false on dry runs.
- `actions`: list, always present; single-shot workflows return exactly one entry.
- `errors`: list, present on the `odf-*-to-pdf` runs — the aggregated per-file deviation reports (same dicts as the `error` actions); an empty list means every
  file converted faithfully to the source's declared properties (converter purity, #216).
- `error`: string — only when the run aborted early.

Each entry in `actions[]` always carries `path` (source input file/entry), `output` (destination when something new was written), `action` (`planned` | `error`
| a domain value such as `merged`, `split`, `replaced`, `skipped`, `sent`, `fetched`, ...), plus domain fields (`pages`, sizes, `original`, ...). Dry run
everywhere: `applied=false` and `action=planned`.

### Backup and disposal

- Backups are opt-in only: `keep_original=true` parks sources under `.originals/<workflow>/`.
- On the merge-like workflows (pdf-duplex-merge, pdf-merge, pdf-split) with `keep_original=false`, the sources move to the storage trashbin after a successful
  `apply_changes=true` run — flat layout with collision suffix `_2`, `_3`, ... Dry runs never move anything; on any per-item error the affected sources stay
  untouched.
- Workflows never delete files. The trashbin move on `keep_original=false` after a successful merge/split is the only allowed disposal path.
- Folder listings skip all dot-directories (name starts with "."), not only `.originals`, unless the dot-directory is passed explicitly as `target_path`;
  recursive descent still skips dot-directories inside them.

## Storage and naming conventions

The normative naming rules live in Interface conventions above; this section describes the flow. The orchestrator (pdf-scanner-processor) renames each processed
file by convention; the standalone merge step (pdf-duplex-merge) names an explicit `title` as `<title>.pdf`, otherwise `<front stem>_merged.pdf`. A merged
front/back pair first gets the intermediate name `Scan_merged_<N>.pdf` (N = larger scan number of the pair); the orchestrator renames it to the final name in
the naming step. The merge step checks that front and back have the same page count; a mismatch reports the pair as `error` and nothing is written. Merging
needs no text layer. Scanned are the targets of the required start parameter target_path: the scanner inbox folder (never subfolders) or a single PDF file
anywhere in the storage. pdf-ocr with keep_original=true (opt-in, default false) moves the original to `.originals/pdf-ocr/<name>` before replacing it; in
folder mode dot-directories are never descended into, so backups are never reprocessed; if a backup already exists, the file is left behind with an error
message, and a backup without a target file resumes an interrupted run. pdf-ocr processes PDFs only (any case), no images, and at most 200 files per run (the
rest is reported). Per file, downloads and parsing are bounded (`MAX_DOWNLOAD_BYTES`, `MAX_PAGES`, `MAX_TOTAL_TEXT_CHARS`, `PDF_PARSE_TIMEOUT_S`, issue #87);
over-limit files are reported as error.

## pdf-duplex-merge input

The pairs are passed as a "pairs" list in the start input (front/back/title per entry):

```json
{
  "pairs": [
    {
      "front": "/<scanner inbox>/2026-01-15 Example A Front.pdf",
      "back":  "/<scanner inbox>/2026-01-15 Example A Back.pdf",
      "title": "2026-01-15 Example A"
    }
  ]
}
```

Rules:

- front/back: absolute Nextcloud paths, both PDFs, same page count (a mismatch is a per-entry error).
- title: optional. With a title the merged file is `<title>.pdf` (sanitized); without one it is `<front stem>_merged.pdf`, with `_2`, `_3`, ... on collisions.
- Results and errors appear in the run result; nothing is written back to any file.
- apply_changes=false (dry run): plans targets, writes nothing.

## Planning of pdf-split

pdf-split has two AI steps, both individually switchable:

- Split-point planning (plan_splits, default true): without split_at the LLM proposes split points; a given split_at always wins. plan_splits false without
  split_at is an error (not: silently no split).
- Without explicit titles a part is named by the suffix convention in Interface conventions (`<stem>_01-05.pdf`, page numbers zero-padded to 2 digits, 3 digits
  for >= 100 pages). Explicit titles still win (`<title>.pdf`).

## Code conventions

- One workflow = one module in its area package `apps/worker/src/worker/workflows/<area>/` (today: pdf/ - orchestrator plus steps/; odf/ - steps/; http/ -
  steps/; email/ - steps/), plus tests in `apps/worker/tests/<area>/` (file names mirror the workflow name). The worker discovers the workflows package
  recursively (discover_all_workflows_in_package on worker.workflows in worker/entrypoints/worker.py), so a new area subpackage needs no entrypoint change.
- Shared logic (file-name sanitizing, duplex interleaving, front/back detection, scan-name handling, Nextcloud transfer, the front-back-check and plan-split
  activities) lives in apps/worker/src/worker/workflows/util/pdf_ops.py and is imported, never duplicated. The constant MAX_CONCURRENT_OCR also lives only
  there.
- The OCR pipeline (OCRmyPDF call, page rotation, deskew, text-layer check) lives in apps/worker/src/worker/workflows/util/ocr.py and is imported, never
  duplicated. Rotate and deskew are options of a single ocrmypdf call; separate passes would be a quality loss without benefit.
- Repository is `mistralai-workflows`, deployment is `mistralai-workflows`; workflow names follow the schema `<domain>-<action>` (pdf-scanner-processor,
  pdf-duplex-merge, pdf-merge, pdf-ocr, pdf-resize, pdf-rotate, pdf-split, pdf-vision, pdf-compress).
- Orchestrator mechanics: the step classes live in the STEPS registry of pdf_scanner_processor.py; child workflows are started by name via
  workflows.workflow.execute_workflow with stable execution IDs ({run}-{step}-{item}, run = uuid4 of the run, stable on replay), per-file children in parallel
  via wait=False + asyncio.Semaphore. Because children dispatch by workflow name, tests register fake step classes under the step names in the test worker.
- Managed deployments: no self-scaling; parallelism within a worker via asyncio.gather (MAX_CONCURRENT_OCR).

## Robustness

- Long activities (OCR, download, upload) send an activity heartbeat every 30 s (heartbeat_timeout 120 s) and have retry_policy_max_attempts=2. A worker restart
  during a run (rollout, crash) is detected in under two minutes and the activity retried; without a heartbeat Temporal would notice the task loss only after
  start_to_close_timeout (up to 45 min) and the run would sit silently.
- apps/worker/src/worker/workflows/util/ocr.py logs start, end, duration and errors of every OCR run to the runtime logs; progress is visible, also in dry runs.
- keep_original=true attempts are resumable: if the backup in .originals/pdf-ocr already exists but the target file is missing, a previously interrupted run is
  resumed at the next start instead of duplicating (resume applies only when keep_original was explicitly true).

## Backup strategy

The normative backup/disposal rules live in Interface conventions above; the safety rule stated precisely: workflows never delete files, and the trashbin move
on `keep_original=false` after a successful merge/split is the only allowed disposal path. When backups are made (`keep_original=true`, opt-in everywhere
including the orchestrator), secured originals are stored uniformly under `<folder>/.originals/<workflow>/`. pdf-split parks the original directly under
`.originals/pdf-split/<name>` (no per-file subfolder — a split has exactly one source file; repeated runs create counter suffixes instead of overwriting);
pdf-duplex-merge backs the pair sources up under `.originals/pdf-duplex-merge/<target name>/` (FrontPages.pdf / BackPages_reversed.pdf); pdf-merge parks a copy
of each source under `.originals/pdf-merge/`; pdf-ocr moves the original to `.originals/pdf-ocr/<name>`; pdf-scanner-processor parks a copy of each raw scan
under `.originals/pdf-scanner-processor/` before anything modifies it — but only with `keep_original=true` (default false). Benefit: one place to inspect and
clean up ("what may go away at some point?").
