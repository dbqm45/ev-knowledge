# ADR 0007: Plain SQL migrations with a small runner

- Status: accepted
- Date: 2026-12-04

## Context

Plan item F2-09 named Alembic. The schema is plain PostgreSQL and the application has no ORM.

## Decision

Numbered SQL files in `evplatform/db/migrations/`, applied once each in a transaction by `evplatform/db/migrate.py`, with the SHA-256 of each file recorded. An applied file is never edited. Alembic can be adopted later by executing the same files.

## Consequences

A test refuses destructive statements. Migrations are tested on an empty database in CI. Destructive migrations are never applied automatically on prod.

## References

`docs/specs/02-database-design.md` §10; `docs/PLATFORM-DB.md`; plan F2-09.
