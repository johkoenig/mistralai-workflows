<!-- SPDX-License-Identifier: AGPL-3.0-only -->

<!-- SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors -->

# ⚙️✨ Workflows für Mistral AI

> Sprache: Deutsch · [English version](README.md)

**`mistralai-workflows`** — fertige Workflows für Mistral AI, die auf den Dateien in **deinem eigenen Speicher** laufen: PDF-Scan-Automatisierung komplett
durchgereicht, ODF-zu-PDF-Konvertierung, serverseitige HTTP-Requests und Klartext-Statusmails.

[![CI](https://img.shields.io/github/actions/workflow/status/johkoenig/mistralai-workflows/ci.yml?branch=main&label=CI)](https://github.com/johkoenig/mistralai-workflows/actions/workflows/ci.yml)
[![CodeQL](https://img.shields.io/github/actions/workflow/status/johkoenig/mistralai-workflows/codeql.yml?branch=main&label=CodeQL)](https://github.com/johkoenig/mistralai-workflows/actions/workflows/codeql.yml)
[![Release](https://img.shields.io/github/v/release/johkoenig/mistralai-workflows)](https://github.com/johkoenig/mistralai-workflows/releases)
[![Lizenz](https://img.shields.io/badge/license-AGPL--3.0--only-blue.svg)](LICENSE)
[![Letzter Commit](https://img.shields.io/github/last-commit/johkoenig/mistralai-workflows)](https://github.com/johkoenig/mistralai-workflows/commits/main)
[![Top-Sprache](https://img.shields.io/github/languages/top/johkoenig/mistralai-workflows)](https://github.com/johkoenig/mistralai-workflows)

Ein Repository, ein Managed Deployment (`mistralai-workflows`) in deinem Mistral-Workspace, organisiert in **Areas** (Bereiche, Übersicht in
[ARCHITECTURE.de.md](ARCHITECTURE.de.md)): **Email** (Status-Mails), **HTTP** (serverseitiger URL-Abruf), **Open Document** (ODF-Konvertierung) und **PDF**
(Scan-Automatisierung). Innerhalb einer Area gibt es **Workflows** in zwei Rollen: den großen **Orchestrator** (den englischen Begriff verwenden wir auch auf
Deutsch), der einen Prozess komplett durchführt, und kleine **Steps** (Schritte) — der Orchestrator ruft die Steps als Child-Workflows auf, jeder Step ist aber
auch einzeln startbar. Aus dem verbundenen Speicher verlässt nur das, was an die Mistral-API geht (Calls für Vision-Lesezugriff und die LLM-gestützte
Duplex-Paar-Erkennung und Trennstellenplanung).

## ✉️ Email-Workflows (`email-*`)

Aktuell ein **Step** — noch kein Orchestrator (nur registriert, wenn mindestens ein Mail-Profil konfiguriert ist, siehe
[OPERATIONS.de.md](OPERATIONS.de.md#deployment)):

| Step                 | Was er tut                                                                                                                                                                         |
|--------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| ✉️ `email-smtp-send` | Versendet pro Lauf genau eine reine Text-Statusmail über SMTP (TLS erzwungen), ausschließlich an serverseitig erlaubte Empfänger, profilbasiert über `EMAIL__<PROFILE>__*`-Secrets |

Start-Input und Ergebnisform: [WORKFLOWS.de.md](WORKFLOWS.de.md#email-workflows-email---step).

## 🌐 HTTP-Workflows (`http-*`)

Aktuell ein **Step** — noch kein Orchestrator:

| Step              | Was er tut                                                                                                                                                                                                                                         |
|-----------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| 🌍 `http-request` | Stateless Request: genau ein serverseitiger HTTP(S)-Request pro Lauf (konfigurierbare Methode/Header/Text- oder binärsicherer Body, Basic- oder Form-Login-Auth), Antwort exakt wie geliefert inline zurückgegeben oder auf eine Datei geschrieben |

Start-Input und Ergebnisform: [WORKFLOWS.de.md](WORKFLOWS.de.md#http-workflows-http---step).

## 🧾 Open-Document-Workflows (`odf-*`)

Aktuell drei **Steps** — noch kein Orchestrator:

| Step                         | Was er tut                                                                        |
|----------------------------|---------------------------------------------------------------------------------|
| 🧾 `odf-presentation-to-pdf` | Konvertiert ODF-Präsentationen (ODP/OTP) per LibreOffice headless nach PDF        |
| 🧾 `odf-spreadsheet-to-pdf`  | Konvertiert ODF-Tabellenkalkulationen (ODS/OTS) per LibreOffice headless nach PDF |
| 🧾 `odf-text-to-pdf`         | Konvertiert ODF-Textdokumente (ODT/OTT) per LibreOffice headless nach PDF         |

Start-Input und Ergebnisform: [WORKFLOWS.de.md](WORKFLOWS.de.md#open-document-workflows-odf---step).

## 📄 PDF-Workflows (`pdf-*`)

**Orchestrator** — führt den kompletten Scanner-Inbox-Prozess durch, auf einem Ordner, einer einzelnen PDF oder `"|"`-getrennten PDF-Dateien (`target_path`,
Pflicht-Start-Eingabe):

| Orchestrator               | Was er tut                                                                                                                 |
|--------------------------|--------------------------------------------------------------------------------------------------------------------------|
| 🧠 `pdf-scanner-processor` | Die komplette Scanner-Inbox-Pipeline — Backup, OCR, Komprimierung, Vision-Fallback, Duplex-Paar-Erkennung + Mischen, Split |

**Steps** — jeder Step läuft auch eigenständig auf einer einzelnen PDF (oder einem Ordner) in deinem Speicher:

| Step                  | Was er tut                                                                                  |
|---------------------|-------------------------------------------------------------------------------------------|
| 🗜️ `pdf-compress`     | Komprimiert Scans (300-dpi-Grenze, optional PDF/A)                                          |
| 📄 `pdf-duplex-merge` | Mischt Duplex-Paare (Vorder-/Rückseiten) alternierend zu einer PDF                          |
| ➕ `pdf-merge`        | Konkateniert eine geordnete Liste von PDFs zu einer neuen PDF                               |
| 📝 `pdf-ocr`          | Fügt PDFs eine durchsuchbare Textebene hinzu                                                |
| 🖼️ `pdf-resize`       | Skaliert Seiten auf einen Zielrahmen und den Inhalt mit (A3/A4/A5/Letter/benutzerdefiniert) |
| 🔄 `pdf-rotate`       | Dreht alle oder ausgewählte Seiten um 90/180/270 Grad                                       |
| ✂️ `pdf-split`        | Teilt eine PDF in Teile (explizite oder KI-geplante Trennstellen)                           |
| 👁️ `pdf-vision`       | Vision-Fallback bei schwachem OCR-Ergebnis (Sidecar-Text, PDF unangetastet)                 |

Start-Input und Ergebnisform: [WORKFLOWS.de.md](WORKFLOWS.de.md#pdf-workflows-pdf---steps).

Alle Workflows werden **ausschließlich manuell** gestartet (Studio, Chat oder MCP `execute_workflow`) — nie per Schedule oder Webhook, damit ein Lauf nie einen
unvollständigen Scan-Job auseinanderreißt. Jeder Workflow beherrscht einen kompletten **Dry-Run** (`apply_changes: false`).

## 🚀 Schnellstart

1. **Deployment anlegen**: Managed-Workflow-Deployment aus diesem Repository (Dockerfile `deploy/docker/Dockerfile.worker`, `hardened=true`) — Details und
   nötige Workspace-Secrets in [OPERATIONS.de.md](OPERATIONS.de.md).
2. **Auf deinen Speicher zeigen lassen**: deinen Datei-Connector plus den Scanner-Eingangsordner, konfiguriert über Workspace-Secrets.
3. **Workflow starten** in Studio/Chat oder per MCP — die vollständige Referenz mit allen Start-Inputs, JSON-Beispielen und Ergebnis-Shapes steht in
   [WORKFLOWS.de.md](WORKFLOWS.de.md) (inklusive Backup-Strategie und der Benennungskonventionen).

## 📚 Dokumentation

| Datei                                    | Inhalt                                                                            |
|----------------------------------------|---------------------------------------------------------------------------------|
| Datei                                    | Inhalt                                                                            |
| [WORKFLOWS.de.md](WORKFLOWS.de.md)       | Referenz aller Workflows: Inputs, Ergebnisse, Pipeline-Diagramm, Backup-Strategie |
| [ARCHITECTURE.de.md](ARCHITECTURE.de.md) | Wie die Areas, Orchestratoren und Steps aufgebaut sind und warum                  |
| [OPERATIONS.de.md](OPERATIONS.de.md)     | Deployment, Secrets, laufender Betrieb, Limits                                    |
| [SECURITY.md](SECURITY.md)               | Sicherheitsmodell und Meldung von Schwachstellen                                  |
| [CHANGELOG.de.md](CHANGELOG.de.md)       | Änderungshistorie                                                                 |

## 🔒 Datenschutz

Alle Dateioperationen laufen über den Datei-Connector deines Workspace **in deinem Namen** (`on_behalf_of=True`). Dokumente werden nur in deinem eigenen
Speicher gelesen und geschrieben; die einzigen externen Aufrufe sind Mistral-API-Calls für Vision-Lesezugriff und die LLM-gestützte Duplex-Paar-Erkennung und
Trennstellenplanung. Secrets liegen als Workspace-Secrets, nie im Repository oder im Image.

## 🛡️ Security

Schwachstellen bitte **privat** über GitHub Security Advisories melden (Security → Advisories → „Report a vulnerability“) — niemals als öffentliches Issue. Die
vollständige Policy (Scope, unterstützte Versionen, koordinierte Offenlegung) steht in [SECURITY.md](SECURITY.md). Kurz: Das Repository enthält keine Secrets
und keine personenbezogenen Daten (durchgesetzt durch CI, Push Protection und Secret Scanning), und nur das jeweils neueste Release aus `main` wird unterstützt
und ausgeliefert (Releases sind Marker auf `main`, keine Branches — siehe SECURITY.md).

## ⚖️ Lizenz

GNU Affero General Public License v3.0 only (AGPL-3.0-only), siehe [LICENSE](LICENSE). §13 der AGPL (Netzwerknutzung) greift: Wer diese Software als
Netzwerkdienst anbietet, muss den Nutzern den entsprechenden Quelltext verfügbar machen — ein Link auf dieses Repository genügt, der komplette Quelltext ist
hier öffentlich.

## 👩‍💻 Für Entwickler

Contribution, lokales Setup, Tests und die CI-Gates stehen in [CONTRIBUTING.md](CONTRIBUTING.md); die verbindlichen Arbeitsregeln für Menschen und KI-Agenten in
[AGENTS.md](AGENTS.md). Kurz: `bash tools/uv.sh sync --all-packages --frozen`, dann die in AGENTS.md aufgeführten Gates lokal laufen lassen, bevor du pushst —
die CI führt genau diese aus.
