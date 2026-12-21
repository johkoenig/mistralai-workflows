<!-- SPDX-License-Identifier: AGPL-3.0-only -->

<!-- SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors -->

# ODF test fixtures

Real OpenDocument files used by `../test_odf_convert_functional.py` for end-to-end conversion tests with a real LibreOffice
(`soffice --headless --convert-to pdf`).

All files are dedicated to the public domain under [CC0 1.0 Universal](https://creativecommons.org/publicdomain/zero/1.0/), which is compatible with this
repository's AGPL-3.0-only license.

| File                             | Format                    | Source                                                                                                                                                        | License                                                                      |
|--------------------------------|-------------------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------|----------------------------------------------------------------------------|
| `text-document.odt`              | ODF 1.3 text              | [openpreserve/format-corpus](https://github.com/openpreserve/format-corpus), `office-examples/LibreOffice7-ODF-1.3/LibreOfficeWriter_odt_1.3.odt`             | CC0 1.0 (whole corpus: "All items are CC0 licenced unless otherwise stated") |
| `spreadsheet.ods`                | ODF 1.3 spreadsheet       | same corpus, `LibreOfficeCalc_ods_1.3.ods`                                                                                                                    | CC0 1.0                                                                      |
| `presentation.odp`               | ODF 1.3 presentation      | same corpus, `LibreOfficeImpress_odp_1.3.odp`                                                                                                                 | CC0 1.0                                                                      |
| `text-template.ott`              | ODF text template         | [The Document Foundation wiki, File:CV.ott](https://wiki.documentfoundation.org/File:CV.ott)                                                                  | CC0 1.0 (category "Content licensed under CC0")                              |
| `spreadsheet-template.ots`       | ODF spreadsheet template  | [TDF wiki, File:Register.ots](https://wiki.documentfoundation.org/File:Register.ots)                                                                          | CC0 1.0 (category "Content licensed under CC0")                              |
| `presentation-template.otp`      | ODF presentation template | [TDF wiki, File:TemplateCC.otp](https://wiki.documentfoundation.org/File:TemplateCC.otp)                                                                      | CC0 1.0 (category "Content licensed under CC0")                              |
| `text-missing-glyph.odt`         | ODF 1.3 text              | self-created for #214: minimal ODT, one paragraph styled Arial containing U+1F784 (sha256 `87e112b1bcfcb9650392a4f323ec9749b7299b8b7bf6acf84f8f22a69b965d5f`) | CC0 1.0 (self-created)                                                       |
| `text-covered-glyph.odt`         | ODF 1.3 text              | self-created for #214: same, with U+2022 BULLET (sha256 `22bcc3a22fcedc48ffe36e7b6bb9bd0383059e20041091210f0fbe5227f9a135`)                                   | CC0 1.0 (self-created)                                                       |
| `spreadsheet-missing-glyph.ods`  | ODF 1.3 spreadsheet       | self-created for #214: minimal ODS, one cell styled Arial containing U+1F784 (sha256 `44b7ff68cc8d54c40c17e369d9e01b32824bfe4306e66c3ebc4a4474da47ab7f`)      | CC0 1.0 (self-created)                                                       |
| `presentation-missing-glyph.odp` | ODF 1.3 presentation      | self-created for #214: minimal ODP, one text box styled Arial containing U+1F784 (sha256 `427185bbe82f4a87f73303a1b02dadfdc27e85f21571aaa10aede73e39379904`)  | CC0 1.0 (self-created)                                                       |
