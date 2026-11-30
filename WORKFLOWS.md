> Language: English · [Deutsche Version](WORKFLOWS.de.md)

# Workflow Reference

Complete reference of the seven workflows of the `mistralai-workflows` deployment: purpose, start input, result shape, and examples. The deployment is a two-level system: `pdf-scanner-processor` (orchestrator) drives the step workflows `pdf-ocr`, `pdf-alternating-merge`, `pdf-split`, `pdf-compress` and `pdf-vision` as child workflows; `pdf-merge` is a standalone manual step — each step can also be started on its own. LLM-generated names, titles and follow-up questions follow the language of the document (the naming prompts instruct the model accordingly). Conventions and architecture are in [ARCHITECTURE.md](ARCHITECTURE.md), usage and deployment operations in [README.md](README.md) and [OPERATIONS.md](OPERATIONS.md). Every start input also accepts an optional `connector` field: the name of a file connector from `FILE_CONNECTOR_NAMES` (empty = default), so one call can target any of the configured connectors.

All workflows:

- are started manually (Studio or chat, or MCP `execute_workflow`); the steps are additionally called by `pdf-scanner-processor` as child workflows;
- use `apply_changes` (default `true`); `false` is the dry run: everything is read, planned and checked, but nothing is written;
- let the LLM choose file names — the project itself defines no name schema, it only sanitizes technically (ASCII, umlauts transliterated, max. 80 characters);
- read the nearest naming rules from `AGENTS.md` (the folder itself or a parent folder; max. 4000 characters; if none exists: the LLM picks a suitable name itself), whenever the AI names something; those rules take precedence over the base prompt and are not part of the project;
- never overwrite files (collisions get `_2`, `_3`, ...);
- back up originals only on explicit opt-in (`keep_original: true`) under `<folder>/.originals/<workflow>/` (`pdf-alternating-merge` creates one subfolder per merge target; all other workflows park the file directly); the default is no backup, because intermediate states are covered by Nextcloud file versioning and the orchestrator's raw-scan backup under `.originals/pdf-scanner-processor/` is the only automatic backup (Backup strategy: see ARCHITECTURE.md). `.originals` is never scanned or reprocessed.

## Result and action glossary

Every run result contains `applied` at the top (true = written, false = planned/read only). Collecting workflows report an `actions` list, single-file workflows a single `action` field. The orchestrator's `actions` entries additionally carry a `step` field (`backup`, `ocr`, `compress`, `vision`, `front-back`, `merge`, `name`, `split`). Unified action vocabulary:

| Action | Meaning | Workflow |
|---|---|---|
| `planned` | dry run: this would happen | all |
| `renamed` | file renamed | orchestrator (step `name`) |
| `left_unchanged` | uncertain (confidence < 0.7 or no title), nothing changed | orchestrator (step `name`) |
| `pair` / `no_pair` | front/back decision of the LLM check | orchestrator (step `front-back`) |
| `merged` | duplex pair merged | merge step (also orchestrator step `merge`) |
| `deferred` | dry run: merged file is only planned, split would run on it after a real merge | orchestrator (step `split`) |
| `replaced` | PDF was replaced (via OCR) | ocr |
| `skipped` | file skipped (text layer present, `force` not set) | ocr |
| `vision_pass` | vision OCR fallback ran (sidecar txt + PDF metadata flag, text layer untouched) | vision (also orchestrator step `vision`) |
| `split` | PDF was split | split |
| `no_split` | everything is one coherent document, no split | split |
| `clarification` | uncertain, follow-up question with `question` and `proposal`, nothing written | split |
| `error` | failure with `error` message | all |

## pdf-scanner-processor

Orchestrator over a scanner inbox folder (top folder level only): OCR, front/back detection + alternating merge, LLM naming, and a confidence-checked split per file — end to end, built from the step workflows `pdf-ocr`, `pdf-alternating-merge`, `pdf-split` and `pdf-vision` (called as child workflows with deterministic execution IDs `{run}-{step}-{item}`).

**Input**

```json
{"folder_path": "/<scanner inbox>", "apply_changes": true, "model": "mistral-small-latest", "connector": "", "merge_front_back": true, "split_parts": true, "vision_fallback": true, "vision_model": "", "ocr_languages": "deu+eng"}
```
(The workspace secret `SCAN_INBOX_FOLDER` (environment variable in the deployment) applies when `folder_path` is omitted; `model` selects the LLM for the checks and naming; `compress: false` skips the compression step (2.5), `vision_fallback: false` skips the vision fallback (step 2.6), `merge_front_back: false` skips the pair detection/merge, `split_parts: false` skips the split step; `compress_profile`/`compress_pdfa` are passed to the pdf-compress child, `vision_model` overrides the `PDF_VISION_MODEL` env knob. `ocr_languages` sets the OCR languages for the pdf-ocr child (default `deu+eng`; scanner-inbox runs can use `deu` to roughly halve OCR time) — naming then runs on every unit directly.)

**Flow**: find `Scan.pdf` / `ScanNNNN.pdf` → park a copy of each raw scan under `.originals/pdf-scanner-processor/` → child `pdf-ocr` on the folder with `keep_original=false` (`with_pages_text=true`; the result carries per-file page count, `has_text`, text snippet, per-page texts and the `ocr_quality` flag (`low_confidence` on weak OCR), so nothing is downloaded again) → child `pdf-compress` on the folder with `keep_original=false` (step 2.5; Ghostscript, 300 dpi downsampling floor, replace only above `min_savings`; runs before the vision fallback so the `/VisionOcrPass` flag survives) → vision fallback for `low_confidence` results via child `pdf-vision` (step 2.6; also covers skipped files whose existing text layer is garbage - in pipeline mode those carry `ocr_quality` too; vision text feeds detection/split/naming only, never the PDF text layer) → detect front/back candidates (consecutive scan order, same page count, size factor 0.5-2.0, both with text) and confirm each candidate with the LLM activity `front-back-check` (accept at confidence >= 0.7; the check is name-independent, so front and back may look completely different) → child `pdf-alternating-merge` per confirmed pair with the intermediate title `ScanMerged<N>.pdf` (N = larger scan number of the pair; child called with `keep_original=false`, so the sources stay in place) → split planning INLINE per unit via the `plan-split` activity (BEFORE naming; content-based, parts are named from the plan) — the `pdf-split` child is spawned only when a split is actually confirmed, then with fixed `split_at` + `titles` → name every unit that was NOT split (`name-document` with the nearest AGENTS.md rules — inbox folder or a parent folder; merged pairs via the combined text; split parts are reported as `named_by_split`) → rename only when confident (>= 0.7), otherwise `left_unchanged`.

**Result**: `{folder, applied, actions[]}`; each action carries `step` (`backup` / `ocr` / `compress` / `vision` / `front-back` / `merge` / `name` / `split`) plus the step-specific fields (`files`, `action`, `to`, `backup`, `confidence`, `result`, ...).

## pdf-alternating-merge

Alternating merge of duplex pairs via the `pairs` list in the start input (format: see ARCHITECTURE.md). Per entry: check the page count, interleave front/back pages alternately (back pages in reverse order), name, and upload next to the sources. `keep_original` (default `false`): with `false` the sources stay in place - never deleted, no `.originals` copy; with `true` they are archived under `.originals/pdf-alternating-merge/<target name>/` (as `FrontPages.pdf` / `BackPages_reversed.pdf`). The orchestrator calls this step per detected pair with an explicit intermediate `title` (`ScanMerged<N>.pdf`).

**Input**

```json
{"pairs": [{"front": "/folder/Doc Front.pdf", "back": "/folder/Doc Back.pdf", "title": "2026-01-15 Invoice A"}], "apply_changes": true, "keep_original": false, "model": "mistral-small-latest", "connector": "", "naming_rules": ""}
```

An explicit `title` wins; otherwise the AI names (`name-document` with the nearest AGENTS.md rules — the front page's folder or a parent folder). Uncertain naming reports the entry with an error.

**Result**: `{applied, actions[]}` with `action` per entry from `planned` / `merged` / `error`.

## pdf-merge

Ordered concatenation of several PDFs into one new PDF (plain concatenation - no interleaving, that is `pdf-alternating-merge`; no OCR, no compression). The order of `target_paths` is the page order of the result; merge order is semantic, so there is deliberately no folder scan. The inputs are read-only: `pdf-merge` creates a new file and never modifies, moves or deletes the sources. `output_path` is optional (default: folder of the first input, name `<stem>-merged.pdf`); an existing output file is never overwritten (collision suffix `_2`, `_3`, ...), and a missing parent folder is an error - folders are never created implicitly. Fewer than 2 inputs, a non-PDF path, a missing/unreadable path or a corrupt PDF produce per-input `error` entries and nothing is written (no partial merges). Not called by the orchestrator; started manually (Studio, chat, MCP).

**Input**

```json
{"target_paths": ["/folder/Doc Teil 1.pdf", "/folder/Doc Teil 2.pdf"], "output_path": "/folder/Doc.pdf", "apply_changes": true, "connector": ""}
```

**Result**: `{applied, action, output, size, pages, inputs[]}` with `action` = `planned` (dry run, nothing written) / `merged` / `error`; `inputs[]` carries per-input `path`, `pages` and 1-based `range` in the result for verification.

## pdf-ocr

Generic OCR processor for a single PDF or a folder (`recursive: true` also subfolders, but never `.originals`). PDFs without a text layer are processed with OCRmyPDF (Tesseract `deu+eng`, deskew, automatic page rotation) and replaced; PDFs with a text layer are skipped (`force: true` uses OCRmyPDF force mode to replace the existing text layer). `keep_original` (default `false`; with `true` the original is moved to `.originals/pdf-ocr/<name>` before replacing it - opt-in, because the Nextcloud file versioning already keeps the pre-OCR state). With `keep_original=true`, a backup that already exists leaves the file with an error message, and a backup without a target file resumes an interrupted run. At most 200 files per run.
- `with_pages_text` (default `false`): every result action also carries `has_text`, a `text` snippet (max 6000 chars) and `pages_text` (per page, capped) - pipeline callers (pdf-scanner-processor) then need no second download. Off by default to keep folder-run results small. Files that were OCRed (`replaced` / `planned` with text) additionally carry `ocr_quality` (`confidence`, `low_confidence`, `metrics`) from the `assess-ocr-quality` heuristic - `low_confidence` flags weak OCR results (threshold `OCR_QUALITY_MIN_CONFIDENCE`, default `0.6`). Skipped files with an existing text layer are assessed as well in pipeline mode, so a garbage text layer from an earlier bad OCR run is also flagged `low_confidence` and routed to the vision fallback by the orchestrator.

**Input**

```json
{"target_path": "/folder", "recursive": false, "force": false, "keep_original": false, "apply_changes": true, "languages": "deu+eng", "connector": "", "with_pages_text": false}
```

**Result**: `{target, kind, applied, actions[]}` with `action` per file from `planned` / `replaced` / `skipped` / `error`; `note` reports limits and empty results.

## pdf-split

Splits a PDF into parts and names them; the parts stay in the folder of the original. `keep_original` (default `false`): with `false` the original stays in place (never deleted, no `.originals` copy); with `true` it is secured under `.originals/pdf-split/<name>` (opt-in, because the Nextcloud file versioning already keeps the pre-split state).

**Input**

```json
{"target_path": "/folder/document.pdf", "split_at": [2, 4], "plan_splits": true, "titles": null, "name_parts": true, "model": "mistral-small-latest", "apply_changes": true, "keep_original": false, "connector": "", "naming_rules": ""}
```

- `split_at`: page numbers (1-based) AFTER which the PDF is cut — the given page stays in the previous part; always wins over planning. Example: `[2, 4]` on 8 pages yields parts 1-2, 3-4, 5-8. The same semantics are stated in the input schema (field description of `split_at`) and in the workflow description. A dry run (`apply_changes: false`) returns `action: "planned"` with the exact `pages` range of every part before anything is written.
- `plan_splits` (default `true`): AI planning of the split points; `false` without `split_at` is an error.
- `titles`: explicit part names (count must match); disable AI naming.
- `name_parts` (default `true`): AI naming; `false` => `<stem> Teil-N.pdf`.
- `naming_rules`: naming rules passed by a caller (e.g. the pdf-scanner-processor orchestrator); when empty, the workflow loads the nearest AGENTS.md itself.

AI planning heuristics (in the split prompt): a NEW document is assumed when the date changes, when a (running) page number changes (e.g. a new 'Seite 1 von 2' / 'Page 1 of 2' run starts), or when a new company name / letterhead appears at the top of a page — a changed company or contract partner almost always means a new document (e.g. invoice). Exception: a company name that appears only because a third-party service was billed or passed through on someone else's behalf ('Fremdleistung im Namen von XY' / 'on behalf of XY') is NOT a new document. The model also verifies every planned boundary before finalizing and removes (merges back) boundaries that would cut through one coherent document.

AI-named parts are called `<title>.pdf` (no stem prefix), named by the nearest AGENTS.md rules.

**Result**: `{target, applied, action, pages, parts[], original?}`; `action` from `planned` / `split` / `no_split` / `clarification` / `error`, `parts` with `pages` (e.g. `"1-2"`), `count`, `to`.

## pdf-vision

Vision OCR fallback for scanned PDFs: renders pages (pypdfium2, max edge 1540 px) and reads them with a vision-capable chat model (base64 PNG parts, max 8 images per request). The vision text feeds duplex detection, split planning and naming in the orchestrator - it never replaces the PDF's searchable text layer.

**Input**

```json
{"target_path": "/folder", "recursive": false, "pages": null, "force": false, "apply_changes": true, "model": "", "languages": "deu+eng", "connector": ""}
```

- `pages`: explicit 1-based page numbers to read; when empty, `force=true` reads all pages, otherwise only files flagged `low_confidence` by the OCR quality heuristic (assess-ocr-quality). Per file the page count is capped by `MAX_VISION_PAGES` (default 8).
- `model`: empty = `PDF_VISION_MODEL` env knob (default `mistral-small-latest`, vision-capable).
- `apply_changes=false` (dry run) plans everything and writes nothing.

**Result storage** (`apply_changes=true`): sidecar `<name>.txt` next to the PDF (never overwrites - collision gets a `_2` suffix) plus a processing flag in the PDF metadata (`/VisionOcrPass`: model, confidence, date, pages); the text layer is untouched.

**Result**: `{target, kind, applied, actions[]}`; `action` per file from `vision_pass` / `planned` / `skipped` / `error`, with `pages`, `model`, `confidence`, `low_confidence`, `text`, `sidecar`.

## pdf-compress

Compresses scanned PDFs with Ghostscript (single file or folder, `recursive` optional, never `.originals`; at most 200 files per run). Embedded images are recompressed - downsampling, JPEG quality, PNG quantization - with a hard floor: **no image is ever downsampled below 300 dpi by any profile** (Tesseract works at ~300 dpi, so every compressed PDF stays fully OCR- and vision-capable; images at or below 300 dpi keep their original resolution, only re-encoded). Profiles differ only above the floor. The OCR text layer and the `/VisionOcrPass` metadata flag survive compression (the flag is re-applied after gs). `pdfa=true` additionally converts to PDF/A-3 (separate flag, not a profile); a failed conversion leaves the original untouched and is reported as `error`. `min_savings` (default `0.2`): the file is only replaced when the result is at least 20% smaller, otherwise `skipped` with both sizes. `keep_original` (default `false`): replace in place (Nextcloud file versioning keeps the pre-compression state); `true` moves the original to `.originals/pdf-compress/<name>` first (opt-in, per the backup strategy in ARCHITECTURE.md).

**Input**

```json
{"target_path": "/folder", "recursive": false, "profile": "archive", "pdfa": false, "min_savings": 0.2, "keep_original": false, "apply_changes": true, "connector": ""}
```

- `profile`: `archive` (default, high quality, CCITT for mono) or `web` (smaller, lower JPEG quality); both enforce the 300 dpi floor.
- `pdfa`: PDF/A-3 conversion on top of compression.

**Result**: `{target, kind, applied, actions[]}`; `action` per file from `replaced` / `skipped` / `planned` / `error`, with `pages`, `has_text`, `size_before`, `size_after`, `saved_pct`, `profile`, `pdfa` (and `original` when `keep_original=true`).
