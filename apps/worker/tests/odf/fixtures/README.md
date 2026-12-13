# ODF test fixtures

Real OpenDocument files used by `../test_odf_convert_functional.py` for end-to-end conversion tests with a real LibreOffice
(`soffice --headless --convert-to pdf`).

All files are dedicated to the public domain under [CC0 1.0 Universal](https://creativecommons.org/publicdomain/zero/1.0/), which is compatible with this
repository's AGPL-3.0-only license.

| File                        | Format                    | Source                                                                                                                                            | License                                                                      |
| --------------------------- | ------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------- |
| `text-document.odt`         | ODF 1.3 text              | [openpreserve/format-corpus](https://github.com/openpreserve/format-corpus), `office-examples/LibreOffice7-ODF-1.3/LibreOfficeWriter_odt_1.3.odt` | CC0 1.0 (whole corpus: "All items are CC0 licenced unless otherwise stated") |
| `spreadsheet.ods`           | ODF 1.3 spreadsheet       | same corpus, `LibreOfficeCalc_ods_1.3.ods`                                                                                                        | CC0 1.0                                                                      |
| `presentation.odp`          | ODF 1.3 presentation      | same corpus, `LibreOfficeImpress_odp_1.3.odp`                                                                                                     | CC0 1.0                                                                      |
| `text-template.ott`         | ODF text template         | [The Document Foundation wiki, File:CV.ott](https://wiki.documentfoundation.org/File:CV.ott)                                                      | CC0 1.0 (category "Content licensed under CC0")                              |
| `spreadsheet-template.ots`  | ODF spreadsheet template  | [TDF wiki, File:Register.ots](https://wiki.documentfoundation.org/File:Register.ots)                                                              | CC0 1.0 (category "Content licensed under CC0")                              |
| `presentation-template.otp` | ODF presentation template | [TDF wiki, File:TemplateCC.otp](https://wiki.documentfoundation.org/File:TemplateCC.otp)                                                          | CC0 1.0 (category "Content licensed under CC0")                              |
