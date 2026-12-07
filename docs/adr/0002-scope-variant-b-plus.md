# ADR 0002: Product scope: variant B+

- Status: accepted
- Date: 2026-12-04 (revised the same day)

## Context

The owner chose among product variants for the platform (decision D-01).

## Decision

Variant B: MCP servers, source ingestion and an asynchronous audit with reports on the site. Revised to B+: an optional chat panel on the site for questions about how things work, limited to the knowledge base. The chat is a convenience on top of the same tools, not the only way in.

## Consequences

Chat tasks return in a reduced form (plan F5-07, F5-12 to F5-14 via F5-17 and F5-18). Every tool must work without the chat.

## References

Plan section 3, D-01; `docs/specs/01-technical-architecture.md` §1.
