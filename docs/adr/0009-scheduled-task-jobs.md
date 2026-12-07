# ADR 0009: Jobs as a scheduled ECS task, queues later

- Status: accepted
- Date: 2026-12-04

## Context

Specification 01 v0.9 proposed EventBridge, SQS and Step Functions or Temporal for a small number of sources (review item SP-18).

## Decision

EventBridge Scheduler starts an ECS task (RunTask). Job state is a database table (`ops.jobs`). SQS with a dead-letter queue is added when a second kind of worker appears.

## Consequences

Fewer moving parts for the MVP. The job table must carry retries and failure states itself.

## References

`docs/specs/01-technical-architecture.md` §3 and §13; plan SP-18.
