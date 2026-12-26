<!-- SPDX-License-Identifier: AGPL-3.0-only -->

<!-- SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors -->

# Areas with an orchestrator/step model in one repository and one deployment

- Status: accepted
- Deciders: Johannes König (project owner)
- Date: 2026-11-22

## Context and Problem Statement

Scan and PDF automation needs several cooperating workflows. They must be discoverable, individually startable, and deployable as one managed unit without a
registration list to maintain.

## Decision Outcome

One repository (`mistralai-workflows`) and one managed deployment (`mistralai-workflows`). Workflows are organized in feature **areas** under
`apps/worker/src/worker/workflows/<area>/`; within an area an **orchestrator** drives a process end to end and calls single-purpose **steps** as child
workflows, and every step is also startable standalone. The worker discovers and registers workflows recursively from the `worker.workflows` package, so a new
area or workflow needs no entrypoint change.

## Consequences

- A new workflow is a new module file plus a test file; no registration list.
- Shared logic lives in `workflows/util/` and is imported, never duplicated.

## More Information

- Normative reference: [ARCHITECTURE.md](../../ARCHITECTURE.md#division-of-work) (sections "Division of work" and "Code conventions").
