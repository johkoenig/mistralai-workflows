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
| Secrets | `scan_inbox_folder` gebunden als Umgebungsvariable `SCAN_INBOX_FOLDER`; optionale Umgebungsvariablen `MAX_CONCURRENT_OCR` (parallele OCR-/Scan-Aktivitäten, Default `2` — nur auf stärkerer Hardware auf 3-4 erhöhen, das ist der OOM-Schutz), `MAX_CONCURRENT_COMPRESS` (parallele Ghostscript-Aktivitäten von pdf-compress, Default `2`), `OCR_QUALITY_MIN_CONFIDENCE` (low_confidence-Schwelle der OCR-Quality-Heuristik, Default `0.6`), `PDF_VISION_MODEL` (Vision-Modell des pdf-vision-Steps, Default `mistral-small-latest`), `PDF_VISION_THRESHOLD` (Default `0.6`), `MAX_VISION_PAGES` (Seiten-Cap pro Vision-Pass, Default `8`), `MAX_DOWNLOAD_BYTES` (Download-Cap je Datei, Default 500 MiB), `MAX_PAGES` (Seiten-Cap je geparster PDF, Default `2000`), `MAX_TOTAL_TEXT_CHARS` (Text-Cap je PDF, Default 20 Mio. Zeichen), `PDF_PARSE_TIMEOUT_S` (Parse-Deadline je Datei, Default `120` s); `file_connector_names` gebunden als `FILE_CONNECTOR_NAMES` (Komma-Liste der Connector-Namen, z. B. `<Dein-Connector-Name>`; Default `nextcloud`) ; optional `FILE_CONNECTOR_URL_HOSTS` (Komma-Liste der erlaubten Hosts fuer die Download-/Upload-URLs des Connectors; leer = nur https-Schema Pflicht, Host unbeschraenkt) |

Das Worker-Image installiert systemseitig `ghostscript`, `tesseract-ocr` mit den Sprachpaketen `deu` und `eng` sowie `osd`, `jbig2dec` und `libreoffice-writer` für die ODF-zu-PDF-Konvertierung (Paketliste: `deploy/docker/worker-packages/workflows.txt`). Basis-Images und Build-Frontend sind im Dockerfile digest-gepinnt; Dependabot hält die Digests aktuell.

Erkennung nach jedem Start: der Worker registriert automatisch alle Workflow-Module aus `apps/worker/src/worker/workflows/` (rekursiv, inklusive der Area-Unterpackages `pdf/`, `odf/`, deren `steps/` und des gemeinsamen `util/`) per `discover_all_workflows_in_package("worker.workflows")`. Im Normalbetrieb müssen alle Workflows aus der [WORKFLOWS.md](WORKFLOWS.de.md) (`pdf-scanner-processor`, die `pdf-*`-Steps, `odf-text-to-pdf`) und alle Activities in den Logs auftauchen, ohne OOM- oder Importfehler.

## Qualitaets-Gates (CI)

[`.github/workflows/ci.yml`](.github/workflows/ci.yml) ist das einzige Gate. Es läuft auf jeden Pull-Request und jeden Push auf `main`, und jede Prüfung ist **blockierend**: `uv sync --all-packages --frozen`, ruff lint, ruff format, semgrep (Fähigkeits-Regeln für Workflows), striktes mypy, die Test-Suiten worker/cli/utils sowie eine Coverage-Untergrenze von **75 %** für den Worker (`--cov-fail-under=75`; aktuelles Niveau etwa 76 %, bewusst nach oben zu schrauben). Tool-Versionen sind im Workflow gepinnt (ruff 0.17.6, mypy 2.4.1, semgrep 1.176.0), damit Läufe reproduzierbar sind. Das Ergebnis jeder Stufe landet als genau ein PR-Kommentar (Marker `<!--ci-quality-report-->`) und auf main in der Job-Summary.

## Update-Prozess

1. Branch vom `main` anlegen, Änderungen pushen (Code samt Tests, Doku mitpflegen).
2. Pull-Request erstellen; das CI-Gate muss vor dem Merge grün sein - auch bei selbst-approved PRs (AGENTS.md). Nach `main` mergen.
3. Deployment neu starten mit dem Merge-Commit-SHA (Parameter wie oben).
4. Auf Bereitschaft warten, dann Worker-Logs prüfen: alle Activities registriert, keine Fehler.
5. Verifikationslauf: empfohlen ein Dry-Run (`apply_changes: false`) auf einem echten Dokument; danach erst ein echter Lauf.

## Releases und SBOM

Das Taggen selbst ist in AGENTS.md definiert (annotierter Tag `vX.Y.Z` auf dem Merge-Commit). Die Release-Pipeline ist vollständig automatisiert (Issue #95) und event-getrieben in drei Stufen:

1. **Starten**: `.github/workflows/release.yml` per `workflow_dispatch` (Run workflow; Inputs optional: `bump` default `auto`). Der Guard `main_ci_green` gilt immer und ist nicht überschreibbar: Läuft der neueste CI-Lauf auf `main` noch, **wartet** der Guard auf ihn (bis zu 10 Min, `MAX_CI_WAIT_S`) und released nur bei grün — direkt nach einem Merge dispatchen ist also ok; eine rote main-CI blockt weiterhin. `force=true` überschreibt nur den monatlichen Cadence-Guard (Hotfixes/Security-Releases außerhalb der 30-Tage-Cadence). Job `prepare` führt die Guards aus (monatliche Cadence: letzter Tag mindestens 30 Tage alt; `Unreleased`-Abschnitt von `CHANGELOG.md` nicht leer; letzter `ci.yml`- Lauf auf `main` grün; berechneter Tag existiert noch nicht; Secret `RELEASE_TOKEN` vorhanden), ermittelt die nächste Version aus den gemergten PR-Titeln seit dem letzten Tag (`feat:*` -> minor, `breaking` -> major, sonst patch), führt `.github/scripts/prepare_release.py` aus (Version in allen 5 pyprojects - Root + 4 Members - plus Changelog-Rollover), erzwingt eine Diff-Whitelist (nur die 6 Release-Dateien dürfen sich ändern) und öffnet den Release-PR: Branch `release/vX.Y.Z`, Live-PR mit Label `release`, Body mit den gemergten PRs und dem neuen Changelog-Abschnitt. Auto-Merge wird von `pr-enable-autocomplete.yaml` eingereiht.
2. **Approven**: der Release-PR ist das einzige menschliche Gate neben dem Start (das main-Ruleset verlangt zusätzlich grüne CI + CodeQL). Job `tag` feuert auf dem gemergten PR und pusht den annotierten Tag `vX.Y.Z` über das Repo-Secret `RELEASE_TOKEN` (einmalige Einrichtung: Fine-Grained-PAT des Repo-Owners mit `Contents: write` und `Workflows: read and write` auf dieses Repo (die Workflows-Berechtigung ist Pflicht, weil ein Tag-Push, der auf Commits mit `.github/workflows/`-Dateien zeigt, sonst mit GH013 abgelehnt wird), als Repo-Secret `RELEASE_TOKEN` hinterlegt; wird als `http.extraHeader` übergeben, nie in der URL), weil das Tag-Ruleset dem Standard-`GITHUB_TOKEN` das Erstellen von Tags verbietet.
Berechtigungsmodell (bewusst Least-Privilege): Die Repo-Einstellung Settings → Actions → „Allow GitHub Actions to create and approve pull requests“ bleibt **aus**, damit Workflows niemals PRs erstellen oder approven können. Der Release-PR wird deshalb von `RELEASE_TOKEN` erstellt (PAT-Berechtigungen: `Metadata: read`, `Contents: write`, `Workflows: read and write`, `Pull requests: write`, `Issues: write`); auch der Tag-Push nutzt `RELEASE_TOKEN`, weil das Tag-Ruleset `GITHUB_TOKEN` blockt. Alles andere — Release-Branch-Push, GitHub-Release + SBOM-Asset, Bump-Commit auf `main`, Milestone-Schließung — nutzt das ephemere `GITHUB_TOKEN` des jeweiligen Jobs (`contents: write` bzw. `issues: write`). Alternative, falls dir die Einstellung lieber ist als PAT-Scopes: Checkbox aktivieren und `prepare` lässt den PR mit `GITHUB_TOKEN` erstellen (Job-Berechtigung `pull-requests: write`).

3. `.github/workflows/post_release.yaml` läuft beim Tag-Push `v*.*.*`: Job `sbom` legt das GitHub-Release mit generierten Notes an und hängt `sbom.spdx.json` an (SPDX-JSON via gepinntem, sha256-verifiziertem syft; die Python-Lock `uv.lock` wird von syfts Python-Kataloger erfasst, JS-Abhängigkeiten aus `bun.lock`, soweit unterstützt); Job `bump` pusht den Commit „Bump to Next Version“ auf `main` (`.github/scripts/bump_unreleased.py`, idempotent); Job `milestone` schließt den Milestone, der wie der Tag ohne `v` heißt (z. B. `0.5.1`), und hängt noch offene Issues an die Release-Notes; Job `health` prüft annotierten Tag, Release + SBOM-Asset, Bump-Commit auf main und geschlossenen Milestone und schlägt bei jeder Lücke laut fehl.

Manuelle Schritte pro Release: Pipeline starten, Release-PR approven — sonst nichts. Falls eine Stufe fehlschlägt: Workflow-Run erneut starten (jede Stufe ist idempotent: vorhandener Tag bzw. offener Release-PR wird erkannt und übersprungen). Falls der `tag`-Job fehlschlug, nachdem der Release-PR bereits gemerged ist (und der Bug inzwischen gefixt wurde), nur den Tag-Job erneut laufen lassen: Workflow „Release pipeline“ dispatchen mit `retag_pr=<PR-Nummer>` (z. B. `retag_pr=111`) — `prepare` wird übersprungen, nur `tag` läuft für diesen PR, danach feuert post-release wie gewohnt. Hotfix/Security-Release: Branch `hotfix/vX.Y.(Z+1)` vom Tag, PR mit Label `release`, oder Dispatch mit `force=true` + `bump=patch`; Rollback ist immer ein neues Patch-Release — Tags sind per Tag-Ruleset gelockt und werden nie umgeschrieben. Das Worker-Image selbst wird in der CI gescannt (Trivy-Gate); ein Image-SBOM an Releases anzuhängen ist ein möglicher Folgepunkt. Signieren/Provenance-Attestierung des SBOM ist vorerst außer Scope.

## Logs

- Runtime-Logs im Studio (Deployment → Logs) bzw. per MCP `get_workflow_deployment_logs`.
- `worker/workflows/util/ocr.py` protokolliert Start, Ende, Dauer und Fehler jedes OCR-Laufs; Fortschritt langer Läufe ist dort sichtbar.
- Heartbeats (alle 30 s bei OCR/Download/Upload) erkennen Worker-Abstürze binnen 2 Minuten und lösen Activity-Wiederholungen aus (je Activity 2 Versuche).

## Konventionen im Betrieb

- **Dry-Run zuerst**: neue oder geänderte Workflows immer zuerst mit `apply_changes: false` gegen ein echtes Dokument prüfen.
- **Manuelle Starts nur**: kein Zeitplan, kein Webhook; Begründung in ARCHITECTURE.md. Sperrige Verarbeitung erst nach vollständigem Scanvorgang.
- **Backup-Strategie** (Regeln: siehe ARCHITECTURE.md "Backup-Strategie"): der Orchestrator parkt jeden Roh-Scan unter `.originals/pdf-scanner-processor/` - das einzige automatische Backup im Scanner-Eingangs-Flow. Step-Workflows sichern nur auf explizites Opt-in (`keep_original: true`, Standard `false`; alternierendes Mischen legt dann einen Unterordner `<Zielname>/` an, die uebrigen Steps parken die Datei direkt); Zwischenstaende sind ueber die Nextcloud-Dateiversionierung abgedeckt. `.originals` wird von Hand aufgeraeumt, sobald die Ergebnisse geprueft sind; die Workflows loeschen nie.

## Bekannte Einschränkungen

- **Kein Verschieben zwischen Team-Speichern**: Der Nextcloud-Connector unterstützt `files_move` nur innerhalb eines Dateibereichs. Dateien, die aus dem Scanner-Eingang (`<Scanner-Eingang>`) in einen anderen Bereich (`<Zielordner>`) einsortiert werden sollen, werden per `files_copy` übernommen; die Originale im Scanner-Eingang sind danach von Hand zu löschen. Ein späterer Arbeitsschritt (eine Erweiterung von pdf-scanner-processor) kann das Einsortieren im Worker direkt übernehmen.
- **Kein Löschen über den Connector**: `files_delete` existiert nicht. Was endgültig entfernt werden muss (dublette Teile, verbrauchte Originale), räumt der Nutzer von Hand.
- **OCR-Limits**: `ocrmypdf -j 1` je Datei und `MAX_CONCURRENT_OCR = 2` parallel (Speicherschutz der Managed-Instanz); pro pdf-ocr-Lauf maximal 200 Dateien. Große Konvolute besser lokal verarbeiten.
- **Komprimierungs-Limits**: Ghostscript je Datei mit `MAX_CONCURRENT_COMPRESS = 2` parallel; pro pdf-compress-Lauf maximal 200 Dateien. Harte Regel: kein Bild wird von irgendeinem Profil unter 300 dpi heruntergerechnet (OCR-sichere Grenze).
- **Eingabe-Limits je Datei** (Issue #87): Downloads sind auf `MAX_DOWNLOAD_BYTES` (Default 500 MiB) begrenzt, das Parsen auf `MAX_PAGES` (2000) Seiten, `MAX_TOTAL_TEXT_CHARS` (20 Mio. Zeichen) extrahierten Text und eine Deadline von `PDF_PARSE_TIMEOUT_S` (120 s); ueberlimitierte Dateien werden als `error` je Datei gemeldet, statt den Worker zu blockieren oder per OOM zu killen.
- **OCR bei handschriftlichen Inhalten** (z. B. handschriftliche Nummern auf Belegen) ist unzuverlässig; im Orchestrator fängt der Vision-Fallback (Schritt 2.6) solche Fälle ab.
