# ADR 0008: Platform code lives in this repository

- Status: accepted
- Date: 2026-12-07 (records the existing layout)

## Context

Plan item F2-07 asked whether platform code goes to a `platform/` directory or a separate repository. The code already exists as `evplatform/` next to the knowledge it indexes.

## Decision

Platform code stays in this repository under `evplatform/` (packages `db`, `ingest`, `knowledge`, later `api` and `audit`). The knowledge tools and the MCP server stay in `tools/`.

## Consequences

One release carries the knowledge and the code that indexes it, and the same gates run on both. **Wniosek:** reconsider a separate repository when a team other than the knowledge owners maintains the platform.

## References

`docs/specs/01-technical-architecture.md` §3 (code location); plan F2-07.
