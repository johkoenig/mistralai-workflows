> Language: English · [Deutsche Version](ARCHITECTURE.de.md)

# Architecture

This repository contains the Mistral workflows for scan and PDF automation.
One repository (`mistralai-workflows`), one managed deployment
(`mistralai-workflows`), several workflows. Usage details are in the README, the complete workflow reference
including the result and action glossary in WORKFLOWS.md, deployment
operations in OPERATIONS.md. German version: [ARCHITECTURE.de.md](ARCHITECTURE.de.md).
This file records conventions and the division of work.

## Division of work

Two levels: six single-purpose step workflows in `workflows/steps/` and one
orchestrator in `workflows/` that calls five of them as child workflows.

| Workflow | Task | Trigger |
|---|---|---|
| pdf-scanner-processor | orchestrator: OCR, front/back detection + merge, split, naming over the scanner inbox | manual |
| pdf-ocr | process PDFs without a text layer (one file, one folder, optionally recursive) | manual or child of pdf-scanner-processor |
| pdf-alternating-merge | interleave duplex pairs alternately (pairs start input) | manual or child of pdf-scanner-processor |
| pdf-merge | concatenate an ordered list of PDFs into one new PDF (inputs read-only) | manual |
| pdf-split | split a PDF into parts (explicit split points or LLM planning with a follow-up question); `keep_original: true` parks the original under .originals/pdf-split/ | manual or child of pdf-scanner-processor |
| pdf-vision | vision OCR fallback for low-confidence OCR results; sidecar <name>.txt + metadata flag, never replaces the text layer | manual or child of pdf-scanner-processor (step 2.6) |
| pdf-compress | compress scanned PDFs (Ghostscript, 300 dpi downsampling floor, optional PDF/A); `keep_original: true` parks the original under .originals/pdf-compress/ | manual or child of pdf-scanner-processor (step 2.5) |

## Trigger philosophy

All workflows are started manually only (Studio or chat, or MCP
execute_workflow). There is deliberately no schedule and no webhook: an
automatic start in the middle of a scan job would tear apart incomplete
duplex sets and cause repeated runs on the same files. Heavy processing
only ever starts after a completed scan. The only "automatic" triggering is
inside one orchestrator run: pdf-scanner-processor starts the steps as child
workflows with deterministic execution IDs.

## Storage and naming conventions

- The orchestrator (pdf-scanner-processor) names deterministically and never
  uses an LLM for names: original name + " processed" suffix
  (`Scan.pdf` -> `Scan processed.pdf`, merged pair -> `<stem> Merged processed.pdf`,
  split parts -> `<stem> processed.pdf`, `_2`, ...). The folder's AGENTS.md is
  never loaded into an orchestrator prompt (prompt-injection hardening, #88).
- The standalone naming steps (pdf-alternating-merge without an explicit title,
  pdf-split with name_parts) still use AI naming: the nearest AGENTS.md (the
  folder itself or a parent folder) defines the conventions and takes precedence
  over the base prompt; without an AGENTS.md the LLM picks a suitable name
  itself. The project only sanitizes file names technically (ASCII, umlauts
  transliterated, max. 80 characters) and never overwrites (counter suffixes).
- A merged front/back pair first gets the intermediate name
  ScanMerged<N>.pdf (N = larger scan number of the pair); the orchestrator
  renames it to the final title in the naming step. ScanMerged*.pdf does not
  match the scan name pattern, so later runs do not pick it up as a new scan.
- With keep_original=true the merge step backs up the source files of a pair
  under .originals/pdf-alternating-merge/<target name>/ (as FrontPages.pdf /
  BackPages_reversed.pdf); by default (keep_original=false) the sources stay
  in place - see Backup strategy below.
- Uncertain naming (confidence < 0.7 in the orchestrator) is left untouched;
  the merge step then requires an explicit title.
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

## pdf-alternating-merge input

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

- front/back: absolute Nextcloud paths, both PDFs, same page count.
- title: optional. Without a title the LLM names from the combined OCR
  text; if the result is uncertain, the entry is reported with an error and
  the title must be supplied.
- Results and errors appear in the run result; nothing is written back to
  any file.
- apply_changes=false (dry run): plans targets, writes nothing.

## Planning of pdf-split

pdf-split has two AI steps, both individually switchable:

- Split-point planning (plan_splits, default true): without split_at the
  LLM proposes split points; a given split_at always wins. plan_splits
  false without split_at is an error (not: silently no split).
- Part naming (name_parts, default true): the LLM provides part titles
  (in AI mode in the same plan-split call as the split points, in manual
  mode as a separate call against fixed split points); false => fallback
  <stem> Teil-N. Explicit titles disable AI naming.
- Folder-specific naming rules (AGENTS.md, max. 4000 characters) apply only to
  the standalone AI-naming steps (pdf-split, pdf-alternating-merge without an
  explicit `title`) via the shared load-naming-rules activity in
  worker/pdf_ops.py; pdf-scanner-processor no longer loads or passes them
  (issue #88: folder AGENTS.md content must never reach an orchestrator prompt).
- AI-named parts are called <title>.pdf without the prefix of the
  original stem (part_filename); with keep_original=true context remains via
  the original in .originals/pdf-split/.
- Invalid proposals are reported as a follow-up question
  (parse_split_plan validates against part_ranges), never applied
  blindly. Uncertain (confidence < 0.7 or needs_input) => action
  "clarification" with question and proposal, without writing. All one
  document => action "no_split".
- Structure: load-split-pages loads and reads, the workflow entrypoint
  plans and decides (resolve_plan, pure logic, testable), split-file
  writes.

## Code conventions

- One workflow = one module in apps/worker/src/worker/workflows/ (orchestrator)
  or apps/worker/src/worker/workflows/steps/ (step workflows), plus tests in
  apps/worker/tests/ (file names mirror the workflow name). The worker
  discovers the package recursively (discover_all_workflows_in_package), so
  the steps subpackage needs no entrypoint change.
- Shared logic (naming rules, duplex interleaving, front/back detection,
  scan-name handling, Nextcloud transfer, the name-document, front-back-check
  and load-naming-rules activities) lives in worker/pdf_ops.py and is
  imported, never duplicated. The constants MAX_CONCURRENT_OCR and
  NAMING_RULES_MAX_CHARS also live only there.
- The OCR pipeline (OCRmyPDF call, page rotation, deskew, text-layer
  check) lives in worker/ocr.py and is imported, never duplicated.
  Rotate and deskew are options of a single ocrmypdf call; separate passes
  would be a quality loss without benefit.
- Repository is `mistralai-workflows`, deployment is `mistralai-workflows`; workflow names
  follow the schema <domain>-<action> (pdf-scanner-processor,
  pdf-alternating-merge, pdf-merge, pdf-ocr, pdf-split, pdf-vision,
  pdf-compress).
- Orchestrator mechanics: the step classes live in the STEPS registry of
  pdf_scanner_processor.py; child workflows are started by name via
  workflows.workflow.execute_workflow with deterministic execution IDs
  ({run}-{step}-{item}, run = uuid4 of the run, stable on replay), per-file
  children in parallel via wait=False + asyncio.Semaphore. Because children
  dispatch by workflow name, tests register fake step classes under the step
  names in the test worker.
- Managed deployments: no self-scaling; parallelism within a worker via
  asyncio.gather (MAX_CONCURRENT_OCR).

## Robustness

- Long activities (OCR, download, upload) send an activity heartbeat every 30 s (heartbeat_timeout 120 s) and have retry_policy_max_attempts=2. A worker restart during a run (rollout, crash) is detected in under two minutes and the activity retried; without a heartbeat Temporal would notice the task loss only after start_to_close_timeout (up to 45 min) and the run would sit silently.
- worker/ocr.py logs start, end, duration and errors of every OCR run to the runtime logs; progress is visible, also in dry runs.
- keep_original=true attempts are resumable: if the backup in .originals/pdf-ocr already exists but the target file is missing, a previously interrupted run is resumed at the next start instead of duplicating (resume applies only when keep_original was explicitly true).

## Backup strategy

1. **Backup responsibility lies once, with the orchestrator.** pdf-scanner-processor parks every raw scan under `.originals/pdf-scanner-processor/` before anything else (unchanged). That is the only automatic backup in the scanner-inbox flow; it preserves the pristine pre-processing state of every input.
2. **Step workflows back up only on explicit opt-in.** All step workflows default to `keep_original: false`: they replace or merge in place, and intermediate states are covered by Nextcloud file versioning. `keep_original: true` parks the original under `.originals/<workflow>/` as before.
3. **Explicitly started steps are expert calls.** Outside the orchestrator, steps run only when deliberately started (Studio, chat, MCP), so the caller decides whether they want a backup; the default is no.
4. **`.originals` is never scanned, reprocessed or compressed.**
5. **pdf-vision and pdf-merge keep no backup routine by design:** pdf-vision never replaces the PDF (sidecar txt + metadata flag only), and pdf-merge treats its inputs as read-only (it creates a new file) — so there is nothing to secure in either.

When backups are made, secured originals are stored uniformly under `<folder>/.originals/<workflow>/`. pdf-split parks the original directly under `.originals/pdf-split/<name>` (no per-file subfolder — a split has exactly one source file; repeated runs create counter suffixes instead of overwriting); pdf-alternating-merge backs the pair sources up under `.originals/pdf-alternating-merge/<target name>/` (FrontPages.pdf / BackPages_reversed.pdf); pdf-ocr moves the original to `.originals/pdf-ocr/<name>`; pdf-scanner-processor parks a copy of each raw scan under `.originals/pdf-scanner-processor/` before anything modifies it. Benefit: one place to inspect and clean up ("what may go away at some point?"). No workflow ever deletes a file.
