# ADR 0010: MCP servers split by permission boundary

- Status: proposed
- Date: 2026-12-04

## Context

Specification 03 v0.9 had nine servers and about 55 tools; many tools make tool choice harder for a model (review item SP-25).

## Decision

Proposed: three servers, `ev-knowledge` (knowledge, same sensitivity as today), `ev-system` (reads the CPMS, needs CPMS access rights) and `ev-audit` (writes platform state only), with domains as name prefixes. Split further only when identity, network or approval rules differ.

## Consequences

Tool names `ev_*` stay. Today only `ev-knowledge` exists (22 tools, all read-only; `ev_compare` and `ev_confidential_check` over stdio only).

## References

`docs/specs/03-mcp-and-agent.md` §2 and §12; plan SP-25, F2-04.
