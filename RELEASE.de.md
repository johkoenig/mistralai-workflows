<!-- SPDX-License-Identifier: AGPL-3.0-only -->

<!-- SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors -->

# Release-Prozess (Two-PR-Mainline-Flow)

Dieses Dokument beschreibt, wie Releases dieses Repositories erstellt werden. Es ist die normative Beschreibung für Issue #311 und ersetzt den Release-Flow v2
(Issue #95): Es gibt kein `release/*`-Branch, keinen RC-Commit und kein `maint/*`-Branch mehr. Die Implementierung liegt in `.github/workflows/release-tag.yml`
und `.github/scripts/` (`prepare_release.py`, `bump_unreleased.py`, `release_tag.py`).

## Die Idee

Ein Release besteht aus **zwei Pull Requests nach `main`**, die beide nur Versions- und Changelog-Änderungen tragen:

1. **Der Release-PR** trägt die finale Version `X.Y.Z` in allen fünf `pyproject.toml`-Dateien und den Changelog-Rollover (`## Unreleased` wird zu
   `## [X.Y.Z] - YYYY-MM-DD` in beiden Changelogs). Er wird lokal mit `prepare_release.py` vorbereitet und nach grüner CI gemergt. Der Merge-Commit auf `main`
   ist der einzige Commit, der jemals eine finale Version trägt.
2. **Der Release-Tag-Workflow** startet bei diesem Merge und wartet auf die CI-Aggregate des exakten Heads (`ci-gate` und
   `DEV-50: all checks are green before merge`). Erst dann erstellt er den annotierten Tag `vX.Y.Z` und das GitHub-Release, einschließlich des
   `sbom.spdx.json`-SBOM-Assets, schließt den Milestone und führt einen Health-Check aus. Alle Schreibzugriffe laufen über das `RELEASE_TOKEN` (Owner-PAT);
   `GITHUB_TOKEN` bleibt read-only.
3. **Der Next-Dev-PR** hebt alle fünf `pyproject.toml`-Dateien auf `X.Y.(Z+1).dev0` an und erzeugt einen frischen, leeren `## Unreleased`-Abschnitt in beiden
   Changelogs. Der Release-Tag-Workflow überspringt Entwicklungsversionen und unveränderte Versionen und taggt den Bump daher nie.
4. **Hotfixes und Rollback sind neue Patch-Releases auf `main`**. Tags werden nie umgeschrieben oder gelöscht, und es werden keine Release-Branches behalten.

## Der Flow auf einen Blick

```mermaid
flowchart TD
    A["lokal vorbereiten: prepare_release.py X.Y.Z - 5 pyprojects final + Changelog-Rollover"] --> B["Short-lived Branch pushen und Release-PR nach main öffnen (Label release)"]
    B --> C["CI grün + menschliche Genehmigung; Auto-Merge eingereiht; Merge nach main"]
    C --> D["Release-Tag-Workflow: auf ci-gate + EG-Aggregate des exakten Merge-Commit warten"]
    D --> E["annotierter Tag vX.Y.Z + GitHub-Release mit sbom.spdx.json + Milestone-Schließung + Health-Check"]
    E --> F["Next-Dev-PR: bump_unreleased.py - X.Y.(Z+1).dev0 + frisches Unreleased nach main"]
    F --> G["main trägt die nächste .dev0-Version; Release-Tag überspringt Dev-Versionen"]
```

## Den Release-PR vorbereiten (lokal)

1. Fetchen und vom aktuellen `origin/main` abzweigen (zum Beispiel `chore/release-v0-10-1`).
2. `python .github/scripts/prepare_release.py X.Y.Z` ausführen. Das Skript bricht fehl, wenn die fünf pyprojects beim aktuellen Stand nicht übereinstimmen, wenn
   das Argument kein schlichtes `X.Y.Z` ist, wenn ein Changelog keinen `## Unreleased`-Abschnitt hat oder wenn die Release-Überschrift bereits existiert. Es
   setzt die finale Version in alle fünf pyprojects und rolled beide Changelogs (leere Kategorien werden entfernt, Link-Definition wird sortiert eingefügt).
3. **Nur** die fünf pyprojects und die zwei Changelogs committen, den Branch pushen und den PR nach `main` mit dem Label `release` öffnen (Release-PRs sind von
   der Issue-Referenz-Pflicht ausgenommen, EG-DEV-30). Vorschlag für den Titel: `chore(release): prepare release vX.Y.Z`.
4. Die vollständige CI läuft auf dem PR; `pr-enable-autocomplete.yaml` reiht Auto-Merge ein. Du bestätigst den PR trotzdem - diese Genehmigung plus grüne CI ist
   das effektive Gate.

## Der `release-tag`-Workflow (automatisch nach dem Merge)

Workflow `.github/workflows/release-tag.yml`, ausgelöst durch Pushes nach `main`, die eine der fünf pyprojects oder einen der beiden Changelogs berühren, sowie
per `workflow_dispatch` für manuelle Recovery (Inputs `tag` und `commit`).

- **Detect** liest die Projektversion am exakten Commit über die API. Eine Entwicklungsversion (`.devN`) oder eine gegenüber dem vorherigen main-Commit
  unveränderte Version wird übersprungen; ein nicht übereinstimmender Workspace lässt den Lauf fehlschlagen.
- **Wait for CI** pollt die Check-Runs des Commits alle 10 Sekunden (Timeout 600 Sekunden), bis die Aggregate-Checks `ci-gate` und
  `DEV-50: all checks are green before merge` auf diesem exakten Commit `completed`/`success` sind. Jede andere Conclusion bricht das Release ab. Das
  Metadata-Aggregate `DEV-50: metadata checks are green before merge` läuft nur auf Pull-Request-Events und ist daher nicht Teil des Push-Waits.
- **Finalize** (mit `RELEASE_TOKEN`) validiert: dieselbe finale Version in allen fünf pyprojects, genau eine datierte `## [X.Y.Z]`-Überschrift in jedem
  Changelog, nicht-leere Release Notes und eine Version, die strikt neuer ist als jeder andere `vX.Y.Z`-Tag. Ein existierender Tag auf einem anderen Commit ist
  ein Fehler - Tags werden nie umgeschrieben. Danach wird der **annotierte** Tag erstellt, der SPDX-SBOM mit dem gepinnten, sha256-verifizierten `syft`-Binary
  gebaut und das GitHub-Release **mit dem `sbom.spdx.json`-Asset im selben Release-Create-Aufruf** erzeugt (immutable Releases verweigern spätere Uploads). Zum
  Schluss wird der Milestone mit dem Titel `X.Y.Z` geschlossen und ein Health-Check ausgeführt (Tag-Ziel, Release-Asset, Milestone-Status).
- Der Lauf ist idempotent: Ein existierender Tag auf demselben Commit und ein existierendes Release mit Asset werden verifiziert und übersprungen, sodass ein
  Re-Run aus der Actions-UI sicher ist.

## Der Next-Dev-PR (lokal)

Nach dem Merge des Release-PR und dem vorhandenen Tag erneut von `main` abzweigen und `python .github/scripts/bump_unreleased.py` ausführen (optional mit
`RELEASE_VERSION=X.Y.Z`). Das Skript fügt den frischen, leeren `## Unreleased`-Block (alle sechs Keep-a-Changelog-Kategorien) über der Release-Überschrift in
beiden Changelogs ein und setzt `X.Y.(Z+1).dev0` in alle fünf pyprojects. Es ist idempotent. Nur diese sieben Dateien committen und den PR nach `main` mit dem
Label `release` öffnen. Der Merge setzt die nächste Entwicklungsversion auf `main`; der Release-Tag-Workflow überspringt ihn.

## Ein Release Schritt für Schritt (der menschliche Teil)

1. Sicherstellen, dass `main` grün ist. Die Version aus der Dev-Basis und den gemergten PRs wählen: `feat` → Minor, `breaking` → Major, sonst Patch (die
   Dev-Version `X.Y.(Z+1).dev0` legt den Patch `X.Y.(Z+1)` nahe).
2. Den Release-PR wie oben beschrieben vorbereiten, nach grüner CI bestätigen und mergen.
3. Den `release-tag`-Workflow beobachten: Er wartet auf die CI des Merge-Commit und taggt und published dann. Der Health-Check muss bestehen.
4. Den Next-Dev-PR vorbereiten und mergen. Fertig - `main` trägt die nächste `.dev0`-Version.

## Hotfixes und Rollback

- **Hotfix**: ein normales Patch-Release auf `main` - der Fix geht in den Release-PR zusammen mit `prepare_release.py X.Y.(Z+1)`. Kein `hotfix/*`-Branch und
  kein Tag des alten Releases wird angefasst.
- **Rollback**: Die unerwünschte Änderung revertten und als neues Patch-Release ausliefern. Tags werden nie umgeschrieben oder gelöscht (Tag-Ruleset).
- **Fehlgeschlagener Workflow-Lauf**: Von der Actions-UI neu starten (jede Stage ist idempotent) oder per **Run workflow** (`workflow_dispatch`) mit explizitem
  `tag` und `commit` einen manuellen Recovery-Lauf starten.

## Einmaliges Setup (diese Liste einmal durcharbeiten)

### 1. Repository-Einstellungen

- [ ] **Settings → General → Pull requests**:
  - [ ] **Allow merge commits** — AN (exakte Formulierung; der Workflow `pr-enable-autocomplete.yaml` merged mit `--merge`)
  - [ ] **Allow auto-merge** — AN (der Workflow `pr-enable-autocomplete.yaml` reiht es ein)
  - [ ] **Automatically delete head branches** — AN (löscht die short-lived Release- und Bump-Branches nach dem PR-Merge)
- [ ] **Settings → Actions → General**:
  - [ ] "Allow GitHub Actions to create and approve pull requests" — **AUS** (least privilege; Release- und Bump-PRs öffnest du selbst)

### 2. Secret `RELEASE_TOKEN` (Settings → Secrets and variables → Actions)

- [ ] Ein **fine-grained PAT** für das eigene Benutzerkonto anlegen, auf dieses Repository beschränkt. Unter "Repository permissions" setzen:
  - [ ] **Metadata** — Read-only (verpflichtend, nicht änderbar)
  - [ ] **Contents** — Read and write (Tags und Releases)
  - [ ] **Issues** — Read and write (Milestone-Schließung)
  - [ ] **Workflows** — Read and write (verpflichtend: Tag-Pushes referenzieren Commits mit `.github/workflows/`-Dateien und werden sonst mit GH013 abgelehnt)
  - [ ] **Pull requests** — nicht mehr erforderlich (keine automatisierte PR-Erstellung seit Ersetzung von Flow v2)
- [ ] Als **Repository-Secret** mit dem Namen `RELEASE_TOKEN` hinzufügen.
- [ ] Das Token gehört dem Repo-Owner und passt daher zum **Admin-Bypass** des Tag-Rulesets unten.

### 3. Rule Sets (Settings → Rules → Rule sets)

- [ ] **Main-Branch** (unverändert): Bypass **Repository admin**, Ziel `main`, Löschungen beschränken, Pull Request mit 1 Genehmigung und Code-Owner-Review
  verlangen, Status-Checks `ci-gate`, `DEV-50: all checks are green before merge` und `DEV-50: metadata checks are green before merge` verlangen, Force-Pushes
  blocken.
- [ ] **Release-Tags** (unverändert): Bypass **Repository admin**, Ziel-Tags `v*`, Erstellung, Updates und Löschungen beschränken, Force-Pushes blocken - nur
  `RELEASE_TOKEN` kann Tags anlegen, Tags sind unveränderlich.
- [ ] **Release-Branches `release/*` und Maint-Branches `maint/*`**: Diese Rulesets werden mit diesem Flow **entfernt** - es existieren keine solchen Branches
  mehr. Die alten `release/vX.Y.Z`-Branches können gelöscht werden, sobald der neue Flow live ist.

### 4. CI-Verdrahtung

- [ ] `ci.yml` (produktive Pipeline) und `eg.yml` (Engineering-Guidelines-Pipeline) triggern auf `pull_request` (alle Basen) und auf Pushes nach `main`;
  `eg-pr-metadata.yml` triggern auf Pull-Request-Metadata-Events, und `eg-issue-metadata.yaml` unterstützt die Issue-Triage auf `issues`-Events.
- [ ] Die in der Main-Ruleset genannten Required Status Checks existieren als Check-Namen: `ci-gate` (ci.yml), `DEV-50: all checks are green before merge`
  (eg.yml) und `DEV-50: metadata checks are green before merge` (eg-pr-metadata.yml) - jeder Aggregate-Job braucht jeden anderen Job seines Workflows und
  schlägt fehl, wenn irgendeiner nicht grün ist. Nach jeder Workflow-Änderung mit Aggregate-Jobs die Ruleset-Contexts per API gegen die tatsächlichen
  Check-Run-Namen abgleichen.
- [ ] `codeql.yml` läuft die CodeQL-Analyse auf jedem Pull Request und auf Pushes nach `main`; das blockierende Alert-Gate ist der Schritt
  `CodeQL alerts on the PR head` in `static-security` (eg.yml), daher ist der Check `Analyze (python)` selbst informativ.

## Skripte (`.github/scripts/`)

| Skript                     | Verwendet von             | Zweck                                                                    |
|--------------------------|-------------------------|------------------------------------------------------------------------|
| `prepare_release.py X.Y.Z` | lokal, Release-PR-Branch  | finale Version in 5 pyprojects + Changelog-Rollover in beiden Changelogs |
| `bump_unreleased.py`       | lokal, Next-Dev-PR-Branch | nächste Dev-Version + frisches Unreleased (idempotent)                   |
| `release_tag.py`           | Release-Tag-Workflow      | `detect`, `wait-ci`, `finalize` (Tag, Release, SBOM, Milestone, Health)  |

## Versionsregeln

- Eine Projektversion überall: Root-`pyproject.toml` + die vier Member-pyprojects werden nur gemeinsam geändert.
- Zwischen Releases trägt `main` `X.Y.(Z+1).dev0` (PEP 440). Der Release-Merge-Commit ist der einzige Commit auf `main` mit einem finalen `X.Y.Z`, und genau auf
  diesen Commit zeigt der annotierte Tag `vX.Y.Z`.
- Die nächste Release-Version wählt der Mensch aus der Dev-Basis plus den gemergten PR-Titeln; `release_tag.py` validiert die finale Version, den
  Changelog-Rollover in beiden Sprachen und die Tag-Priorität (ein Release ist strikt neuer als jeder andere Tag). Entwicklungsversionen werden nie getaggt.
