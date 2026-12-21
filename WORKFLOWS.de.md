<!-- SPDX-License-Identifier: AGPL-3.0-only -->

<!-- SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors -->

# Workflow-Referenz

> Sprache: Deutsch · [English version](WORKFLOWS.md)

Vollständige Referenz der vierzehn Workflows des Deployments `mistralai-workflows`: Zweck, Start-Input, Ergebnisform und Beispiele. Das Projekt ist in **Areas**
(Bereiche) organisiert (die aktuellen Areas sind in [ARCHITECTURE.de.md](ARCHITECTURE.de.md) gelistet): **Email** (`email-*`), **HTTP** (`http-*`), **Open
Document** (`odf-*`) und **PDF** (`pdf-*`). Innerhalb einer Area gibt es Workflows in zwei Rollen: den **Orchestrator** (führt einen Prozess komplett aus und
ruft Steps als Child-Workflows auf) und **Steps** (einzelne Aufgabe, jeder auch einzeln startbar). Der Bereich Email hat aktuell den einen Step
`email-smtp-send` (fail-closed-Registrierung — siehe [OPERATIONS.de.md](OPERATIONS.de.md#deployment)) — noch keinen Orchestrator. Der Bereich HTTP hat aktuell
den einen Step `http-request` (Stateless Request) — noch keinen Orchestrator. Der Bereich Open Document hat aktuell die drei Steps `odf-presentation-to-pdf`,
`odf-spreadsheet-to-pdf` und `odf-text-to-pdf` — noch keinen Orchestrator. Der Bereich PDF hat den Orchestrator `pdf-scanner-processor`, der die Steps
`pdf-compress`, `pdf-duplex-merge`, `pdf-ocr`, `pdf-split` und `pdf-vision` als Child-Workflows aufruft; `pdf-merge`, `pdf-resize` und `pdf-rotate` sind
eigenständige manuelle Steps. Die Benennung folgt festen Konventionen (siehe Zeile Naming unten); die KI-Schritte (Duplex-Paar-Erkennung, Trennstellenplanung)
folgen der Sprache des Dokuments. Konventionen und Architektur stehen in [ARCHITECTURE.md](ARCHITECTURE.de.md), Bedienung und Deployment-Betrieb in
[README.md](README.de.md) und [OPERATIONS.md](OPERATIONS.de.md). Jeder Start-Input akzeptiert außerdem ein optionales Feld `connector`: der Name eines
Datei-Connectors aus `FILE_CONNECTORS_NEXTCLOUD_MCP` (leer = Default), damit ein Aufruf gezielt einen der konfigurierten Connector ansprechen kann.

Areas und Rollen auf einen Blick — jede Area hat Workflows in den Rollen Orchestrator / Steps:

| Area                    | Rolle        | Workflows                                                                                                                                                                                   | Typischer Input                                                                                          |
|-----------------------|------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|--------------------------------------------------------------------------------------------------------|
| Email (`email-*`)       | Step         | `email-smtp-send` (in dieser Area noch kein Orchestrator; fail-closed-Registrierung, siehe [OPERATIONS.de.md](OPERATIONS.de.md#deployment))                                                 | ein Profilname plus Empfänger aus der serverseitigen Allowlist des Profils                               |
| HTTP (`http-*`)         | Step         | `http-request` (in dieser Area noch kein Orchestrator)                                                                                                                                      | eine einzelne URL — inline zurückgegeben oder auf einen Nextcloud-Dateipfad geschrieben                  |
| Open Document (`odf-*`) | Steps        | `odf-presentation-to-pdf`, `odf-spreadsheet-to-pdf`, `odf-text-to-pdf` (in dieser Area noch kein Orchestrator)                                                                              | eine einzelne ODF-Datei oder ein Ordner                                                                  |
| Open Document (`odf-*`) | Step         | `odf-text-to-pdf` (in dieser Area noch kein Orchestrator)                                                                                                                                   | eine einzelne ODT/OTT-Datei oder ein Ordner                                                              |
| PDF (`pdf-*`)           | Orchestrator | `pdf-scanner-processor`                                                                                                                                                                     | ein Scanner-Eingangsordner, eine einzelne PDF oder \`"                                                   |
| PDF (`pdf-*`)           | Steps        | `pdf-compress`, `pdf-duplex-merge`, `pdf-ocr`, `pdf-split`, `pdf-vision` (werden vom Orchestrator als Child-Workflows aufgerufen) und `pdf-merge`, `pdf-resize`, `pdf-rotate` (nur manuell) | auch eine einzelne PDF irgendwo in deinem Speicher — jeder Step läuft eigenständig auf Datei oder Ordner |

Registry-Metadaten: `display_name` und `description` stehen nur in den Workflow-Modulen als `WORKFLOW_META` (Konvention in [AGENTS.md](AGENTS.md), Issue #151);
der verpflichtende Deploy-Sync traegt sie per Update-Workflow-API ein (Ablauf: [OPERATIONS.md](OPERATIONS.de.md), Update-Prozess). Diese Referenz wiederholt sie
absichtlich nicht.

Gemeinsame Konventionen aller Workflows — die normativen Regeln (Input-Keys, Dry-Run, Dateinamen-Suffixe, Run-Report-Schema, Backups/Entsorgung) sind einmal in
den „Interface-Konventionen" von [ARCHITECTURE.de.md](ARCHITECTURE.de.md) festgelegt und werden hier nur referenziert:

| Konvention     | Detail                                                                                                                                                                                                                                                                                                 |
|--------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Start          | manuell (Studio, Chat oder MCP `execute_workflow`); die Steps werden zusätzlich von `pdf-scanner-processor` als Child-Workflows aufgerufen                                                                                                                                                             |
| Dry-Run        | `apply_changes: false` an jedem Workflow — Semantik in ARCHITECTURE.de.md (Interface-Konventionen)                                                                                                                                                                                                     |
| Benennung      | Dateinamen-Suffix-Konvention (lowercase, Unterstrich, Seitenbereiche mit Bindestrich, Kollisions-Suffixe) in ARCHITECTURE.de.md (Interface-Konventionen)                                                                                                                                               |
| Backups        | `.originals` nur auf Opt-in via `keep_original: true`, Papierkorb-Entsorgung bei `keep_original: false`, nie löschen — ARCHITECTURE.de.md (Interface-Konventionen)                                                                                                                                     |
| Eingabe-Limits | je Datei: Download gedeckelt auf `MAX_DOWNLOAD_BYTES` (Default 500 MiB), Parse gedeckelt auf `MAX_PAGES` (2000) Seiten, `MAX_TOTAL_TEXT_CHARS` (20 Mio. Zeichen) Text und eine Deadline von `PDF_PARSE_TIMEOUT_S` (120 s); ueberlimitierte Dateien werden als `error` gemeldet, nie unbegrenzt geparst |

## Ergebnis- und Action-Glossar

Jedes Laufergebnis folgt dem einheitlichen Run-Report-Schema (`target`, `kind`, `applied`, `actions[]`, `error`) aus ARCHITECTURE.de.md
(Interface-Konventionen). Die `actions`-Einträge des Orchestrators tragen zusätzlich ein `step`-Feld (`backup`, `ocr`, `compress`, `vision`, `front-back`,
`merge`, `name`, `split`). Einheitliches Action-Vokabular:

| Action             | Bedeutung                                                                                          | Workflow                                                         |
|------------------|--------------------------------------------------------------------------------------------------|----------------------------------------------------------------|
| `sent`             | reine Text-Statusmail per SMTP versendet (TLS erzwungen), nur an erlaubte Empfänger                | email-smtp-send                                                  |
| `fetched`          | URL serverseitig abgerufen, Body inline exakt wie geliefert zurückgegeben (UTF-8-Text oder base64) | http-request                                                     |
| `written`          | URL serverseitig abgerufen, Body auf einen Nextcloud-Dateipfad geschrieben (Text und Binär)        | http-request                                                     |
| `converted`        | ODF-Datei nach PDF konvertiert, als `<Stamm>.pdf` neben die Quelle hochgeladen                     | odf-presentation-to-pdf, odf-spreadsheet-to-pdf, odf-text-to-pdf |
| `converted`        | ODF-Textdatei nach PDF konvertiert, als `<Stamm>.pdf` neben die Quelle hochgeladen                 | odf-text-to-pdf                                                  |
| `merged`           | Duplex-Paar gemischt                                                                               | Merge-Step (auch Orchestrator-Step `merge`)                      |
| `replaced`         | PDF wurde (per OCR) ersetzt                                                                        | ocr                                                              |
| `resized`          | Seiten auf den Zielrahmen skaliert, Inhalt je nach Skaliermodus proportional angepasst             | resize                                                           |
| `rotated`          | Seiten um die angegebenen Grad gedreht (nur Metadaten `/Rotate`, voll umkehrbar)                   | rotate                                                           |
| `skipped`          | Datei übersprungen (Textebene vorhanden, `force` nicht gesetzt; Backup-Datei)                      | ocr                                                              |
| `renamed`          | Datei nach `<Name>_processed.pdf` umbenannt                                                        | Orchestrator (Step `name`)                                       |
| `renamed_parts`    | Split-Teile nach `<Stamm>_processed.pdf`, `_2`, ... umbenannt (`from`/`to` sind Listen)            | Orchestrator (Step `name`)                                       |
| `planned_parts`    | Dry-Run: Teile bekämen die processed-Namen                                                         | Orchestrator (Step `name`)                                       |
| `pair` / `no_pair` | Vorder-/Rückseiten-Entscheidung des LLM-Checks                                                     | Orchestrator (Step `front-back`)                                 |
| `deferred`         | Dry-Run: gemischte Datei ist nur geplant, Split käme nach einem echten Merge                       | Orchestrator (Step `split`)                                      |
| `split`            | PDF wurde aufgeteilt                                                                               | split                                                            |
| `no_split`         | alles ein zusammenhängendes Dokument, kein Split                                                   | split                                                            |
| `clarification`    | unsicher, Rückfrage mit `question` und `proposal`, nichts geschrieben                              | split                                                            |
| `vision_pass`      | Vision-OCR lief (Markdown-Sidecar, Quell-PDF unangetastet)                                         | vision (auch Orchestrator-Step `vision`)                         |
| `planned`          | Dry-Run: dies würde passieren                                                                      | alle                                                             |
| `error`            | Fehler mit `error`-Meldung                                                                         | alle                                                             |

## Email-Workflows (`email-*`) — Step

### email-smtp-send

Versendet **pro Lauf genau eine reine Text-Statusmail über SMTP**. Der Step ist **profilbasiert**: Jeder Lauf zielt auf genau ein Mail-Profil (`profile`, ein
einzelner Name), und alles, was die Mail steuert, liegt **serverseitig und profilspezifisch** in `EMAIL__<PROFILE>__*`-Umgebungsvariablen (als Workspace-Secrets
auf dem Deployment-Host gebunden): SMTP-Postfach und Credentials, fester Absender (Adresse + Anzeigename), optionaler Reply-To, die **erlaubten Empfänger**, der
Betreff-Präfix und das stündliche Cap pro Profil. Die KI kann nie einen Empfänger, Absender oder Präfix erfinden — sie kann nur innerhalb serverseitig
definierter Kreise wählen. Der Step ist nur registriert, wenn mindestens ein Profil vollständig konfiguriert ist (fail-closed); der Aufruf eines unbekannten
oder unvollständigen Profils zur Laufzeit schlägt sauber fehl. Die maßgebliche Referenz für Profil-Keys, Defaults und Registrierungsverhalten ist
[OPERATIONS.de.md](OPERATIONS.de.md#known-limitations). Start manuell (Studio, Chat, MCP); wird von keinem Orchestrator aufgerufen.

**Erlaubte Empfänger** (`EMAIL__<PROFILE>__ALLOWED_RECIPIENTS`): Einträge getrennt durch Komma, Semikolon oder Leerzeichen; eine exakte Adresse
(`name@example.com`) matcht nur diese Adresse, ein Domain-Muster (`@example.com`, äquivalent `*@example.com`) matcht jeden Local-Part dieser Domain. Jede
`to`-Adresse muss matchen, sonst schlägt der Lauf **vor jeglichem SMTP-I/O** fehl. Ein fehlerhafter Eintrag deaktiviert das Profil (fail-closed).

**Ablauf pro Lauf**: Profil auflösen → alle Empfänger gegen die Allowlist prüfen → stündliches Cap pro Profil durchsetzen
(`EMAIL__<PROFILE>__MAX_MAILS_PER_HOUR`, Default 20; in-memory pro Worker, siehe OPERATIONS.md) → Mail bauen (`Subject: [{prefix}] {subject}`, Klammern vom Code
gesetzt; nur reiner Text, kein HTML/Anhänge in v1) → senden mit erzwungenem TLS (`starttls` Default / `ssl`; Klartext verweigert, Zertifikatsprüfung immer an) →
Audit-Log des Versuchs (Zeitstempel, Run-ID, Profil, Empfänger, Ergebnis — nie Credentials).

**Input**:

```json
{
  "profile": "status",
  "to": ["ops@example.com"],
  "subject": "Nightly scan done",
  "body": "12 files processed, 0 errors.",
  "apply_changes": true
}
```

- `to` akzeptiert eine Adresse oder eine Liste; jede Adresse muss in den erlaubten Empfängern des Profils sein.
- `subject` max. 500 Zeichen (nach dem Präfix), `body` max. 100 000 Zeichen — Überlauf ist ein `error`, nie heimlich gekürzt. Injizierte Extrafelder werden
  abgelehnt (`extra="forbid"`); es gibt keine `from`-, `reply_to`-, `prefix`- oder `bcc`-Eingabe — alles serverseitig.
- `apply_changes: false` = Dry Run: validiert und baut die Mail, sendet nichts und meldet, was gesendet worden wäre (`action: "planned"`).

**Ergebnis**: einheitlicher Run-Report `{target, kind, applied, actions[]}` mit `kind` = `mail`, `target` = Profilname und genau einem `actions`-Eintrag:
`action` = `sent` (plus `sent`, `message_id`, `subject` mit Präfix) / `planned` (Dry Run) / `error` (mit geheimnisfreier `error`-Meldung).

## HTTP-Workflows (`http-*`) — Step

### http-request

**Stateless Request**: ein serverseitiger Request pro Lauf, in sich abgeschlossen, es wird nichts zwischen Läufen gehalten. Eine mögliche künftige
**Stateful-Request**-Variante (`http-request-stateful`, Session-Cookie über eine begrenzte Requestsequenz auf derselben Origin gehalten) ist bewusst nicht Teil
dieses Workflows; die Benennung reserviert nur das Konzept. Start manuell (Studio, Chat, MCP); wird von keinem Orchestrator aufgerufen.

Führt genau einen Request auf dem Deployment-Host aus (der über allgemeinen ausgehenden Netzwerkzugriff verfügt) — mit konfigurierbarer Methode, Headern, Body,
Timeout, maximaler Request-/Antwortgröße und begrenzter Redirect-Anzahl; Methode und Bodies decken auch einfache REST-Calls ab, daher braucht es keine eigene
`rest-*`-Area. Der Antwort-Body wird **exakt wie vom Server geliefert** zurückgegeben, ohne Transformation (bei gewöhnlichen Webseiten: das komplette
HTML-Dokument); Nachbearbeitung (Text-/Link-Extraktion) ist nicht Teil dieses Workflows. Genau ein Request pro Lauf (plus ggf. ein Login-POST) — keine
Massen-Requests, keine automatische Retry-Schleife.

**Protokoll-Scope**: der Input verlangt eine absolute http/https-URL — eine bewusste Grenze; kein anderes Schema (`ftp`, `file`, `smb`, ...) wird jemals
akzeptiert. Ein Nicht-HTTP-Transport bekäme einen eigenen Workflow mit eigenem Threat-Model, keine Erweiterung dieses.

**Request-Body**: `body` ist Klartext und wird als UTF-8 gesendet (nur sicher für Payloads, die bereits gültiges UTF-8 sind); `body_base64` wird
base64-dekodiert und als Roh-Bytes binärsicher gesendet, sodass PUT/POST beliebiger Binärdaten (PDFs, Bilder, Office-Dateien) byte-identisch ankommt. Genau
eines der beiden darf gesetzt sein; ungültiges Base64 wird abgelehnt, bevor irgendein Request gesendet wird, und der dekodierte Body ist auf `max_request_bytes`
gedeckelt.

**Egress-Guard (SSRF-Schutz)**: weil der Host allgemeinen ausgehenden Zugriff hat, ist das Ziel auf öffentliche, global routbare Adressen beschränkt.
IP-Literale werden direkt abgelehnt; DNS-Namen werden pro Request aufgelöst und abgelehnt, sobald eine aufgelöste Adresse nicht öffentlich ist (Loopback,
RFC1918, Link-Local inkl. Cloud-Metadaten `169.254.0.0/16`, Multicast, reserviert). Jeder Redirect-Hop wird genauso erneut geprüft, ein Redirect kann also nicht
auf ein internes Ziel führen. Beim ersten Hop auf eine andere Origin (Scheme + Host + Port) werden Session-Cookie, `Authorization`-Header und Basic-Auth
entfernt — der Request läuft ab dort anonym weiter, Credentials gelangen so nie an ein Redirect-Ziel. Die optionale Allowlist `HTTP_REQUEST_ALLOWED_HOSTS`
(durch Komma, Semikolon oder Leerzeichen getrennte Hostnamen, leer = jeder öffentliche Host) engt den Egress weiter ein.

**Ausgabemodi**:

- inline (Default): der Body kommt im Ergebnis zurück — UTF-8-Text als `body` mit `body_encoding: "utf-8"`, alles andere base64 mit `body_encoding: "base64"`.
  Bodies über `HTTP_MAX_INLINE_BYTES` (Default 5 MiB) sind ein `error` — dafür gibt es den Datei-Modus.
- write-to-file (`output_path`): der Body wird auf einen Nextcloud-Dateipfad geschrieben (Text und Binär), gedeckelt auf `max_response_bytes`, nie
  überschreibend (Kollisions-Suffix `_2`, `_3`, ...); bei fehlgeschlagenem Abruf wird nichts geschrieben (keine stillen Teil-Schreibzugriffe).

**Client-Identität**: der Workflow tritt als regulärer HTTP-Client mit den üblichen Identifikations-Headern auf (`Accept`, `Accept-Language`, `User-Agent`). Es
gibt keine kuratierte Browser-String-Liste im Repository: die Identität wird entweder explizit pro Request gesetzt (`user_agent` bzw. ein `User-Agent`-Eintrag
in `headers`) oder gar nicht geändert — dann identifiziert sich die zugrunde liegende HTTP-Bibliothek ehrlich selbst (httpx sendet `python-httpx/<Version>`).
Eine explizite Identität ist pro Request konsistent, nie randomisiert.

**Authentifizierung** (profilbasiert, origin-gebunden): jeder Aufruf trägt `url` plus ein optionales `profile`; leeres `profile` ist ein anonymer Request
(unverändertes Verhalten). Die Credentials liegen in **profilbezogenen Umgebungsvariablen auf dem Deployment-Host** (in `.env.example` namentlich deklariert,
Realwerte nur auf dem Host) — nie in Workflow-Parametern, Logs, Ergebnissen oder Fehlern: `HTTP__<PROFILE>__SCHEME` (`basic`, RFC 7617, in der ersten
Iteration), `HTTP__<PROFILE>__USERNAME`, `HTTP__<PROFILE>__PASSWORD` sowie entweder `HTTP__<PROFILE>__ALLOWED_ORIGINS` (Komma-getrennte absolute
HTTP(S)-Origins) oder das Legacy-`HTTP__<PROFILE>__ALLOWED_HOSTS` (Hostnamen, abgebildet auf HTTPS-Port 443). Einer der beiden Schlüssel ist verpflichtend und
fail-closed. Scheme, Host und effektiver Port müssen zusammen zu einem erlaubten Origin passen, sonst schlägt der Lauf mit einem geheimnisfreien Fehler fehl,
**bevor irgendein Request gesendet wird** — Credentials erreichen nie einen fremden Origin. Profile werden beim Start validiert: unvollständige Profile werden
mit ihrem Grund geloggt und zur Laufzeit abgelehnt; der Workflow selbst bleibt ohne Profil registriert. Es liegt keine Origin-Konfiguration im Repository.
Auth-Fehler nennen ausschließlich den normalisierten Origin, niemals Credentials.

**Input**:

```json
{
  "url": "https://example.org/seite",
  "method": "GET",
  "headers": {},
  "body": "",
  "body_base64": "",
  "user_agent": "",
  "timeout_s": 60,
  "max_request_bytes": 52428800,
  "max_response_bytes": 52428800,
  "max_redirects": 5,
  "profile": "",
  "apply_changes": true,
  "output_path": "",
  "connector": ""
}
```

- `body` / `body_base64`: gegenseitig exklusiv; `body_base64` muss gültiges Base64 sein und wird abgelehnt, bevor irgendein Request gesendet wird, wenn nicht.
  Beispiel binärsicherer Upload: `{"method": "PUT", "url": "https://files.example.org/inbox/bericht.pdf", "body_base64": "<Base64 der Datei>"}`.
- `timeout_s` wird auf `HTTP_TIMEOUT_MAX_S` (Default 300) begrenzt, `max_request_bytes` auf `HTTP_MAX_REQUEST_BYTES_CAP` (Default 500 MiB, Defaultwert
  `HTTP_MAX_REQUEST_BYTES` = 50 MiB), `max_response_bytes` auf `HTTP_MAX_RESPONSE_BYTES_CAP` (Default 500 MiB, Defaultwert `HTTP_MAX_RESPONSE_BYTES` = 50 MiB),
  `max_redirects` auf 10 — überlimitierte Bodies/Antworten sind ein `error`, nie heimlich gekürzt. HTTP-Status >= 400 ist ein `error` (`HTTP <Status>`). Die
  erlaubten Methoden sind die geschlossene Menge `GET, POST, PUT, PATCH, DELETE, HEAD, OPTIONS` plus die RFC-4918-WebDAV-Methoden
  `PROPFIND, PROPPATCH, MKCOL, COPY, MOVE, LOCK, UNLOCK` (kein CONNECT, kein TRACE). WebDAV-Requests geben ihre Header (`Depth`, `Destination`, `Overwrite`,
  `If`, `Timeout`) unverändert durch, und Antworten — einschließlich eines 207-Multi-Status-XML — werden raw zurückgegeben, nie geparst; bei `COPY`/`MOVE` wird
  die `Destination`-URL mit denselben Public-Egress-Regeln wie die Request-URL geprüft, und ein nicht-öffentliches Ziel schlägt fehl, bevor irgendein Request
  gesendet wird.
- `output_path` leer = inline; gesetzt = write-to-file (`connector` wählt dann den Datei-Connector aus `FILE_CONNECTORS_NEXTCLOUD_MCP`).

**Ergebnis**: einheitlicher Run-Report `{target, kind, applied, actions[]}` mit `kind` = `request`, `target` = sichere URL und genau einem `actions`-Eintrag:
`action` = `fetched` (inline: plus `body`, `body_encoding`) / `written` (Datei-Modus: plus `to`, der tatsächliche Zielpfad) / `error` (mit geheimnisfreier
`error`-Meldung). Antwort-Header werden nie zurückgegeben (ein Form-Login-Session-Cookie darf nicht in Ergebnisse gelangen).

## Open-Document-Workflows (`odf-*`) — Step

### odf-presentation-to-pdf

Gleicher Ablauf wie `odf-text-to-pdf` für ODF-Präsentationen (`.odp`/`.otp`, Groß-/Kleinschreibung egal): konvertiert sie per LibreOffice headless im
Worker-Image nach PDF, `target_path` eine einzelne Präsentation oder ein Ordner (mit `recursive: true` auch Unterordner, nie `.originals`), höchstens 200
Dateien pro Lauf, Ausgabe `<Stamm>.pdf` neben der Quelle, kollisionssicher, Quellen read-only, Dry Run über `apply_changes: false`. Wird nicht vom Orchestrator
aufgerufen; Start manuell (Studio, Chat, MCP).

**Input**: identisch mit `odf-text-to-pdf` (`target_path`, `recursive`, `apply_changes`, `connector`).

**Ergebnis**: identisch mit `odf-text-to-pdf`.

### odf-spreadsheet-to-pdf

Gleicher Ablauf wie `odf-text-to-pdf` für ODF-Tabellenkalkulationen (`.ods`/`.ots`, Groß-/Kleinschreibung egal): konvertiert sie per LibreOffice headless im
Worker-Image nach PDF, `target_path` eine einzelne Tabellenkalkulation oder ein Ordner (mit `recursive: true` auch Unterordner, nie `.originals`), höchstens 200
Dateien pro Lauf, Ausgabe `<Stamm>.pdf` neben der Quelle, kollisionssicher, Quellen read-only, Dry Run über `apply_changes: false`. Wird nicht vom Orchestrator
aufgerufen; Start manuell (Studio, Chat, MCP).

**Input**: identisch mit `odf-text-to-pdf` (`target_path`, `recursive`, `apply_changes`, `connector`).

**Ergebnis**: identisch mit `odf-text-to-pdf`.

### odf-text-to-pdf

Konvertiert ODF-Textdokumente (`.odt`/`.ott`, Groß-/Kleinschreibung egal) per LibreOffice headless (`soffice --headless --convert-to pdf`) im Worker-Image nach
PDF. `target_path` ist eine einzelne ODF-Textdatei oder ein Ordner (mit `recursive: true` auch Unterordner, nie `.originals`); höchstens 200 Dateien pro Lauf.
Pro Datei wird die PDF neben die Quelle als `<Stamm>.pdf` geschrieben; vorhandene Dateien werden nie überschrieben (Kollisions-Suffix `_2`, `_3`, ...). Die
Quellen sind read-only: der Step legt eine neue Datei an und verändert, verschiebt oder löscht die Quellen nie. Wird nicht vom Orchestrator aufgerufen; Start
manuell (Studio, Chat, MCP).

**Input**:

```json
{
  "target_path": "/Ordner/Brief.odt",
  "recursive": false,
  "apply_changes": true,
  "connector": "",
  "substitute_missing_fonts": {},
  "replace_missing_glyphs": {},
  "expected_pages": null
}
```

`substitute_missing_fonts` ist die vom Aufrufer angeordnete Schriftarten-Ersetzungsmap (angeforderte Schriftart -> Ersatzschriftart), nur relevant, wenn das
Dokument Schriftarten anfordert, die im Worker-Image nicht installiert sind (#197). Der Workflow ersetzt nie von selbst: Vor der Konvertierung werden die vom
Dokument angeforderten Schriftarten (`content.xml`/`styles.xml`) mit dem installierten Bestand (`fc-list`) verglichen. Sind alle installiert, wird die Datei wie
verfasst konvertiert. Fehlen Schriftarten und ist keine Map angegeben, schlägt die Datei mit `action: "error"` und einer `missing_fonts`-Liste fehl, und es wird
keine PDF erzeugt. Eine angegebene Map wird streng validiert (installierter Key, nicht installierter Wert, Selbst-Ersetzung, doppelter oder nicht zutreffender
Key, fehlerhafter Eintrag oder eine nicht abgedeckte fehlende Schriftart: jeder Fall ist ein Fehler und verwirft den Lauf vor der Konvertierung) und dann
angewendet, indem eine Arbeitskopie der heruntergeladenen Datei umgeschrieben wird — das hochgeladene Original wird nie verändert.

`replace_missing_glyphs` ist die vom Aufrufer angeordnete Glyph-Ersetzungsmap (Zeichen oder `U+XXXX`-Codepoint -> Ersatzzeichen oder Codepoint), nur relevant,
wenn das Dokument Zeichen enthält, für die die effektive Schriftart kein Glyph hat (#214). Eine Schriftart kann installiert sein und das Glyph trotzdem nicht
liefern; dann würde LibreOffice das Zeichen stillschweigend fallen lassen. Nach der Schriftarten-Auflösung wird jedes nicht-triviale Zeichen des Dokuments
(Leer- und Steuerzeichen ausgeschlossen) per `fc-list :charset=<Codepoint>` auf Glyph-Abdeckung in seiner effektiven Schriftart geprüft. Sind alle Zeichen
abgedeckt, wird die Datei wie verfasst konvertiert. Fehlen Glyphs und ist keine Map angegeben, schlägt die Datei mit `action: "error"` und einer
`missing_glyphs`-Liste (`{character, codepoint, font}` pro Eintrag) fehl, und es wird keine PDF erzeugt. Eine angegebene Map wird streng validiert (fehlerhafter
Eintrag, Key, der kein fehlendes Glyph dieses Dokuments ist, Selbst-Ersetzung, Ersatz ohne Glyph in derselben effektiven Schriftart oder ein nicht abgedecktes
fehlendes Glyph: jeder Fall ist ein Fehler und verwirft den Lauf vor der Konvertierung) und dann angewendet, indem die Arbeitskopie umgeschrieben wird — das
hochgeladene Original wird nie verändert.

`expected_pages` ist die optionale Seitenzahl-Assertion (#215): eine einzelne positive ganze Zahl (gilt für die Zieldatei bzw. im Ordnermodus für jede Datei)
oder eine Map Dateibasename -> positive ganze Zahl (Ordnermodus; die Keys müssen Basenames der Ziele des Laufs sein). Jede konvertierte Datei meldet ihre
PDF-Seitenzahl als `pages`; weicht die tatsächliche Zahl von der assertierten ab, schlägt die Datei mit `action: "error"`, `error_kind: "page_count_mismatch"`,
`expected_pages` und `pages` fehl, und es wird keine PDF geschrieben. Seitenkritische Dokumente (Briefe, One-Pager) sollten immer mit `expected_pages`
konvertiert werden, weil gleichnamige Schriftarten keine identischen Metriken über Umgebungen hinweg garantieren und eine kleine Umbruch-Drift Inhalt auf eine
Zusatzseite schieben kann; Aufrufer, die Schriftarten-Ersetzungen über `substitute_missing_fonts` ausdrücklich anordnen, akzeptieren dieses Drift-Risiko und
sollten `expected_pages` assertieren.

**Ergebnis**: `{target, kind, applied, actions[], errors}`; `action` pro Datei aus `converted` / `planned` / `error`, mit `output` (Zielpfad) und `size_after`.
Erfolgreiche Datei-Reports enthalten `pages` (die PDF-Seitenzahl), `substitutions` (Liste aus `{requested, replacement}`, leer wenn nichts ersetzt wurde) und
`glyph_substitutions` (Liste aus `{character, codepoint, replacement, replacement_codepoint}`, leer wenn nichts ersetzt wurde); Fehlende-Schriftarten-Fehler
enthalten `missing_fonts`, Fehlende-Glyph-Fehler enthalten `missing_glyphs`, Seitenzahl-Abweichungen enthalten `error_kind: "page_count_mismatch"` mit
`expected_pages` und `pages`. Die Top-Level-Liste `errors` aggregiert alle Datei-Abweichungen (leere Liste = jede Datei getreu konvertiert, #216).

**Converter Purity (#216)**: die drei `odf-*-to-pdf`-Workflows sind strikte In/Out-Konverter. Sie enthalten keine hartkodierten Alias-, Ersatz- oder
Fallback-Tabellen; jede Ersetzung (Schriftart oder Glyph) wirkt nur über die vom Aufrufer angegebenen Input-Maps und wird vollständig berichtet. Jede erkannte
Abweichung von den deklarierten Eigenschaften des Quelldokuments — eine referenzierte, im Worker nicht installierte Schriftart, ein Zeichen ohne Glyph in seiner
effektiven Schriftart oder eine Seitenzahl, die von `expected_pages` abweicht — bricht die Datei mit einem Fehler ab, statt eine Best-Effort-PDF zu erzeugen.
Gleiche Eingaben erzeugen gleiche Ausgaben über Läufe hinweg; nichts Umgebungsabhängiges wird implizit entschieden.

## PDF-Workflows (`pdf-*`) — Orchestrator

### pdf-scanner-processor

Orchestrator über einen Scanner-Eingangsordner (nur erste Ordnerebene): OCR, Vorder-/Rückseiten-Erkennung + alternierendes Mischen und bei sicherer Erkennung
ein Split pro Datei — komplett durchgereicht, aufgebaut aus den Steps `pdf-ocr`, `pdf-duplex-merge`, `pdf-split` und `pdf-vision` (als Child-Workflows mit
stabilen Ausführungs-IDs `{run}-{step}-{item}` aufgerufen).

**Input**:

```json
{
  "target_path": "/<Scanner-Eingang> oder /<Datei>.pdf oder /<A>.pdf|/<B>.pdf",
  "apply_changes": true,
  "keep_original": false,
  "model": "mistral-small-latest",
  "connector": "",
  "merge_front_back": true,
  "split_parts": true,
  "vision_fallback": true,
  "vision_model": "",
  "ocr_languages": "deu+eng"
}
```

- `target_path`: Ordner (Scanner-Eingang: nur erste Ebene, Namensfilter `Scan.pdf`/`ScanNNNN.pdf`) oder eine einzelne PDF-Datei irgendwo im Speicher. Eine
  explizite Datei umgeht den Namensfilter; sie läuft die komplette Pipeline, Backup unter `.originals/pdf-scanner-processor/` neben der Datei, Ausgabe
  `<stem>_processed.pdf` neben der Quelle; ein fehlendes oder Nicht-PDF-Ziel ist ein sauberer Fehler. `target_path` ist eine Pflicht-Start-Eingabe.
- `model`: LLM für die Prüfungen.
- `compress: false` überspringt den Komprimierungs-Step (2.5), `vision_fallback: false` überspringt den Vision-Fallback (Schritt 2.6), `merge_front_back: false`
  überspringt Paar-Erkennung/Mischen, `split_parts: false` überspringt den Split-Step; `quality`/`pdfa` gehen an den pdf-compress-Child, `vision_model`
  überschreibt die Umgebungsvariable `PDF_VISION_MODEL`. `ocr_languages` setzt die OCR-Sprachen für den pdf-ocr-Child (Default `deu+eng`; Scanner-Eingangs-Läufe
  können `deu` setzen und so die OCR-Zeit etwa halbieren) — die Benennung läuft dann direkt auf jede Einheit.

**Pipeline** (die Schritte laufen in dieser Reihenfolge; `compress: false` überspringt 2.5, `vision_fallback: false` überspringt 2.6, `merge_front_back: false`
überspringt 3-4, `split_parts: false` überspringt 5):

```mermaid
flowchart TB
    subgraph row1["Ordner-Durchlauf: jeder Scan im Eingang"]
        direction LR
        S(["Scan.pdf / ScanNNNN.pdf im Eingang"]) --> B1["1 · Backup: jeden Roh-Scan unter .originals/pdf-scanner-processor/ parken"]
        B1 --> B2["2 · Child pdf-ocr auf den Ordner (keep_original=false, with_pages_text=true)"]
        B2 --> B25["2.5 · Child pdf-compress auf den Ordner (300-dpi-Grenze, min_savings)"]
        B25 --> B26["2.6 · Child pdf-vision für low_confidence-Ergebnisse (auch übersprungene Dateien mit Müll-Textebene)"]
    end
    subgraph row2["pro Einheit: erkennen, mischen, teilen, benennen"]
        direction LR
        B3["3 · Vorder-/Rückseiten-Kandidaten erkennen + LLM front-back-check (Annahme ab >= 0.7)"] --> B4["4 · Child pdf-duplex-merge pro bestätigtem Paar (Scan_merged_<N>.pdf)"]
        B4 --> B5["5 · plan-split inline pro Einheit (vor der Benennung); pdf-split-Child nur bei bestätigtem Split"]
        B5 --> B6["6 · Benennung: <Name>_processed.pdf (<Name>_merged_processed.pdf bei gemischten Paaren; Split-Teile bekommen processed-Namen)"]
    end
    B26 --> B3
```

Details pro Schritt: das pdf-ocr-Ergebnis trägt pro Datei Seitenzahl, `has_text`, Textausschnitt, seitenweise Texte und das `ocr_quality`-Flag (`low_confidence`
bei schwachem OCR), es wird also nichts erneut heruntergeladen; Vision-Text fließt nur in Erkennung/Split ein, nie in die PDF-Textebene; die Paar-Erkennung ist
namensunabhängig (Vorder- und Rückseite dürfen völlig anders aussehen); die Split-Planung ist inhaltsbasiert und läuft VOR der Benennung, der Split-Child
bekommt Platzhalter-Teilenamen, die Schritt 6 nach `..._processed.pdf` umbenennt (`renamed_parts`).

**Ergebnis**: `{target, kind, applied, actions[]}`; jeder Eintrag trägt `step` (`backup` / `ocr` / `compress` / `vision` / `front-back` / `merge` / `name` /
`split`) plus die step-spezifischen Felder (`files`, `action`, `to`, `backup`, `confidence`, `result`, ...).

## PDF-Workflows (`pdf-*`) — Steps

Jeder Step läuft auch eigenständig auf einer einzelnen Datei oder einem Ordner irgendwo in deinem Speicher (PDFs für die `pdf-*`-Steps, ODF-Dateien für die
`odf-*-to-pdf`-Steps) — der Orchestrator ruft nur die `pdf-*`-Steps als Child-Workflows auf.

### pdf-compress

Komprimiert gescannte PDFs mit Ghostscript (einzelne Datei oder Ordner, `recursive` optional, nie `.originals`; hoechstens 200 Dateien pro Lauf). Eingebettete
Bilder werden neu komprimiert - Downsampling, JPEG-Qualitaet, PNG-Quantisierung - mit einer harten Untergrenze: **kein Bild wird von irgendeinem Profil unter
300 dpi heruntergerechnet** (Tesseract arbeitet mit ~300 dpi, jedes komprimierte PDF bleibt also voll OCR- und vision-tauglich; Bilder bei oder unter 300 dpi
behalten ihre Originalaufloesung, werden nur neu kodiert). Profile unterscheiden sich nur oberhalb der Grenze. Die OCR-Textebene und das Metadaten-Flag
`/VisionOcrPass` ueberleben die Komprimierung (das Flag wird nach gs erneut gesetzt). `pdfa=true` konvertiert zusaetzlich nach PDF/A-3 (eigenes Flag, kein
Profil); eine fehlgeschlagene Konvertierung laesst das Original unberuehrt und wird als `error` gemeldet. `min_savings` (Default `0.2`): die Datei wird nur
ersetzt, wenn das Ergebnis mindestens 20% kleiner ist, sonst `skipped` mit beiden Groessen. `keep_original` (Standard `false`): Ersetzen an Ort und Stelle (die
Nextcloud-Dateiversionierung sichert den Zustand vor der Komprimierung); `true` verschiebt das Original zuerst nach `.originals/pdf-compress/<Name>` (Opt-in,
siehe Backup-Strategie in ARCHITECTURE.md).

**Input**:

```json
{
  "target_path": "/Ordner",
  "recursive": false,
  "quality": "archive",
  "pdfa": false,
  "min_savings": 0.2,
  "keep_original": false,
  "apply_changes": true,
  "connector": ""
}
```

- `quality`: `archive` (Default, hohe Qualitaet, CCITT fuer Mono) oder `web` (kleiner, niedrigere JPEG-Qualitaet); beide setzen die 300-dpi-Grenze durch.
  (`profile` ist reserviert für serverseitige Secret-Profile, #223.)
- `pdfa`: PDF/A-3-Konvertierung zusaetzlich zur Komprimierung.

**Ergebnis**: `{target, kind, applied, actions[]}`; `action` pro Datei aus `replaced` / `skipped` / `planned` / `error`, mit `pages`, `has_text`, `size_before`,
`size_after`, `saved_pct`, `quality`, `pdfa` (und `original` bei `keep_original=true`).

### pdf-duplex-merge

Duplex-Mischen von Vorder-/Rueckseiten-Paaren per `pairs`-Liste im Start-Input (Format: siehe ARCHITECTURE.md). Pro Eintrag: prüfen, dass die Seitenzahlen
übereinstimmen, Vorder-/Rückseiten alternierend mischen (Rückseiten in umgekehrter Reihenfolge), den Zielnamen vergeben und neben den Quellen hochladen;
`keep_original` (Standard `false`): bei `false` wandern die Quellen nach erfolgreichem Lauf in den `.trashbin` des Ordners - nie geloescht; bei `true` werden
sie unter `.originals/pdf-duplex-merge/<Zielname>/` archiviert (als `FrontPages.pdf` / `BackPages_reversed.pdf`). Der Orchestrator ruft diesen Step pro
erkanntem Paar mit explizitem Zwischen-`title` auf (`Scan_merged_<N>.pdf`).

Interleaving (Vorderseiten in Scan-Reihenfolge, Rückseiten umgekehrt, sodass auf jede Vorderseite ihre Rückseite folgt):

```mermaid
flowchart LR
    F["Vorderseite.pdf — Seiten 1..n (Scan-Reihenfolge)"] --> M["gemischte PDF"]
    B["Rueckseite.pdf — Seiten n..1 (umgekehrt)"] --> M
    M --> O["Seitenfolge: V1, Rn, V2, R(n-1), …"]
```

**Input**:

```json
{
  "pairs": [
    {
      "front": "/Ordner/Dok Vorderseite.pdf",
      "back": "/Ordner/Dok Rueckseite.pdf",
      "title": "2026-01-15 Rechnung A"
    }
  ],
  "apply_changes": true,
  "keep_original": false,
  "connector": ""
}
```

Expliziter `title` gewinnt (`<Titel>.pdf`, bereinigt); ohne ihn heisst die gemischte Datei nach der Vorderseite: `<Stamm-der-Vorderseite>_merged.pdf`
(Kollisions-Suffix `_2`, `_3`, ...). Bei unterschiedlicher Seitenzahl von Vorder- und Rückseite wird der Eintrag als `error` gemeldet und nichts geschrieben.

**Ergebnis**: einheitlicher Run-Report `{target, kind, applied, actions[]}` mit `kind` = `pairs` und pro Eintrag `path` (Vorder-Quelldatei), `output`
(Misch-Ziel), `action` aus `planned` / `merged` / `error`.

### pdf-merge

Geordnete Aneinanderreihung mehrerer PDFs zu einer neuen PDF (reine Konkatenation - kein Interleaving, das ist `pdf-duplex-merge`; kein OCR, keine
Komprimierung). Die Reihenfolge von `target_paths` ist die Seitenreihenfolge des Ergebnisses; die Reihenfolge ist semantisch, deshalb gibt es bewusst keinen
Ordner-Scan. Die Quellen werden nie geloescht: mit Standard `keep_original=false` wandert jede Quelle nach erfolgreichem Merge in den `.trashbin` des
Ausgabeordners, mit `keep_original=true` wird eine Kopie jeder Quelle unter `.originals/pdf-merge/` geparkt. `output_path` ist optional (Default: Ordner der
ersten Eingabe, Name `<Stamm>_merged.pdf`); eine vorhandene Ausgabedatei wird nie ueberschrieben (Kollisions-Suffix `_2`, `_3`, ...), und ein fehlender
Elternordner ist ein Fehler - Ordner werden nie implizit angelegt. Weniger als 2 Eingaben, ein Nicht-PDF-Pfad, ein fehlender/unlesbarer Pfad oder eine korrupte
PDF erzeugen Fehler je Eintrag, und es wird nichts geschrieben (keine Teil-Merges). Wird nicht vom Orchestrator aufgerufen; Start manuell (Studio, Chat, MCP).

**Input**:

```json
{
  "target_paths": [
    "/Ordner/Dok Teil 1.pdf",
    "/Ordner/Dok Teil 2.pdf"
  ],
  "output_path": "/Ordner/Dok.pdf",
  "apply_changes": true,
  "connector": ""
}
```

**Ergebnis**: einheitlicher Run-Report `{target, kind, applied, actions[]}` mit `kind` = `file`, `target` = Ausgabepfad und genau einem `actions`-Eintrag mit
`output`, `action` = `planned` (Dry-Run, nichts geschrieben) / `merged` / `error`, `size`, `pages`, `inputs[]` je Eingabe `path`, `pages` und den 1-basierten
`range` im Ergebnis zur Pruefung.

### pdf-ocr

Generischer OCR-Prozessor für eine einzelne PDF oder einen Ordner (`recursive: true` auch Unterordner, aber nie `.originals`). PDFs ohne Textebene werden mit
OCRmyPDF (Tesseract `deu+eng`, Deskew, automatische Seitenrotation) aufbereitet und ersetzt; PDFs mit Textebene werden übersprungen (`force: true` ersetzt die
vorhandene Textebene im Force-Modus von OCRmyPDF). `keep_original` (Standard `false`; bei `true` wird das Original vor dem Ersetzen nach
`.originals/pdf-ocr/<Name>` verschoben - Opt-in, weil die Nextcloud-Dateiversionierung den Zustand vor dem OCR bereits sichert). Bei `keep_original=true` bleibt
die Datei mit Fehlermeldung stehen, wenn bereits ein Backup existiert, und ein Backup ohne Zieldatei setzt einen unterbrochenen Lauf fort. Höchstens 200 Dateien
pro Lauf.

- `with_pages_text` (Standard `false`): jede Ergebnis-Action enthält dann zusätzlich `has_text`, einen `text`-Ausschnitt (max. 6000 Zeichen) und `pages_text`
  (pro Seite gedeckelt) — Pipeline-Caller (pdf-scanner-processor) brauchen dann keinen zweiten Download. Standard aus, damit Ordner-Läufe schlanke Ergebnisse
  liefern. Dateien, die per OCR aufbereitet wurden (`replaced` / `planned` mit Text), tragen außerdem `ocr_quality` (`confidence`, `low_confidence`, `metrics`)
  aus der Heuristik `assess-ocr-quality` — `low_confidence` markiert schwache OCR-Ergebnisse (Schwelle `OCR_QUALITY_MIN_CONFIDENCE`, Default `0.6`).
  Übersprungene Dateien mit vorhandener Textebene werden im Pipeline-Modus ebenfalls bewertet, sodass auch eine Müll-Textebene aus einem frühen schlechten
  OCR-Lauf als `low_confidence` markiert und vom Orchestrator an den Vision-Fallback geroutet wird.

**Input**:

```json
{
  "target_path": "/Ordner",
  "recursive": false,
  "force": false,
  "keep_original": false,
  "apply_changes": true,
  "languages": "deu+eng",
  "connector": "",
  "with_pages_text": false
}
```

**Ergebnis**: `{target, kind, applied, actions[]}` mit `action` pro Datei aus `planned` / `replaced` / `skipped` / `error`; `note` meldet Limits und leere
Ergebnisse.

### pdf-resize

Verkleinert bzw. vergrößert die Seiten einer einzelnen PDF auf einen Zielrahmen und skaliert den Inhalt je nach Skaliermodus proportional mit — der eine Step
für beides, Rahmenänderung und proportionale Skalierung (ein separater `pdf-scale`-Step wird bewusst nicht gebaut; KISS: ein Step, drei Skaliermodi). Nur eine
einzelne Datei (bewusst kein Ordner-Modus). `keep_original` (Standard `false`): bei `false` ersetzt die skalierte Datei das Original an Ort und Stelle (die
Nextcloud-Dateiversionierung hält den Stand vor dem Resize); bei `true` wird das Original vor dem Ersetzen unter `.originals/pdf-resize/<name>` geparkt
(Opt-in). Qualitätsversprechen beim Skalieren: Text und Vektoren bleiben bei jedem Faktor scharf, eingebettete Bilder behalten ihre vollen Pixeldaten (nie neu
gerastert), Textebenen und OCR-Ergebnisse bleiben erhalten, und die Operation ist in jedem Modus voll umkehrbar, indem man auf die Originalgröße zurück skaliert
(bis auf Fließkomma-Rundung).

Skalier-Anwendungsfälle als Rezepte:

- A3-Scan -> A4 für einheitliche Archivierung: `target_size: "A4"`, `scale: "fit"` (exakter Sitz, kein Rand)
- A4 -> A5 Booklet: `target_size: "A5"`, `scale: "fit"`
- A5 -> A4 hochskalieren: gleiche Logik, Faktor > 1 (die Grenze ist die Druck-Lesbarkeit, nicht die Datenintegrität)
- Reine Rahmen-Verschiebung ohne Skalierung: `scale: "none"`

**Input**:

```json
{
  "target_path": "/Ordner/Dokument.pdf",
  "target_size": "A4",
  "orientation": "auto",
  "width_mm": 0,
  "height_mm": 0,
  "scale": "none",
  "keep_original": false,
  "apply_changes": true,
  "connector": ""
}
```

- `target_size`: `A3`, `A4`, `A5`, `Letter` oder `custom` (Groß-/Kleinschreibung egal); jeder andere Wert wird vom Schema mit klarer Fehlermeldung abgelehnt.
  Bei `custom` definieren die erforderlichen `width_mm` / `height_mm` (positive Zahlen, maximal eine Dezimalstelle) die Seitengröße.
- `orientation`: `auto` (Standard) wendet die Zielgröße in der Ausrichtung jeder Seite an (effektive sichtbare Größe, MediaBox unter Berücksichtigung von
  `/Rotate`); `portrait` / `landscape` erzwingen die Rahmenausrichtung in Sichtrichtung unabhängig von der Seite. Bei `custom` wird der Parameter ignoriert.
- `scale` (Standard `none`): `none` lässt den Inhalt in der Größe unverändert und zentriert ihn auf dem neuen Rahmen (symmetrische Ränder; Inhalt, der über den
  Rahmen hinausragt, bleibt physisch in der Datei und wird nur in der Darstellung abgeschnitten); `shrink` verkleinert gerade so weit, dass es passt (Faktor \<=
  1, nur bei Überlauf); `fit` skaliert, bis der Inhalt den Rahmen in einer Dimension füllt (Faktor darf > 1 sein; bei den sqrt(2)-Paaren A3/A4/A5 exakt ohne
  Rand). Ein einheitlicher Faktor pro Seite — Verzerrung wird nie angewendet.
- `apply_changes: false` (Dry-Run) meldet `action: "planned"` mit der Seitenvorschau und schreibt nichts.

**Ergebnis**: einheitlicher Run-Report `{target, kind, applied, actions[]}` mit `kind` = `file` und genau einem `actions`-Eintrag mit `path`, `action` aus
`resized` / `planned` / `error`, `target_size`, `orientation`, `scale`, `pages`, pro Seite `page_details` (`size_before` / `size_after` in mm, `offset` in mm
sowie `scale_factor` bei `shrink` / `fit`) und `original?` (Backup-Pfad bei `keep_original`).

### pdf-rotate

Dreht alle oder ausgewählte Seiten einer einzelnen PDF um 90, 180 oder 270 Grad. Nur eine einzelne Datei (bewusst kein Ordner-Modus). `keep_original` (Standard
`false`): bei `false` ersetzt die gedrehte Datei das Original an Ort und Stelle (die Nextcloud-Dateiversionierung hält den Stand vor dem Drehen); bei `true`
wird das Original vor dem Ersetzen unter `.originals/pdf-rotate/<name>` geparkt (Opt-in). Die Drehung ist reine Metadaten-Änderung (`/Rotate`): Inhalts-Streams,
Textebenen und OCR-Ergebnisse bleiben unberührt, die Operation ist also voll umkehrbar, indem man die inverse Drehung anwendet (90 \<-> 270, 180 \<-> 180).

**Input**:

```json
{
  "target_path": "/Ordner/Dokument.pdf",
  "pages": [],
  "rotation": 90,
  "keep_original": false,
  "apply_changes": true,
  "connector": ""
}
```

- `pages`: optionale Liste 1-basierter Seitenzahlen (konsistent mit `split_at` und `start_page`/`end_page`). Leer oder weggelassen = alle Seiten. Seitenzahlen
  außerhalb des Dokuments sind ein harter `error`, niemals ein stilles No-Op.
- `rotation`: Ganzzahl aus der abgeschlossenen Menge `{-90, 90, 180, 270}` (Standard `90`). Der Wert wird zum vorhandenen pro-Seite-`/Rotate`-Wert addiert,
  modulo 360 (`((existing + rotation) % 360 + 360) % 360`), sodass das PDF-Wörterbuch immer den kanonischen positiven Bereich 0 bis 270 behält. `-90` ist das
  akzeptierte Alias für `270` (links drehen). Jeder andere Wert (0, 45, -180, ...) wird vom Schema mit klarer Fehlermeldung abgelehnt.
- `apply_changes: false` (Dry-Run) meldet `action: "planned"` mit der resultierenden Drehung pro Seite und schreibt nichts.

**Ergebnis**: einheitlicher Run-Report `{target, kind, applied, actions[]}` mit `kind` = `file` und genau einem `actions`-Eintrag mit `path`, `action` aus
`rotated` / `planned` / `error`, `pages` (die gewählte Liste oder `"all"`), `rotation`, pro Seite `page_details` (`rotate_before` / `rotate_after` in Grad) und
`original?` (Backup-Pfad bei `keep_original`).

### pdf-split

Teilt eine PDF in Teile und benennt sie; Teile bleiben im Ordner der Originaldatei. `keep_original` (Standard `false`): bei `false` wandert das Original nach
erfolgreichem Split in den `.trashbin` des Ordners (nie geloescht); bei `true` wird es unter `.originals/pdf-split/<Name>` gesichert.

**Input**:

```json
{
  "target_path": "/Ordner/Dokument.pdf",
  "split_at": [
    2,
    4
  ],
  "plan_splits": true,
  "titles": null,
  "model": "mistral-small-latest",
  "apply_changes": true,
  "keep_original": false,
  "connector": "",
}
```

- `split_at`: Seitenzahlen (1-basiert), NACH denen getrennt wird — die angegebene Seite bleibt im vorherigen Teil; gewinnt immer über die Planung. Beispiel:
  `[2, 4]` bei 8 Seiten ergibt die Teile 1-2, 3-4, 5-8. Dieselbe Semantik steht in der Input-Schema-Beschreibung des Feldes `split_at` und in der
  Workflow-Beschreibung. Ein Dry-Run (`apply_changes: false`) liefert `action: "planned"` mit dem genauen `pages`-Bereich jedes Teils, bevor etwas geschrieben
  wird.
- `plan_splits` (Standard `true`): AI-Planung der Trennstellen; `false` ohne `split_at` ist ein Fehler.
- `titles`: explizite Teilnamen (Anzahl muss passen). Ohne `titles` bekommen die Teile Namen nach Schema: `<Stamm>_<Start>-<Ende>.pdf`, Seitenzahlen
  null-gepadded auf 2 Stellen (3 Stellen ab 100 Seiten), z. B. `Scan_01-05.pdf`.

Heuristiken der AI-Planung (im Split-Prompt): Ein NEUES Dokument wird angenommen, wenn sich das Datum ändert, wenn sich eine (laufende) Seitenzahl ändert (z. B.
ein neuer Lauf 'Seite 1 von 2' beginnt) oder wenn oben auf einer Seite ein neuer Firmenname/Briefkopf steht — eine geänderte Firma oder ein geänderter
Vertragspartner bedeutet fast immer ein neues Dokument (z. B. Rechnung). Ausnahme: Ein Firmenname, der nur erscheint, weil eine Fremdleistung im Namen von
jemandem abgerechnet oder durchgerechnet wurde ('Fremdleistung im Namen von XY' / 'on behalf of XY'), ist KEIN neues Dokument. Das Modell prüft außerdem jede
geplante Trennstelle vor dem Finalisieren und entfernt Trennstellen (führt betroffene Teile wieder zusammen), die mitten durch ein kohärentes Dokument schneiden
würden.

**Ergebnis**: einheitlicher Run-Report `{target, kind, applied, actions[]}` mit `kind` = `file` und genau einem `actions`-Eintrag mit `path`, `action` aus
`planned` / `split` / `no_split` / `clarification` / `error`, `pages`, `parts` (pro Teil `pages` z. B. `"1-2"`, `count`, `output`) und `original?`. `pages` (z.
B. `"1-2"`), `count`, `to`.

### pdf-vision

Vision-OCR für gescannte PDFs (#218): rendert Seiten (pypdfium2, standardmäßig 300 dpi JPEG - Umgebungsvariablen `VISION_RENDER_DPI`/`VISION_JPEG_QUALITY` - mit
der längsten Kante bei `VISION_MAX_RENDER_PX` = 4000 px gedeckelt für übergroße Seiten) und liest sie mit einem vision-fähigen Chat-Modell (base64-JPEG-Teile,
max. 3 Bilder pro Request). Die Transkription kommt als Markdown zurück (Tabellen als Pipe-Tabellen); außerdem klassifiziert das Modell den Dokumenttyp und
listet nicht-gedruckte Elemente (Handschrift, Stempel, Unterschriften, Checkboxen) mit Art, Position und wörtlichem Inhalt - diese landen nur im Sidecar und im
Lauf-Report. Der Vision-Text fließt in Duplex-Erkennung und Split-Planung im Orchestrator ein - die durchsuchbare Textebene der PDF wird nie ersetzt.

**Input**:

```json
{
  "target_path": "/Ordner",
  "recursive": false,
  "start_page": null,
  "end_page": null,
  "apply_changes": true,
  "model": "",
  "connector": ""
}
```

- `start_page` / `end_page`: optionaler inklusiver 1-basierter Seitenbereich; jeder Wert einzeln, beide oder keiner (leer = unbegrenzt, also das ganze
  Dokument). Validierung: `1 <= start_page <= end_page <= Seitenzahl`, sonst schlägt die Datei mit einem klaren Fehler fehl. Nicht zusammenhängende Seitenmengen
  sind außerhalb des Scopes - dafür mehrere Aufrufe. Zweck: große Dokumente kostenbewusst halten, wenn nur ein Abschnitt von Interesse ist.
- Alle Seiten des Bereichs werden gelesen - die alte Logik "Seiten mit vorhandener Textebene überspringen" gibt es nicht mehr: eine vorhandene, aber kaputte
  Textebene ist genau der Fall, für den pdf-vision existiert (#218). Pro Datei gedeckelt durch `MAX_VISION_PAGES` (Default 8).
- `model`: leer = Umgebungsvariable `PDF_VISION_MODEL` (Default `mistral-small-latest`, vision-fähig).
- `apply_changes=false` (Dry-Run) plant alles und schreibt nichts.

**Ergebnis-Speicherung** (`apply_changes=true`): ein einzelnes Markdown-Sidecar `<Name>.md` neben der PDF (nie überschreiben - Kollision bekommt `_2`-Suffix)
mit Metadaten-Header (Quelldatei, Modell, Confidence, Lauf-Datum, verarbeiteter Seitenbereich), einem Abschnitt `## Page N` pro verarbeiteter Seite (Tabellen
als Markdown-Tabellen) und einem abschließenden Abschnitt `## Detected elements`. Die Quell-PDF wird nie verändert - das Sidecar ist die einzige Ausgabe.

**Ergebnis**: `{target, kind, applied, actions[]}`; `action` pro Datei aus `vision_pass` / `planned` / `error`, mit `pages`, `page_range`, `model`,
`confidence`, `low_confidence`, `text`, `document_type`, `elements`, `sidecar`.
