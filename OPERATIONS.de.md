> Sprache: Deutsch · [English version](OPERATIONS.md)

# Betrieb (Operations)

Deployment und Betriebsregeln für `mistralai-workflows`. Bedienung der Workflows: [README.md](README.de.md) und [WORKFLOWS.md](WORKFLOWS.de.md); Architektur: [ARCHITECTURE.md](ARCHITECTURE.de.md).

## Deployment

Ein Repository, ein Managed Deployment. Konkret gerundete Parameter des Deployments `mistralai-workflows`:

| Parameter | Wert |
|---|---|
| Deployment-Name | `mistralai-workflows` |
| GitHub-Repository | `https://github.com/johkoenig/mistralai-workflows` |
| Build-Context | `.` |
| Dockerfile | `deploy/docker/Dockerfile.worker` |
| Hardened | `true` (Pflicht, weil alle Workflows `on_behalf_of=True` nutzen) |
| Secrets | `scan_inbox_folder` gebunden als Umgebungsvariable `SCAN_INBOX_FOLDER`; optionale Umgebungsvariablen `MAX_CONCURRENT_OCR` (parallele OCR-/Scan-Aktivitäten, Default `2` — nur auf stärkerer Hardware auf 3-4 erhöhen, das ist der OOM-Schutz), `MAX_CONCURRENT_COMPRESS` (parallele Ghostscript-Aktivitäten von pdf-compress, Default `2`), `OCR_QUALITY_MIN_CONFIDENCE` (low_confidence-Schwelle der OCR-Quality-Heuristik, Default `0.6`), `PDF_VISION_MODEL` (Vision-Modell des pdf-vision-Steps, Default `mistral-small-latest`), `PDF_VISION_THRESHOLD` (Default `0.6`), `MAX_VISION_PAGES` (Seiten-Cap pro Vision-Pass, Default `8`), `MAX_DOWNLOAD_BYTES` (Download-Cap je Datei, Default 500 MiB), `MAX_PAGES` (Seiten-Cap je geparster PDF, Default `2000`), `MAX_TOTAL_TEXT_CHARS` (Text-Cap je PDF, Default 20 Mio. Zeichen), `PDF_PARSE_TIMEOUT_S` (Parse-Deadline je Datei, Default `120` s); `file_connector_names` gebunden als `FILE_CONNECTOR_NAMES` (Komma-Liste der Connector-Namen, z. B. `<Dein-Connector-Name>`; Default `nextcloud`) |; optional `FILE_CONNECTOR_URL_HOSTS` (Komma-Liste der erlaubten Hosts fuer die Download-/Upload-URLs des Connectors; leer = nur https-Schema Pflicht, Host unbeschraenkt) |

Das Worker-Image installiert systemseitig `ghostscript`, `tesseract-ocr-all` und `jbig2dec` (Paketliste: `deploy/docker/worker-packages/workflows.txt`).

Erkennung nach jedem Start: der Worker registriert automatisch alle Workflow-Module aus `apps/worker/src/worker/workflows/` (rekursiv, inklusive `workflows/steps/`) per `discover_all_workflows_in_package`. Im Normalbetrieb müssen die vier Workflows `pdf-scanner-processor`, `pdf-ocr`, `pdf-alternating-merge`, `pdf-split` und alle Activities aus der [WORKFLOWS.md](WORKFLOWS.de.md) in den Logs auftauchen, ohne OOM- oder Importfehler.

## Qualitaets-Gates (CI)

[`.github/workflows/ci.yml`](.github/workflows/ci.yml) ist das einzige Gate. Es läuft auf jeden Pull-Request und jeden Push auf `main`, und jede Prüfung ist **blockierend**: `uv sync --all-packages --frozen`, ruff lint, ruff format, semgrep (Fähigkeits-Regeln für Workflows), striktes mypy, die Test-Suiten worker/cli/utils sowie eine Coverage-Untergrenze von **55 %** für den Worker (`--cov-fail-under=55`; aktuelles Niveau 58 %, bewusst nach oben zu schrauben). Tool-Versionen sind im Workflow gepinnt (ruff 0.17.6, mypy 2.4.1, semgrep 1.176.0), damit Läufe reproduzierbar sind. Das Ergebnis jeder Stufe landet als genau ein PR-Kommentar (Marker `<!--ci-quality-report-->`) und auf main in der Job-Summary.

## Update-Prozess

1. Branch vom `main` anlegen, Änderungen pushen (Code samt Tests, Doku mitpflegen).
2. Pull-Request erstellen; das CI-Gate muss vor dem Merge grün sein - auch bei selbst-approved PRs (AGENTS.md). Nach `main` mergen.
3. Deployment neu starten mit dem Merge-Commit-SHA (Parameter wie oben).
4. Auf Bereitschaft warten, dann Worker-Logs prüfen: alle Activities registriert, keine Fehler.
5. Verifikationslauf: empfohlen ein Dry-Run (`apply_changes: false`) auf einem echten Dokument; danach erst ein echter Lauf.

## Releases und SBOM

Das Taggen selbst ist in AGENTS.md definiert (annotierter Tag `vX.Y.Z` auf dem Merge-Commit). Die Release-Pipeline ist automatisiert (Issue #78): `.github/workflows/release.yml` per `workflow_dispatch` starten (Run workflow). Sie ermittelt die nächste Version aus den gemergten PR-Titeln seit dem letzten Tag, eröffnet den Release-PR (`release/vX.Y.Z`, Versions-Bump + Changelog via `.github/scripts/prepare_release.py`), wartet auf deine Approval + Auto-Merge und pusht dann den annotierten Tag selbst. Cadence: monatlich — die Pipeline läuft nur, wenn der letzte Tag mindestens 30 Tage alt ist und seitdem mindestens ein PR gemerged ist (Override über den `force`-Input). Das Tag-Pushen braucht das Repo-Secret `RELEASE_TOKEN` (einmalige Einrichtung: Fine-Grained-PAT des Repo-Owners mit `Contents: write` auf dieses Repo, als Repo-Secret `RELEASE_TOKEN` hinterlegt), weil das Tag-Ruleset dem Standard-`GITHUB_TOKEN` das Erstellen von Tags verbietet. Manuelle Schritte pro Release: Pipeline starten, Release-PR approven — sonst nichts. Zusätzlich läuft [`.github/workflows/post_release.yaml`](.github/workflows/post_release.yaml) bei jedem Tag-Push passend zu `v*.*.*` und erledigt die gesamte Nacharbeit nach dem Merge automatisch: Job `sbom` erzeugt ein SPDX-JSON-SBOM des Quellbaums mit gepinntem syft-Release-Binary (die Python-Lock `uv.lock` wird von syfts Python-Kataloger erfasst; JS-Abhängigkeiten aus `bun.lock`, soweit unterstützt) und hängt es als `sbom.spdx.json` an das GitHub-Release an - das Release wird mit generierten Notes angelegt, falls es noch nicht existiert; Job `bump` pusht den Commit „Bump to Next Version“ auf `main` (`.github/scripts/bump_unreleased.py` legt den leeren Unreleased-Abschnitt in beiden Changelogs neu an; idempotent, Direkt-Push laut main-Ruleset erlaubt). Falls der Workflow fehlschlägt, beide Schritte manuell ausführen. Das Worker-Image selbst wird in der CI gescannt (Trivy-Gate); ein Image-SBOM an Releases anzuhängen ist ein möglicher Folgepunkt. Signieren/Provenance-Attestierung des SBOM ist vorerst außer Scope.

## Logs

- Runtime-Logs im Studio (Deployment → Logs) bzw. per MCP `get_workflow_deployment_logs`.
- `worker/ocr.py` protokolliert Start, Ende, Dauer und Fehler jedes OCR-Laufs; Fortschritt langer Läufe ist dort sichtbar.
- Heartbeats (alle 30 s bei OCR/Download/Upload) erkennen Worker-Abstürze binnen 2 Minuten und lösen Activity-Wiederholungen aus (je Activity 2 Versuche).

## Konventionen im Betrieb

- **Dry-Run zuerst**: neue oder geänderte Workflows immer zuerst mit `apply_changes: false` gegen ein echtes Dokument prüfen.
- **Manuelle Starts nur**: kein Zeitplan, kein Webhook; Begründung in ARCHITECTURE.md. Sperrige Verarbeitung erst nach vollständigem Scanvorgang.
- **Backup-Strategie** (Regeln: siehe ARCHITECTURE.md "Backup-Strategie"): der Orchestrator parkt jeden Roh-Scan unter `.originals/pdf-scanner-processor/` - das einzige automatische Backup im Scanner-Eingangs-Flow. Step-Workflows sichern nur auf explizites Opt-in (`keep_original: true`, Standard `false`; alternierendes Mischen legt dann einen Unterordner `<Zielname>/` an, die uebrigen Steps parken die Datei direkt); Zwischenstaende sind ueber die Nextcloud-Dateiversionierung abgedeckt. `.originals` wird von Hand aufgeraeumt, sobald die Ergebnisse geprueft sind; die Workflows loeschen nie.

## Benennungsregeln (AGENTS.md)

Ordnerspezifische Benennungsregeln liegen als `AGENTS.md` im jeweiligen Ordner oder einem Elternordner — die nächstliegende gewinnt (z. B. eine AGENTS.md im Scanner-Eingang oder darüber). Nur die standalone-KI-Benennungsschritte (`pdf-alternating-merge` ohne expliziten `title`, `pdf-split` mit `name_parts: true`) laden sie über die Activity `load-naming-rules` (max. 4000 Zeichen) und geben sie dem Modell mit Vorrang vor dem Basis-Prompt. Der Orchestrator `pdf-scanner-processor` benennt deterministisch (Originalname + Suffix ` processed`) und lädt keine Ordner-AGENTS.md in einen Prompt — das war eine Prompt-Injection-Lücke (Issue #88). AGENTS.md-Inhalt ist privat — er wird weder in diesem Repository noch in dessen Doku gespiegelt. Änderungen an der AGENTS.md wirken ohne Redeploy ab dem nächsten Lauf des standalone-Schritts.

## Bekannte Einschränkungen

- **Kein Verschieben zwischen Team-Speichern**: Der Nextcloud-Connector unterstützt `files_move` nur innerhalb eines Dateibereichs. Dateien, die aus dem Scanner-Eingang (`<Scanner-Eingang>`) in einen anderen Bereich (`<Zielordner>`) einsortiert werden sollen, werden per `files_copy` übernommen; die Originale im Scanner-Eingang sind danach von Hand zu löschen. Ein späterer Arbeitsschritt (eine Erweiterung von pdf-scanner-processor) kann das Einsortieren im Worker direkt übernehmen.
- **Kein Löschen über den Connector**: `files_delete` existiert nicht. Was endgültig entfernt werden muss (dublette Teile, verbrauchte Originale), räumt der Nutzer von Hand.
- **OCR-Limits**: `ocrmypdf -j 1` je Datei und `MAX_CONCURRENT_OCR = 2` parallel (Speicherschutz der Managed-Instanz); pro pdf-ocr-Lauf maximal 200 Dateien. Große Konvolute besser lokal verarbeiten.
- **Komprimierungs-Limits**: Ghostscript je Datei mit `MAX_CONCURRENT_COMPRESS = 2` parallel; pro pdf-compress-Lauf maximal 200 Dateien. Harte Regel: kein Bild wird von irgendeinem Profil unter 300 dpi heruntergerechnet (OCR-sichere Grenze).
- **Eingabe-Limits je Datei** (Issue #87): Downloads sind auf `MAX_DOWNLOAD_BYTES` (Default 500 MiB) begrenzt, das Parsen auf `MAX_PAGES` (2000) Seiten, `MAX_TOTAL_TEXT_CHARS` (20 Mio. Zeichen) extrahierten Text und eine Deadline von `PDF_PARSE_TIMEOUT_S` (120 s); ueberlimitierte Dateien werden als `error` je Datei gemeldet, statt den Worker zu blockieren oder per OOM zu killen.
- **OCR bei handschriftlichen Inhalten** (z. B. handschriftliche Nummern auf Belegen) ist unzuverlässig; im Orchestrator fängt der Vision-Fallback (Schritt 2.6) solche Fälle ab.
