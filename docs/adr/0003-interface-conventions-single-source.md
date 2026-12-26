<!-- SPDX-License-Identifier: AGPL-3.0-only -->

<!-- SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors -->

# Interface conventions have exactly one authoritative location

- Status: accepted
- Deciders: Johannes König (project owner)
- Date: 2026-12-14
- Technical Story: [#225](https://github.com/johkoenig/mistralai-workflows/issues/225)

## Context and Problem Statement

Input keys, file-name suffix conventions and the run-report schema were repeated across AGENTS.md, WORKFLOWS.md, input schemas and PR descriptions, which made
drift between the copies likely.

## Decision Outcome

The interface conventions are specified exactly once, in the "Interface conventions" section of [ARCHITECTURE.md](../../ARCHITECTURE.md#interface-conventions):
input keys, file-name suffixes, the run-report schema, and the backup/disposal rules. Everywhere else (AGENTS.md, WORKFLOWS.md, input schemas, PR descriptions)
only references that section, never a repetition. Standing rule: any PR that changes a key, a suffix or the report schema updates that section in the same PR.

## Consequences

- One place to change, one place to review; drift between copies is impossible by construction.
- WORKFLOWS.md and AGENTS.md reference the section instead of restating it.

## More Information

- Normative reference: [ARCHITECTURE.md](../../ARCHITECTURE.md#interface-conventions).
