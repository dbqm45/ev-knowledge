# ADR 0001: Git is the source of truth; the database is a derived index

- Status: accepted
- Date: 2026-12-04

## Context

Specification 02 v0.9 made PostgreSQL the system of record for knowledge. The knowledge base already keeps every record in Git with source tags, review in pull requests and the `skill_check.py` gate (review item S1).

## Decision

Curated knowledge (`knowledge/`, `skills/`, `sources/`, `taxonomy/`) is edited only in Git. The database holds a derived, rebuildable index built from one commit, plus the runtime data that does not exist in Git (ingestion state, snapshots, audits, findings).

## Consequences

Every index record carries the Git commit and path. `importer --verify` is the "no losses" gate and `evplatform.db.inventory` compares against an earlier revision. A rebuild from Git must give the same identifiers and counts.

## References

`docs/specs/01-technical-architecture.md` §2 principle 1; `docs/specs/02-database-design.md` §13; `docs/KNOWLEDGE-DB-MAPPING.md`; plan S1.
