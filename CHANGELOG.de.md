<!-- SPDX-License-Identifier: AGPL-3.0-only -->

<!-- SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors -->

# Changelog

> Sprache: Deutsch · [English version](CHANGELOG.md)

Alle wesentlichen Änderungen an diesem Projekt sind in dieser Datei dokumentiert.

Das Format folgt [Keep a Changelog](https://keepachangelog.com/de/1.1.0/), und das Projekt hält sich an
[Semantic Versioning](https://semver.org/spec/v2.0.0.html). Lizenz: AGPL-3.0-only, siehe [LICENSE](LICENSE).

Einträge sind Einzeiler; am Ende ist in Klammern manuell das Ticket verlinkt (`.../issues/NN`) — der Pull-Request (`.../pull/NN`) nur, wenn es kein Ticket gibt.
`Unreleased` trägt keine Link-Definition (die müsste bei jedem Push aktualisiert werden); freigegebene Versionen verlinken über die Definitionen am Dateiende
auf Tag oder PR.

## Unreleased

### Added

### Changed

- Architekturentscheidungen sind jetzt als MADR-ADRs in `docs/adr/` festgehalten (EG-DOC-40) statt im ARCHITECTURE.md-Abschnitt; die veralteten
  EG-DOC-05-Verweise sind entfernt. ([#276](https://github.com/johkoenig/mistralai-workflows/issues/276))
- Die Contributor-Docs folgen der EG-DOC-20-Referenzkette (README.md, CONTRIBUTING.md, AGENTS.md, `docs/adr/`) ohne Inhaltsduplikation, das PR-Template
  übernimmt die EG-Struktur mit `Refs` statt `Closes`, und die Delegation von Merge/Approve an KI-Agenten ist dokumentiert (Owner-Entscheidung 2026-12-26).
  ([#276](https://github.com/johkoenig/mistralai-workflows/issues/276))
- Die Attribution- und SPDX-Gates übernehmen Engineering Guidelines 2.1.0: `check_authors.py` löst Git-Identitäten fail-closed über die Hierarchie auf (Handle,
  exakt, case-insensitive, umlaut-normalisierter Name), `check_spdx_headers.py` erzwingt die EG-LAW-11-Formatmatrix mit dokumentierter `.agents/`-Exclusion,
  `AUTHORS.md` ist konsolidiert und die Doku beschreibt commit-only EG-DEV-40-Operator-Attribution.
  ([#308](https://github.com/johkoenig/mistralai-workflows/issues/308))
- PR- und Issue-Metadaten sowie Aggregate-Gates werden mit dedizierten Metadaten-Workflows und eventbewussten required checks auf EG 2.1.0 migriert.
  ([#307](https://github.com/johkoenig/mistralai-workflows/issues/307))
- KI-spezifische Autonomie- und Working-Method-Vorgaben werden aus `AGENTS.md`, `CONTRIBUTING.md`, `README.md` (+ `.de.md`-Spiegel) und dem PR-Template
  entfernt; die Dokumentation folgt einem rollenbasierten Ansatz unter EG 2.1.0, während EG-DEV-40-Attribution und EG-LAW-20-Autor-Regeln intakt bleiben.
  ([#314](https://github.com/johkoenig/mistralai-workflows/issues/314))
- PR- und Issue-Metadaten sowie Aggregate-Gates werden mit dedizierten Metadaten-Workflows, eventbewussten required checks und der Entfernung der alten
  Metadaten-Jobs auf EG 2.1.0 migriert. ([#307](https://github.com/johkoenig/mistralai-workflows/issues/307))
- Die Dynamic-Boundary-Rückgabetypen unter EG-COD-31 sind Boundary für Boundary geprüft: `unwrap_child_result` liefert jetzt `dict[str, Any]` mit
  Runtime-Validierung, die fünf tatsächlich dynamischen Boundaries behalten Allowlist-Einträge mit konkreter Begründung, und ein Ratchet-Test beweist, dass
  veraltete Einträge und neue Bare-Top-Type-Annotationen scheitern. ([#300](https://github.com/johkoenig/mistralai-workflows/issues/300))
- Der Engineering-Guidelines-Pin steigt auf 2.1.0: Der Regelkatalog wird nicht mehr unter `rules/` vendored, sondern vom Upstream-Repository verlinkt,
  `eg.schema.json` entspricht dem 2.1.0-Schema, das verwaiste `check_issue_metadata.py` samt Tests wird entfernt, und der produktive mypy-Gate folgt dem
  Katalog-Pin 2.5.0. ([#306](https://github.com/johkoenig/mistralai-workflows/issues/306))
- Releases nutzen den Two-PR-Mainline-Flow nach `main` (Release-PR + Next-Dev-Bump-PR) mit einem `release-tag`-Workflow, der nach grüner CI des exakten
  Merge-Commit taggt; `release/*`- und `maint/*`-Branches, RC-Commits sowie `release-invoke`/`release-finalize` werden entfernt.
  ([#311](https://github.com/johkoenig/mistralai-workflows/issues/311))
- ci.yml und eg.yml übernehmen die EG-2.1.0-Referenz-Pipeline-Struktur (ADR-0004): Das eg.yml-Aggregate heißt jetzt `DEV-50: all checks are green before merge`
  mit event-aware Gate, ci.yml bleibt die dokumentierte produktive Repository-Extension, und Release-Tag-Workflow sowie Main-Ruleset nutzen den neuen
  Required-Check-Kontext. ([#311](https://github.com/johkoenig/mistralai-workflows/issues/311))

### Deprecated

### Removed

### Fixed

- Die dokumentierte Coverage-Untergrenze ist überall 80 %; `COVERAGE_FLOOR` in `.github/workflows/ci.yml` ist ihre einzige Quelle.
  ([#251](https://github.com/johkoenig/mistralai-workflows/issues/251))
- Neun veraltete Anker-Links in der Dokumentation korrigiert, die deutsche Operations-Überschrift zu 'Bekannte Limits' (ASCII-Anker) umbenannt und den
  EG-Doc-Link-Check als DOC-32-Gate verdrahtet ([#276](https://github.com/johkoenig/mistralai-workflows/issues/276))
- Das PR-Template übernimmt die Struktur der Engineering Guidelines (Verification Evidence, AI Disclosure, Review-Finding-Artefakt) und AGENTS.md dokumentiert
  die Konvention für KI-unterstützte Commits wieder. ([#251](https://github.com/johkoenig/mistralai-workflows/issues/251))
- `compact_tables.py` lässt Tabellen in Fenced-Code-Blöcken unverändert, ein CommonMark-Contract-Test sichert den EG-DOC-30/31-Fence-Style ab, und das
  PR-Template verwendet rollenneutrale Reviewer-Formulierungen (Angleichung an EG 2.1.0). ([#309](https://github.com/johkoenig/mistralai-workflows/issues/309))
- Connector-Fehler in `ensure_folder` und `list_names` werden nicht mehr still verschluckt; sie propagieren zu Broad-Catches auf Activity-Ebene, die
  strukturierte Fehlerergebnisse zurückgeben. Activities ohne Broad-Exception-Handling (`pdf_resize`, `pdf_rotate`, `pdf_split`, `pdf_vision`, `pdf_merge`,
  `pdf_scanner_processor`) besitzen sie nun. ([#299](https://github.com/johkoenig/mistralai-workflows/issues/299))
- Negative-Control-Test ergänzt, der beweist, dass ruff BLE001 undokumentierte Broad Catches meldet (EXC-01), sowie Format-Tests für strukturierte
  Fehlerergebnisse (EXC-04). Batch-Isolation wird durch bestehende Workflow-Tests bewiesen (EXC-05).
  ([#299](https://github.com/johkoenig/mistralai-workflows/issues/299))

### Security

- HTTP-Auth-Profile binden Credentials an geparstes Scheme, Host und effektiven Port; Legacy-Host-Allowlists verwenden standardmäßig HTTPS-Port 443 und
  Cross-Origin-Redirects entfernen Credentials. ([#251](https://github.com/johkoenig/mistralai-workflows/issues/251))

## [0.10.0] - 2026-12-19

### Added

- Die `odf-*-to-pdf`-Steps melden die PDF-Seitenzahl jeder konvertierten Datei als `pages` und unterstützen den optionalen Input `expected_pages` (positive
  ganze Zahl, oder Basename -> ganze Zahl-Map im Ordnermodus): Bei einer Seitenzahl-Abweichung schlägt die Datei mit `error_kind` `page_count_mismatch`
  (erwartet vs. tatsächlich) fehl, und es wird keine PDF geschrieben, sodass stilles Layout-Drifting zwischen Autoren- und Worker-Umgebung (z. B. Umbruch durch
  Schriftarten-Ersetzung, der Inhalt auf eine Zusatzseite schiebt) erkannt statt ausgeliefert wird.
  ([#215](https://github.com/johkoenig/mistralai-workflows/issues/215))
- Converter-Purity-Prinzip für die `odf-*-to-pdf`-Workflows, dokumentiert in WORKFLOWS.md und den Workflow-Spezifikationen: strikte In/Out-Konvertierung, keine
  hartkodierten Alias-/Fallback-Tabellen, Ersetzungen nur über die vom Aufrufer angegebenen Input-Maps (`substitute_missing_fonts`, `replace_missing_glyphs`),
  Fail-closed bei jeder Abweichung (fehlende Schriftart, fehlendes Glyph, Seitenzahl-Abweichung), und der Run-Report trägt eine strukturierte `errors`-Liste,
  die alle Datei-Abweichungen aggregiert (leer = getreue Konvertierung). ([#216](https://github.com/johkoenig/mistralai-workflows/issues/216))
- Neuer Step-Workflow `pdf-rotate`: dreht alle oder ausgewählte Seiten einer einzelnen PDF um `-90`/`90`/`180`/`270` Grad — reine Metadaten-Änderung (`/Rotate`,
  kanonischer Bereich 0–270, `-90` als Alias für 270), sodass Textebenen und OCR-Ergebnisse erhalten bleiben und die Operation durch die inverse Drehung voll
  umkehrbar ist; Seitenzahlen außerhalb des Dokuments sind ein harter `error`; Dry-Run, `keep_original`-Backup unter `.originals/pdf-rotate/` und die
  Standard-Input-Limits gelten. ([#229](https://github.com/johkoenig/mistralai-workflows/issues/229))
- Neuer Step-Workflow `pdf-resize`: skaliert jede Seite einer einzelnen PDF auf einen Zielrahmen (`A3`/`A4`/`A5`/`Letter`/`custom` mit `width_mm`/`height_mm`,
  Orientierung `auto`/`portrait`/`landscape`) und den Inhalt je nach Skaliermodus (`none` zentriert und unverändert, `shrink` gerade passend verkleinert, `fit`
  füllt den Rahmen in einer Dimension) über eine einheitliche Transformationsmatrix pro Seite, sodass Textebenen und OCR-Ergebnisse erhalten bleiben und die
  Operation voll umkehrbar ist; Dry-Run, `keep_original`-Backup unter `.originals/pdf-resize/` und die Standard-Input-Limits gelten.
  ([#230](https://github.com/johkoenig/mistralai-workflows/issues/230), [#231](https://github.com/johkoenig/mistralai-workflows/issues/231))
- Blockierendes Markdown-Qualitäts-Gate in der CI (Job `markdown-lint`): `markdownlint-cli2` und `mdformat --check` über alle Markdown-Dateien mit gepinnten
  Konfigurationen (`.markdownlint.yaml`, `.mdformat.toml`) und gepinnten Werkzeugversionen; Tabellen-Trennzeilen im Leerzeichen-freien `|----|`-Stil (erzwungen
  via das repo-lokale `mdformat-tight-table-sep`-Plugin); das Sprach-Banner in den zehn zweisprachigen Dokumenten steht nun unterhalb der H1, alle bisherigen
  Verstöße sind behoben. ([#213](https://github.com/johkoenig/mistralai-workflows/issues/213))
- Die `odf-*-to-pdf`-Steps prüfen jedes nicht-triviale Dokumentzeichen auf Glyph-Abdeckung in seiner effektiven Schriftart (`fc-list :charset=...`), schlagen
  bei fehlendem Glyph mit einer `missing_glyphs`-Liste (Zeichen, Codepoint, Schriftart) fehl (fail closed) und bieten mit der streng validierten
  `replace_missing_glyphs`-Map eine Arbeitskopie-basierte Ersetzung, die als `glyph_substitutions` berichtet wird.
  ([#214](https://github.com/johkoenig/mistralai-workflows/issues/214))
- `pdf-vision` schreibt ein einzelnes Markdown-Sidecar `<Stamm>.md` (Metadaten-Header, ein Abschnitt `## Page N` pro Seite, abschließender Abschnitt mit
  erkannten Elementen), liest standardmäßig alle Seiten des optionalen inklusiven Bereichs `start_page`/`end_page` (Seiten mit Textebene werden nicht mehr
  übersprungen, #218) und verändert die Quell-PDF nie. ([#218](https://github.com/johkoenig/mistralai-workflows/issues/218))
- ARCHITECTURE.de.md erhält den Single-Source-of-Truth-Abschnitt „Interface-Konventionen" (Input-Keys, Dateinamen-Suffixe, Run-Report-Schema,
  Backup-/Entsorgungsregeln); AGENTS.md und WORKFLOWS.de.md verweisen nur noch darauf. ([#225](https://github.com/johkoenig/mistralai-workflows/issues/225)) —
  umsetzende Issues: ([#221](https://github.com/johkoenig/mistralai-workflows/issues/221)),
  ([#222](https://github.com/johkoenig/mistralai-workflows/issues/222)), ([#223](https://github.com/johkoenig/mistralai-workflows/issues/223)),
  ([#224](https://github.com/johkoenig/mistralai-workflows/issues/224))

### Changed

- Einheitliche Dateinamen-Suffix-Konvention (lowercase, Unterstrich): Orchestrator-Rename `<Stamm>_processed.pdf`, gemischtes Paar
  `<Stamm>_merged_processed.pdf`, Merge-Ausgaben `<Stamm>_merged.pdf`, Split-Teile `<Stamm>_01-05.pdf`, Zwischenname `Scan_merged_<N>.pdf`; Namens-Helfer
  zentral in `util/pdf_ops.py`. ([#221](https://github.com/johkoenig/mistralai-workflows/issues/221))
- Input-Key-Bereinigung: `http-request` benennt `auth_profile` in `profile` um und erhält `apply_changes` (false = kein Schreiben nach `output_path`),
  `pdf-compress` benennt `profile` in `quality` um, `pdf-vision` streicht den ungenutzten `languages`-Input, und `pdf-scanner-processor` akzeptiert
  `target_path` nur als einzelne Datei oder Ordner (keine `|`-Liste mehr) und übergibt `quality`/`pdfa` an den Komprimierungs-Child.
  ([#223](https://github.com/johkoenig/mistralai-workflows/issues/223))
- `keep_original` ist ueberall false (Default), auch im Orchestrator (Schritt 1 parkt Roh-Scans nur auf Opt-in unter `.originals/pdf-scanner-processor/`); bei
  `keep_original=false` verschieben die Merge-artigen Workflows (pdf-duplex-merge, pdf-merge, pdf-split) ihre Quellen nach erfolgreichem
  `apply_changes=true`-Lauf in den `.trashbin` des Ordners (flaches Layout, Kollisions-Suffix, nie geloescht); Ordner-Listings ueberspringen alle
  Dot-Verzeichnisse. ([#222](https://github.com/johkoenig/mistralai-workflows/issues/222))
- Einheitliches Run-Report-Schema für alle 12 Workflows (`target`, `kind`, `applied`, `actions[]` mit `path`/`output`/`action`, `error` bei frühem Abbruch;
  Dry-Runs melden `applied=false`, `action=planned`). ([#224](https://github.com/johkoenig/mistralai-workflows/issues/224))

### Security

- `http-request`: `_safe_url` entfernt jetzt auch die Userinfo aus URLs, sodass als `https://user:pass@host/` eingebettete Zugangsdaten nicht mehr in
  Worker-Logs oder Run-Reports auftauchen; `validate_url` lehnt solche URLs jetzt komplett ab (Zugangsdaten kommen nur aus serverseitigen Profilen).
  ([#236](https://github.com/johkoenig/mistralai-workflows/issues/236))
- PDF/ODF-Downloads: Vom Connector gemeldete Dateinamen werden vor dem Zusammenfügen mit dem lokalen Arbeitsverzeichnis auf ihren Basisnamen reduziert, sodass
  ein Name mit Pfadbestandteilen niemals außerhalb des Download-Verzeichnisses pro Lauf schreiben kann (härtet die Scan-Prüf-, `pdf-vision`- und
  ODF-Konvertierungs-Sinks ab). ([#236](https://github.com/johkoenig/mistralai-workflows/issues/236))

## [0.9.0] - 2026-12-13

### Added

- `pdf-vision` meldet den Dokumenttyp und nicht-gedruckte Elemente (Handschrift, Stempel, Unterschriften, Checkboxen mit Position und wörtlichem Inhalt) im
  Metadaten-Flag `/VisionOcrPass` und im Lauf-Report. ([#195](https://github.com/johkoenig/mistralai-workflows/issues/195))
- Das Worker-Image bringt freie Tier-1-Schriftarten (Liberation, Carlito, Caladea, DejaVu, URW base35, Selawik) für ODF-zu-PDF mit, optionale MS Core Fonts über
  das Build-Flag `ACCEPT_MS_CORE_FONTS_EULA`, und die Steps `odf-*-to-pdf` prüfen angeforderte Schriftarten gegen den installierten Bestand, schlagen mit einer
  `missing_fonts`-Liste fehl oder wenden eine streng validierte, vom Aufrufer gelieferte `substitute_missing_fonts`-Map auf eine Arbeitskopie an und melden sie
  als `substitutions`. ([#197](https://github.com/johkoenig/mistralai-workflows/issues/197))

### Changed

- Start-Eingabe `target_path` von `pdf-scanner-processor` ist jetzt eine Pflicht-Start-Eingabe; es gibt keinen Deployment-seitigen Default mehr (breaking in der
  0.x-Phase). ([#196](https://github.com/johkoenig/mistralai-workflows/issues/196))
- Die Umgebungsvariable `FILE_CONNECTOR_NAMES` (Deployment-Secret `file_connector_names`) heißt jetzt `FILE_CONNECTORS_NEXTCLOUD_MCP` (Secret
  `file_connectors_nextcloud_mcp`), und der Fallback `nextcloud` entfällt: nicht gesetzt oder leer wird kein Datei-Connector eingebunden, und jeder
  Datei-Workflow schlägt dann deterministisch an seiner ersten Datei-Operation fehl, wobei die Fehlermeldung die Variable nennt; die konfigurierten Connectors
  müssen die Datei-Tool-Schnittstelle von MCP for Cloud (mcp-for-nextcloud) implementieren (App Store:
  [Nextcloud App Store](https://apps.nextcloud.com/apps/mcp), Version >= 1.0.0). ([#196](https://github.com/johkoenig/mistralai-workflows/issues/196))
- `pdf-vision` rendert Seiten mit 300 dpi als JPEG (neue Umgebungsvariablen `VISION_RENDER_DPI`, `VISION_JPEG_QUALITY`; Render-Kanten-Cap auf 4000 px erhöht,
  max. 3 Bilder pro Request) und schickt nur Seiten mit niedriger seitenweiser OCR-Confidence in den Vision-Pass statt ganzer Dateien.
  ([#195](https://github.com/johkoenig/mistralai-workflows/issues/195))

### Removed

- Das Workspace-Secret `scan_inbox_folder` (Umgebungsvariable `SCAN_INBOX_FOLDER`) entfällt aus Deployment und Repo; `target_path` von `pdf-scanner-processor`
  ist Pflicht. ([#196](https://github.com/johkoenig/mistralai-workflows/issues/196))

### Fixed

- Von Connectoren gelieferte Download-/Upload-URLs werden jetzt zusätzlich auf nicht-öffentliche Ziele geprüft (IP-Literale und DNS-Ergebnisse, inkl.
  Redirect-Hops) und schließen damit eine SSRF-Lücke zu internen/Metadaten-Adressen. ([#202](https://github.com/johkoenig/mistralai-workflows/issues/202))
- `http-request` pinnt Verbindungen auf die validierte öffentliche IP einer einzigen DNS-Auflösung und schließt damit einen DNS-Rebinding-Bypass (TOCTOU) des
  Egress-Guards. ([#203](https://github.com/johkoenig/mistralai-workflows/issues/203))

## [0.8.1] - 2026-12-12

### Added

- `pdf-scanner-processor` akzeptiert explizite PDF-Datei-Ziele über die neue Start-Eingabe `target_path`: eine einzelne Datei irgendwo im Speicher oder mehrere
  Dateien getrennt durch `|` (Ordner, einzelne Datei oder Dateiliste; die Listenreihenfolge bestimmt die Duplex-Nachbarschaft; Zielfehler bei fehlenden oder
  Nicht-PDF-Zielen brechen die übrigen Ziele nicht ab). ([#189](https://github.com/johkoenig/mistralai-workflows/issues/189))
- `http-request` erhält eine profilbasierte, host-gebundene Authentifizierung: die neue Start-Eingabe `auth_profile` löst Credentials aus Deployment-Secrets
  `HTTP__<PROFILE>__*` auf (`SCHEME` = `basic` in der ersten Iteration, `USERNAME`, `PASSWORD`, verpflichtende Fail-Closed-`ALLOWED_HOSTS`); ein URL-Host
  außerhalb von `ALLOWED_HOSTS` schlägt fehl, bevor ein Request gesendet wird, unvollständige Profile werden beim Start geloggt und zur Laufzeit abgelehnt,
  leeres `auth_profile` bleibt anonym. ([#186](https://github.com/johkoenig/mistralai-workflows/issues/186))
- `http-request` akzeptiert den vollen RFC-4918-WebDAV-Methodensatz (`PROPFIND`, `PROPPATCH`, `MKCOL`, `COPY`, `MOVE`, `LOCK`, `UNLOCK`) mit
  Raw-Response-Passthrough (207-Multi-Status-XML wird ungeparst zurückgegeben); bei `COPY`/`MOVE` wird die `Destination`-URL vor dem Senden mit denselben
  Public-Egress-Regeln wie die Request-URL validiert. ([#192](https://github.com/johkoenig/mistralai-workflows/issues/192))

### Changed

- Start-Eingabe `folder_path` von `pdf-scanner-processor` in `target_path` umbenannt (breaking in der 0.x-Phase); leer bleibt Default `SCAN_INBOX_FOLDER`, und
  ein Ordner-Ziel behält das exakte Scanner-Inbox-Verhalten. ([#189](https://github.com/johkoenig/mistralai-workflows/issues/189))
- Alle listenwertigen Umgebungsvariablen (`EMAIL__<PROFILE>__ALLOWED_RECIPIENTS`, `FILE_CONNECTOR_NAMES`, `FILE_CONNECTOR_URL_HOSTS`,
  `HTTP_REQUEST_ALLOWED_HOSTS`) nutzen jetzt einen einheitlichen Parser, der Komma, Semikolon und Whitespace (Leerzeichen, Tabs, Zeilenumbrüche) als Trenner
  akzeptiert, Einträge stripped und Leereinträge verwirft; ersetzt die bisherige Toleranz nur bei E-Mail und das reine Komma-Splitting anderswo. Jeder bisher
  gültige Wert parst identisch. ([#187](https://github.com/johkoenig/mistralai-workflows/pull/187))

### Removed

- Die versionierte Origin-Mapping `deploy/http-origins.yaml` und die Start-Eingabe `auth_alias` von `http-request` (samt Form-Login-Verfahren) entfallen
  zugunsten der `HTTP__<PROFILE>__*`-Auth-Profile; es liegt keine Origin-Konfiguration mehr im Repository.
  ([#186](https://github.com/johkoenig/mistralai-workflows/issues/186))

## [0.8.0] - 2026-12-12

### Added

- `http-request` (bisher `http-fetch`): neuer optionaler Input `body_base64` sendet einen base64-dekodierten Request-Body binärsicher als Roh-Bytes (PUT/POST
  von PDFs, Bildern, Office-Dateien kommt jetzt byte-identisch an), gegenseitig exklusiv zum Text-`body`, ungültiges Base64 wird vor jedem Request abgelehnt und
  der dekodierte Body ist auf `max_request_bytes` gedeckelt (geclampt auf `HTTP_MAX_REQUEST_BYTES_CAP`).
  ([#172](https://github.com/johkoenig/mistralai-workflows/issues/172))
- Neue Workflow-Area `email` mit dem Step `email-smtp-send`: versendet pro Lauf genau eine reine Text-Statusmail über SMTP (TLS erzwungen, Zertifikatsprüfung
  immer an) ausschließlich an serverseitig erlaubte Empfänger, profilbasiert über `EMAIL__<PROFILE>__*`-Workspace-Secrets/Env-Variablen, mit geklammertem
  Betreff-Präfix, stündlichem Cap pro Profil, Dry Run und geheimnisfreiem Audit-Log. ([#81](https://github.com/johkoenig/mistralai-workflows/issues/81))

### Changed

- Workflow `http-fetch` in `http-request` umbenannt (Registrierung, Activities, Doku; Anzeigename `HTTP: Request`), passend zum tatsächlichen Vertrag beliebiger
  einzelner HTTP-Requests; bestehende Ausführungen behalten ihren historischen Workflow-Namen, der alte Name wird beim Deploy-Abgleich archiviert.
  ([#172](https://github.com/johkoenig/mistralai-workflows/issues/172))
- Dokumentation gemäß #149 dedupliziert: eine kanonische Pfadnotation (`apps/worker/src/worker/workflows/<area>/`) für den Workflows-Baum in allen Docs,
  Docstrings und Kommentaren; WORKFLOWS.de.md ist die developer-facing Referenz pro Workflow (README behält ihre user-facing Tabellen, ARCHITECTURE behält
  Area-One-Liner plus Links), OPERATIONS.de.md die einzige Heimat für Profil-/Secret-Keys, Registrierung und Discovery, und ARCHITECTURE.de.md die einzige Liste
  der Areas (alle anderen Area-Aufzählungen verlinken nur dorthin). ([#149](https://github.com/johkoenig/mistralai-workflows/issues/149))
- Alle Dokumente, die Workflows auflisten (WORKFLOWS, ARCHITECTURE, README, OPERATIONS, TESTING, AGENTS, Worker-Entrypoint-Docstring, beide Sprachversionen),
  sortieren diese jetzt alphabetisch nach Workflow-Identity (`email-*` zuerst). ([#157](https://github.com/johkoenig/mistralai-workflows/issues/157))
- Workflow-Identitaet `pdf-alternating-merge` in `pdf-duplex-merge` umbenannt (Modul, Decorator, Child-Workflow-/Aktivitaetsnamen, `.originals`-Backup-Ordner,
  Aufrufer und Doku); Anzeigename `PDF: Duplex Merge` unveraendert. ([#152](https://github.com/johkoenig/mistralai-workflows/issues/152))
- Benennungskonvention fuer Workflows uebernommen (#151): technische Namen in kebab-case, Anzeige-Namen als `Area: Term`, Beschreibungen als ein Satz, je Modul
  als `WORKFLOW_META` gepflegt und beim Deploy per Update-Workflow-API einggetragen; registrierte Workflows ohne Gegenstueck im Code werden beim Abgleich
  archiviert. ([#151](https://github.com/johkoenig/mistralai-workflows/issues/151))

### Fixed

- `http-request`: PUT/POST mit Text-`body` korrumpiert beliebige Binär-Payloads nicht mehr (Bytes über 0x7F wurden zu mehrbyteigem UTF-8 expandiert); für
  binärsichere Uploads `body_base64` verwenden. ([#172](https://github.com/johkoenig/mistralai-workflows/issues/172))
- `http-fetch` beschränkt den Egress jetzt auf öffentliche, global routbare Adressen (SSRF-Schutz): nicht-öffentliche IP-Literale werden direkt abgelehnt,
  DNS-Namen werden pro Request aufgelöst und abgelehnt, sobald eine aufgelöste Adresse nicht öffentlich ist (Loopback, RFC1918, Link-Local inkl. Cloud-Metadaten
  `169.254.0.0/16`), und jeder Redirect-Hop wird erneut geprüft; optionale Host-Allowlist über `HTTP_FETCH_ALLOWED_HOSTS`.
  ([#160](https://github.com/johkoenig/mistralai-workflows/issues/160))
- `http-fetch`: ein expliziter `auth_alias` greift jetzt nur, wenn die Request-URL tatsächlich zur Origin dieses Alias gehört (Scheme + Host + Port seines
  `match`); anderenfalls wird der Request mit geheimnisfreiem Fehler abgelehnt, bevor Credentials oder Session-Cookie den Host verlassen können.
  ([#161](https://github.com/johkoenig/mistralai-workflows/issues/161))
- `http-fetch`: der Origin-Auto-Match vergleicht jetzt Scheme + Host + Port der URL mit dem `match` jedes Eintrags statt eines rohen String-Präfixes, damit ein
  Eintrag ohne abschließenden Slash nicht mehr auf Lookalike-Hosts matchen kann (z. B. `files.example.org.evil.tld`).
  ([#162](https://github.com/johkoenig/mistralai-workflows/issues/162))
- Der `dependencies`-CI-Gate klassifiziert Audit-Findings jetzt über `tools/audit_gate.py` anhand der committeten `known-unfixed-vulnerabilities.yaml`: ein
  Advisory mit verfügbarem Fix failt den Gate (auch wenn gelistet), ein nicht gelistetes Advisory ohne Fix failt, und ein gelistetes Advisory ohne Fix warnt nur
  — die Fix-Verfügbarkeit wird bei jedem Run neu geprüft, der Gate wird also wieder rot, sobald upstream einen Fix liefert. Jeder Listeneintrag referenziert ein
  offenes Issue mit Label `security`, das das Lock-Bump verfolgt. ([#166](https://github.com/johkoenig/mistralai-workflows/issues/166))

### Security

- `http-request`: das `body_base64`-Groessencap wird jetzt anhand der kodierten Laenge vor dem Dekodieren durchgesetzt, ein uebercap-Payload wird also
  abgelehnt, ohne die dekodierten Bytes zu allozieren. ([#176](https://github.com/johkoenig/mistralai-workflows/issues/176))
- `http-request`: bei einem Redirect auf eine andere Origin (Scheme + Host + Port) werden Session-Cookie, `Authorization`-Header und Basic-Auth jetzt entfernt,
  der Request laeuft ab dort anonym weiter, damit Credentials nicht mehr an ein Redirect-Ziel leaken; die oeffentliche Egress-Neupruefung pro Hop bleibt
  unveraendert. ([#174](https://github.com/johkoenig/mistralai-workflows/issues/174))
- `http-request`: Logs, Run-Ergebnisse und Fehlermeldungen enthalten die Request-URL jetzt ohne Query-String und Fragment (neuer `_safe_url`-Helfer), sodass
  signierte URLs (`?sig=...`) nie mehr in Logs oder Ergebnissen auftauchen. ([#175](https://github.com/johkoenig/mistralai-workflows/issues/175)) (fix(http):
  strip query string from URLs in logs, results and errors (#175))

## [0.7.0] - 2026-12-08

### Added

- Neue Workflow-Area `http` mit dem Step `http-fetch` (Stateless Fetch): ein serverseitiger URL-Abruf pro Lauf mit konfigurierbarer
  Methode/Headern/Body/Timeout/Groessenkappe, begrenzten Redirects, expliziter oder Bibliotheks-Default-Client-Identitaet sowie HTTP-Basic- oder Form-Login-Auth
  ueber Host-Umgebungsvariablen via die geheimnisfreie Origin-Mapping `deploy/http-origins.yaml`; der Antwort-Body wird inline exakt wie geliefert
  zurueckgegeben oder auf einen Nextcloud-Dateipfad geschrieben (Text und Binaer). ([#138](https://github.com/johkoenig/mistralai-workflows/issues/138))
- Neue Step-Workflows `odf-spreadsheet-to-pdf` und `odf-presentation-to-pdf`: konvertieren ODF-Tabellenkalkulationen (ODS/OTS) und -Präsentationen (ODP/OTP) per
  LibreOffice headless im Worker-Image (Calc-/Impress-Komponenten ergänzt) nach PDF, gleiche Garantien wie `odf-text-to-pdf` (Ausgabe `<Stamm>.pdf` neben der
  Quelle, kollisionssicher, Quellen read-only, Dry-Run über `apply_changes=false`). ([#94](https://github.com/johkoenig/mistralai-workflows/issues/94))

### Changed

- CI und Tests strukturiert nach #140 umgebaut: `ci.yml` führt pro Gate einen benannten parallelen Job aus (gemeinsames Setup in einer Composite Action), die
  Worker-Suite läuft als getrennte `unit`-/`integration`-Marker-Läufe mit JUnit-PR-Annotationen und Coverage-Artefakten (Floor 75 % unverändert), die
  CLI-/Utils-Suiten erhielten gemessene Coverage-Floors (70 %/55 %), die Test-Map folgt `test_<step-name>.py` / `test_<module>_helpers.py`, und neue inhaltliche
  Tests laufen mit echten CC0-lizenzierten PDF-Fixtures; siehe `TESTING.de.md`. ([#140](https://github.com/johkoenig/mistralai-workflows/issues/140))

## [0.6.0] - 2026-12-06

### Added

- Dokumentation: README/WORKFLOWS/ARCHITECTURE strukturieren das Projekt jetzt konsistent nach Areas (PDF, Open Document) und Rollen (Orchestrator, Steps),
  EN+DE. ([#122](https://github.com/johkoenig/mistralai-workflows/pull/122))
- Neuer Step-Workflow `odf-text-to-pdf` (neue Area `odf`, standalone - wird nicht vom Orchestrator aufgerufen): konvertiert ODF-Textdokumente (ODT/OTT) per
  LibreOffice headless im Worker-Image nach PDF; Ausgabe `<Stamm>.pdf` neben der Quelle, kollisionssicher (`_2`, ...), Quellen read-only, Dry-Run über
  `apply_changes=false`. ([#94](https://github.com/johkoenig/mistralai-workflows/issues/94))

### Fixed

- Dokumentation: README/WORKFLOWS/ARCHITECTURE beschreiben Dateibenennung und externe Mistral-API-Calls jetzt konsistent zum implementierten Verhalten (keine
  LLM-/Ordner-AGENTS.md-Benennungsansprüche mehr). ([#117](https://github.com/johkoenig/mistralai-workflows/pull/117))

## [0.5.1] - 2026-12-06

### Changed

- Release-Automatisierung: Das Pushen des annotierten Tags `vX.Y.Z` triggert jetzt `.github/workflows/post_release.yaml`, das das GitHub-Release mit SBOM-Asset
  anlegt und den Commit „Bump to Next Version" automatisch auf `main` pusht (AGENTS.md/OPERATIONS.md entsprechend aktualisiert).
  ([#68](https://github.com/johkoenig/mistralai-workflows/pull/68))
- Worker-Image-Härtung: Basis-Image, Build-Frontend und das uv-Image in `deploy/docker/Dockerfile.worker` sind jetzt digest-gepinnt (das
  Dependabot-Docker-Ökosystem hält die Digests aktuell), und Tesseract liefert nur noch die Standard-Sprachpakete `deu`+`eng` plus `osd` statt
  `tesseract-ocr-all` (~160 Sprachpakete); weitere Sprachen lassen sich pro Deployment in `deploy/docker/worker-packages/workflows.txt` ergänzen.
  ([#89](https://github.com/johkoenig/mistralai-workflows/issues/89))

### Removed

- `pdf-split` benennt Teile nicht mehr per LLM oder Ordner-`AGENTS.md`: Teile heissen deterministisch `<Stamm>_pages_<Start>-<Ende>.pdf` (null-gepadded auf 2
  Stellen, 3 ab 100 Seiten); explizite `titles` gewinnen weiterhin. ([#99](https://github.com/johkoenig/mistralai-workflows/issues/99))
- `pdf-alternating-merge` benennt nicht mehr per LLM oder Ordner-`AGENTS.md`: ein expliziter `title` wird zu `<Titel>.pdf`, sonst heisst die gemischte Datei
  `<Stamm-der-Vorderseite>_merged.pdf` (Kollisions-Suffix `_2`, ...); die Seitenzahl-Prüfung ist jetzt ein reines Seiten-Parsen ohne Textextraktion. Damit liest
  kein Workflow mehr eine Ordner-AGENTS.md in einen Prompt - der letzte KI-Benennungspfad ist entfallen. Die Activities `name-document`/`load-naming-rules` und
  die Merge-Inputs `model`/`naming_rules` wurden entfernt. ([#100](https://github.com/johkoenig/mistralai-workflows/issues/100))
- `pdf-scanner-processor` benennt nicht mehr per LLM oder Ordner-`AGENTS.md`: Die Benennung ist deterministisch (Originalname + Suffix ` processed`; gemischte
  Paare `<Stamm> Merged processed.pdf`; Split-Teile `<Stamm> processed.pdf`, `_2`, ...), damit gelangt AGENTS.md-Inhalt des Ordners nie mehr in einen
  Orchestrator-Prompt. ([#88](https://github.com/johkoenig/mistralai-workflows/issues/88))

### Security

- `pdf-compress` deaktiviert die Ghostscript-Sandbox nicht mehr für untrusted Downloads: `pdfa=true` lässt SAFER an (nur die gebündelten ICC-Profile sind
  lese-berechtigt) und ein PDF-Header-Magic-Check weist Nicht-PDF-Input zurück, bevor gs läuft.
  ([#86](https://github.com/johkoenig/mistralai-workflows/issues/86))
- Untrusted PDFs werden je Datei begrenzt: Downloads gedeckelt auf `MAX_DOWNLOAD_BYTES` (Default 500 MiB), Parsen auf `MAX_PAGES` (2000) Seiten,
  `MAX_TOTAL_TEXT_CHARS` (20 Mio. Zeichen) extrahierten Text und eine `PDF_PARSE_TIMEOUT_S`-Deadline (120 s), in einen Thread ausgelagert, damit die Event-Loop
  des Workers weiter heartbeatet; ueberlimitierte Dateien werden als `error` gemeldet. ([#87](https://github.com/johkoenig/mistralai-workflows/issues/87))
- Vom Connector zurueckgegebene Download-/Upload-URLs werden vor dem Fetch validiert: https-Schema Pflicht, und mit `FILE_CONNECTOR_URL_HOSTS` muss der Host in
  der Allowlist stehen (`http_get`/`http_put` in `worker/pdf_ops.py`). ([#88](https://github.com/johkoenig/mistralai-workflows/issues/88))

## [0.5.0] - 2026-12-01

### Added

- Neuer Step-Workflow `pdf-merge`: konkateniert eine geordnete Liste von PDFs zu einer neuen PDF (Eingaben bleiben read-only, Kollisions-Suffix bei der Ausgabe,
  seitenweise Bereiche je Eingabe im Ergebnis, Dry-Run via `apply_changes: false`). ([#63](https://github.com/johkoenig/mistralai-workflows/issues/63))
- Neuer Step-Workflow `pdf-compress`: Ghostscript-Komprimierung gescannter PDFs (einzelne Datei oder Ordner) mit harter 300-dpi-Downsampling-Grenze, Profilen
  `archive`/`web`, optional PDF/A-3, `min_savings`-Schwelle und `keep_original` (Standard `false`); der Orchestrator fuehrt ihn als Schritt 2.5 direkt nach dem
  OCR aus, dadurch rueckt der Vision-Fallback auf Schritt 2.6 (`compress: false` ueberspringt ihn).
  ([#59](https://github.com/johkoenig/mistralai-workflows/issues/59))

### Changed

- Dokumentations-Housekeeping: Die README ist jetzt eine menschenfreundliche Startseite (Badges, Workflow-Übersicht, Doku-Map), die technische Tiefe liegt in
  WORKFLOWS/ARCHITECTURE/OPERATIONS; WORKFLOWS.md visualisiert Pipeline und Duplex-Verschränkung mit Mermaid; das Changelog verlinkt Tickets statt PRs bis
  runter zu 0.2.0; AGENTS.md hält die allgemeinen Dokumentationsregeln fest; Worker-Docstrings dokumentieren jetzt alle Parameter und jede Modul-Konstante hat
  eine einzeilige Erklärung. ([#66](https://github.com/johkoenig/mistralai-workflows/pull/66))
- README/WORKFLOWS trennen den Orchestrator (einziger Workflow mit Ordnerpfad) von den Step-Workflows (eigenständig auf jeder einzelnen PDF);
  Input-JSON-Beispiele sind mehrzeilig, das Pipeline-Diagramm läuft in zwei Zeilen von links nach rechts, und die README bekommt eine echte Überschrift plus
  eine Security-Section mit Link auf SECURITY.md. ([#66](https://github.com/johkoenig/mistralai-workflows/pull/66))
- README-Überschrift heißt jetzt „Workflows für Mistral AI“ (nicht PDF-spezifisch, weitere Dokumenttypen können folgen), dazu
  CodeQL-/Last-Commit-/Sprache-Badges; SECURITY.md stellt klar, dass Releases Versions-Marker auf `main` sind und nur das neueste Release
  unterstützt/ausgeliefert wird — kein Widerspruch zu „neuestes main“. ([#66](https://github.com/johkoenig/mistralai-workflows/pull/66))
- Einheitliche Backup-Strategie: `pdf-ocr` hat jetzt standardmäßig `keep_original: false` (Ersetzen an Ort und Stelle; die Nextcloud-Dateiversionierung sichert
  den Zustand vor dem OCR), und `pdf-alternating-merge`/`pdf-split` erhalten `keep_original` (Standard `false`, Opt-in-Archivierung unter
  `.originals/<Workflow>/`); der Orchestrator übergibt `keep_original=false` explizit bei jedem Child-Aufruf, sodass das Roh-Scan-Backup unter
  `.originals/pdf-scanner-processor/` das einzige automatische Backup bleibt. ([#60](https://github.com/johkoenig/mistralai-workflows/issues/60))

### Removed

- `pdf-alternating-merge` unterstützt die JSON-Steuerdatei-Variante nicht mehr (`control_file`, Status-Rückschreiben je Eintrag, Resume-by-Status); `pairs` im
  Start-Input ist die einzige Input-Form. ([#62](https://github.com/johkoenig/mistralai-workflows/issues/62))

### Fixed

- Der CI-Quality-Report landet wieder als PR-Kommentar: Der Body wird jetzt unterhalb von GitHubs Größenlimit gedeckelt (Log-Tails werden schrittweise gekürzt),
  statt dass das Upsert mit HTTP 422 fehlschlägt. ([#66](https://github.com/johkoenig/mistralai-workflows/pull/66))
- `pdf-ocr` bewertet im Pipeline-Modus (`with_pages_text=true`) jetzt auch uebersprungene Dateien mit vorhandener Textebene, sodass eine Muell-Textebene als
  `low_confidence` markiert und an den `pdf-vision`-Fallback geroutet wird. ([#44](https://github.com/johkoenig/mistralai-workflows/issues/44))
- `pdf-ocr` verarbeitet PDFs mit vorhandener Textebene erneut, wenn `force: true` gesetzt ist.
  ([#43](https://github.com/johkoenig/mistralai-workflows/issues/43))
- `pdf-vision` läuft jetzt mit `on_behalf_of=True` wie alle anderen Workflows; ohne OBO schlug die Connector-Auflösung auf dem Managed Deployment mit 404 fehl.
  ([#42](https://github.com/johkoenig/mistralai-workflows/pull/42))

## [0.4.0] - 2026-11-27

### Added

- Neuer Step-Workflow `pdf-vision`: Vision-OCR-Fallback (Seiten via pypdfium2 gerendert, von einem Vision-Modell gelesen), Sidecar `<Name>.txt` +
  PDF-Metadaten-Flag `/VisionOcrPass`, Textebene unangetastet; Orchestrator-Schritt 2.5 schickt `low_confidence`-OCR-Ergebnisse hindurch (`vision_fallback` /
  `vision_model`-Inputs). ([#35](https://github.com/johkoenig/mistralai-workflows/issues/35))

### Changed

- `pdf-ocr`-Ergebnisse tragen jetzt `ocr_quality` (`confidence` / `low_confidence` / `metrics`) aus der neuen Heuristik `assess-ocr-quality`; der Orchestrator
  markiert schwache OCR-Ergebnisse im Run-Report als `low_confidence` (Umgebungsvariable `OCR_QUALITY_MIN_CONFIDENCE`, Default `0.6`).
  ([#34](https://github.com/johkoenig/mistralai-workflows/issues/34))

## [0.3.0] - 2026-11-27

### Changed

- Release- und Changelog-Prozess ist in `AGENTS.md` kodifiziert: Inhaltliche PRs, sechs Standardkategorien, dedizierter Release-PR, „Bump to Next
  Version“-Commit, annotierte Tags auf `main`, kein Dev-Suffix. ([#37](https://github.com/johkoenig/mistralai-workflows/pull/37))
- Changelog-Einträge sind Einzeiler mit in Klammern gesetztem PR-Link; bestehende Einträge entsprechend überarbeitet.
  ([#37](https://github.com/johkoenig/mistralai-workflows/pull/37))
- Pipeline-Speed-up (Roadmap-Punkt A): Text-Metadaten fließen aus dem `pdf-ocr`-Ergebnis durch den Orchestrator (kein erneuter Download pro Scan), die
  Split-Planung läuft inline und der `pdf-split`-Child wird nur bei bestätigtem Split gestartet.
  ([#29](https://github.com/johkoenig/mistralai-workflows/issues/29))
- Backup-Loop und `name-document`-LLM-Calls im Orchestrator laufen jetzt parallel über den gemeinsamen Semaphor (Roadmap-Punkt B).
  ([#30](https://github.com/johkoenig/mistralai-workflows/issues/30))

## [0.2.1] - 2026-11-24

### Changed

- `pdf-scanner-processor` führt `pdf-split` vor der Benennung aus; nur nicht gesplittete Einheiten werden umbenannt.
  ([#27](https://github.com/johkoenig/mistralai-workflows/pull/27))
- `pdf-split` parkt das Original direkt unter `.originals/pdf-split/<Name>`. ([#27](https://github.com/johkoenig/mistralai-workflows/pull/27))
- Changelogs folgen Keep a Changelog mit versionierten Abschnitten und Link-Definitionen. ([#25](https://github.com/johkoenig/mistralai-workflows/pull/25))
- Produkt-Pakete (`workflows-app`, `cli`, `env`, `utils`) auf 0.2.1 angehoben. ([#27](https://github.com/johkoenig/mistralai-workflows/pull/27))

### Fixed

- Der `pdf-split`-Planungs-Prompt enthält explizite Dokumentgrenzen-Heuristiken (Datum, laufende Seitenzahl, Briefkopf; Fremdleistungs-Namen ausgenommen).
  ([#28](https://github.com/johkoenig/mistralai-workflows/pull/28))

## [0.2.0] - 2026-11-24

Zweistufige Architektur: drei spezialisierte Step-Workflows plus ein Orchestrator für den kompletten Scan-Inbox-Prozess.

### Added

- `pdf-scanner-processor`-Orchestrator: Backups, OCR, Vorder-/Rückseitenerkennung, Mischung, Benennung, Split; Child-Workflows mit deterministischen IDs; voller
  Dry-Run. ([#24](https://github.com/johkoenig/mistralai-workflows/pull/24))
- Step-Workflows unter `workflows/steps/`: `pdf-ocr`, `pdf-split`, `pdf-alternating-merge`, je genau eine Aufgabe und einzeln triggerbar.
  ([#24](https://github.com/johkoenig/mistralai-workflows/pull/24))
- LLM-Activity `front-back-check`: namensunabhängige Inhaltsprüfung für Vorder-/Rückseiten-Kandidaten.
  ([#24](https://github.com/johkoenig/mistralai-workflows/pull/24))
- `load-naming-rules` liest die nächstliegende `AGENTS.md`; ohne eine wählt das LLM selbst einen passenden Namen.
  ([#24](https://github.com/johkoenig/mistralai-workflows/pull/24))
- Einheitliche Original-Backups unter `.originals/<Workflow>`. ([#23](https://github.com/johkoenig/mistralai-workflows/pull/23))

### Changed

- `pdf-merge-duplex` umbenannt zu `pdf-alternating-merge`. ([#24](https://github.com/johkoenig/mistralai-workflows/pull/24))
- Benennungskonventionen aus dem Projekt herausgezogen; AGENTS.md-Regeln haben Vorrang. ([#24](https://github.com/johkoenig/mistralai-workflows/pull/24))
- Studio-sichtbare Titel und Beschreibungen enthalten kein „manuell“ mehr. ([#24](https://github.com/johkoenig/mistralai-workflows/pull/24))
- README überarbeitet: Orchestrator/Steps-Trennung, Optionen-Tabelle, Konventionen und AGPL-§13-Lizenzhinweis.
  ([#24](https://github.com/johkoenig/mistralai-workflows/pull/24))
- Produkt-Pakete auf 0.2.0 angehoben. ([#24](https://github.com/johkoenig/mistralai-workflows/pull/24))

### Removed

- `pdf-scan-inbox-triage`, ersetzt durch `pdf-scanner-processor` (alte Studio-Einträge verschwinden beim Redeploy).
  ([#24](https://github.com/johkoenig/mistralai-workflows/pull/24))
- Lexikalische Textähnlichkeits-Paarerkennung und Vorder-/Rückseiten-Suffixe. ([#24](https://github.com/johkoenig/mistralai-workflows/pull/24))

## [0.1.0] - 2026-11-22

Erstes öffentliches Release von `mistralai-workflows` — Mistral-Workflows für Scanner- und PDF-Automatisierung auf Nextcloud: `pdf-scan-inbox-triage`,
`pdf-merge-duplex`, `pdf-ocr`, `pdf-split` in einem Managed Deployment.

### Added

- Voller Dry-Run für jeden Workflow per `apply_changes: false`.
- Originale immer unter `.originals/<Workflow>/` gesichert, nie überschrieben; die Workflows löschen nie.
- Ordnerspezifische Benennung per `AGENTS.md`, wählbarer Datei-Connector, LLM antwortet in der Dokumentsprache.
- Heartbeats erkennen einen abgestürzten Worker binnen ~2 Minuten und wiederholen automatisch.
- Worker-Image auf Python 3.15, ein blockierendes CI-Gate pro PR, Dependabot mit Auto-Merge-Queue.
- AGPL §13: Der Quellcode ist für Netzwerknutzung in diesem Repository verfügbar.

Die Git-Historie wurde bei der Neuerstellung des Repositories für die Veröffentlichung auf einen Commit squasht; frühere PR-Referenzen lösen nicht mehr auf.

- Child-Workflows (`pdf-split`, `pdf-alternating-merge`) akzeptieren caller-übergebene `naming_rules`; der Orchestrator reicht seine geladenen Regeln weiter,
  statt die AGENTS.md pro Child neu zu laden. ([#31](https://github.com/johkoenig/mistralai-workflows/issues/31))
- Neues Orchestrator-Input `ocr_languages` (Default `deu+eng`) wird an den `pdf-ocr`-Child durchgereicht; Scanner-Eingangs-Läufe können `deu` nutzen.
  ([#32](https://github.com/johkoenig/mistralai-workflows/issues/32))
- `MAX_CONCURRENT_OCR` ist jetzt eine Umgebungsvariable (Default `2`, OOM-Schutz). ([#33](https://github.com/johkoenig/mistralai-workflows/issues/33))

[0.1.0]: https://github.com/johkoenig/mistralai-workflows/releases/tag/v0.1.0
[0.10.0]: https://github.com/johkoenig/mistralai-workflows/releases/tag/v0.10.0
[0.2.0]: https://github.com/johkoenig/mistralai-workflows/releases/tag/v0.2.0
[0.2.1]: https://github.com/johkoenig/mistralai-workflows/releases/tag/v0.2.1
[0.3.0]: https://github.com/johkoenig/mistralai-workflows/releases/tag/v0.3.0
[0.4.0]: https://github.com/johkoenig/mistralai-workflows/releases/tag/v0.4.0
[0.5.0]: https://github.com/johkoenig/mistralai-workflows/releases/tag/v0.5.0
[0.5.1]: https://github.com/johkoenig/mistralai-workflows/releases/tag/v0.5.1
[0.6.0]: https://github.com/johkoenig/mistralai-workflows/releases/tag/v0.6.0
[0.7.0]: https://github.com/johkoenig/mistralai-workflows/releases/tag/v0.7.0
[0.8.0]: https://github.com/johkoenig/mistralai-workflows/releases/tag/v0.8.0
[0.8.1]: https://github.com/johkoenig/mistralai-workflows/releases/tag/v0.8.1
[0.9.0]: https://github.com/johkoenig/mistralai-workflows/releases/tag/v0.9.0
