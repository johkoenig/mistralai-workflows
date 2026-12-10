> Sprache: Deutsch · [English version](ARCHITECTURE.md)

# Architektur

Dieses Repository enthaelt die Mistral-Workflows der Scan- und PDF-Automatisierung.
Ein Repository (`mistralai-workflows`), ein Managed Deployment (`mistralai-workflows`), mehrere Workflows.
Details zur Bedienung stehen in der README, die vollstaendige Workflow-Referenz
mit Ergebnis- und Action-Glossar in WORKFLOWS.md, Deployment-Betrieb in
OPERATIONS.md. Hier sind Konventionen und Arbeitsteilung festgehalten.

## Arbeitsteilung

Das Projekt ist in **Areas** (Bereiche) organisiert (Code: `apps/worker/src/worker/workflows/` mit Area-Unterpackages `<Area>/` und gemeinsamem `util/`; Workflow-Namen tragen das Area-Praefix, z. B. `banking-*`, `email-*`, `http-*`, `odf-*`, `pdf-*`). Heute (alphabetisch nach Workflow-Identity): **Banking**, **Email**, **HTTP**, **Open Document** und **PDF**. Innerhalb einer Area gibt es zwei Rollen: den **Orchestrator** (führt einen Prozess komplett aus und ruft Steps als Child-Workflows auf) und **Steps** (einzelne Aufgabe, auch einzeln startbar). Der Bereich PDF hat einen Orchestrator und sechs Steps; die Bereiche Open Document, HTTP, Email und Banking haben aktuell drei bzw. je einen oder zwei Steps und noch keinen Orchestrator.

| Area | Workflow | Aufgabe | Trigger |
|---|---|---|---|
| Banking | banking-fints-fetch-accounts | schreibgeschütztes FinTS-Kontoinventar (mit Salden) für ein Bank-Profil pro Lauf, als Run-Ergebnis zurückgegeben; profilbasiert über `BANKING__<PROFILE>__*`-Host-Umgebungsvariablen, nur registriert bei mindestens einem vollständig konfigurierten Profil (fail-closed) | manuell |
| Banking | banking-fints-fetch-transactions | schreibgeschützter FinTS-Umsatzabruf für ein Bank-Profil pro Lauf, alle angefragten Konten in einem Dialog gebündelt mit 120 s SCA-Polling, als Run-Ergebnis zurückgegeben | manuell |
| Email | email-smtp-send | eine reine Text-Statusmail pro Lauf per SMTP versenden (TLS erzwungen), nur an die serverseitig erlaubten Empfänger des Profils; profilbasiert ueber `EMAIL__<PROFILE>__*`-Host-Umgebungsvariablen, nur registriert bei mindestens einem vollstaendig konfigurierten Profil (fail-closed) | manuell |
| HTTP | http-fetch | Stateless Fetch: ein serverseitiger URL-Abruf pro Lauf mit konfigurierbarer Methode/Headern/Body/Timeout/Groessenkappe, Client-Identität (explizit oder ehrlicher Bibliotheks-Default) und Basic-/Form-Login-Auth über Host-Umgebungsvariablen + `deploy/http-origins.yaml`; Body inline exakt wie geliefert oder auf einen Nextcloud-Dateipfad geschrieben | manuell |
| Open Document | odf-presentation-to-pdf | ODF-Präsentationen (ODP/OTP) per LibreOffice headless nach PDF konvertieren; gleiche Garantien wie odf-text-to-pdf | manuell |
| Open Document | odf-spreadsheet-to-pdf | ODF-Tabellenkalkulationen (ODS/OTS) per LibreOffice headless nach PDF konvertieren; gleiche Garantien wie odf-text-to-pdf | manuell |
| Open Document | odf-text-to-pdf | ODF-Textdokumente (ODT/OTT) per LibreOffice headless nach PDF konvertieren; Quellen read-only, Ausgabe `<Stamm>.pdf` neben der Quelle, kollisionssicher | manuell |
| PDF | pdf-compress | gescannte PDFs komprimieren (Ghostscript, 300-dpi-Downsampling-Grenze, optional PDF/A); `keep_original: true` parkt das Original unter .originals/pdf-compress/ | manuell oder Child des pdf-scanner-processor (Schritt 2.5) |
| PDF | pdf-duplex-merge | Duplex-Paare alternierend mischen (pairs-Start-Input) | manuell oder Child von pdf-scanner-processor |
| PDF | pdf-merge | geordnete Liste von PDFs zu einer neuen PDF konkatenieren (Eingaben read-only) | manuell |
| PDF | pdf-ocr | PDFs ohne Textebene aufbereiten (eine Datei, ein Ordner, optional rekursiv) | manuell oder Child von pdf-scanner-processor |
| PDF | pdf-scanner-processor | Orchestrator: OCR, Vorder-/Rueckseiten-Erkennung + Mischen, Split ueber den Scanner-Eingang | manuell |
| PDF | pdf-split | PDF in Teile zerlegen (explizite Trennstellen oder LLM-Planung mit Rueckfrage); `keep_original: true` parkt das Original unter .originals/pdf-split/ | manuell oder Child von pdf-scanner-processor |
| PDF | pdf-vision | Vision-OCR-Fallback für low-confidence-OCR-Ergebnisse; Sidecar <Name>.txt + Metadaten-Flag, ersetzt nie die Textebene | manuell oder Child des pdf-scanner-processor (Schritt 2.6) |

## Trigger-Philosophie

Alle Workflows werden ausschliesslich manuell gestartet (Studio oder Chat
bzw. MCP execute_workflow). Es gibt bewusst keinen Zeitplan und keinen
Webhook: Ein automatischer Start mitten im Scanvorgang wuerde unvollstaendige
Duplex-Saetze trennen und Mehrfachausfuehrungen an denselben Dateien
erzeugen. Sperrige Verarbeitung immer erst nach vollstaendigem Scan. Das
einzige "automatische" Ausloesen liegt innerhalb eines Orchestrator-Laufs:
pdf-scanner-processor startet die Steps als Child-Workflows mit
stabilen Ausfuehrungs-IDs.

## Ablage- und Benennungskonventionen

- Der Orchestrator (pdf-scanner-processor) benennt jede Datei um: Originalname
  + Suffix " processed" (`Scan.pdf` -> `Scan processed.pdf`, gemischtes Paar ->
  `<Stamm> Merged processed.pdf`, Split-Teile -> `<Stamm> processed.pdf`, `_2`, ...).
- Auch der standalone-Merge-Step (pdf-duplex-merge) benennt um:
  ein expliziter `title` wird zu `<Titel>.pdf`, sonst heisst die gemischte Datei
  `<Stamm-der-Vorderseite>_merged.pdf`. Das Projekt bereinigt Dateinamen nur
  technisch (ASCII, Umlaute transliteriert, max. 80 Zeichen) und ueberschreibt
  nie (Zaehler-Suffixe).
- Ein gemischtes Vorder-/Rueckseiten-Paar bekommt zunaechst den Zwischennamen
  ScanMerged<N>.pdf (N = groessere Scan-Nummer des Paares); der Orchestrator
  benennt ihn im Benennungsschritt in den endgueltigen Namen (`<stem> Merged processed.pdf`) um. ScanMerged*.pdf
  passt nicht auf das Scan-Namensmuster, spaetere Laeufe nehmen es also nicht
  als neuen Scan auf.
- Mit keep_original=true sichert der Merge-Step die Quelldateien eines Paares
  unter .originals/pdf-duplex-merge/<Zielname>/ (als FrontPages.pdf /
  BackPages_reversed.pdf); standardmaessig (keep_original=false) bleiben die
  Quellen liegen - siehe Backup-Strategie weiter unten.
- Der Merge-Step prueft, dass Vorder- und Rueckseite dieselbe Seitenzahl haben;
  bei Abweichung wird das Paar als `error` gemeldet und nichts geschrieben.
  Zum Mischen wird keine Textebene gebraucht.
- Gescannt wird der Scanner-Eingang (Start-Parameter folder_path; Default aus der Umgebungsvariable SCAN_INBOX_FOLDER, im Deployment als Workspace-Secret gebunden), nie Unterordner.
- pdf-ocr verschiebt das Original mit keep_original=true (Opt-in, Standard false) vor dem
  Ersetzen nach .originals/pdf-ocr/<Name>. Im Ordner-Modus wird .originals nie
  betreten, Backups werden also nie erneut verarbeitet; existiert ein Backup bereits, bleibt die Datei mit
  Fehlermeldung liegen, und ein Backup ohne Zieldatei setzt einen unterbrochenen Lauf fort.
- pdf-ocr verarbeitet nur PDFs (Schreibweise egal), keine Bilder, und pro
  Lauf maximal 200 Dateien (der Rest wird gemeldet). Je Datei sind Download und
  Parsen begrenzt (`MAX_DOWNLOAD_BYTES`, `MAX_PAGES`, `MAX_TOTAL_TEXT_CHARS`,
  `PDF_PARSE_TIMEOUT_S`, Issue #87); ueberlimitierte Dateien werden als Fehler gemeldet.

## pdf-duplex-merge-Input

Die Paare werden als "pairs"-Liste im Start-Input uebergeben
(front/back/title je Eintrag):

    {
      "pairs": [
        {
          "front": "/<Scanner-Eingang>/2026-01-15 Beispiel A Vorderseite.pdf",
          "back":  "/<Scanner-Eingang>/2026-01-15 Beispiel A Rueckseite.pdf",
          "title": "2026-01-15 Beispiel A"
        }
      ]
    }

Regeln:

- front/back: absolute Nextcloud-Pfade, beide PDFs, gleiche Seitenzahl (bei
  Abweichung Fehler pro Eintrag).
- title: optional. Mit Titel heisst die gemischte Datei `<Titel>.pdf`
  (bereinigt); ohne Titel `<Stamm-der-Vorderseite>_merged.pdf`, bei Kollision
  mit `_2`, `_3`, ...
- Ergebnisse und Fehler erscheinen im Lauf-Ergebnis; in keine Datei wird
  etwas zurueckgeschrieben.
- apply_changes=false (Dry-Run): plant Ziele, schreibt nichts.

## Planung von pdf-split

pdf-split kennt zwei AI-Schritte, beide einzeln abschaltbar:

- Trennstellen-Planung (plan_splits, Default true): ohne split_at schlaegt das
  LLM Trennstellen vor; ein angegebenes split_at gewinnt immer. plan_splits
  false ohne split_at ist ein Fehler (nicht: stille keine Trennung).
- Ohne explizite Titel heisst ein Teil
  `<Stamm>_pages_<Start>-<Ende>.pdf` (Seitenzahlen null-gepadded auf 2 Stellen,
  3 Stellen ab 100 Seiten). Explizite Titel gewinnen (`<Titel>.pdf`).
- Mit keep_original=true bleibt Kontext ueber das Original in .originals/pdf-split/.
- Ungueltige Vorschlaege werden als Rueckfrage gemeldet (parse_split_plan
  validiert gegen part_ranges), nie blind angewendet. Unsicher
  (confidence < 0.7 oder needs_input) => action "clarification" mit Frage und
  Vorschlag, ohne Schreibvorgang. Alles ein Dokument => action "no_split".
- Struktur: load-split-pages laedt und liest, der Workflow-Entrypoint plant
  und entscheidet (resolve_plan, reine Logik, testbar), split-file schreibt.

## Code-Konventionen

- Ein Workflow = ein Modul im jeweiligen Area-Package apps/worker/src/worker/workflows/<Area>/
  (heute: pdf/ - Orchestrator plus steps/; odf/ - steps/; http/ - steps/; email/ - steps/; banking/ - steps/), plus
  Tests in apps/worker/tests/<Area>/ (Dateinamen spiegeln den Workflow-Namen). Der Worker
  entdeckt das Workflows-Package rekursiv (discover_all_workflows_in_package auf
  worker.workflows in worker/entrypoints/worker.py), ein neues Area-Unterpackage braucht
  also keine Entrypoint-Aenderung.
- Gemeinsame Logik (Dateinamen-Bereinigung, Duplex-Interleaving, Vorder-/Rueckseiten-
  Erkennung, Scan-Namen-Behandlung, Nextcloud-Transfer, die Activities
  front-back-check und plan-split) liegt in worker/workflows/util/pdf_ops.py und wird
  importiert, nie dupliziert. Auch die Konstante MAX_CONCURRENT_OCR liegt nur dort.
- Die OCR-Pipeline (OCRmyPDF-Aufruf, Seitenrotation, Deskew, Pruefung der
  Textebene) liegt in worker/workflows/util/ocr.py und wird importiert, nie dupliziert.
  Rotate und Deskew sind Optionen eines einzigen ocrmypdf-Aufrufs; separate
  Durchlaeufe waeren Qualitaetsverlust ohne Nutzen.
- Repositorium heisst `mistralai-workflows`, Deployment `mistralai-workflows`; Workflow-Namen
  folgen dem Schema <Domae>-<Aktion> (pdf-scanner-processor,
  pdf-duplex-merge, pdf-merge, pdf-ocr, pdf-split, pdf-vision,
  pdf-compress).
- Orchestrator-Mechanik: die Step-Klassen liegen in der STEPS-Registry von
  pdf_scanner_processor.py; Child-Workflows werden per Name ueber
  workflows.workflow.execute_workflow mit stabilen Ausfuehrungs-IDs
  ({run}-{step}-{item}, run = uuid4 des Laufs, stabil beim Replay) gestartet,
  Datei-pro-Step-Kinder parallel via wait=False + asyncio.Semaphore. Weil
  Kinder per Workflow-Namen dispatchet werden, registrieren Tests Fake-Step-
  Klassen unter den Step-Namen im Test-Worker.
- Manage Deployments: kein eigenes Hochskalieren, Parallelitaet innerhalb eines
  Workers via asyncio.gather (MAX_CONCURRENT_OCR).

## Robustheit

- Lange Aktivitaeten (OCR, Download, Upload) senden alle 30 s einen Aktivitaets-Heartbeat (heartbeat_timeout 120 s) und haben retry_policy_max_attempts=2. Ein Worker-Neustart waehrend eines Laufs (Rollout, Crash) wird dadurch in unter zwei Minuten erkannt und die Aktivitaet neu versucht; ohne Heartbeat wuerde Temporal den Aufgabenverlust erst nach start_to_close_timeout (bis zu 45 min) bemerken und der Lauf stuende stumm still.
- worker/workflows/util/ocr.py loggt Start, Ende, Dauer und Fehler jedes OCR-Laufs in die Runtime-Logs; Fortschritt ist damit sichtbar, auch in Dry-Runs.
- keep_original=true-Versuche sind fortsetzbar: Existiert das Backup in .originals/pdf-ocr schon, aber die Zieldatei fehlt, wird ein frueher unterbrochener Lauf beim naechsten Start fortgesetzt, statt doppelt anzulegen (Resume greift nur, wenn keep_original explizit true war).

## Backup-Strategie

1. **Backup-Verantwortung liegt einmal beim Orchestrator.** pdf-scanner-processor parkt jeden Roh-Scan vor allem anderen unter `.originals/pdf-scanner-processor/` (unveraendert). Das ist das einzige automatische Backup im Scanner-Eingangs-Flow; es bewahrt den unbearbeiteten Ausgangszustand jeder Eingabe.
2. **Steps sichern nur auf explizites Opt-in.** Alle Steps haben standardmaessig `keep_original: false`: Sie ersetzen oder mischen an Ort und Stelle, und Zwischenstaende sind ueber die Nextcloud-Dateiversionierung abgedeckt. `keep_original: true` parkt das Original wie bisher unter `.originals/<Workflow>/`.
3. **Explizit gestartete Steps sind Experten-Aufrufe.** Ausserhalb des Orchestrators laufen Steps nur bei bewusstem Start (Studio, Chat, MCP); der Aufrufer entscheidet also selbst, ob er ein Backup moechte; der Default ist nein.
4. **`.originals` wird nie durchsucht, erneut verarbeitet oder komprimiert.**
5. **pdf-vision und pdf-merge haben konstruktionsbedingt kein Backup:** pdf-vision ersetzt die PDF nie (nur Sidecar-Txt + Metadaten-Flag), und pdf-merge behandelt seine Eingaben read-only (es legt eine neue Datei an) — es gibt also nichts zu sichern.

Wenn Backups angelegt werden, landen gesicherte Originale einheitlich unter `<Ordner>/.originals/<Workflow>/`. pdf-split parkt das Original direkt unter `.originals/pdf-split/<Name>` (kein Ordner pro Datei — ein Split hat genau eine Quelldatei; wiederholte Läufe erzeugen Zähler-Suffixe statt zu überschreiben); pdf-duplex-merge sichert die Paar-Quellen unter `.originals/pdf-duplex-merge/<Zielname>/` (FrontPages.pdf / BackPages_reversed.pdf); pdf-ocr verschiebt das Original nach `.originals/pdf-ocr/<Name>`; pdf-scanner-processor parkt vor jeder Änderung eine Kopie jedes Roh-Scans unter `.originals/pdf-scanner-processor/`. Vorteil: ein Ort zum Prüfen und Aufräumen („was darf irgendwann weg?“). Kein Workflow loescht jemals eine Datei.
