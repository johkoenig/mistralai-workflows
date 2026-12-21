<!-- SPDX-License-Identifier: AGPL-3.0-only -->

<!-- SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors -->

# Architektur

> Sprache: Deutsch · [English version](ARCHITECTURE.md)

Dieses Repository enthaelt die Mistral-Workflows der Scan- und PDF-Automatisierung. Ein Repository (`mistralai-workflows`), ein Managed Deployment
(`mistralai-workflows`), mehrere Workflows. Details zur Bedienung stehen in der README, die vollstaendige Workflow-Referenz mit Ergebnis- und Action-Glossar in
WORKFLOWS.md, Deployment-Betrieb in OPERATIONS.md. Hier sind Konventionen und Arbeitsteilung festgehalten.

## Architekturentscheidungen (ADRs)

Dieser Abschnitt ist das autoritative ADR-Log des Repositories. Die owner-genehmigte Projektabweichung von EG-DOC-05 fuehrt ADRs hier statt in einzelnen Dateien
unter `docs/`; es wird kein paralleler ADR-Baum angelegt.

Jede neue Entscheidung erhaelt eine fortlaufende ADR-Nummer und ein Datum und haelt Kontext, Entscheidung, Auswirkungen, Status sowie das zugehoerige Issue oder
den Pull Request fest. Die folgenden Abschnitte enthalten die aktuellen Architekturkonventionen und ihre Entscheidungsgruende.

## Arbeitsteilung

Das Projekt ist in **Areas** (Bereiche) organisiert (Code: `apps/worker/src/worker/workflows/` mit Area-Unterpackages `<Area>/` und gemeinsamem `util/`;
Workflow-Namen tragen das Area-Praefix, z. B. `email-*`, `http-*`, `odf-*`, `pdf-*`). Heute (alphabetisch nach Workflow-Identity): **Email**, **HTTP**, **Open
Document** und **PDF**. Innerhalb einer Area gibt es zwei Rollen: den **Orchestrator** (führt einen Prozess komplett aus und ruft Steps als Child-Workflows auf)
und **Steps** (einzelne Aufgabe, auch einzeln startbar). Der Bereich PDF hat einen Orchestrator und acht Steps; die Bereiche Open Document, HTTP und Email haben
aktuell drei bzw. je einen Step und noch keinen Orchestrator.

| Area                    | Workflows                                                                                                                                                     | Area-Zusammenfassung                                                    |
|-----------------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------|-----------------------------------------------------------------------|
| Email (`email-*`)       | `email-smtp-send`                                                                                                                                             | eine reine Text-Statusmail pro Lauf per SMTP, nur an erlaubte Empfänger |
| HTTP (`http-*`)         | `http-request`                                                                                                                                                | ein serverseitiger HTTP-Request pro Lauf (Stateless Request)            |
| Open Document (`odf-*`) | `odf-presentation-to-pdf`, `odf-spreadsheet-to-pdf`, `odf-text-to-pdf`                                                                                        | ODF per LibreOffice headless nach PDF                                   |
| PDF (`pdf-*`)           | Orchestrator `pdf-scanner-processor`; Steps `pdf-compress`, `pdf-duplex-merge`, `pdf-merge`, `pdf-ocr`, `pdf-resize`, `pdf-rotate`, `pdf-split`, `pdf-vision` | Scanner-Inbox-Automatisierung                                           |

Zweck, Start-Input und Ergebnis jedes Workflows: [WORKFLOWS.de.md](WORKFLOWS.de.md) (die Referenz); Registrierungs-/Discovery-Verhalten:
[OPERATIONS.de.md](OPERATIONS.de.md#deployment).

## Trigger-Philosophie

Alle Workflows werden ausschliesslich manuell gestartet (Studio oder Chat bzw. MCP execute_workflow). Es gibt bewusst keinen Zeitplan und keinen Webhook: Ein
automatischer Start mitten im Scanvorgang wuerde unvollstaendige Duplex-Saetze trennen und Mehrfachausfuehrungen an denselben Dateien erzeugen. Sperrige
Verarbeitung immer erst nach vollstaendigem Scan. Das einzige "automatische" Ausloesen liegt innerhalb eines Orchestrator-Laufs: pdf-scanner-processor startet
die Steps als Child-Workflows mit stabilen Ausfuehrungs-IDs.

## Interface-Konventionen

Single Source of Truth fuer die Interface-Konventionen aller Workflows: Input-Keys, Dateinamen-Suffixe, das Run-Report-Schema und Backup-/Entsorgungsregeln.
Ueberall sonst (AGENTS.md, WORKFLOWS.md, Input-Schemas, PR-Beschreibungen) wird nur auf diesen Abschnitt verwiesen, nicht wiederholt. Stehende Regel: Jedes PR,
das einen Key, ein Suffix oder das Report-Schema aendert, aktualisiert diesen Abschnitt im selben PR.

### Input-Keys

- `target_path`: genau eine Datei oder ein Ordner — niemals eine Liste, niemals ein `"|"`-getrennter Mehrfach-String.
- `apply_changes` (bool, Default true) an jedem Workflow: `false` = Dry-Run — liest, plant und prueft alles, schreibt nichts.
- `connector` (string, Default `""`) an jedem dateizugreifenden Workflow: Name eines Datei-Connectors aus `FILE_CONNECTORS_NEXTCLOUD_MCP` (leer = Default).
- `keep_original` (bool, Default false) ueberall, wo ein Workflow eine Quelle ersetzen oder konsumieren kann.
- `profile` ist reserviert fuer serverseitige Secret-Profile (`<PRAEFIX>__<PROFILE>__<KEY>`-Umgebungsvariablen, z. B. `HTTP__<PROFILE>__*`,
  `EMAIL__<PROFILE>__*`). Alles andere verwendet Domain-Substantive: `quality` fuer die Kompressionsprofile usw.

### Dateinamen-Suffixe

- Ueberall ein Separator: Unterstrich, alles lowercase. Abgeleitete Namen: `<Stamm>_processed.pdf` (Orchestrator-Umbenennung), `<Stamm>_merged.pdf`
  (Merge-Ergebnisse), `<Stamm>_merged_processed.pdf` (gemischtes Paar, Orchestrator).
- Split-Teile behalten den Seitenbereich mit Bindestrich: `<Stamm>_01-05.pdf` (null-gepadded auf 2 Stellen, 3 Stellen ab 100 Seiten).
- Zwischenname eines gemischten Paares: `Scan_merged_0004.pdf` — darf nicht auf das Scan-Namensmuster passen, damit spaetere Orchestrator-Laeufe ihn nicht als
  neuen Scan aufnehmen.
- Kollisions-Suffix `_2`, `_3`, ... unveraendert. Titel werden nur technisch bereinigt (ASCII, Umlaute transliteriert, max. 80 Zeichen) und nie ueberschrieben.

### Run-Report-Schema

Jeder Workflow-Lauf liefert dieselbe Ergebnisform:

- `target`: string — Echo des Laufziels (Pfad, Ordner, URL, Profilname).
- `kind`: string — eines von `file` | `folder` | `pairs` | `request` | `mail`.
- `applied`: bool — false bei Dry-Runs.
- `actions`: Liste, immer vorhanden; Single-Shot-Workflows liefern genau einen Eintrag.
- `errors`: Liste, bei den `odf-*-to-pdf`-Laeufen vorhanden — die aggregierten Datei-Abweichungs-Reports (dieselben Dicts wie die `error`-Aktionen); eine leere
  Liste bedeutet, dass jede Datei getreu den deklarierten Eigenschaften der Quelle konvertiert wurde (Converter Purity, #216).
- `error`: string — nur wenn der Lauf frueh abgebrochen ist.

Jeder Eintrag in `actions[]` traegt immer `path` (Quelldatei/-eintrag), `output` (Ziel, wenn etwas Neues geschrieben wurde), `action` (`planned` | `error` |
Domain-Wert wie `merged`, `split`, `replaced`, `skipped`, `sent`, `fetched`, ...), plus Domain-Felder (`pages`, Groessen, `original`, ...). Dry-Run ueberall:
`applied=false` und `action=planned`.

### Backup und Entsorgung

- Backups nur auf explizites Opt-in: `keep_original=true` parkt Quellen unter `.originals/<Workflow>/`.
- Bei den Merge-artigen Workflows (pdf-duplex-merge, pdf-merge, pdf-split) mit `keep_original=false` wandern die Quellen nach einem erfolgreichen Lauf mit
  `apply_changes=true` in den Speicher-Papierkorb — flaches Layout mit Kollisions-Suffix `_2`, `_3`, ... Dry-Runs bewegen nie etwas; bei einem Fehler pro
  Eintrag bleiben die betroffenen Quellen unberuehrt.
- Workflows loeschen niemals Dateien. Das Papierkorb-Verschieben bei `keep_original=false` nach einem erfolgreichen Merge/Split ist der einzige zulaessige
  Entsorgungsweg.
- Ordner-Listings ueberspringen alle Dot-Verzeichnisse (Name beginnt mit `.`), nicht nur `.originals`, es sei denn, das Dot-Verzeichnis wird ausdruecklich als
  `target_path` uebergeben; rekursives Absteigen ueberspringt Dot-Verzeichnisse in ihnen ebenfalls.

## Ablage- und Benennungskonventionen

Die normativen Benennungsregeln liegen in den Interface-Konventionen oben; dieser Abschnitt beschreibt den Ablauf. Der Orchestrator (pdf-scanner-processor)
benennt jede verarbeitete Datei nach Konvention um; der standalone-Merge-Step (pdf-duplex-merge) benennt einen expliziten `title` als `<Titel>.pdf`, sonst
`<Stamm-der-Vorderseite>_merged.pdf`. Ein gemischtes Vorder-/Rueckseiten-Paar erhaelt zunaechst den Zwischennamen `Scan_merged_<N>.pdf` (N = groessere
Scan-Nummer des Paares); der Orchestrator benennt ihn im Benennungsschritt um. Der Merge-Step prueft, dass Vorder- und Rueckseite dieselbe Seitenzahl haben; bei
Abweichung wird das Paar als `error` gemeldet und nichts geschrieben. Zum Mischen wird keine Textebene gebraucht. Gescannt werden die Ziele der
Pflicht-Start-Eingabe target_path: der Scanner-Eingang (nie Unterordner) oder eine einzelne PDF-Datei irgendwo im Speicher. pdf-ocr verschiebt das Original mit
keep_original=true (Opt-in, Standard false) vor dem Ersetzen nach `.originals/pdf-ocr/<Name>`; im Ordner-Modus werden Dot-Verzeichnisse nie betreten, Backups
werden also nie erneut verarbeitet; existiert ein Backup bereits, bleibt die Datei mit Fehlermeldung liegen, und ein Backup ohne Zieldatei setzt einen
unterbrochenen Lauf fort. pdf-ocr verarbeitet nur PDFs (Schreibweise egal), keine Bilder, und pro Lauf maximal 200 Dateien (der Rest wird gemeldet). Je Datei
sind Download und Parsen begrenzt (`MAX_DOWNLOAD_BYTES`, `MAX_PAGES`, `MAX_TOTAL_TEXT_CHARS`, `PDF_PARSE_TIMEOUT_S`, Issue #87); ueberlimitierte Dateien werden
als Fehler gemeldet.

## pdf-duplex-merge-Input

Die Paare werden als "pairs"-Liste im Start-Input uebergeben (front/back/title je Eintrag):

```json
{
  "pairs": [
    {
      "front": "/<Scanner-Eingang>/2026-01-15 Beispiel A Vorderseite.pdf",
      "back":  "/<Scanner-Eingang>/2026-01-15 Beispiel A Rueckseite.pdf",
      "title": "2026-01-15 Beispiel A"
    }
  ]
}
```

Regeln:

- front/back: absolute Nextcloud-Pfade, beide PDFs, gleiche Seitenzahl (bei Abweichung Fehler pro Eintrag).
- title: optional. Mit Titel heisst die gemischte Datei `<Titel>.pdf` (bereinigt); ohne Titel `<Stamm-der-Vorderseite>_merged.pdf`, bei Kollision mit `_2`,
  `_3`, ...
- Ergebnisse und Fehler erscheinen im Lauf-Ergebnis; in keine Datei wird etwas zurueckgeschrieben.
- apply_changes=false (Dry-Run): plant Ziele, schreibt nichts.

## Planung von pdf-split

pdf-split kennt zwei AI-Schritte, beide einzeln abschaltbar:

- Trennstellen-Planung (plan_splits, Default true): ohne split_at schlaegt das LLM Trennstellen vor; ein angegebenes split_at gewinnt immer. plan_splits false
  ohne split_at ist ein Fehler (nicht: stille keine Trennung).
- Ohne explizite Titel heisst ein Teil nach der Suffix-Konvention in den Interface-Konventionen `<Stamm>_01-05.pdf` (Seitenzahlen null-gepadded auf 2 Stellen, 3
  Stellen ab 100 Seiten). Explizite Titel gewinnen (`<Titel>.pdf`).
- Mit keep_original=true bleibt Kontext ueber das Original in .originals/pdf-split/.
- Ungueltige Vorschlaege werden als Rueckfrage gemeldet (parse_split_plan validiert gegen part_ranges), nie blind angewendet. Unsicher (confidence < 0.7 oder
  needs_input) => action "clarification" mit Frage und Vorschlag, ohne Schreibvorgang. Alles ein Dokument => action "no_split".
- Struktur: load-split-pages laedt und liest, der Workflow-Entrypoint plant und entscheidet (resolve_plan, reine Logik, testbar), split-file schreibt.

## Code-Konventionen

- Ein Workflow = ein Modul im jeweiligen Area-Package `apps/worker/src/worker/workflows/<Area>/` (heute: pdf/ - Orchestrator plus steps/; odf/ - steps/; http/ -
  steps/; email/ - steps/), plus Tests in `apps/worker/tests/<Area>/` (Dateinamen spiegeln den Workflow-Namen). Der Worker entdeckt das Workflows-Package
  rekursiv (discover_all_workflows_in_package auf worker.workflows in worker/entrypoints/worker.py), ein neues Area-Unterpackage braucht also keine
  Entrypoint-Aenderung.
- Gemeinsame Logik (Dateinamen-Bereinigung, Duplex-Interleaving, Vorder-/Rueckseiten- Erkennung, Scan-Namen-Behandlung, Nextcloud-Transfer, die Activities
  front-back-check und plan-split) liegt in apps/worker/src/worker/workflows/util/pdf_ops.py und wird importiert, nie dupliziert. Auch die Konstante
  MAX_CONCURRENT_OCR liegt nur dort.
- Die OCR-Pipeline (OCRmyPDF-Aufruf, Seitenrotation, Deskew, Pruefung der Textebene) liegt in apps/worker/src/worker/workflows/util/ocr.py und wird importiert,
  nie dupliziert. Rotate und Deskew sind Optionen eines einzigen ocrmypdf-Aufrufs; separate Durchlaeufe waeren Qualitaetsverlust ohne Nutzen.
- Repositorium heisst `mistralai-workflows`, Deployment `mistralai-workflows`; Workflow-Namen folgen dem Schema `<Domae>-<Aktion>` (pdf-scanner-processor,
  pdf-duplex-merge, pdf-merge, pdf-ocr, pdf-resize, pdf-rotate, pdf-split, pdf-vision, pdf-compress).
- Orchestrator-Mechanik: die Step-Klassen liegen in der STEPS-Registry von pdf_scanner_processor.py; Child-Workflows werden per Name ueber
  workflows.workflow.execute_workflow mit stabilen Ausfuehrungs-IDs ({run}-{step}-{item}, run = uuid4 des Laufs, stabil beim Replay) gestartet,
  Datei-pro-Step-Kinder parallel via wait=False + asyncio.Semaphore. Weil Kinder per Workflow-Namen dispatchet werden, registrieren Tests Fake-Step- Klassen
  unter den Step-Namen im Test-Worker.
- Manage Deployments: kein eigenes Hochskalieren, Parallelitaet innerhalb eines Workers via asyncio.gather (MAX_CONCURRENT_OCR).

## Robustheit

- Lange Aktivitaeten (OCR, Download, Upload) senden alle 30 s einen Aktivitaets-Heartbeat (heartbeat_timeout 120 s) und haben retry_policy_max_attempts=2. Ein
  Worker-Neustart waehrend eines Laufs (Rollout, Crash) wird dadurch in unter zwei Minuten erkannt und die Aktivitaet neu versucht; ohne Heartbeat wuerde
  Temporal den Aufgabenverlust erst nach start_to_close_timeout (bis zu 45 min) bemerken und der Lauf stuende stumm still.
- apps/worker/src/worker/workflows/util/ocr.py loggt Start, Ende, Dauer und Fehler jedes OCR-Laufs in die Runtime-Logs; Fortschritt ist damit sichtbar, auch in
  Dry-Runs.
- keep_original=true-Versuche sind fortsetzbar: Existiert das Backup in .originals/pdf-ocr schon, aber die Zieldatei fehlt, wird ein frueher unterbrochener Lauf
  beim naechsten Start fortgesetzt, statt doppelt anzulegen (Resume greift nur, wenn keep_original explizit true war).

## Backup-Strategie

Die normativen Backup-/Entsorgungsregeln liegen in den Interface-Konventionen oben; die Sicherheitsregel präzise: Workflows loeschen niemals Dateien, und das
Papierkorb-Verschieben bei `keep_original=false` nach einem erfolgreichen Merge/Split ist der einzige zulaessige Entsorgungsweg. Wenn Backups angelegt werden
(`keep_original=true`, ueberall Opt-in einschliesslich des Orchestrators), landen gesicherte Originale einheitlich unter `<Ordner>/.originals/<Workflow>/`.
pdf-split parkt das Original direkt unter `.originals/pdf-split/<Name>` (kein Ordner pro Datei — ein Split hat genau eine Quelldatei; wiederholte Läufe erzeugen
Zähler-Suffixe statt zu überschreiben); pdf-duplex-merge sichert die Paar-Quellen unter `.originals/pdf-duplex-merge/<Zielname>/` (FrontPages.pdf /
BackPages_reversed.pdf); pdf-merge parkt eine Kopie jeder Quelle unter `.originals/pdf-merge/`; pdf-ocr verschiebt das Original nach
`.originals/pdf-ocr/<Name>`; pdf-scanner-processor parkt vor jeder Änderung eine Kopie jedes Roh-Scans unter `.originals/pdf-scanner-processor/` — aber nur mit
`keep_original=true` (Default false). Vorteil: ein Ort zum Prüfen und Aufräumen („was darf irgendwann weg?“).
