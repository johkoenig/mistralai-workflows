<!-- SPDX-License-Identifier: AGPL-3.0-only -->

<!-- SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors -->

# Rule catalog linked from upstream, not vendored

- Status: accepted
- Deciders: Johannes König (project owner)
- Date: 2026-12-27
- Technical Story: [#306](https://github.com/johkoenig/mistralai-workflows/issues/306)

## Context and Problem Statement

The Engineering Guidelines rule catalog had to be available to this repository's CI gates (deviation checks, SPDX header format, branch name validation, AI
attribution). Vendoring the catalog would create drift between the upstream rules and the local copy, and would duplicate content that has exactly one
authoritative source.

## Decision Outcome

The Engineering Guidelines rule catalog is not vendored in this repository. The rules are linked from the upstream
[johkoenig/engineering-guidelines](https://github.com/johkoenig/engineering-guidelines) repository at the tag matching `guidelines_version` in `.eg.yaml`
(currently `2.1.0`). The `.eg.yaml` consumer configuration references the upstream repository and pins the version; deviations are recorded in `.eg.yaml` only
once owner-approved.

## Consequences

- Without a local catalog, `check_eg_config.py` skips the deviation rule ID existence check (repo adaptation, issue #306); all other configuration checks remain
  enforced.
- Adopted EG catalog scripts live 1:1 in `.github/workflows/tools/` with original SPDX headers kept as third-party content; their quality is enforced by the EG
  tool-quality checks (COD-20/31/40/60) wired as `eg.yml` sub-jobs.
- One documented adaptation exists (issue #335): `check_third_party_licenses.py` additionally validates `uv.lock`/`bun.lock` coverage against
  `THIRD-PARTY-LICENSES.md`.

## More Information

- Normative reference: `.eg.yaml` (consumer configuration), [CONTRIBUTING.md](../../CONTRIBUTING.md#quality-gates-run-before-pushing).
