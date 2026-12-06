# Release-Prozess (Release-Flow v2)

Finales Konzept zu Issue #95, am 2026-12-07 im Chat abgestimmt. Normativ ist diese Datei;
die Pipelines sind `.github/workflows/release-invoke.yml` (manueller Start) und
`.github/workflows/release-finalize.yml` (Push-Events auf `release/*`).

## Invarianten

1. **main trägt immer nur eine Entwicklungsversion** (`X.Y.(Z+1).dev0` in allen fünf
   `pyproject.toml` + frischer leerer `## Unreleased` in beiden Changelogs). Eine finale
   oder RC-Version landet nie auf main.
2. **Ein fertiges Release hängt ausschließlich an seinem Release-Branch `release/vX.Y.Z`**:
   Die pyprojects tragen die finale Version `X.Y.Z`, der Branch ist per Ruleset dauerhaft
   gelockt, der annotierte Tag `vX.Y.Z` zeigt auf seinen finalen Commit, und das GitHub
   Release (mit `sbom.spdx.json`) ist daran verlinkt. Release-Branches bleiben für immer
   bestehen - sie sind der einzige Ort mit einer finalen Version.
3. **Jedes ausgelöste Release erzeugt zwei parallele PRs**: #A `release-flow/finalize-vX.Y.Z`
   → `release/vX.Y.Z` und #B `release-flow/bump-to-vX.Y.Z` → main (nächste Dev-Version).
   #B wird üblicherweise schnell genehmigt.
4. **RC-Phase**: ab der Initiierung ist das Release für neue direkte Commits gesperrt (das
   `release/*`-Ruleset verbietet direkte Pushes ohnehin). Fixes laufen als PR gegen
   `release/vX.Y.Z`; die Rebase-Kette unten trägt sie in beide Flow-PRs, sodass main sie
   über PR #B bekommt - solange #B noch nicht gemerged ist, ist kein separater Cherry-pick
   nötig. Ist #B bereits gemerged, muss der Fix manuell auf main gecherry-pickt werden.
5. **Kein Rollback**: ein initiiertes Release kann nie zurückgenommen werden. Wird es nie
   finalisiert, wird der Release-Branch verworfen; falls der Bump-PR bereits gemerged
   wurde, endet diese Version als Geisterversion und wird nie released.

## Der Ablauf

```
dispatch release-invoke (bump=auto)
  │ Guards: Unreleased nicht leer, main-CI grün (wartet while running),
  │         Tag v<next> existiert nicht, RELEASE_TOKEN vorhanden, kein offener Release-PR/Branch
  │ Version vX.Y.Z aus gemergten PR-Titeln seit dem letzten Tag (feat: -> minor, ...)
  ├─ release/vX.Y.Z                 Commit 1: Changelog Unreleased -> [X.Y.Z] - <Datum>,
  │                                  5 pyprojects -> X.Y.Zrc1     (prepare_release.py --rc 1)
  │   └─ release-flow/finalize-vX.Y.Z  Commit 2: 5 pyprojects rc1 -> X.Y.Z  (finalize_release.py)
  │        └─ PR #A ──► release/vX.Y.Z     approven + Auto-Merge wird automatisch eingereiht
  │             └─ Push (finale Version) ──► release-finalize / Job finalize:
  │                  annotierter Tag vX.Y.Z (RELEASE_TOKEN, http.extraHeader)
  │                  + GitHub Release MIT sbom.spdx.json in demselben gh-release-create-Aufruf
  │                  + Milestone X.Y.Z schließen + Health-Check
  │   (RC-Phase: Fix-PR auf release/vX.Y.Z gemerged, solange Version rcN)
  │        └─ Push (rc) ──► release-finalize / rebase-chain:
  │             Finalize-Branch wird auf den Release-Tip gerebased (PR #A aktualisiert sich),
  │             Bump-Branch auf den neuen Finalize-Tip, solange PR #B offen ist
  └─ release-flow/bump-to-vX.Y.Z     Commit 3: 5 pyprojects -> X.Y.(Z+1).dev0,
  │                                  Changelogs bekommen frischen leeren Unreleased (bump_unreleased.py)
  │        └─ PR #B ──► main            approven + Auto-Merge eingereiht; Head-Branch auto-gelöscht
  └─ main-Push ──► ci.yml läuft wie gewohnt (main-Health: alle pyprojects tragen .dev0)
```

PR #A und #B durchlaufen das volle CI-Quality-Gate (`ci.yml` feuert auf `pull_request`).
Auto-Merge wird von `pr-enable-autocomplete.yaml` automatisch eingereiht (Bases main und
`release/*`); der Owner genehmigt jeden PR weiterhin selbst - Auto-Merge kann nie selbst
approven („Allow GitHub Actions to create and approve pull requests" bleibt AUS).

## Manuelle Schritte pro Release

1. Workflow **release-invoke** starten (bump default `auto`).
2. **PR #A** und **PR #B** approven (Auto-Merge feuert, sobald die CI grün ist).

Das ist alles. Tag/Release/SBOM/Milestone starten über das Commit-Event auf dem
Release-Branch - kein Polling, keine Warte-Jobs.

## Rulesets und Repo-Settings (Owner, einmalig)

- `refs/tags/v*.*.*`: gelockt, nur Admin-Bypass (existiert bereits). RELEASE_TOKEN muss ein
  Fine-Grained-PAT **des Repo-Owners** sein mit `Contents: write`, `Pull requests: write`,
  `Issues: write`, `Metadata: read` **und `Workflows: read and write`** (GH013: Tag-Pushes
  referenzieren Workflow-Dateien).
- `release/*`: derselbe Schutz wie main - keine direkten Pushes, kein Löschen, kein
  Force-Push, PR-Pflicht mit 1 Genehmigung + Code-Owner-Review + required checks (CI +
  CodeQL). Bypass: RepositoryRole Admin (damit die Pipeline mit RELEASE_TOKEN den Branch
  anlegen und pushen kann; Menschen arbeiten per PR). Dauerhaft gelockt.
- `release-flow/*`: technische Branches - keine menschlichen Pushes/PRs; Direkt-Push
  gesperrt, Admin-Bypass für das Pipeline-Token.
- Repo-Setting **„Automatically delete head branches"** AN: löscht `release-flow/*` nach
  dem Merge ihrer PRs. `release/*` sind Base-Branches und werden nie auto-gelöscht.
- Secret `RELEASE_TOKEN` (siehe oben). Wird nie ausgegeben; Übergabe per
  `http.extraHeader`, nie in einer Push-URL eingebettet.

## Skripte (`.github/scripts/`)

- `release_guards.py` - Preflight-Guards (wo möglich reine Funktionen): Unreleased nicht
  leer, main-CI grün (wartet bis `MAX_CI_WAIT_S`), Tag fehlt, Token vorhanden, offener
  Release-PR wird wiederverwendet. Der alte 30-Tage-Cadence-Guard ist entfallen.
- `prepare_release.py X.Y.Z --rc N` - Commit 1: Changelog-Rollover auf die finale
  Überschrift + pyprojects auf `X.Y.ZrcN` (ohne `--rc`: finale Version).
- `finalize_release.py X.Y.Z` - Commit 2: pyprojects rc → final (idempotent).
- `bump_unreleased.py` - Commit 3: nächste Dev-Version + frischer Unreleased (idempotent).
- `release_finalize.py` - `detect` (rc vs final aus dem Root-pyproject), `notes`
  (Changelog-Abschnitt → Release-Notes-Datei), `milestone` (schließen), `health` (Tag +
  Release + SBOM-Asset + Milestone; schlägt bei Lücken laut fehl).
- `release_rebase.py` - die Rebase-Kette für RC-Fixes (force-with-lease, überspringt den
  Bump-Branch, sobald dessen PR gemerged ist).

## Fehler der alten Pipeline, die dieses Design vermeidet

- **Polling-Job vom Runner-Timeout gekillt → Tag-Push verloren** → kein Polling; alles
  event-getrieben (`workflow_dispatch`, Push-Events), kurze Jobs.
- **SBOM-Upload 422 bei immutable Releases** → das SBOM-Asset wird im einen
  `gh release create`-Aufruf mitgegeben; spätere Uploads werden nie versucht.
- **Bump als Direkt-Push auf main (GH013 / „changes must be made through a PR")** → der Bump
  ist PR #B, nie ein Direkt-Push.
- **Tag-Push mit GITHUB_TOKEN vom Tag-Ruleset abgelehnt** → RELEASE_TOKEN (Owner-PAT,
  Admin-Bypass) mit `Workflows: read and write`; Token per `http.extraHeader`, nie in der
  URL (Sichtbarkeit in Prozessliste / git-Fehlerausgabe).
- **`git tag -a` ohne Committer-Identität** → der Job setzt `user.name`/`user.email`.
- **PR-Erstellung mit GITHUB_TOKEN abgelehnt („Actions may create/approve PRs" aus)** → PRs
  werden mit RELEASE_TOKEN erstellt.
- **Nicht-idempotente Re-Runs** → Guards erkennen existierenden Release-Branch, offenen
  Release-PR oder existierenden Tag und springen mit Hinweis; `finalize` überspringt
  vorhandene Tag/Release.
- **Pipeline-Bug schmuggelt Code in ein Release** → Diff-Whitelist pro Commit (Commit 1/3:
  5 pyprojects + 2 Changelogs; Commit 2: 5 pyprojects).
- **Release von rotem main** → main-CI-Guard wartet auf laufende CI (begrenzt) und verlangt grün.
- **RC-Fixes gehen verloren** → Rebase-Kette bei jedem RC-Push auf `release/*`.

## Hotfixes und RC-Fixes

- RC-Fix (Release initiiert, noch nicht finalisiert): PR gegen `release/vX.Y.Z`; der Push
  triggert automatisch die Rebase-Kette.
- Hotfix nach einem Release: Branch vom Tag `vX.Y.Z`, Fix, PR auf main (normaler Flow) -
  oder neues Release via release-invoke mit `bump=patch`. Rollback ist immer ein neues
  Patch-Release; Tags werden nie umgeschrieben oder gelöscht (Tag-Ruleset).
- Geisterversion (initiiert, nie finalisiert): Release-Branch verwerfen; die Version bleibt
  unreleased, weil der Bump-PR main bereits weitergetragen hat.
