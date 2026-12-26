<!-- SPDX-License-Identifier: AGPL-3.0-only -->

<!-- SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors -->

# Manual-only triggering, child workflows inside one orchestrator run

- Status: accepted
- Deciders: Johannes König (project owner)
- Date: 2026-11-22

## Context and Problem Statement

An automatic start (schedule or webhook) in the middle of a scan job would tear apart incomplete duplex sets and cause repeated runs on the same files.

## Decision Outcome

All workflows are started manually only (Studio or chat, or MCP `execute_workflow`). There is deliberately no schedule and no webhook. The only automatic
triggering happens inside one orchestrator run: `pdf-scanner-processor` starts the steps as child workflows with stable execution IDs (`{run}-{step}-{item}`,
stable on replay).

## Consequences

- Heavy processing only ever starts after a completed scan.
- Rollouts and crashes are handled via activity heartbeats and retries, not via automatic re-triggering (see
  [0004](0004-opt-in-backups-trashbin-only-disposal.md) for the disposal side and ARCHITECTURE.md "Robustness" for the retry side).

## More Information

- Normative reference: [ARCHITECTURE.md](../../ARCHITECTURE.md#trigger-philosophy).
