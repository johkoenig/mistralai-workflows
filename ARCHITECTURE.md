> Language: English · [Deutsche Version](ARCHITECTURE.de.md)

# Architecture

This repository contains the Mistral workflows for scan and PDF automation.
One repository (`mistralai-workflows`), one managed deployment
(`mistralai-workflows`), several workflows. Usage details are in the README, the complete workflow reference
including the result and action glossary in WORKFLOWS.md, deployment
operations in OPERATIONS.md. German version: [ARCHITECTURE.de.md](ARCHITECTURE.de.md).
This file records conventions and the division of work.

## Division of work

The project is organized in **areas** (code: `apps/worker/src/worker/workflows/` with area subpackages `<area>/` and shared `util/`; workflow names carry the area prefix, e.g. `banking-*`, `email-*`, `http-*`, `odf-*`, `pdf-*`). Today (alphabetical by workflow identity): **Banking**, **Email**, **HTTP**, **Open Document** and **PDF**. Within an area, workflows come in two roles: the **orchestrator** (drives a process end to end and calls steps as child workflows) and **steps** (single-purpose, also startable standalone). The PDF area has one orchestrator and six steps; the Open Document area currently has three steps, the HTTP area one step, the Email area one step and the Banking area two steps — none of the four has an orchestrator yet.

| Area | Workflow | Task | Trigger |
|---|---|---|---|
| Banking | banking-fints-fetch-accounts | read-only FinTS account inventory (with balances) for one bank profile per run, returned as the run result; profile-based via `BANKING__<PROFILE>__*` host env vars, registered only with at least one fully configured profile (fail-closed) | manual |
| Banking | banking-fints-fetch-transactions | read-only FinTS transaction retrieval for one bank profile per run, all requested accounts bundled in one dialog with 120 s SCA polling, returned as the run result | manual |
| Email | email-smtp-send | send one plain-text status mail per run over SMTP (TLS enforced) to the profile's server-defined allowed recipients only; profile-based via `EMAIL__<PROFILE>__*` host env vars, registered only with at least one fully configured profile (fail-closed) | manual |
| HTTP | http-fetch | Stateless Fetch: one server-side URL retrieval per run with configurable method/headers/body/timeout/size cap, client identity (explicit or honest library default) and Basic/form-login auth via host env vars + `deploy/http-origins.yaml`; body returned inline exactly as delivered or written to a Nextcloud file path | manual |
| Open Document | odf-presentation-to-pdf | convert ODF presentations (ODP/OTP) to PDF via LibreOffice headless; same guarantees as odf-text-to-pdf | manual |
| Open Document | odf-spreadsheet-to-pdf | convert ODF spreadsheets (ODS/OTS) to PDF via LibreOffice headless; same guarantees as odf-text-to-pdf | manual |
| Open Document | odf-text-to-pdf | convert ODF text documents (ODT/OTT) to PDF via LibreOffice headless; sources read-only, output `<stem>.pdf` next to the source, collision-safe | manual |
| PDF | pdf-compress | compress scanned PDFs (Ghostscript, 300 dpi downsampling floor, optional PDF/A); `keep_original: true` parks the original under .originals/pdf-compress/ | manual or child of pdf-scanner-processor (step 2.5) |
| PDF | pdf-duplex-merge | interleave duplex pairs alternately (pairs start input) | manual or child of pdf-scanner-processor |
| PDF | pdf-merge | concatenate an ordered list of PDFs into one new PDF (inputs read-only) | manual |
| PDF | pdf-ocr | process PDFs without a text layer (one file, one folder, optionally recursive) | manual or child of pdf-scanner-processor |
| PDF | pdf-scanner-processor | orchestrator: OCR, front/back detection + merge, split over the scanner inbox | manual |
| PDF | pdf-split | split a PDF into parts (explicit split points or LLM planning with a follow-up question); `keep_original: true` parks the original under .originals/pdf-split/ | manual or child of pdf-scanner-processor |
| PDF | pdf-vision | vision OCR fallback for low-confidence OCR results; sidecar <name>.txt + metadata flag, never replaces the text layer | manual or child of pdf-scanner-processor (step 2.6) |

## Trigger philosophy

All workflows are started manually only (Studio or chat, or MCP
execute_workflow). There is deliberately no schedule and no webhook: an
automatic start in the middle of a scan job would tear apart incomplete
duplex sets and cause repeated runs on the same files. Heavy processing
only ever starts after a completed scan. The only "automatic" triggering is
inside one orchestrator run: pdf-scanner-processor starts the steps as child
workflows with stable execution IDs.

## Storage and naming conventions

- The orchestrator (pdf-scanner-processor) renames each file: original
  name + " processed" suffix (`Scan.pdf` -> `Scan processed.pdf`, merged pair
  -> `<stem> Merged processed.pdf`, split parts -> `<stem> processed.pdf`, `_2`, ...).
- The standalone merge step (pdf-duplex-merge) also renames:
  an explicit `title` becomes `<title>.pdf`, otherwise the merged file is
  `<front stem>_merged.pdf`. The project only sanitizes names technically
  (ASCII, umlauts transliterated, max. 80 characters) and never overwrites
  (counter suffixes).
- A merged front/back pair first gets the intermediate name
  ScanMerged<N>.pdf (N = larger scan number of the pair); the orchestrator
  renames it to the final name (`<stem> Merged processed.pdf`) in the naming step. ScanMerged*.pdf does not
  match the scan name pattern, so later runs do not pick it up as a new scan.
- With keep_original=true the merge step backs up the source files of a pair
  under .originals/pdf-duplex-merge/<target name>/ (as FrontPages.pdf /
  BackPages_reversed.pdf); by default (keep_original=false) the sources stay
  in place - see Backup strategy below.
- The merge step checks that front and back have the same page count; a
  mismatch reports the pair as `error` and nothing is written. Merging needs
  no text layer.
- Scanned is the scanner inbox (start parameter folder_path; default from
  the environment variable SCAN_INBOX_FOLDER, bound as a workspace secret
  in the deployment), never subfolders.
- pdf-ocr with keep_original=true (opt-in, default false) moves the original
  to .originals/pdf-ocr/<name> before replacing it. In folder mode .originals
  is never descended into, so backups are never reprocessed; if a backup
  already exists, the file is left behind with an error message, and a backup
  without a target file resumes an interrupted run.
- pdf-ocr processes PDFs only (any case), no images, and at most 200
  files per run (the rest is reported). Per file, downloads and parsing are
  bounded (`MAX_DOWNLOAD_BYTES`, `MAX_PAGES`, `MAX_TOTAL_TEXT_CHARS`,
  `PDF_PARSE_TIMEOUT_S`, issue #87); over-limit files are reported as error.

## pdf-duplex-merge input

The pairs are passed as a "pairs" list in the start input (front/back/title
per entry):

    {
      "pairs": [
        {
          "front": "/<scanner inbox>/2026-01-15 Example A Front.pdf",
          "back":  "/<scanner inbox>/2026-01-15 Example A Back.pdf",
          "title": "2026-01-15 Example A"
        }
      ]
    }

Rules:

- front/back: absolute Nextcloud paths, both PDFs, same page count (a
  mismatch is a per-entry error).
- title: optional. With a title the merged file is `<title>.pdf` (sanitized);
  without one it is `<front stem>_merged.pdf`, with `_2`, `_3`, ... on
  collisions.
- Results and errors appear in the run result; nothing is written back to
  any file.
- apply_changes=false (dry run): plans targets, writes nothing.

## Planning of pdf-split

pdf-split has two AI steps, both individually switchable:

- Split-point planning (plan_splits, default true): without split_at the
  LLM proposes split points; a given split_at always wins. plan_splits
  false without split_at is an error (not: silently no split).
- Without explicit titles a part is
  called `<stem>_pages_<start>-<end>.pdf` (page numbers zero-padded to 2 digits,
  3 digits for >= 100 pages). Explicit titles still win (`<title>.pdf`).

## Code conventions

- One workflow = one module in its area package apps/worker/src/worker/workflows/<area>/
  (today: pdf/ - orchestrator plus steps/; odf/ - steps/; http/ - steps/; email/ - steps/; banking/ - steps/), plus
  tests in apps/worker/tests/<area>/ (file names mirror the workflow name). The worker
  discovers the workflows package recursively (discover_all_workflows_in_package on
  worker.workflows in worker/entrypoints/worker.py), so a new area subpackage needs no
  entrypoint change.
- Shared logic (file-name sanitizing, duplex interleaving, front/back detection,
  scan-name handling, Nextcloud transfer, the front-back-check and plan-split
  activities) lives in worker/workflows/util/pdf_ops.py and is imported, never duplicated.
  The constant MAX_CONCURRENT_OCR also lives only there.
- The OCR pipeline (OCRmyPDF call, page rotation, deskew, text-layer
  check) lives in worker/workflows/util/ocr.py and is imported, never duplicated.
  Rotate and deskew are options of a single ocrmypdf call; separate passes
  would be a quality loss without benefit.
- Repository is `mistralai-workflows`, deployment is `mistralai-workflows`; workflow names
  follow the schema <domain>-<action> (pdf-scanner-processor,
  pdf-duplex-merge, pdf-merge, pdf-ocr, pdf-split, pdf-vision,
  pdf-compress).
- Orchestrator mechanics: the step classes live in the STEPS registry of
  pdf_scanner_processor.py; child workflows are started by name via
  workflows.workflow.execute_workflow with stable execution IDs
  ({run}-{step}-{item}, run = uuid4 of the run, stable on replay), per-file
  children in parallel via wait=False + asyncio.Semaphore. Because children
  dispatch by workflow name, tests register fake step classes under the step
  names in the test worker.
- Managed deployments: no self-scaling; parallelism within a worker via
  asyncio.gather (MAX_CONCURRENT_OCR).

## Robustness

- Long activities (OCR, download, upload) send an activity heartbeat every 30 s (heartbeat_timeout 120 s) and have retry_policy_max_attempts=2. A worker restart during a run (rollout, crash) is detected in under two minutes and the activity retried; without a heartbeat Temporal would notice the task loss only after start_to_close_timeout (up to 45 min) and the run would sit silently.
- worker/workflows/util/ocr.py logs start, end, duration and errors of every OCR run to the runtime logs; progress is visible, also in dry runs.
- keep_original=true attempts are resumable: if the backup in .originals/pdf-ocr already exists but the target file is missing, a previously interrupted run is resumed at the next start instead of duplicating (resume applies only when keep_original was explicitly true).

## Backup strategy

1. **Backup responsibility lies once, with the orchestrator.** pdf-scanner-processor parks every raw scan under `.originals/pdf-scanner-processor/` before anything else (unchanged). That is the only automatic backup in the scanner-inbox flow; it preserves the pristine pre-processing state of every input.
2. **Steps back up only on explicit opt-in.** All steps default to `keep_original: false`: they replace or merge in place, and intermediate states are covered by Nextcloud file versioning. `keep_original: true` parks the original under `.originals/<workflow>/` as before.
3. **Explicitly started steps are expert calls.** Outside the orchestrator, steps run only when deliberately started (Studio, chat, MCP), so the caller decides whether they want a backup; the default is no.
4. **`.originals` is never scanned, reprocessed or compressed.**
5. **pdf-vision and pdf-merge keep no backup routine by design:** pdf-vision never replaces the PDF (sidecar txt + metadata flag only), and pdf-merge treats its inputs as read-only (it creates a new file) — so there is nothing to secure in either.

When backups are made, secured originals are stored uniformly under `<folder>/.originals/<workflow>/`. pdf-split parks the original directly under `.originals/pdf-split/<name>` (no per-file subfolder — a split has exactly one source file; repeated runs create counter suffixes instead of overwriting); pdf-duplex-merge backs the pair sources up under `.originals/pdf-duplex-merge/<target name>/` (FrontPages.pdf / BackPages_reversed.pdf); pdf-ocr moves the original to `.originals/pdf-ocr/<name>`; pdf-scanner-processor parks a copy of each raw scan under `.originals/pdf-scanner-processor/` before anything modifies it. Benefit: one place to inspect and clean up ("what may go away at some point?"). No workflow ever deletes a file.
