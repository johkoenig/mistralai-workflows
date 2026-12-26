<!-- SPDX-License-Identifier: AGPL-3.0-only -->

<!-- SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors -->

# Betrieb (Operations)

> Sprache: Deutsch · [English version](OPERATIONS.md)

Deployment und Betriebsregeln für `mistralai-workflows`. Bedienung der Workflows: [README.md](README.de.md) und [WORKFLOWS.md](WORKFLOWS.de.md); Architektur:
[ARCHITECTURE.md](ARCHITECTURE.de.md).

## Deployment

Ein Repository, ein Managed Deployment. Konkret gerundete Parameter des Deployments `mistralai-workflows`:

| Parameter         | Wert                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              |
|-----------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Deployment-Name   | `mistralai-workflows`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             |
| GitHub-Repository | `https://github.com/johkoenig/mistralai-workflows`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                |
| Build-Context     | `.`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| Dockerfile        | `deploy/docker/Dockerfile.worker`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| Hardened          | `true` (Pflicht, weil alle Workflows `on_behalf_of=True` nutzen)                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| Secrets           | `file_connectors_nextcloud_mcp` gebunden als Umgebungsvariable `FILE_CONNECTORS_NEXTCLOUD_MCP` (Liste (Komma, Semikolon oder Leerzeichen) der Connector-Namen, z. B. `<Dein-Connector-Name>`; die Connectors müssen die Datei-Tool-Schnittstelle von MCP for Cloud (mcp-for-nextcloud) implementieren - Nextcloud App Store: [mcp-for-nextcloud](https://apps.nextcloud.com/apps/mcp), Version >= 1.0.0; kein Default: nicht gesetzt oder leer bedeutet, dass kein Datei-Connector eingebunden ist und jeder Datei-Workflow an seiner ersten Datei-Operation deterministisch fehlschlägt und dabei die Variable nennt); optionale Umgebungsvariablen `MAX_CONCURRENT_OCR` (parallele OCR-/Scan-Aktivitäten, Default `2` — nur auf stärkerer Hardware auf 3-4 erhöhen, das ist der OOM-Schutz), `MAX_CONCURRENT_COMPRESS` (parallele Ghostscript-Aktivitäten von pdf-compress, Default `2`), `OCR_QUALITY_MIN_CONFIDENCE` (low_confidence-Schwelle der OCR-Quality-Heuristik, Default `0.6`), `PDF_VISION_MODEL` (Vision-Modell des pdf-vision-Steps, Default `mistral-small-latest`), `PDF_VISION_THRESHOLD` (Default `0.6`), `MAX_VISION_PAGES` (Seiten-Cap pro Vision-Pass, Default `8`), `MAX_DOWNLOAD_BYTES` (Download-Cap je Datei, Default 500 MiB), `MAX_PAGES` (Seiten-Cap je geparster PDF, Default `2000`), `MAX_TOTAL_TEXT_CHARS` (Text-Cap je PDF, Default 20 Mio. Zeichen), `PDF_PARSE_TIMEOUT_S` (Parse-Deadline je Datei, Default `120` s); optional `FILE_CONNECTOR_URL_HOSTS` (Liste (Komma, Semikolon oder Leerzeichen) der erlaubten Hosts fuer die Download-/Upload-URLs des Connectors; leer = nur https-Schema Pflicht, Host unbeschraenkt) |

Das Worker-Image installiert systemseitig `ghostscript`, `tesseract-ocr` mit den Sprachpaketen `deu` und `eng` sowie `osd`, `jbig2dec` und `libreoffice-writer`
für die ODF-zu-PDF-Konvertierung (Paketliste: `deploy/docker/worker-packages/workflows.txt`). Zur Schriftarten-Abdeckung bei ODF-zu-PDF (#197) installiert das
Image außerdem die freien Tier-1-Schriftpakete (Liberation, Carlito, Caladea, DejaVu, URW base35) sowie Selawik über einen sha256-gepinnten Download
(`deploy/docker/worker-packages/install-fonts.sh`); das Build-Flag `ACCEPT_MS_CORE_FONTS_EULA` (Default `false`, fail-closed) installiert zusätzlich die MS Core
Fonts über `ttf-mscorefonts-installer`. Das Setzen auf `true` ist die eigene Erklärung des Operators, der das Image baut, dass er die MS-Core-Fonts-EULA
([MS-Core-Fonts-EULA](https://corefonts.sourceforge.net/eula.htm)) persönlich akzeptiert und für deren Bedingungen haftet — insbesondere keine gewinnorientierte
oder produktbezogene Weitergabe der Schriftarten oder eines sie enthaltenden Images und keine Änderung außer der Dokument-Subsetting; Flag-aktivierte Images
sind privat für dieses Deployment und dürfen nie in eine öffentliche Registry gepusht werden. Basis-Images und Build-Frontend sind im Dockerfile digest-gepinnt;
Dependabot hält die Digests aktuell.

**Aktivieren des Flags auf einem verwalteten Deployment (Mistral Studio)** — das Build-Flag kann nicht direkt am Deployment gesetzt werden, zuerst ist ein
Workspace-Secret nötig:

1. Legen Sie das Secret im Secret Manager von Mistral Studio an. Secret-Namen sind dort per Design kleingeschrieben, z. B. `accept_ms_core_fonts_eula`, mit dem
   Wert `true` (der Wert wird 1:1 an den Build durchgereicht; alles außer `true` hält den Build fail-closed).
2. Binden Sie es am Deployment als Umgebungsvariable / Dockerfile-Build-Arg `ACCEPT_MS_CORE_FONTS_EULA` (großgeschrieben, passend zum `ARG` in
   `deploy/docker/Dockerfile.worker`). Die Deploy-API stellt ein gebundenes Workspace-Secret unter diesem Namen sowohl als Env-Variable als auch als Build-Arg
   bereit.
3. Beachten Sie die Schreibweisungs-Konvention: **Secret-Manager-Namen sind kleingeschrieben, Deployment-Binding-Namen großgeschrieben**. Ein Verweis auf einen
   nicht existierenden Secret-Namen lässt den Deploy-Aufruf mit HTTP 424 fehlschlagen, bevor ein Build startet.
4. Ein erneutes Deployment ohne die Bindung fällt stillschweigend auf den Default `false` zurück (fail-closed) — und das Flag-aktivierte Image bleibt privat für
   dieses Deployment, wie oben ausgeführt.

Erkennung nach jedem Start: der Worker registriert automatisch alle Workflow-Module aus `apps/worker/src/worker/workflows/` (rekursiv, inklusive der
Area-Unterpackages (in [ARCHITECTURE.de.md](ARCHITECTURE.de.md) gelistet), deren `steps/` und des gemeinsamen `util/`) per
`discover_all_workflows_in_package("worker.workflows")`. Im Normalbetrieb müssen alle Workflows aus der [WORKFLOWS.de.md](WORKFLOWS.de.md) (`email-smtp-send`,
`http-request`, die `odf-*`- und `pdf-*`-Steps) und alle Activities in den Logs auftauchen, ohne OOM- oder Importfehler. Ausnahme: der profilbasierte Step ist
nur registriert, wenn mindestens eines seiner Profile vollständig konfiguriert ist (fail-closed): `email-smtp-send` braucht ein komplettes
`EMAIL__<PROFILE>__*`-Mail-Profil. Ohne ein solches Profil fehlt der Step planmäßig in den Logs, unvollständige Profile werden beim Start mit Grund
protokolliert.

## Qualitaets-Gates (CI)

[`.github/workflows/ci.yml`](.github/workflows/ci.yml) (Produktiv-Pipeline) und [`.github/workflows/eg.yml`](.github/workflows/eg.yml)
(Engineering-Guidelines-Pipeline) sind die zwei vollständigen Pipelines.
[`.github/workflows/eg-pr-metadata.yml`](.github/workflows/eg-pr-metadata.yml) ist das dedizierte PR-Metadaten-Gate,
und [`.github/workflows/eg-issue-metadata.yaml`](.github/workflows/eg-issue-metadata.yaml) unterstützt die Issue-Triage ohne Fehler.
Die vollständigen Pipelines laufen auf jeden Pull-Request und jeden Push auf `main`; der Metadaten-Workflow läuft auf Pull-Request-Metadaten-Events,
und jede required Prüfung ist **blockierend**:
`uv sync --all-packages --frozen`, ruff lint, ruff format, semgrep (Fähigkeits-Regeln für Workflows), striktes mypy, die Test-Suiten worker/cli/utils sowie eine
Coverage-Untergrenze von **80 %** für den Worker (einzige Quelle: `COVERAGE_FLOOR` in `.github/workflows/ci.yml`; nur bewusst weiter schrauben). Tool-Versionen
sind im Workflow gepinnt (ruff 0.17.6, mypy 2.4.1, semgrep 1.176.0), damit Läufe reproduzierbar sind. Die Aggregate-Jobs `ci-gate` (ci.yml), `eg` (eg.yml) und
`DEV-50: metadata checks are green before merge` (eg-pr-metadata.yml) sind die erforderlichen Status-Checks auf `main` und `release/*` (siehe [RELEASE.md](RELEASE.md));
jeder schlägt fehl, wenn irgendein anderer Job seines Workflows nicht grün ist, sodass ein rotes oder fehlendes Gate den Merge von allein blockiert,
und das Ergebnis je Job ist in den Actions-Check-Runs sichtbar.

## Update-Prozess

1. Branch vom `main` anlegen, Änderungen pushen (Code samt Tests, Doku mitpflegen).
2. Pull-Request erstellen; das CI-Gate muss vor dem Merge grün sein - auch bei selbst-approved PRs (AGENTS.md). Nach `main` mergen.
3. Deployment neu starten mit dem Merge-Commit-SHA (Parameter wie oben).
4. **Registry-Sync (verpflichtend):** die `WORKFLOW_META` (`display_name`, `description`) aller Workflow-Module dieses Commits per Update-Workflow-API
   eintragen. Niemals Metadaten manuell in Studio editieren; die Module sind die einzige Quelle (AGENTS.md, Issue #151).
5. **Registry-Abgleich (verpflichtend):** jeden registrierten Workflow archivieren, der im Code dieses Commits nicht mehr existiert — keine feste Liste,
   Registrierungen gegen die Module vergleichen; Deployments stoppen, die nur archivierte Namen bedienen.
6. Auf Bereitschaft warten, dann Worker-Logs prüfen: alle Activities registriert, keine Fehler.
7. Verifikationslauf: empfohlen ein Dry-Run (`apply_changes: false`) auf einem echten Dokument; danach erst ein echter Lauf.

## Releases und SBOM

Der Release-Flow v2 (Issue #95) ist vollständig automatisiert und event-getrieben; die normative Beschreibung ist [RELEASE.md](RELEASE.md) (deutsch:
[RELEASE.de.md](RELEASE.de.md)).

Kurzfassung: Workflow **release-invoke** starten (`workflow_dispatch`; `bump` default `auto`). Er prüft die Guards (Commits auf main seit dem letzten Bump,
neueste main-CI grün - wartet, solange sie läuft, berechneter Tag existiert noch nicht, `RELEASE_TOKEN` vorhanden), ermittelt vX.Y.Z aus den gemergten PR-Titeln
seit dem letzten Tag und legt an: `release/vX.Y.Z` (Commit 1: Changelog `[X.Y.Z]` + 5 pyprojects `X.Y.Zrc1`), `maint/finalize-vX.Y.Z` (Commit 2: finale Version)
mit PR #A in den Release-Branch sowie `maint/bump-to-vX.Y.Z` (Commit 3: nächste `.dev0`-Version + frischer Unreleased) mit PR #B nach main. Beide PRs approven -
Auto-Merge wird automatisch eingereiht (`pr-enable-autocomplete.yaml` deckt main und `release/*`-Bases ab); die einzigen manuellen Schritte sind Pipeline
starten und die zwei PRs genehmigen.

Das Mergen von PR #A pusht den Commit mit der finalen Version auf `release/*` und triggert **release-finalize**: annotierter Tag `vX.Y.Z` über das Repo-Secret
`RELEASE_TOKEN` (einmalige Einrichtung: Fine-Grained-PAT des Repo-Owners mit `Contents: write`, `Pull requests: write`, `Issues: write`, `Metadata: read` und
`Workflows: read and write` - die Workflows-Berechtigung ist Pflicht, weil Tag-Pushes auf Commits mit `.github/workflows/`-Dateien sonst mit GH013 abgelehnt
werden; Übergabe als `http.extraHeader`, nie in der URL; das Tag-Ruleset blockt `GITHUB_TOKEN`), GitHub-Release mit dem `sbom.spdx.json`-Asset (gepinntes,
sha256-verifiziertes syft) in **demselben** Release-Create-Aufruf - immutable Releases verweigern spätere Uploads - sowie Milestone-Schließung und Health-Check.
Die Repo-Einstellung „Allow GitHub Actions to create and approve pull requests“ bleibt **aus** (Least Privilege): PRs und Tag werden mit `RELEASE_TOKEN`
erstellt/gepusht.

Rulesets (Owner, einmalig): `release/*` wie main (keine direkten Pushes, PR + Genehmigung + Code-Owner-Review + die required Checks `ci-gate`, `eg` und Metadaten-Aggregate;
Admin-Bypass für das Token; dauerhaft gelockt) und `maint/*` (technisch, keine menschlichen Pushes). Repo-Setting „Automatically delete head branches“ an, damit
`maint/*` nach den PR-Merges gelöscht wird. Release-Branches bleiben für immer bestehen und sind die einzigen Branches mit finaler Version; main trägt immer nur
`.dev0`. RC-Fixes: PR gegen `release/vX.Y.Z` - die Rebase-Kette in `release-finalize` trägt sie automatisch in beide Flow-PRs (kein Cherry-pick nötig, solange
PR #B offen ist). Rollback ist immer ein neues Patch-Release; Tags werden nie umgeschrieben (Tag-Ruleset). Das Worker-Image wird in der CI gescannt
(Trivy-Gate); ein Image-SBOM an Releases ist ein möglicher Folgepunkt; SBOM-Signierung ist vorerst außer Scope.

## Logs

- Runtime-Logs im Studio (Deployment → Logs) bzw. per MCP `get_workflow_deployment_logs`.
- `apps/worker/src/worker/workflows/util/ocr.py` protokolliert Start, Ende, Dauer und Fehler jedes OCR-Laufs; Fortschritt langer Läufe ist dort sichtbar.
- Heartbeats (alle 30 s bei OCR/Download/Upload) erkennen Worker-Abstürze binnen 2 Minuten und lösen Activity-Wiederholungen aus (je Activity 2 Versuche).

## Konventionen im Betrieb

- **Dry-Run zuerst**: neue oder geänderte Workflows immer zuerst mit `apply_changes: false` gegen ein echtes Dokument prüfen.
- **Manuelle Starts nur**: kein Zeitplan, kein Webhook; Begründung in ARCHITECTURE.md. Sperrige Verarbeitung erst nach vollständigem Scanvorgang.
- **Backup-Strategie** (Regeln: siehe ARCHITECTURE.md "Backup-Strategie"): der Orchestrator parkt jeden Roh-Scan unter `.originals/pdf-scanner-processor/` - das
  einzige automatische Backup im Scanner-Eingangs-Flow. Step-Workflows sichern nur auf explizites Opt-in (`keep_original: true`, Standard `false`;
  alternierendes Mischen legt dann einen Unterordner `<Zielname>/` an, die uebrigen Steps parken die Datei direkt); Zwischenstaende sind ueber die
  Nextcloud-Dateiversionierung abgedeckt. `.originals` wird von Hand aufgeraeumt, sobald die Ergebnisse geprueft sind; die Workflows loeschen nie.

## Bekannte Limits

Dieser Abschnitt ist die einzige maßgebliche Referenz (pro Sprache) für Profil-/Secret-Key-Namen, Defaults und das Registrierungsverhalten der Profile;
`.env.example`, README, ARCHITECTURE und WORKFLOWS verlinken hierher, statt sie zu wiederholen.

- **Mail-Profile** (`email-smtp-send`, Issue #81): jedes Mail-Profil ist ein Satz von Workspace-Secrets, gebunden als `EMAIL__<PROFILE>__*`-Umgebungsvariablen
  (`SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_SECURITY` = `starttls` (Default) oder `ssl`, `FROM_ADDRESS`, optional
  `FROM_NAME`/`REPLY_TO`, `ALLOWED_RECIPIENTS`, optional `SUBJECT_PREFIX` (Default: Profilname) und `MAX_MAILS_PER_HOUR` (Default 20)). Ein neues Postfach ist
  ein neues Profil in den Secrets, keine Code-Änderung. Credentials werden nie geloggt, auch nicht im strukturierten Log-Kontext. Das stündliche Cap ist
  in-memory pro Worker-Prozess: beim Single-Worker-Deployment gilt es Deployment-weit; bei mehreren Workern je Worker.
- **Kein Verschieben zwischen Team-Speichern**: Der Nextcloud-Connector unterstützt `files_move` nur innerhalb eines Dateibereichs. Dateien, die aus dem
  Scanner-Eingang (`<Scanner-Eingang>`) in einen anderen Bereich (`<Zielordner>`) einsortiert werden sollen, werden per `files_copy` übernommen; die Originale
  im Scanner-Eingang sind danach von Hand zu löschen. Ein späterer Arbeitsschritt (eine Erweiterung von pdf-scanner-processor) kann das Einsortieren im Worker
  direkt übernehmen.
- **Kein Löschen über den Connector**: `files_delete` existiert nicht. Was endgültig entfernt werden muss (dublette Teile, verbrauchte Originale), räumt der
  Nutzer von Hand.
- **OCR-Limits**: `ocrmypdf -j 1` je Datei und `MAX_CONCURRENT_OCR = 2` parallel (Speicherschutz der Managed-Instanz); pro pdf-ocr-Lauf maximal 200 Dateien.
  Große Konvolute besser lokal verarbeiten.
- **Komprimierungs-Limits**: Ghostscript je Datei mit `MAX_CONCURRENT_COMPRESS = 2` parallel; pro pdf-compress-Lauf maximal 200 Dateien. Harte Regel: kein Bild
  wird von irgendeinem Profil unter 300 dpi heruntergerechnet (OCR-sichere Grenze).
- **Eingabe-Limits je Datei** (Issue #87): Downloads sind auf `MAX_DOWNLOAD_BYTES` (Default 500 MiB) begrenzt, das Parsen auf `MAX_PAGES` (2000) Seiten,
  `MAX_TOTAL_TEXT_CHARS` (20 Mio. Zeichen) extrahierten Text und eine Deadline von `PDF_PARSE_TIMEOUT_S` (120 s); ueberlimitierte Dateien werden als `error` je
  Datei gemeldet, statt den Worker zu blockieren oder per OOM zu killen.
- **OCR bei handschriftlichen Inhalten** (z. B. handschriftliche Nummern auf Belegen) ist unzuverlässig; im Orchestrator fängt der Vision-Fallback (Schritt 2.6)
  solche Fälle ab.
