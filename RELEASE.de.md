<!-- SPDX-License-Identifier: AGPL-3.0-only -->

<!-- SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors -->

# Release-Prozess (Release-Flow v2)

Dieses Dokument beschreibt, wie Releases dieses Repos gemacht werden. Lies es, wenn du zum ersten Mal ein Release auslöst oder verstehen willst, was die
Workflows `release-invoke` / `release-finalize` tun. Es ist die normative Beschreibung zu Issue #95; die Implementierung liegt in
`.github/workflows/release-invoke.yml`, `.github/workflows/release-finalize.yml` und `.github/scripts/`.

## Die Idee

Ein Release ist **kein** Commit auf `main`. Stattdessen:

1. **main trägt immer nur eine Entwicklungsversion** (`X.Y.(Z+1).dev0` in allen fünf `pyproject.toml`). Der `## Unreleased` in beiden Changelogs ist nur direkt
   nach dem Bump auf die nächste Dev-Version leer; danach sammelt er die Einträge bis zum nächsten Release. Eine finale oder RC-Version landet nie auf main.
2. **Ein fertiges Release hängt an seinem eigenen Branch `release/vX.Y.Z`** (bleibt für immer bestehen): Dort tragen die pyprojects die finale Version `X.Y.Z`,
   der Branch ist per Ruleset gelockt, der annotierte Tag `vX.Y.Z` zeigt auf seinen finalen Commit, und das GitHub-Release (mit `sbom.spdx.json`-SBOM-Asset) ist
   am Tag verlinkt.
3. **Das Starten eines Releases öffnet zwei parallele PRs**: PR #A finalisiert den Release-Branch, PR #B bumpt main auf die nächste Dev-Version. Du genehmigst
   beide, alles andere läuft automatisch.
4. **In der RC-Phase** (pyproject-Version `X.Y.ZrcN`) nimmt der Release-Branch keine direkten Commits an. Fixes gehen als PR gegen `release/vX.Y.Z` und werden
   automatisch in beide PRs gerebased (siehe unten) - main bekommt sie so über PR #B, ohne separaten Cherry-pick.
5. **Es gibt kein Rollback.** Ein initiiertes Release kann nie zurückgenommen werden. Wird es nie finalisiert, wird der Release-Branch einfach verworfen; falls
   der Bump-PR bereits gemerged wurde, wird diese Version zur „Geisterversion" und nie released. Rollback ist immer ein neues Patch-Release; Tags werden nie
   umgeschrieben oder gelöscht.

## Der Ablauf auf einen Blick

Farben/Formen im Diagramm: **blaues Stadium = Pipeline-Schritt**, **grün = Branch**, **gelbes Stadium = Pull Request**, **rot = automatische Folgeaktion**,
**lila = Ergebnis**.

```mermaid
flowchart TD
    classDef pipeline fill:#dbeafe,stroke:#2563eb,stroke-width:2px,color:#1e3a8a
    classDef branch fill:#dcfce7,stroke:#16a34a,color:#14532d
    classDef pr fill:#fef9c3,stroke:#ca8a04,color:#713f12
    classDef action fill:#ffe4e6,stroke:#e11d48,color:#881337
    classDef result fill:#ede9fe,stroke:#7c3aed,color:#4c1d95

    D(["release-invoke: manueller Dispatch (bump=auto)"]):::pipeline --> G{"Guards ok? Commits auf main seit letztem Bump, main-CI gruen, Tag fehlt, RELEASE_TOKEN vorhanden, kein offener Release-PR/Branch"}:::pipeline
    G -->|ja| V["Version vX.Y.Z aus pyproject-Dev-Version + gemergten PR-Titeln seit letztem Bump berechnen"]:::pipeline
    G -->|nein| STOP(["Abbruch mit Begruendung - es passiert nichts"]):::pipeline
    V --> R["Branch release/vX.Y.Z - Commit 1: Changelog auf [X.Y.Z], 5 pyprojects auf X.Y.Zrc1"]:::branch
    R --> F["Branch maint/finalize-vX.Y.Z - Commit 2: pyprojects rc1 auf X.Y.Z"]:::branch
    F --> PRA(["PR #A: finalize -> release/vX.Y.Z (du genehmigst; Auto-Merge queued)"]):::pr
    F --> B["Branch maint/bump-to-vX.Y.Z - Commit 3: pyprojects auf X.Y.(Z+1).dev0, frischer Unreleased"]:::branch
    B --> PRB(["PR #B: bump -> main (du genehmigst; Auto-Merge queued; Head-Branch auto-geloescht)"]):::pr
    R -->|"Push in RC-Phase: RC-Fix per PR gemerged"| REB["release-finalize / rebase-chain: finalize auf Release-Tip gerebased, bump auf neuen Finalize-Tip (nur solange PR #B offen; sonst Cherry-pick nach main manuell)"]:::action
    REB --> PRA
    REB --> PRB
    PRA -->|"Merge pusht den Commit mit finaler Version"| FIN["release-finalize / finalize: annotierter Tag vX.Y.Z + GitHub Release MIT sbom.spdx.json im selben Create-Aufruf + Milestone + Health"]:::action
    PRB -->|"Merge"| MAIN(["main: X.Y.(Z+1).dev0 + leerer Unreleased"]):::result
```

## Die beiden Pipelines

### `release-invoke` — der manuelle Start

Workflow `.github/workflows/release-invoke.yml`, nur per **workflow_dispatch** auslösbar (Run workflow). Ein kurzer Job (kein Polling, kein Warten): Guards,
Version berechnen, drei Branches mit ihren Commits anlegen, zwei PRs öffnen - dann endet der Job. Details:

- **Guards** (`.github/scripts/release_guards.py`, fail-closed, jeweils mit klarer Begründung):
  - auf `main` gibt es Commits seit dem letzten Bump (sonst gibt es nichts zu releasen; der `## Unreleased`-Abschnitt ist bewusst nicht das Kriterium - ein
    Release kann auch nur aus Dependency-Updates bestehen, die nie im Changelog landen)
  - der neueste `ci.yml`-Lauf auf `main` ist grün - läuft er noch, wartet der Guard begrenzt (`MAX_CI_WAIT_S` = 600 s); direkt nach einem Merge dispatchen ist
    also ok
  - Tag `v<berechnet>` existiert noch nicht
  - Repo-Secret `RELEASE_TOKEN` ist gesetzt (nur Anwesenheit wird geprüft, nie ausgegeben)
  - es gibt keinen offenen PR mit Label `release` und keinen Branch `release/v<berechnet>` (idempotent: erneutes Dispatchen meldet nur, was zu genehmigen ist)
- **Version**: aus der Dev-Version in den fünf `pyproject.toml`-Dateien auf main berechnet (`X.Y.(Z+1).dev0` → Patch `X.Y.(Z+1)`, Minor `X.(Y+1).0`, Major
  `(X+1).0.0`), mit dem Bump-Typ aus den seit dem letzten Bump-Commit gemergten PR-Titeln (`feat` mit oder ohne Scope → minor, `breaking` → major, sonst patch);
  der Input `bump` überschreibt das. Ein abgebrochenes (Ghost-)Release wird automatisch übersprungen, weil sein Bump-PR die Dev-Version schon über die nie
  releaste Nummer hinausbewegt hat. Die gemergten PR-Titel werden nach dem letzten `chore(release): bump to vX.Y.(Z+1).dev0`-Commit auf main gesammelt (den PR
  #B direkt nach einem Release hinterlässt; ältere Bump-Commits ohne Scope werden weiterhin erkannt); vor dem ersten v2-Release nach dem letzten von main
  erreichbaren Tag. Tags sind NICHT die Versionsquelle - Release-Tags zeigen auf `release/vX.Y.Z`, das nie nach main gemergt wird, daher kann `git describe` von
  main aus den neuesten Tag nicht sehen (Issue #142); der höchste Repo-weite Tag dient nur einer fail-closed Konsistenzprüfung (berechnetes Next muss neuer
  sein) und den „existiert-schon"-Guards.
- **Branches + Commits**, jeder mit Diff-Whitelist, damit ein Pipeline-Bug keinen Code in ein Release schmuggeln kann:
  - `release/vX.Y.Z` — Commit 1 `chore(release): prepare release vX.Y.Z (rc1)`: `prepare_release.py X.Y.Z --rc 1` → Changelog `## Unreleased` wird in beiden
    Changelogs zu `## [X.Y.Z] - <Datum>` (leere Kategorien gestrichen, Link-Definition ergänzt), alle 5 pyprojects → `X.Y.Zrc1`. Erlaubte Dateien: 5 pyprojects
    \+ 2 Changelogs.
  - `maint/finalize-vX.Y.Z` — Commit 2 `chore(release): finalize release vX.Y.Z`: `finalize_release.py X.Y.Z` → pyprojects rc1 → `X.Y.Z`. Erlaubt: nur die 5
    pyprojects. Öffnet **PR #A** (Base `release/vX.Y.Z`, Label `release`).
  - `maint/bump-to-vX.Y.Z` (vom Finalize-Tip) — Commit 3 `chore(release): bump to vX.Y.(Z+1).dev0`: `bump_unreleased.py` → pyprojects auf nächste Dev-Version,
    frischer leerer `## Unreleased` (alle sechs Kategorien) in beiden Changelogs. Erlaubt: 5 pyprojects + 2 Changelogs. Öffnet **PR #B** (Base `main`, Label
    `release`).
- Alle git-Pushes und beide PR-Erstellungen authentifizieren mit `RELEASE_TOKEN` per `http.extraHeader` (`Authorization: Basic …`) - das Token steht nie in
  einer URL und wird nie ausgegeben.

### `release-finalize` — die automatische Folgekette

Workflow `.github/workflows/release-finalize.yml`, ausgelöst durch **jeden Push auf `release/*`**. Kein Polling; das Push-Event ist der Trigger.

- Job `detect` liest die Projektversion aus dem Root-`pyproject.toml` des gepushten Commits und klassifiziert die Phase: `X.Y.ZrcN` → **rc**, plain `X.Y.Z` →
  **final**.
- Job `rebase-chain` (RC-Phase): Ein RC-Fix wurde per PR auf `release/vX.Y.Z` gemerged. `release_rebase.py` rebased `maint/finalize-vX.Y.Z` auf den neuen
  Release-Tip und pusht mit `--force-with-lease` (PR #A aktualisiert sich von allein), danach `maint/bump-to-vX.Y.Z` auf den neuen Finalize-Tip - **aber nur,
  solange PR #B noch offen ist**; ist #B bereits gemerged, loggt das Skript, dass der Fix manuell auf main gecherry-pickt werden muss. Rebase-Konflikte brechen
  sauber mit Fehler ab (RC-Fixes dürfen die Versionszeilen der pyprojects nicht anfassen).
- Job `finalize` (Final-Phase - kommt durch den Merge von PR #A): idempotent.
  1. Annotierten Tag `vX.Y.Z` pushen (`git tag -a`, git-Identität gesetzt, `RELEASE_TOKEN` per `http.extraHeader`; wird übersprungen, falls der Tag schon
     existiert). Das Tag-Ruleset erlaubt das nur über den Admin-Bypass - deshalb muss das Token dem Repo-Owner gehören.
  2. SPDX-SBOM mit gepinntem, sha256-verifiziertem `syft`-Binary erzeugen.
  3. Release-Notes aus dem Changelog-Abschnitt `## [X.Y.Z]` extrahieren.
  4. GitHub-Release **mit dem `sbom.spdx.json`-Asset im selben `gh release create`-Aufruf** anlegen - immutable Releases verweigern spätere Asset-Uploads,
     deshalb muss das Asset beim Anlegen mitgegeben werden.
  5. Milestone `X.Y.Z` schließen.
  6. Health-Check: Tag vorhanden, Release hat SBOM-Asset, Milestone geschlossen; schlägt bei jeder Lücke laut fehl (`::error::` + Exit non-zero), ein Re-Run ist
     sichtbar und sicher.

Beide PRs (#A und #B) durchlaufen das volle CI-Quality-Gate (`ci.yml` feuert auf jedem `pull_request`), und `pr-enable-autocomplete.yaml` reiht Auto-Merge
automatisch ein für die Bases `main` und `release/*`. Auto-Merge ist nur eine Warteschlange: Sie kann nicht selbst approven - **du genehmigst jeden PR weiterhin
selbst**; diese Genehmigung plus grüne CI ist das eigentliche Gate.

## Branches und PRs

| Name                    | Zweck                                                                                                 | Lebenszyklus                                             |
|-----------------------|-----------------------------------------------------------------------------------------------------|--------------------------------------------------------|
| `main`                  | Entwicklung; immer eine `.dev0`-Version                                                               | durch das main-Ruleset geschützt (PR-Pflicht)            |
| `release/vX.Y.Z`        | das Release: rc1 nach Commit 1, final `X.Y.Z` nach Merge von PR #A; Tag + GitHub-Release hängen daran | bleibt für immer, per `release/*`-Ruleset gelockt        |
| `maint/finalize-vX.Y.Z` | technischer Branch für Commit 2 / PR #A                                                               | nach Merge von PR #A automatisch gelöscht (Repo-Setting) |
| `maint/bump-to-vX.Y.Z`  | technischer Branch für Commit 3 / PR #B                                                               | nach Merge von PR #B automatisch gelöscht (Repo-Setting) |

## Ein Release Schritt für Schritt (der manuelle Teil)

1. main ist grün und hat Commits seit dem letzten Bump.
2. Workflow **release-invoke** starten (Actions → release-invoke → Run workflow; `bump` default `auto`).
3. Der Lauf legt die drei Branches an und öffnet **PR #A** und **PR #B**. Review sie (die Diffs sind auf Versions-/Changelog-Dateien whitelisted).
4. **PR #A** und **PR #B** approven. Auto-Merge (automatisch queued) mergt sie, sobald die CI grün ist.
5. Der Merge von PR #A triggert `release-finalize`: Tag, GitHub-Release + SBOM, Milestone, Health. Der Merge von PR #B setzt die nächste `.dev0`-Version auf
   main.

Das ist alles. Schlägt ein Workflow-Run fehl, im Actions-UI erneut laufen lassen - jede Stufe ist idempotent (existierender Branch / offener PR / Tag / Release
wird erkannt und übersprungen).

## RC-Fixes, Hotfixes, Geisterversionen

- **RC-Fix** (Release gestartet, noch nicht finalisiert): PR gegen `release/vX.Y.Z` öffnen. Sein Merge triggert die Rebase-Kette, die den Fix in PR #A und
  (solange offen) PR #B trägt - main bekommt ihn über PR #B, kein manueller Cherry-pick. Ist PR #B bereits gemerged, cherry-picke den Fix selbst auf main.
- **Hotfix nach einem Release**: Branch `hotfix/X.Y.(Z+1)` vom Tag `vX.Y.Z`, Fix, PR nach main; oder neues Release via release-invoke mit `bump=patch`.
- **Geisterversion**: ein initiiertes, aber nie finalisiertes Release - Release-Branch verwerfen; die Version bleibt unreleased, weil main sie bereits
  übersprungen hat.

## Einmalige Einrichtung (diese Liste einmal durcharbeiten)

### 1. Repo-Einstellungen

- [ ] **Settings → General → Pull requests**:
  - [ ] **Allow merge commits** — AN (exaktes Wording; der Workflow `pr-enable-autocomplete.yaml` merged mit `--merge`)
  - [ ] **Allow auto-merge** — AN (darauf queued der Workflow `pr-enable-autocomplete.yaml`)
  - [ ] **Automatically delete head branches** — AN (löscht `maint/*` nach dem Merge ihrer PRs; `release/*` sind Base-Branches und werden nie auto-gelöscht)
- [ ] **Settings → Actions → General**:
  - [ ] „Allow GitHub Actions to create and approve pull requests" — **AUS** (Least Privilege; PRs und Tags werden mit `RELEASE_TOKEN` erstellt)

### 2. Secret `RELEASE_TOKEN` (Settings → Secrets and variables → Actions)

- [ ] **Fine-Grained-PAT** für dein User-Konto erstellen, auf dieses Repo beschränkt. Unter „Repository permissions" setzen (Reihenfolge und Wording wie im
  Backend gelistet):
  - [ ] **Metadata** — Read-only (Pflicht, nicht änderbar)
  - [ ] **Contents** — Read and write
  - [ ] **Issues** — Read and write
  - [ ] **Pull requests** — Read and write
  - [ ] **Workflows** — Read and write (Pflicht: Tag-Pushes, die auf Commits mit `.github/workflows/`-Dateien zeigen, werden sonst mit GH013 abgelehnt)
- [ ] Als **Repository-Secret** namens `RELEASE_TOKEN` hinterlegen.
- [ ] Das Token gehört dem Repo-Owner und greift damit in den Admin-Bypass der Rulesets unten.

### 3. Rule sets (Settings → Rules → Rule sets → „New ruleset"; Regel-Namen und Reihenfolge wie im Backend gelistet)

- [ ] **Main branch**:
  - [ ] Bypass-Liste: **Repository admin**, „Always allow"
  - [ ] Target-Branches: `main`
  - [ ] **Restrict deletions** — AN
  - [ ] **Require a pull request before merging** — AN:
    - [ ] **Required approvals**: 1
    - [ ] **Require review from Code Owners** — AN (`CODEOWNERS` = Repo-Owner; direkte Pushes auf main werden abgelehnt: „Changes must be made through a pull
      request")
  - [ ] **Require status checks to pass before merging** — AN:
    - [ ] **Require branches to be up to date before merging** — AN (offene Entscheidung auf `main`, verfolgt in Issue #276)
    - [ ] required checks: genau drei — `ci-gate` (ci.yml, Produktiv-Pipeline), `eg` (eg.yml, Engineering-Guidelines-Pipeline) und
      `DEV-50: metadata checks are green before merge` (eg-pr-metadata.yml), jeweils der Aggregate-Job, der fehlschlägt, wenn irgendein anderer Job seines
      Workflows nicht grün ist; alle anderen Jobs sind informativ
  - [ ] **Block force pushes** — AN
- [ ] **Release tags**:
  - [ ] Bypass-Liste: **Repository admin**, „Always allow" (damit `RELEASE_TOKEN` Tags anlegen kann, `GITHUB_TOKEN` nicht)
  - [ ] Target-Tags: `v*` (ohne `refs/tags/`-Präfix)
  - [ ] **Restrict creations** — AN
  - [ ] **Restrict updates** — AN
  - [ ] **Restrict deletions** — AN
  - [ ] **Block force pushes** — AN
- [ ] **Release branches**:
  - [ ] Bypass-Liste: **Repository admin**, „Always allow" (damit die Pipeline den Branch anlegen und Commit 1 sowie die Merge-Commits der RC-Fixes pushen kann)
  - [ ] Target-Branches: `release/*` (ohne `refs/heads/`-Präfix)
  - [ ] **Restrict updates** — AN (Pipeline über Admin-Bypass, Menschen über PRs)
  - [ ] **Restrict deletions** — AN
  - [ ] **Require a pull request before merging** — AN:
    - [ ] **Required approvals**: 1
    - [ ] **Require review from Code Owners** — AN
    - [ ] **Allowed merge methods**: nur **Allow merge commits** (der Autocomplete-Workflow merged mit `--merge`)
  - [ ] **Require status checks to pass before merging** — AN, genau drei Checks:
    - [ ] `ci-gate` (ci.yml), `eg` (eg.yml) und `DEV-50: metadata checks are green before merge` (eg-pr-metadata.yml) — die Aggregate-Jobs, die fehlschlagen,
      wenn irgendein anderer Job ihres Workflows nicht grün ist; alle anderen Jobs sind informativ
  - [ ] **Block force pushes** — AN
- [ ] **Maint branches**:
  - [ ] Bypass-Liste: **Repository admin**, „Always allow" (die Pipeline pusht/force-pusht diese Branches)
  - [ ] Target-Branches: `maint/*` (ohne `refs/heads/`-Präfix)
  - [ ] **Restrict updates** — AN
  - [ ] **Restrict deletions** — AN
  - [ ] **Block force pushes** — AN

### 4. CI-Verkabelung

- [ ] `ci.yml` (Produktiv-Pipeline) und `eg.yml` (Engineering-Guidelines-Pipeline) feuern auf `pull_request` (alle Bases) und auf Pushes nach `main`;
  `eg-pr-metadata.yml` feuert auf Pull-Request-Metadaten-Events, und `eg-issue-metadata.yaml` unterstützt die Issue-Triage auf `issues`-Events
- [ ] `codeql.yml` feuert auf `pull_request` für die Bases `main` und `release/*` sowie auf Pushes nach `main`
- [ ] die in den Rule sets genannten required checks existieren als Check-Namen:
  - [ ] `ci-gate` (ci.yml), `eg` (eg.yml) und `DEV-50: metadata checks are green before merge` (eg-pr-metadata.yml) — jeder Aggregate-Job braucht (`needs`)
    jeden anderen Job seines Workflows und schlägt fehl, wenn irgendeiner nicht grün ist
- [ ] `codeql.yml` führt die CodeQL-Analyse weiterhin auf jedem Pull Request aus; das blockierende Alert-Gate ist der Schritt `CodeQL alerts on the PR head` in
  `static-security` (eg.yml), der `Analyze (python)`-Check selbst ist informativ

## Skripte (`.github/scripts/`)

| Skript                            | Genutzt von                     | Zweck                                                                     |
|---------------------------------|-------------------------------|-------------------------------------------------------------------------|
| `release_guards.py`               | release-invoke                  | Preflight-Guards (wo möglich reine Funktionen)                            |
| `prepare_release.py X.Y.Z --rc N` | release-invoke, Commit 1        | Changelog-Rollover auf finale Überschrift + pyprojects auf `X.Y.ZrcN`     |
| `finalize_release.py X.Y.Z`       | release-invoke, Commit 2        | pyprojects rc → final (idempotent)                                        |
| `bump_unreleased.py`              | release-invoke, Commit 3        | nächste Dev-Version + frischer Unreleased (idempotent)                    |
| `release_finalize.py`             | release-finalize                | `detect` (rc/final), `notes` (Changelog-Abschnitt), `milestone`, `health` |
| `release_rebase.py`               | release-finalize (rebase-chain) | rebase der Flow-Branches auf RC-Fixes                                     |

## Versionierungsregeln

- Eine Projekt-Version überall: Root-`pyproject.toml` + die vier Member-pyprojects werden nur zusammen geändert.
- Zwischen Releases trägt main `X.Y.(Z+1).dev0` (PEP 440).
- Der Release-Branch geht `X.Y.Zrc1` (Commit 1) → `X.Y.Z` (Commit 2, via PR #A); main bleibt durch PR #B auf `.dev0`.
- Die nächste Release-Version wird immer aus der pyproject-Dev-Version auf main gelesen (`X.Y.(Z+1).dev0`), kombiniert mit dem Bump-Typ aus den seit dem letzten
  Bump-Commit gemergten PR-Titeln. Danach wird die Existenz von Tag `v<next>` und Branch `release/v<next>` geprüft (Guards), damit ein bereits existierendes
  Release nie neu erzeugt wird. `git describe` wird nie verwendet: Release-Tags sind von main aus nicht erreichbar.
