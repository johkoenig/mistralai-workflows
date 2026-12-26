<!-- SPDX-License-Identifier: AGPL-3.0-only -->

<!-- SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors -->

# Opt-in backups, trashbin move as the only disposal path

- Status: accepted
- Deciders: Johannes König (project owner)
- Date: 2026-11-30
- Technical Story: [#60](https://github.com/johkoenig/mistralai-workflows/issues/60)

## Context and Problem Statement

Workflows replace or consume source files. Users must be able to trust that nothing is lost silently, and there must be exactly one place to inspect and clean
up secured originals.

## Decision Outcome

Workflows never delete files. Backups are opt-in only (`keep_original=true`, default false) and park secured originals uniformly under
`<folder>/.originals/<workflow>/`. The trashbin move after a successful merge/split run with `keep_original=false` is the only allowed disposal path. Dry runs
never move anything; on any per-item error the affected sources stay untouched. `keep_original=true` runs are resumable: an existing backup without a target
file resumes the interrupted run instead of duplicating.

## Consequences

- One place to inspect and clean up ("what may go away at some point?").
- Dot-directories are never descended into, so backups are never reprocessed.

## More Information

- Normative reference: [ARCHITECTURE.md](../../ARCHITECTURE.md#backup-strategy) (sections "Backup strategy" and "Interface conventions").
