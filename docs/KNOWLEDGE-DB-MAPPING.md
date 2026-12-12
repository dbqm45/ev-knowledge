# Knowledge model (YAML) → platform database: field mapping

Plan item F2-02. This document states, field by field, where each part of the Git knowledge model lands in the
platform database (`evplatform/db/migrations/`, written by `evplatform/db/importer.py`). The general design is in
`docs/specs/02-database-design.md` §5 and §6. The model itself is described in `docs/KNOWLEDGE-MODEL.md`.

`tests/test_knowledge_db_mapping.py` keeps this document in step with the files. Every field path that occurs in
`knowledge/` must be listed in the section of its kind. Every record kind and every reference type allowed by the
migrations must be listed here.

## Rule: Git is the source of truth, the database is derived (S1)

- Records are edited in Git only. The database is an index rebuilt from one commit (`knowledge.index_builds.git_commit`).
  Every record keeps the `path` of its file. Nothing in the knowledge schema is edited in the database.
- One import writes one new build with status `building` and switches it to `current`. The newest two builds are kept
  (`importer --keep`).
- `importer --verify` is the "no losses" gate. Counts per kind and the keys of every record in the current build must
  equal what Git has, and so must the taxonomy domains, the sources and the unavailable register.
  `evplatform.db.inventory --base <rev>` compares against an earlier revision (F2-10e).
- Kept across builds: the rows of `knowledge.requirements` (their ids are referenced by audits and traceability
  links) and traceability links that a person reviewed. A requirement removed from Git keeps its row with
  status `withdrawn` and no entity (migration 0009).
- No verbatim source text is stored (decision D-03). The database holds our paraphrases (as in Git), source tags and
  locators.

## Common columns of `knowledge.entities`

| Column | Value |
|---|---|
| `kind` | record kind, one of the sections below |
| `key` | identifier of the record within its kind (rule per kind below; the same rule as `tools/ev_kb_model.py`) |
| `protocol`, `version` | top-level `protocol` / `version` of the file, when the kind has them; otherwise NULL |
| `title` | `title`, else `name`, else the key |
| `confidence` | top-level `confidence` when it is one of `official`, `verified`, `observed`, `hypothesis`; otherwise NULL |
| `last_verified` | top-level `last_verified` |
| `body` | the whole record as JSON, unchanged; extra keys added by the importer are listed per kind |
| `path` | the file path relative to the repository root |
| `search_vector` | `to_tsvector('simple', …)` of every string of the body except the values of `sources` fields (tags written inside a text stay), cut to 100,000 characters; for a skill only `name`, `description`, `references` and `content`; empty for registers and test cases (not searchable) |

Derived rows, the same for every kind:

| Table | What creates a row |
|---|---|
| `knowledge.entity_sources` | each distinct `[doc §locator]` tag found in any string of the body (`doc_key`, `locator`, `tag`); `section_id` stays NULL until documents are ingested (phase 3) |
| `knowledge.entity_sources` (unavailable) | each name in any `unavailable` list that matches an entry of `sources/niedostepne.yaml`: `doc_key = 'UNAVAILABLE'`, `tag = 'unavailable:<name>'`, `unavailable_id` set, no locator |
| `knowledge.entity_refs` | see "References" below |

## Record kinds

### `process`: `knowledge/processes/<id>.yaml`

One entity per file. Key: `id`. Steps and variants have no rows of their own: they stay in `body`. They are
addressed as (process key, `steps.id`) and (process key, `variants.id`). This is decision SP-05 of
`docs/specs/02-database-design.md` §13: the process version holds the definition as written in Git.

| Field | Lands in |
|---|---|
| `id` | `key` |
| `title` | `title` |
| `summary` | `body` |
| `confidence`, `last_verified` | columns |
| `actors` | `body` |
| `steps` | `body`, in file order |
| `steps.id`, `steps.name`, `steps.description` | `body` |
| `steps.boundary`, `steps.from`, `steps.to`, `steps.protocols` | `body` (taxonomy facet values; not rows, see gap 2) |
| `steps.messages` | `body`; each name that is a message key → `entity_refs` `message` |
| `steps.variables` | `body`; each name that is a variable key → `entity_refs` `variable` |
| `steps.sources` | `body` and `entity_sources` |
| `steps.unavailable` | `body` and `entity_sources` (unavailable) |
| `steps.not_specified` | `body` |
| `variants` | `body`, in file order |
| `variants.id`, `variants.title`, `variants.condition` | `body` |
| `variants.sequence` | `body` (step ids; checked by `ev_kb process-validate`, not by the database) |
| `variants.variables` | `body`; → `entity_refs` `variable` |
| `variants.sources` | `body` and `entity_sources` |
| `variants.not_specified` | `body` |

### `action`: `knowledge/actions/<id>.yaml`

One entity per file. Key: `id`. Variants stay in `body`.

| Field | Lands in |
|---|---|
| `id` | `key` |
| `title` | `title` |
| `category`, `summary` | `body` |
| `confidence`, `last_verified` | columns |
| `variants` | `body` |
| `variants.protocol`, `variants.version` | `body` (the entity columns `protocol` and `version` stay NULL: one action spans several versions) |
| `variants.trigger`, `variants.preconditions`, `variants.expected_behaviour`, `variants.failure_scenarios`, `variants.impact_on_session`, `variants.dependencies` | `body` |
| `variants.messages` | `body`; → `entity_refs` `message` |
| `variants.variables` | `body`; → `entity_refs` `variable` |
| `variants.sources` | `body` and `entity_sources` |
| `variants.not_specified` | `body` |

### `message`: `knowledge/messages/<protocol>/<Name>.yaml`

One entity per file. Key: `<protocol directory>/<file name>`, e.g. `ocpp-2.0.1/Authorize`.

| Field | Lands in |
|---|---|
| `name` | `body` |
| `protocol` | column `protocol` |
| `title` | `title` |
| `role`, `sender`, `receiver` | `body` |
| `expected_response` | `body`; → `entity_refs` `message` |
| `fields` | `body` |
| `fields.name`, `fields.required`, `fields.note` | `body` |
| `fields.type` | `body`; the base type → `entity_refs` `data_type` when `<protocol>/<type>` is a data type record |
| `statuses` | `body` |
| `schema_file` | `body` |
| `sources` | `body` and `entity_sources` |
| `unavailable` | `body` and `entity_sources` (unavailable) |
| `not_specified` | `body` |
| `confidence`, `last_verified` | columns |

### `requirement`: `knowledge/requirements/<topic>.yaml`

One entity **per requirement**, not per file. Key: `requirements.id`, e.g. `authorization.01`. Each requirement also
gets a typed row in `knowledge.requirements`. The importer adds `topic`, `topic_title` and `position` to `body`.

| Field | Lands in |
|---|---|
| `topic` | `body.topic`; `knowledge.requirements.topic` |
| `title` | `body.topic_title` |
| `confidence`, `last_verified` | entity columns of every requirement of the file; `knowledge.requirements.status` = `verified` when `confidence` is `verified`, else `candidate` |
| `requirements` | one entity each, in file order (`body.position`) |
| `requirements.id` | `key`, `title`; `knowledge.requirements.req_key` |
| `requirements.text` | `body`; `knowledge.requirements.paraphrase` |
| `requirements.kind` | `body`; `knowledge.requirements.kind` (`must`, `should`, `may`, `undefined`) |
| `requirements.artifacts` | `body`; `knowledge.requirements.artifacts` (only `code`, `story`, `design`) |
| `requirements.check_hint` | `body`; `knowledge.requirements.check_hint` |
| `requirements.sources` | `body` and `entity_sources`; the first cited document gives `knowledge.requirements.protocol_version_id` (`docs/PLATFORM-DB.md`); errata tags also give `knowledge.requirement_amendments` and `source.source_relations` (gap 5) |
| `requirements.unavailable` | `body` and `entity_sources` (unavailable) |
| `requirements.not_specified` | `body` |

`knowledge.requirements.scope` is always `standard` today. Company (`internal`) requirements have no source in Git yet. Migration 0014 keeps the two kinds apart: an `internal` requirement has no protocol version, and `tests/test_link_and_scope_rules.py` checks that every requirement in `knowledge/requirements/` cites a registered document (or names the unavailable one it depends on).
**Wniosek:** company requirements get their own tree (for example `knowledge/company/requirements/`), imported with `scope = 'internal'` and related to standard requirements through `knowledge.requirement_relations`; the location is decided with F6-01.

### `variable`: `knowledge/variables/<Component>/<Variable>.yaml`

One entity per file. Key: `<component directory>.<file name>`, e.g. `TxCtrlr.TxStartPoint`.

| Field | Lands in |
|---|---|
| `component`, `name`, `instance` | `body` |
| `title` | `title` |
| `protocol` | column `protocol` (absent in some files: NULL) |
| `profile` | `body` (OCPP 1.6 feature profile) |
| `required`, `mutability`, `datatype`, `unit`, `values`, `aliases` | `body` |
| `description` | `body` |
| `sources` | `body` and `entity_sources` |
| `not_specified` | `body` |
| `confidence`, `last_verified` | columns |

### `data_type`: `knowledge/types/<protocol>/<Name>.yaml`

One entity per file (migration 0011). Key: `<protocol directory>/<file name>`.

| Field | Lands in |
|---|---|
| `name`, `kind`, `description` | `body` |
| `protocol` | column `protocol` |
| `title` | `title` |
| `values`, `values.value`, `values.note` | `body` (enumeration) |
| `fields`, `fields.name`, `fields.required`, `fields.note` | `body` (class) |
| `fields.type` | `body`; → `entity_refs` `data_type` |
| `sources` | `body` and `entity_sources` |
| `not_specified` | `body` |
| `confidence`, `last_verified` | columns |

### `test_case` and `test_index`: `knowledge/tests/<protocol>.yaml`

One entity **per test case** (migration 0012), and one `test_index` per file (migration 0016, key = protocol) whose
`body` holds the file-level fields and the number of test cases; it is not searchable. Key: `test_cases.id`, e.g. `TC_B_01_CS`. Test cases are not searchable.
The importer copies the file's `sources` and adds `position` to each `body`.

| Field | Lands in |
|---|---|
| `protocol` | column `protocol` of every test case of the file |
| `sources` | copied into each `body.sources` and `entity_sources` |
| `confidence`, `last_verified` | columns of every test case of the file |
| `title`, `note`, `generated_by` | `body` of the `test_index` record (gap 4, closed); `title` is also its title |
| `test_cases` | one entity each, in file order |
| `test_cases.id` | `key` |
| `test_cases.name` | `title` |
| `test_cases.system_under_test`, `test_cases.profiles`, `test_cases.use_cases`, `test_cases.removed`, `test_cases.errata` | `body` |
| `test_cases.requirements` | `body`; shared requirement ids → `process.requirement_test_links` with `link_status = 'inferred'` and `test_ref = 'oca:<protocol>:<id>'` |
| `test_cases.requirements_note` | `body` |

### `equipment`: `knowledge/equipment/<id>.yaml`

One entity per file (migration 0019). Key: `id`. A device or part of a charging site tied to an OCPP Device Model
physical component (G-059).

| Field | Lands in |
|---|---|
| `id` | `key` |
| `title` | `title` |
| `ocpp_component`, `category`, `protocols`, `description`, `device_model_variables` | `body` |
| `variables` | `body`; → `entity_refs` `variable` |
| `sources` | `body` and `entity_sources` |
| `unavailable` | `body` and `entity_sources` (unavailable) |
| `not_specified` | `body` |
| `confidence`, `last_verified` | columns |

### `site_configuration`: `knowledge/site-configurations/<id>.yaml`

One entity per file (migration 0019). Key: `id`. A charging site setup with its equipment, actors and processes
(G-059).

| Field | Lands in |
|---|---|
| `id` | `key` |
| `title` | `title` |
| `summary`, `topology`, `protocols`, `actors`, `other_elements` | `body` |
| `equipment` | `body`; → `entity_refs` `equipment` |
| `processes` | `body`; → `entity_refs` `process` |
| `sources` | `body` and `entity_sources` |
| `unavailable` | `body` and `entity_sources` (unavailable) |
| `not_specified` | `body` |
| `confidence`, `last_verified` | columns |

### `skill` and `skill_reference`: `skills/<name>/SKILL.md`, `skills/<name>/references/*.md`

| Record | Key | Body |
|---|---|---|
| `skill` | `name` from the front matter | `name`, `description`, `references`, `content`, `dir`, `front_matter`, `position` |
| `skill_reference` | `<skill>/<file>` | `skill`, `file`, `content` |

The skill of a taxonomy subdomain is in `taxonomy.domain_skills` (from `taxonomy/taxonomy.yaml`).

### Registers: `source_document`, `unavailable_document`, `taxonomy`

The registers are records of the build (migration 0010), so that the tools read one consistent state. They are not
searchable and have no source links. They are also written to their own tables:

| File | Record (key) | Tables |
|---|---|---|
| `sources/*.yaml` | `source_document` (document `id`) | `source.sources`, `source.source_versions`, `source.documents`; `sources/poufne/*.yaml` metadata only |
| `sources/niedostepne.yaml` | `unavailable_document` (`nazwa`) | `source.unavailable_documents` (never citable, no `id`) |
| `taxonomy/taxonomy.yaml` | `taxonomy` (`taxonomy`) | `taxonomy.facets`, `taxonomy.domains`, `taxonomy.domain_skills` |

Not imported: `knowledge/implementation-intelligence/` holds only a template (`_szablon.yaml`), no records.

## References (`knowledge.entity_refs.ref_type`)

| Type | Written from |
|---|---|
| `message` | every `messages` list anywhere in a body, and `expected_response` of a message, when the name is a message key |
| `variable` | every `variables` list anywhere in a body, when the name is a variable key |
| `data_type` | `fields.type` of a message or a data type, when `<protocol>/<base type>` is a data type key |
| `equipment` | `equipment` of a site configuration, when the id is an equipment key (migration 0019) |
| `process` | `processes` of a site configuration, when the id is a process key (migration 0019) |
| `requirement` | allowed by the schema, **not written** (gap 2) |
| `process_step` | allowed by the schema, **not written** (gap 2) |
| `action` | allowed by the schema, **not written** (gap 2) |
| `skill` | allowed by the schema, **not written** (gap 2) |

## Gaps between the specification and the import

Measured on commit `833bf16` with a local PostgreSQL 16: 1,767 entities, 655 references (`message` 409, `data_type`
141, `variable` 105), 11,076 source links (24 to unavailable documents), 455 typed requirements, 498 inferred
requirement–test links. `importer --verify` passes.

1. **Reference processes are not in the `process` schema.** Spec 02 §6 defines `process.processes.scope = 'reference'`
   as "from knowledge/processes". The importer writes processes only as `knowledge.entities`, so
   `process.processes`, `process.process_versions` and `process.process_requirement_links` stay empty. Blocker:
   `process.processes.domain` is `NOT NULL`, and a process file has no domain.
   **Wniosek:** add an optional `domain` field (a taxonomy key such as `D07.04`) to process files, checked by
   `knowledge_check.py` against `taxonomy.yaml`. Then the importer writes one process with version 1 per Git build,
   with `definition` = the file. A schema change to a nullable `domain` would hide the gap instead. This is an owner
   decision on the model (F2-03).
2. **Six reference types were allowed but never written.** *Partly closed (migration 0016, 2026-12-07):* `boundary` and
   `actor` are no longer allowed; the four others stay until the model names their targets.
   Before: `boundary` and `actor` are taxonomy facet values and
   process-local names, not entities, so an entity reference cannot express them. `requirement`, `process_step`,
   `action` and `skill` have no field in the YAML that names such a record.
   **Wniosek:** in F2-03, remove `boundary` and `actor` from the `CHECK` and filter by facets in `body` instead.
   Keep the other four only if the model gains a field that names the target, e.g. `steps.requirements` or
   `variants.process`.
3. **Process ↔ requirement links exist only as a computation.** `ev_kb process-coverage` links a process and a
   requirement through shared source tags, but the database stores no such link. Once gap 1 is closed, the
   importer can write them as `process.process_requirement_links` with `link_status = 'inferred'` and the shared
   tags as evidence, in the same way as the requirement–test links.
4. **File-level fields of the test case index were lost.** *Closed (migration 0016, 2026-12-07):* they are the `body`
   of one `test_index` record per file. Before: `title`, `note` and `generated_by` of
   `knowledge/tests/<protocol>.yaml` are not stored. The tools do not read them from the database today.
   **Wniosek:** store them in the `body` of a register-like record, or accept the loss and say so in
   `docs/KNOWLEDGE-MODEL.md`.
5. **Requirement relations have no source in the model.** `knowledge.requirement_relations` exists (spec 02 §5)
   but nothing in the YAML fills it. Errata are no longer a gap (F3-12, migration 0013): a requirement that cites an
   errata sheet (`[201-E …]`, `[21-E …]`, `[16E …]`, `[J16E …]`; `ev_kb.ERRATA_DOCS`) gets one
   `knowledge.requirement_amendments` row per errata tag with `change_type = 'unclassified'`, and the errata sheet
   `amends` the other documents of its package that the requirement cites (`source.source_relations`). Whether the
   errata adds, changes or withdraws is not in the tags; a person classifies the row and an import keeps it.
