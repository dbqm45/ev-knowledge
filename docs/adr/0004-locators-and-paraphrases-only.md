# ADR 0004: Only locators and paraphrases of source content

- Status: accepted
- Date: 2026-12-04

## Context

Source documents carry licences that forbid modified copies (OCA and EVRoaming documents: CC BY-ND 4.0), and some are confidential or paid (decision D-03).

## Decision

The platform stores and returns metadata, locators `[id §section]` and our own paraphrases. No verbatim source text. Storage modes per source: `metadata_only`, `locator_only` (default for OCA, EVRoaming and regulators), `paraphrase`.

## Consequences

The search index is built from `knowledge/` and the skills, not from document text. `ev_cite` on the shared server returns registry data and a locator check, no excerpt. Full text would need a separate decision and the publishers' consent.

## References

Plan section 3, D-03; `docs/specs/01-technical-architecture.md` §5.2; `docs/specs/02-database-design.md` §4.
