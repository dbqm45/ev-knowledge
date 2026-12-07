# ADR 0011: Vector search only after a benchmark

- Status: proposed
- Date: 2026-12-04

## Context

pgvector is available on the shared instance, but whether vectors improve answers over full-text search on our records is not measured.

## Decision

Proposed: start with PostgreSQL full-text search over our own records. Add pgvector only if a benchmark with three arms (current `ev_search`, full-text, full-text plus vectors) justifies it. The vector table stays an optional migration (`--vector`).

## Consequences

Paid parts of the benchmark (embeddings) need the owner's consent (D-10, open).

## References

`docs/specs/01-technical-architecture.md` §3 and §10; `docs/specs/02-database-design.md` §5 and §12; plan F4-04.
