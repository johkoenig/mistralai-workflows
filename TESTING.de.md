<!-- SPDX-License-Identifier: AGPL-3.0-only -->

<!-- SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors -->

# Testing (deutsche Version)

> Sprache: Deutsch · [English version](TESTING.md)

Wie dieses Repository seine Worker-Workflows und Pakete testet und was jeder CI-Check beweist. Die CI-Pipeline (`.github/workflows/ci.yml`) führt pro
Gate-Kategorie einen benannten Job aus; jeder Gate ist blockierend, und ein fehlgeschlagener Gate erscheint als eigener roter Check im PR.

## Test-Layout und Namenskonvention

- `apps/worker/tests/` — die Worker-Suite, ein Verzeichnis pro Workflow-Area (Areas in [ARCHITECTURE.de.md](ARCHITECTURE.de.md) gelistet) plus Entrypoint- und
  Repository-Automation-Tests auf oberster Ebene.
- Namenskonvention: `test_<step-name>.py` pro Workflow-Step (z. B. `test_pdf_ocr.py` für `pdf-ocr`), `test_<module>_helpers.py` für Util-Modul-Tests (z. B.
  `test_ocr_helpers.py` für `apps/worker/src/worker/workflows/util/ocr.py`), `test_<area>_functional.py` für Tests, die reale Binärdateien gegen reale Fixtures
  laufen lassen (z. B. `test_pdf_content_functional.py`, `test_odf_convert_functional.py`), und `support/` für gemeinsame Fakes.
- `packages/py/cli/tests/`, `packages/py/utils/tests/` — die Paket-Suiten.

## Testkategorien (Worker-Suite)

Jede Worker-Testdatei deklariert ihre Kategorie per `pytestmark` auf Modulebene:

- `unit` — reine Logik mit gefaktem Subprozess-/Konnektor-I/O (Helper, Kommando-Builder, Validierung, Parser).
- `integration` — mehrere Module zusammen (komplette Workflow-Läufe über den Test-Worker des SDK, funktionale Tests mit echten Fixtures), weiterhin ohne
  Netzwerk.
- `protocol` — echte Loopback-HTTP-Protokolltests gegen den exakten Checkout, wiederholt auf jeder unterstützten Python-Major-Version.

Alle Marker sind in `apps/worker/pyproject.toml` registriert, und `addopts = "--strict-markers"` lässt unmarkierte Tests bereits beim Sammeln fehlschlagen. Die
CI führt die drei Kategorien als getrennte pytest-Aufrufe, damit das Log die fehlschlagende Kategorie sofort zeigt:

```bash
cd apps/worker
uv run --frozen --with pytest-cov python -m pytest -m unit -q
uv run --frozen --with pytest-cov python -m pytest -m integration -q
uv run --all-packages --frozen python -m pytest tests/http/test_http_protocol.py -q
```

Fehler werden im PR inline annotiert (JUnit-XML plus `pytest-github-actions-annotate-failures`, aktiv bei `GITHUB_ACTIONS=true`).

## Coverage

- Worker: `--cov=worker` pro Aufruf, per `--cov-append` kombiniert; die Floor von **80 %** wird einmal über die kombinierte Coverage geprüft. `term-missing`
  steht im Log; `coverage-worker-<kategorie>.xml` wird als CI-Artefakt hochgeladen. Der erzwungene Wert ist genau einmal gespeichert, als `COVERAGE_FLOOR` in
  `.github/workflows/ci.yml`; dieses Dokument schreibt 80 % vor und verweist darauf.
- Paket CLI: Floor **80 %** (Baseline 100 % mit den Entrypoint-Tests), gleiche `COVERAGE_FLOOR`-Quelle.
- Paket Utils: Floor **80 %** (Baseline 98 % mit den Telemetrie- und Logging-Tests), gleiche `COVERAGE_FLOOR`-Quelle.
- Per-Modul-Floors sind ein bewusstes Follow-up, nicht Teil der Baseline.

## Testdaten und Lizenzen

Tests faken jegliches I/O (Konnektor-Aufrufe, Subprozesse, HTTP); kein Workflow-Test fasst Nextcloud oder das Internet an. Funktionale Tests, die echte
Dokumente brauchen, nutzen vendorte Fixtures unter `apps/worker/tests/<area>/fixtures/`, alle **CC0-1.0** (kompatibel zur AGPL-3.0-only-Lizenz dieses Repos) mit
per-Datei-Provenienz (Quelle, gepinnter Commit, sha256) in der `README.md` der Fixtures; die Lizenzinventur steht in
[THIRD-PARTY-LICENSES.md](THIRD-PARTY-LICENSES.md). Die Fixtures enthalten ausschließlich Platzhalter-Content (Lorem ipsum / CC0-Dedication) — niemals
personenbezogene Daten. Funktionale Tests, die eine Binärdatei brauchen (soffice, ocrmypdf/tesseract), skippen auf Runnern ohne diese und laufen in der CI, die
sie per apt installiert.

## Lokale Aufrufe

```bash
# komplette Worker-Suite (vom Repo-Root)
bash tools/uv.sh run --directory apps/worker --frozen --with pytest-cov \
  python -m pytest --cov=worker --cov-fail-under=80

# Paket-Suiten
bash tools/uv.sh run --directory packages/py/cli --frozen pytest -q
bash tools/uv.sh run --directory packages/py/utils --frozen pytest -q
```

## CI-Checks

| Check (Job)               | Was er beweist                                                                                               |
|-------------------------|------------------------------------------------------------------------------------------------------------|
| `dependencies`            | `uv.lock`/`bun.lock` synchronisieren frozen und sind frei bekannter Schwachstellen (`uv audit`, `bun audit`) |
| `repo-contract`           | Pflichtdateien, Issue-/PR-Templates, CODEOWNERS, `src`-Layouts und `py.typed`-Marker sind vorhanden          |
| `lint`                    | ruff check, ruff format und generische SPDX-Header sind sauber                                               |
| `markdown-lint`           | Markdown-Lint/Format bestehen; eine MD033-Negativkontrolle weist Inline-HTML ab und erlaubt Kommentare       |
| `type-check`              | `mypy --strict` besteht auf allen src-Bäumen                                                                 |
| `workflow-lints`          | actionlint + zizmor akzeptieren `.github/workflows`                                                          |
| `static-security`         | semgrep (Capability-Regeln + repo-weit), gitleaks, Skill-Drift, CodeQL-Alerts                                |
| `docker`                  | Basis-Image passt zu `requires-python`, hadolint sauber, Image baut, trivy image + config bestehen           |
| `test-worker`             | Unit- + Integrations-Suite bestehen, kombinierte Coverage ≥ 80 %, JUnit + Annotationen + Coverage-Artefakte  |
| `http-protocol`           | echte Loopback-Origin-Tests bestehen auf Python 3.12-3.15 gegen den exakten Head-SHA                         |
| `test-cli` / `test-utils` | Paket-Suiten bestehen mit ihren Coverage-Floors                                                              |
