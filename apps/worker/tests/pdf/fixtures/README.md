<!-- SPDX-License-Identifier: AGPL-3.0-only -->

<!-- SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors -->

# PDF test fixtures

Real PDF files used by `../test_pdf_content_functional.py` for content tests that run the actual PDF processing (split, merge, text extraction, OCR) instead of
faked subprocesses.

All files come from the [openpreserve/format-corpus](https://github.com/openpreserve/format-corpus) at commit `366f068cec399d0cdfd61fa473de3ab6dc858098`, which
is dedicated to the public domain under [CC0 1.0 Universal](https://creativecommons.org/publicdomain/zero/1.0/), compatible with this repository's AGPL-3.0-only
license. The corpus states: "All items are CC0 licenced unless otherwise stated". None of the files contains personal data (lorem ipsum placeholder text and a
CC0 dedication notice only).

| File                     | Pages | Text layer                           | Source path in format-corpus                            | sha256                                                             |
|------------------------|-----|------------------------------------|-------------------------------------------------------|------------------------------------------------------------------|
| `lorem-ipsum-2pages.pdf` | 2     | yes (lorem ipsum placeholder)        | `variations/variations/application/pdf/lorem-ipsum.pdf` | `b55fd1597a4f1a91ea0c02e8571610541ccaf1aa02b68000726b419afe407ea8` |
| `cc0-text-only.pdf`      | 1     | yes (CC0 dedication text)            | `pdfCabinetOfHorrors/text_only_fontsNotEmbedded.pdf`    | `fc11edd136ab259f3f22a13c2740edccda4d9225c80aec94fe6834aad5a87713` |
| `image-only-page.pdf`    | 1     | no (rendered page image, OCR target) | `pdfCabinetOfHorrors/veraPDFHiRes.pdf`                  | `a9be3e1100d450637da1b9f8837384934b435ace122b3962136797fa8568a611` |
