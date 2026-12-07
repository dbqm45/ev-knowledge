# ADR 0003: No dependency on one model vendor

- Status: accepted
- Date: 2026-12-04 (revised the same day)

## Context

The tools should be usable from different MCP clients and models, and the knowledge must stay reachable without a model (decision D-02).

## Decision

MCP is an add-on that any MCP-capable client can use. The site chat uses a provider adapter, so the model is chosen by configuration. Access to the knowledge never requires a model.

## Consequences

Every tool needs a strict input schema and bounded results that a weaker tool-calling model can use. The MCP server is tested with at least two clients (`docs/MCP-CLIENTS.md`).

## References

Plan section 3, D-02; `docs/specs/01-technical-architecture.md` §2 principle 7; `docs/specs/03-mcp-and-agent.md` §2.
