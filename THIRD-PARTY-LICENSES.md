<!-- SPDX-License-Identifier: AGPL-3.0-only -->

<!-- SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors -->

# Third-party licenses

> English only (dev-facing file, like `AGENTS.md`). Inventory of the licenses of everything this project depends on or ships in its worker image. The repository
> itself is **AGPL-3.0-only** (see [LICENSE](LICENSE)). Generated from `uv.lock`/installed package metadata, `bun.lock`, and
> `deploy/docker/worker-packages/workflows.txt`.

## Summary

The strongest copyleft license in the dependency tree is **AGPL-3.0** (this repository plus the `ghostscript` and `jbig2dec` system packages in the worker
image). Everything else is permissive (MIT/BSD/Apache-2.0/ISC/PSF) or **MPL-2.0 / LGPL-3.0**, which are compatible with AGPL-3.0 (MPL-2.0 §3.3 allows
combination with AGPL-licensed code; LGPL-3.0 is GPL-3.0-based and its additional permissions do not conflict with AGPL-3.0's §13). AGPL §13 (network use)
applies to the service as a whole and is stated in the [README](README.md): the source is this repository.

## Python (runtime, worker) — from installed package metadata

Direct runtime dependencies of the worker (`apps/worker/pyproject.toml`): `mistralai` (Apache-2.0), `mistralai-workflows[mistralai]` (Apache-2.0), `pydantic`
(MIT), `structlog` (MIT OR Apache-2.0), `ocrmypdf` (MPL-2.0), `pypdf` (BSD-3-Clause), plus the workspace packages `utils` and `env` (this repository,
AGPL-3.0-only).

Transitive dependencies by license group:

- **MIT**: annotated-doc, annotated-types, anyio, asynciolimiter, attrs, eval-type-backport, fonttools, griffe, griffelib, h11, iniconfig, joserfc, jsonpatch,
  jsonpath-python, jsonschema, jsonschema-specifications, libcst, markdown-it-py, mdurl, mcp, mcp-types, pillow (MIT-CMU), pluggy, pydantic-core,
  pydantic-settings, pyjwt, pytest, python-dateutil, python-dotenv, pyyaml, referencing, rich, rpds-py, structlog, tenacity, temporalio, truststore, typer,
  typing-inspection, tzdata, urllib3, watchfiles
- **BSD-2-Clause / BSD-3-Clause**: authlib, cffi (MIT-0), click, colorama, httpcore, httpx, idna, jsonpointer, lxml, packaging, pycparser, pygments, pypdf,
  pypdfium2, sse-starlette, starlette, uvicorn, wrapt
- **Apache-2.0**: cryptography (Apache-2.0 OR BSD-3-Clause), googleapis-common-protos, mistralai, mistralai-capabilities-backend-workflows,
  mistralai-capabilities-deployment-apps, mistralai-workflows, mistralai-workflows-plugins-mistralai, mistralai-workflows-\* extras, opentelemetry-\*
  (api/sdk/exporters/instrumentation), protobuf (3-Clause BSD), python-multipart, requests, uharfbuzz
- **MPL-2.0**: certifi, meteorjson (MPL-2.0 AND (Apache-2.0 OR MIT)), ocrmypdf, pikepdf
- **LGPL-3.0+**: img2pdf (transitive via ocrmypdf), fpdf2 (transitive)
- **ISC**: griffecli, shellingham
- **PSF-2.0**: typing-extensions
- **BSD (upstream, wheel lacks SPDX classifier)**: aiocache

## npm / bun (`package.json`, `bun.lock`)

- Runtime: `@mistralai-capabilities/backend-workflows`, `@mistralai-capabilities/base-core`, `@mistralai-capabilities/deployment-apps` (Apache-2.0)
- Dev-only: `nx` (MIT), `typescript` (Apache-2.0), `@types/bun` (MIT)

## System packages in the worker image (`deploy/docker/worker-packages/workflows.txt`)

- `ghostscript` — **AGPL-3.0-or-later**
- `tesseract-ocr`, `tesseract-ocr-deu`, `tesseract-ocr-eng`, `tesseract-ocr-osd` — Apache-2.0
- `jbig2dec` — **AGPL-3.0-or-later**
- `libreoffice-writer`, `libreoffice-calc`, `libreoffice-impress` (pull in `libreoffice-core`) — **MPL-2.0**
- Font coverage for the odf-\*-to-pdf steps (#197), all in the default image and fully redistributable:
  - `fontconfig` — MIT-style (fontconfig license)
  - `fonts-liberation`, `fonts-liberation2` (Liberation Sans/Serif/Mono, metric-compatible with Arial/Times New Roman/Courier New) — **SIL OFL 1.1**
  - `fonts-crosextra-carlito` (Carlito, metric-compatible with Calibri) — **SIL OFL 1.1**
  - `fonts-crosextra-caladea` (Caladea, metric-compatible with Cambria) — **SIL OFL 1.1** / Apache-2.0
  - `fonts-dejavu` (DejaVu family) — Bitstream Vera license / public-domain-style terms
  - `fonts-urw-base35` (URW base35, Nimbus Sans etc., metric-compatible with PostScript Level 1 names like Helvetica/Times) — URW license (AGPL-style, see
    package `COPYING`)
  - Selawik (metric-compatible with Segoe UI) — **SIL OFL 1.1**; no Debian package exists, so the image installs the pinned upstream release `microsoft/Selawik`
    tag `1.01` (`Selawik_Release.zip`, sha256 `3f62c51e05e3b5a1e6241cf92a371f0be2ea1183aa87b30718bbd40832a8d423`) via
    `deploy/docker/worker-packages/install-fonts.sh`, license text: <https://github.com/microsoft/Selawik/blob/master/LICENSE.txt>
- **Only in builds with `ACCEPT_MS_CORE_FONTS_EULA=true`** (never in the default image, never in any published image): `ttf-mscorefonts-installer` (contrib)
  installs the MS Core Fonts for the Web (Arial, Times New Roman, Verdana, Georgia, ...). License: the MS Core Fonts EULA,
  <https://corefonts.sourceforge.net/eula.htm>. Acceptance mechanism: the build flag itself — the operator who builds the image declares by setting it that they
  personally accept the EULA and take responsibility for its conditions, in particular no profitable or product distribution of the fonts or of an image
  containing them and no modification beyond document subsetting (subsetting/embedding into generated PDFs is explicitly licensed). Flag-enabled images are
  private to that operator's deployment and must never be pushed to a public registry.

These run as separate processes invoked by OCRmyPDF; they are not linked into the Python code. The AGPL-3.0 obligations therefore attach to the image/service,
which is why the repository itself is AGPL-3.0-only and the README states the §13 source offer.

## Test fixtures (`apps/worker/tests/odf/fixtures/`)

- Six real ODF files (ODT/ODS/ODP documents and OTT/OTS/OTP templates), all **CC0-1.0** (public domain dedication, compatible with AGPL-3.0-only): the three
  documents from the [openpreserve/format-corpus](https://github.com/openpreserve/format-corpus) (CC0 corpus), the three templates from The Document Foundation
  wiki (category "Content licensed under CC0"). Per-file provenance: [apps/worker/tests/odf/fixtures/README.md](apps/worker/tests/odf/fixtures/README.md).

## Test fixtures (`apps/worker/tests/pdf/fixtures/`)

- Three real PDF files (a 2-page lorem-ipsum text document, a 1-page CC0-dedication text document, a 1-page image-only scan), all **CC0-1.0** (public domain
  dedication, compatible with AGPL-3.0-only), all from the [openpreserve/format-corpus](https://github.com/openpreserve/format-corpus) (CC0 corpus, pinned
  commit in the fixtures README). No personal data: placeholder text only. Per-file provenance:
  [apps/worker/tests/pdf/fixtures/README.md](apps/worker/tests/pdf/fixtures/README.md).

## Notes

- License texts: each installed package carries its license in its `dist-info` (`licenses/`); the canonical texts are on [SPDX](https://spdx.org/licenses/) and
  the vendors' sites.
- If dependencies are added or upgraded, re-run this inventory (the source data is the lockfiles plus the installed metadata) and update this file in the same
  PR.
