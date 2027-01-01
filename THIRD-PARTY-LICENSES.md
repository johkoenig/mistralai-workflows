<!-- SPDX-License-Identifier: AGPL-3.0-only -->

<!-- SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors -->

# Third-party licenses

> English only (dev-facing file, like `AGENTS.md`). Inventory of the licenses of everything this project depends on or ships in its worker image. The repository
> itself is **AGPL-3.0-only** (see [LICENSE](LICENSE)). Generated from `uv.lock`/installed package metadata, `bun.lock`, and
> `deploy/docker/worker-packages/workflows.txt`. Every third-party package of `uv.lock` and `bun.lock` is listed below; the CI license gate (see Notes)
> mechanically verifies the coverage against both lockfiles (EG-LAW-21, issue #335).

## Summary

The strongest copyleft license in the dependency tree is **AGPL-3.0** (this repository plus the `ghostscript` and `jbig2dec` system packages in the worker
image). Everything else is permissive — MIT, BSD, Apache-2.0, ISC, PSF-2.0, 0BSD, Python-2.0, BlueOak-1.0.0 (all permissive and GPL-compatible per the
[FSF license list](https://www.gnu.org/licenses/license-list.html)) — or **MPL-2.0 / LGPL-3.0**, which are compatible with AGPL-3.0 (MPL-2.0 §3.3 allows
combination with AGPL-licensed code; LGPL-3.0 is GPL-3.0-based and its additional permissions do not conflict with AGPL-3.0's §13). AGPL §13 (network use)
applies to the service as a whole and is stated in the [README](README.md): the source is this repository.

## Coverage rules (machine-checked)

The license gate (`.github/workflows/tools/check_third_party_licenses.py`, wired as the `third-party-licenses` job in `eg-pipeline.yml`) mechanically compares
every third-party package of `uv.lock` and `bun.lock` against this file (EG-LAW-21). The grouping and exclusion rules are stated explicitly here; the fenced
block below is the single source of truth the gate machine-reads:

```text
# One wildcard group per line: fnmatch pattern, matched case-insensitively.
# A package matching a pattern is covered by the group entry named in the prose.
wildcard: opentelemetry-*
wildcard: @nx/nx-*
wildcard: @typescript/typescript-*
```

- **Wildcard groups** cover package families that share one license and provenance: the OpenTelemetry packages (API, SDK, exporters, instrumentation, semantic
  conventions — all Apache-2.0), the ten platform-specific binary packages of `nx` (all MIT like `nx` itself), and the 21 platform-specific packages of
  `typescript` (all Apache-2.0 like `typescript` itself). Platform packages are grouped instead of listed individually because exactly one platform package is
  installed per machine; the group entry states the license of every member. The exact patterns live only in the machine-readable block above, so a pattern
  prefix cannot accidentally satisfy a package-name match in the prose.
- **Local first-party packages are excluded mechanically, not by wildcard**: uv workspace members carry a non-registry source (`editable`/`virtual`) in
  `uv.lock` — currently `cli`, `env`, `utils`, `workflows-app`, and the virtual root `github-johkoenig-mistralai-workflows` — and are this repository's own
  AGPL-3.0-only code. The bun workspace root is not a registry package in `bun.lock`. Every other package in both lockfiles must be named in this file.
- **Matching**: a package name is covered when it appears with word boundaries in the prose of this file (fenced blocks are excluded from matching) or when it
  matches a documented wildcard pattern, case-insensitively.

## Python (runtime, worker) — from installed package metadata

Direct runtime dependencies of the worker (`apps/worker/pyproject.toml`): `mistralai` (Apache-2.0), `mistralai-workflows[mistralai]` (Apache-2.0), `pydantic`
(MIT), `structlog` (MIT OR Apache-2.0), `ocrmypdf` (MPL-2.0), `pypdf` (BSD-3-Clause), plus the workspace packages `utils` and `env` (this repository,
AGPL-3.0-only).

Transitive dependencies by license group (provenance in parentheses where it is not obvious from the name):

- **MIT**: annotated-doc, annotated-types, anyio, asynciolimiter, attrs, charset-normalizer (via requests and pdfminer-six), eval-type-backport, fonttools,
  griffe, griffelib, h11, iniconfig, joserfc, jsonpatch, jsonpath-python, jsonschema, jsonschema-specifications, libcst, markdown-it-py, mdurl, mcp, mcp-types,
  nexus-rpc (via temporalio), pdfminer-six (via ocrmypdf), pillow (MIT-CMU), pluggy, pydantic-core, pydantic-settings, pyjwt, pytest,
  pytest-github-actions-annotate-failures (dev-only), pyyaml-ft (MIT PyYAML fork via libcst), python-dateutil, python-dotenv, pyyaml, referencing, rich,
  rpds-py, structlog, tenacity, temporalio, truststore, typer, typing-inspection, tzdata, urllib3, watchfiles
- **BSD-2-Clause / BSD-3-Clause**: authlib, cffi (MIT-0), click, colorama, httpcore, httpcore2 (BSD-3-Clause fork via mistralai and mcp), httpx, httpx2
  (BSD-3-Clause fork via mistralai and mcp), httpx2-jsfetch (BSD-3-Clause fork, emscripten platform only), idna, jsonpointer, lxml, packaging, pycparser,
  pygments, pypdf, pypdfium2, sse-starlette, starlette, uvicorn, wrapt
- **Apache-2.0**: cryptography (Apache-2.0 OR BSD-3-Clause), googleapis-common-protos, mistralai, mistralai-capabilities-backend-workflows,
  mistralai-capabilities-deployment-apps, mistralai-workflows, mistralai-workflows-plugins-mistralai (the `[mistralai]` extra), the OpenTelemetry packages
  (grouped per the coverage rules), protobuf (3-Clause BSD), pytest-asyncio (dev-only), python-multipart, requests, types-protobuf (via temporalio), uharfbuzz
- **MPL-2.0**: certifi, meteorjson (MPL-2.0 AND (Apache-2.0 OR MIT)), ocrmypdf, pikepdf
- **LGPL-3.0+**: img2pdf (transitive via ocrmypdf), fpdf2 (transitive)
- **ISC**: griffecli, shellingham
- **PSF-2.0**: pywin32 (Windows-only marker via mcp), typing-extensions
- **BSD (upstream, wheel lacks SPDX classifier)**: aiocache

## npm / bun (`package.json`, `bun.lock`)

All npm packages resolve from the npm registry as pinned in `bun.lock`; the licenses below are the registry metadata of the locked versions (verified
2026-12-27). The tree is tooling-only: the runtime packages provide the vendored capability scaffold, everything else is dev-only (nx, typescript, type
declarations); no npm package ships in the worker image.

- Runtime (app workspace `package.json`): `@mistralai-capabilities/backend-workflows`, `@mistralai-capabilities/base-core`,
  `@mistralai-capabilities/deployment-apps` — Apache-2.0
- Dev-only direct (`package.json` devDependencies): `nx` — MIT, `typescript` — Apache-2.0, `@types/bun` — MIT
- Transitive dev-only, by license group:
  - **MIT**: `@clack/core`, `@clack/prompts`, `@emnapi/core`, `@emnapi/runtime`, `@emnapi/wasi-threads`, `@jest/diff-sequences`, `@napi-rs/wasm-runtime`,
    `@tybys/wasm-util`, `@types/node`, `@zkochan/js-yaml`, `ansi-regex`, `ansi-styles`, `balanced-match`, `base64-js`, `bl`, `brace-expansion`, `buffer`,
    `bun-types`, `cli-spinners`, `color-convert`, `color-name`, `emoji-regex`, `end-of-stream`, `escalade`, `escape-string-regexp`,
    `fast-string-truncated-width`, `fast-string-width`, `fast-wrap-ansi`, `figures`, `fs-constants`, `ignore`, `is-fullwidth-code-point`, `json5`,
    `jsonc-parser`, `lines-and-columns`, `minimist`, `npm-run-path`, `path-key`, `readable-stream`, `require-directory`, `resolve.exports`, `safe-buffer`,
    `sisteransi`, `string-width`, `string_decoder`, `strip-ansi`, `strip-bom`, `tar-stream`, `tmp`, `tsconfig-paths`, `undici`, `undici-types`,
    `util-deprecate`, `wrap-ansi`, `yargs`
  - **MIT, platform group**: the ten platform-specific binary packages of `nx` 24.2.1 (one per OS/architecture and libc variant) — grouped per the coverage
    rules; every member carries the same MIT license as `nx` itself
  - **Apache-2.0**: `ejs`, plus the typescript platform group: the 21 platform-specific packages of `typescript` 7.1.2 (one per OS/architecture) — grouped per
    the coverage rules; every member carries the same Apache-2.0 license as `typescript` itself
  - **BSD-2-Clause**: `@yarnpkg/lockfile`, `dotenv`, `dotenv-expand`
  - **BSD-3-Clause**: `ieee754`, `smol-toml`
  - **ISC**: `cliui`, `get-caller-file`, `inherits`, `isexe`, `once`, `picocolors`, `semver`, `which`, `wrappy`, `y18n`, `yaml`, `yargs-parser`
  - **BlueOak-1.0.0**: `@isaacs/nonrecursive-glob-match`, `minimatch`
  - **Python-2.0**: `argparse`
  - **0BSD**: `tslib`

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
  private to that operator's deployment and must never be pushed to a public registry. **Owner review completed (EG-LAW-22, issue #335, 2026-12-27):** the
  license-compatibility assessment of the MS Core Fonts EULA with this AGPL-3.0-only repository has been reviewed by the owner. The fonts are not distributed
  via this package or repository; they are only optionally enabled by the deployer through the `ACCEPT_MS_CORE_FONTS_EULA` build switch. This approach does not
  conflict with the EULA: the fonts remain a private, operator-selected reference during deployment, never redistributed. The owner has determined that this
  deployment-time opt-in mechanism is acceptable.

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
- Coverage gate: `.github/workflows/tools/check_third_party_licenses.py` (repository adaptation of the adopted EG catalog script, issue #335) runs in
  `eg-pipeline.yml` as the `third-party-licenses` job and fails when a package of `uv.lock` or `bun.lock` is missing from this file; the wildcard groups and the
  local-package exclusion are defined in the coverage-rules section above.
- If dependencies are added or upgraded, re-run this inventory (the source data is the lockfiles plus the installed metadata) and update this file in the same
  PR; the coverage gate fails the PR until the inventory is complete again.
