# MCP and Chat Specification: EV Intelligence

Version 1.0 (draft for architecture review) · 2026-12-04 · supersedes v0.9 (`todo/specs/03_MCP_AI_Agent_Specification.docx`, "MCP and AI Agent")

Companion documents: `01-technical-architecture.md` (scope, decisions, infrastructure), `02-database-design.md` (data), `docs/MCP-CLIENTS.md` (client setup), plan `todo/plan-extended.md` (review findings SP-21 to SP-31 are applied here).

The file name keeps the v0.9 numbering. The "agent" of v0.9 no longer exists as an orchestrator: questions are answered by whichever MCP client and model the user chooses, and the optional site chat is a small tool-calling loop (section 7).

## 1. Purpose and scope

This document defines the MCP servers and tools, their input and output contracts, the optional site chat, the asynchronous audit workflow, the security controls and the evaluation of all of them.

Decisions behind it (`todo/plan-extended.md` section 3):

| Decision | Effect here |
|---|---|
| D-01 (variant B+) | MCP servers, ingestion, asynchronous audit, optional chat panel on the site. |
| D-02 | No dependency on a model vendor. MCP is usable from any client with any model. The tools never call a model. |
| D-03 | The shared server returns metadata, locators, hashes and our paraphrases. No verbatim source text (local stdio use with the person's own document copies is unchanged). |
| D-14 (open) | How the chat obtains model access (user token through the company gateway, service identity, Bedrock from the task role, or no chat at first). |

## 2. Design principles

1. **Servers follow permission boundaries, not domains.** Three servers, with domains as name prefixes inside them:
   - `ev-knowledge`: everything that is public or internal knowledge (standards, requirements, processes, actions, messages, variables, skills, devices, roaming partners, source status). Same sensitivity as the current server.
   - `ev-system`: everything that reads the CPMS (code, API definitions, catalog, configuration, logs, metrics, architecture). Needs CPMS access rights.
   - `ev-audit`: audits and their results. Writes platform state, never the CPMS.
   Splitting further happens only when a different identity, network or approval rule requires it.
2. **Stable public names.** Existing tools keep their names (`ev_route`, `ev_skill`, `ev_search`, `ev_process`, `ev_action`, `ev_message`, `ev_requirements`, `ev_variable`, `ev_compare`, `ev_cite`, `ev_confidential_check`, `ev_check`) and their result fields. New tools use the prefix `ev_` and a domain word. Contracts use semantic versioning; a breaking change needs a new tool name or a version bump with a deprecation period.
3. **Model- and client-neutral.** Every tool has a short description, a strict JSON Schema for input and an `outputSchema`, bounded results and explicit limits, so a weaker tool-calling model can use it. The tool list shown to a client depends on the caller's role, so most users see fewer than 25 tools.
4. **Stateless.** Each request carries what it needs (the current MCP specification does the same: no session handshake, metadata in every request). Several instances can run behind the load balancer.
5. **Read-only toward the CPMS; two kinds of writes.** Tools never change the CPMS. Platform-state writes (`ev_create_audit`, `ev_verify_finding`, `ev_register_source_drop`) require a role and an idempotency key and are annotated as non-read-only.
6. **Content is data.** Documents, code, comments, logs and results of other tools are untrusted material that may be quoted and analyzed, never executed as instructions.
7. **No generic power tools.** There is no `execute_sql`, shell, arbitrary HTTP or unrestricted Git tool, and none will be added.
8. **Provenance on every result.** Source id, source version, locator and hash (or Git commit and path for our own records), plus warnings and limits.
9. **Unavailable is explicit.** A result that depends on a paid or blocked standard says so (`status: unavailable`, with the register entry), never silently omits it.
10. **Confidential tools stay local.** `ev_compare` and `ev_confidential_check` exist only over stdio and are not registered on the shared server.

## 3. Transports and annotations

- Shared server: Streamable HTTP behind the internal ALB, `Authorization: Bearer <token>` (header preferred over a token in the path); identity of the caller is resolved from the token now and from the company SSO later (D-07).
- Local: stdio from a clone of the repository, for development and for confidential tools.
- Every tool carries MCP annotations: `readOnlyHint` (true for all but the three platform-state writes), `destructiveHint` (false), `idempotentHint` (true for reads and for writes with an idempotency key), `openWorldHint` (false).

## 4. Response envelope

All tools return a structured result. Existing tools keep their current fields and gain the envelope fields without removing anything.

```json
{
  "status": "ok | partial | not_found | denied | unavailable | error",
  "data": {},
  "provenance": [{
    "source": "201-P2",
    "source_version": "Edition 4",
    "locator": "B01.FR.08",
    "content_hash": "sha256...",
    "git": {"commit": "abc123", "path": "knowledge/requirements/cold-boot.yaml"},
    "usage_policy": "paraphrase_only | metadata_only | may_quote"
  }],
  "unavailable": [{"document": "ISO 15118", "access": "paid", "purchase": "not-planned", "links": []}],
  "warnings": [],
  "trace_id": "uuid"
}
```

- **Implementation (plan task F2-05, `tools/ev_envelope.py`).** The 12 existing tools return the envelope added to their current fields; nothing is removed or renamed. `provenance` has one entry per source tag found in the result, with `source`, `locator`, `tag`, `source_title`, `source_date`, `content_hash` (SHA-256 of the **registered document**, not of the section) and `hash_kind`. `knowledge_version` (release and commit of the knowledge base) is added at the top level. The envelope owns the top-level `status`: no tool has its own (a test enforces it). `ev_cite` reports why a tag could not be resolved in `reason` (`UNAVAILABLE` or `UNKNOWN_DOCUMENT`). The status words of tag checks (`OK`, `UNKNOWN_DOCUMENT`, `SECTION_NOT_FOUND`, `NO_TEXT`, `UNAVAILABLE`, `NOT_IN_REGISTRY`) and of the confidential check (`PRESENT`, `ABSENT`) are English since 2026-12-04. `unavailable` entries nested in a result (process steps, action variants) are also collected at the top level with a warning, and a result whose own top-level `unavailable` is set has the status `unavailable`.
- `status: unavailable` means the question depends on a document that this base does not have. `data` may still hold what the available sources say. The register entries are returned in `unavailable`.
- `usage_policy` tells the client what it may do with the content: `paraphrase_only` is the default for OCA, EVRoaming and regulator sources (licence and decision D-03).
- Stable error codes: `INVALID_ARGUMENT`, `NOT_AUTHORIZED`, `NOT_FOUND`, `SOURCE_STALE`, `RATE_LIMITED`, `UPSTREAM_UNAVAILABLE`, `PARSE_FAILED`, `POLICY_BLOCKED`, `SOURCE_UNAVAILABLE`, `NOT_CONFIGURED`.
  `NOT_CONFIGURED` (added 2026-12-08, found by `tests/test_mcp_contract.py`): a tool needs the platform database or a package that this deployment does not have; the tool never answers from memory instead (`docs/LOCAL-RUN.md`).
- Large results are paginated or returned as an artifact reference. A result that was cut is `partial` with a warning.

## 5. Tool catalog

Legend for the phase column: **now** exists today; **MVP-A**, **MVP-B**, **MVP-C**, **P2** as in section 11. Names in parentheses are the v0.9 names.

The three sections are the tool groups of `tools/ev_servers.py` (F5-00): `python3 tools/ev_kb_mcp.py --server ev-system` (or `EV_KB_SERVER`) publishes one group; the default `all` publishes every tool from one process, as before. A tool's section here must equal its group (test `tests/test_spec_tool_catalog.py`).

### 5.1 `ev-knowledge`

| Tool | Input (main fields) | Result | Phase |
|---|---|---|---|
| `ev_route` | `task`, `limit` | Skills and topics that match the task. | now |
| `ev_skill` | `name?`, `file?` | Skill catalog, skill text or reference file. | now |
| `ev_search` (`search_knowledge`) | `query`, `limit`, `domain?`, `facet?`, `protocol?`, `version?`, `edition?`, `errata?` | Matching records with provenance. `errata` is `applied` (default) or `ignored`; the answer states what was applied. A hit in a skill file carries `section` (heading path and line) of the best matching section (F4-01). | now, extended in MVP-A |
| `ev_process` (`get_process`, `search_processes`) | `id?`, `query?`, `variant?` | Process with steps, boundaries, variants, sources, `unavailable`. | now |
| `ev_action` | `name?`, `protocol?`, `version?`, `category?` | Action card with variants per protocol and version. | now |
| `ev_message` | `name?`, `protocol?`, `version?` | Message with fields, statuses, expected response. | now |
| `ev_requirements` (`get_requirement`) | `topic?`, `artifact?`, `kind?`, `query?` | Checkable requirements (paraphrases and tags). | now |
| `ev_variable` | `id?`, `query?` | Configuration variable. | now |
| `ev_cite` (`get_document_section`) | `tag` | Registry entry (URL, date, SHA-256, licence) and locator check. On the shared server no document copies are mounted, so it returns no section text (D-03). Over stdio from a clone that has local copies of the documents it keeps returning the excerpt for the person's own reading, as today. | now |
| `ev_check` | `text`, `require_text?`, `answer?` | Checks the source tags in a text; with `answer` also the answer rules of section 7 (`tools/ev_answer.py`). | now |
| `ev_compare_versions` (`compare_spec_versions`) | `document`, `old_version?`, `new_version?` (default: the newest version against the current one) | Added, removed, changed and renumbered sections by locator and hash, and the records that cite them and need a re-check; marked machine-generated, no document text. A `section_filter` stays an MVP-A extension. | now (needs the database) |
| `ev_document_changes` (`get_document_changes`) | `document`, `limit?` | Ingest runs of one document, newest first: version status, section change counts, records to re-check. Filters `since` and `status` and a view across all sources stay MVP-A extensions. | now (needs the database) |
| `ev_related_requirements` (`find_related_requirements`) | `document`, `locator`, `kind?` (default `requirement`; empty = every kind) | Records that cite a section, its parent or its child (relation `exact`, `cites_a_parent`, `cites_a_child`). The v0.9 lookup from a requirement to related requirements (`requirement_id`, `relation_types`) is not implemented: `knowledge.requirement_relations` has no source in the Git model yet (`docs/KNOWLEDGE-DB-MAPPING.md`, gap 5). | now (needs the database) |
| `ev_graph` | `kind`, `key`, `depth?` (1 to 4), `direction?` (`out`, `in`, `both`), `ref_types?` | Records linked to one record by the explicit references of the index build (recursive query in PostgreSQL, F4-07): nodes with their distance and typed edges, at most 500 nodes. | now |
| `ev_impact` | `document`, `locators?`, `job_id?`, `depth?` | Impact of a change of a standard: records citing the changed sections, records using them through explicit references, affected processes, OCA test cases linked to affected requirements, linked components (none until phase 7); candidates for a re-check, never proof of a change (F9-01). | now |
| `ev_check_trace` | `frames`, `protocol`, `process?`, `retry?`, `clock?`, `meter?` | Deterministic audit rules over a recorded OCPP-J trace: frame shape, unknown action, required fields, types and enumerations of the base or the official schemas when cached, direction, unanswered calls and orphan responses, order against the reference process, transaction lifecycle, and with `retry` (attempts, interval, message timeout) and frame times the E13 retry rules, with connection events the offline flag and the order of dropped offline messages, with `clock` the clock synchronisation after BootNotification, with `meter` the meter value rules (F8-03), the registration status after BootNotification, remote start and stop (F01, F03; 1.6 §5.11, §5.12), reservations and availability (H01, G03, G04; 1.6 §5.13, §5.2), reset, trigger message and deauthorisation (B12, F06, E05; 1.6 §5.14, §5.17), device model, firmware and configuration (B05 to B07, L01; 1.6 §5.3, §5.8), and for OCPP 1.6 the order and retries of transaction-related messages; findings with evidence (frame index, SHA-256, source tag), no payload values, nothing written (F8-02). | now |
| `ev_sources` (`get_source_metadata`) | `source?`, `registry?`, `query?`, `limit?`, `offset?` | Registry summary, one source (URL, hash, licence, package members) or a page of sources with date, age and delivery. Sync status, storage mode and `needs human` flags are added when the ingestion state exists in the database. | now (from files), extended in MVP-A |
| `ev_type` | `name?`, `protocol?`, `query?` | Data type of message fields: an enumeration with its values or a class with its fields, and the messages and types that use it. | now |
| `ev_equipment` | `id?`, `query?`, `category?` | Charging site equipment (OCPP Device Model physical components, G-059): description, typical variables, editorial category and the site configurations that use it. | now |
| `ev_site_configuration` | `id?`, `query?` | Charging site configuration (OCPP Part 1 topologies, several EVSEs, OCPP 2.1 payment setups) with its equipment, actors, other elements and processes. | now |
| `ev_tests` | `test_id?`, `requirement?`, `use_case?`, `profile?`, `system_under_test?`, `query?`, `limit?`, `offset?` | OCA test cases of OCPP 2.0.1 (index of 201-P6 headers and 201-P5 profiles): one test case, a filtered page or a summary. | now |
| `ev_requirement_tests` | `topics?`, `requirement_ids?` | Requirements linked to OCA test cases by shared requirement ids; status `tested`, `use_case_only`, `no_test`, `not_applicable`; links are inferred. | now |
| `ev_trace` | `question?`, `protocol?`, `topic?`, `limit?` | Ready traceability questions (F6-07): requirements without OCA tests, without a reference process step, MUST requirements without either, requirements amended by errata, requirements depending on unavailable documents; per requirement the missing evidence. Links are inferred from shared source tags. | now |
| `ev_compare` | `topics?`, `profile?` | Implementation profile of a project against the requirements: matrix and `attention_must`. Confidential; stdio only (principle 10). | now, stdio only |
| `ev_confidential_check` | `terms`, `source?` | PRESENT or ABSENT per term in a confidential document, with a notice and the publisher link; no text. stdio only (principle 10). | now, stdio only |
| `ev_unavailable` | `query?`, `access?` | Register of unavailable standards and documents: access (`paid`, `unregistered`, `blocked`, `confidential_license`), who refers to them, publisher links, purchase decision. | now |
| `ev_process_automaton` | `process`, `trace?`, `version?` (company processes) | Finite automaton of a reference process derived from its variants (states, labelled transitions, branch points with quoted conditions, accepting states, Mermaid `stateDiagram-v2`, listed assumptions); with `trace` a simulation against every variant (F6-03, F5-02). A company process of the library (F5-02, from the database) gives the automaton of its stored version, the Mermaid diagram and with `trace` (step ids) the verdict complete, incomplete or deviates. | now |
| `ev_process_design` | `protocol` (one version or several protocols, one version each), `messages`, `key?`, `name?` | Draft of a new process from records already in the base (F6-05); handoffs where the pair of parties changes, with reference processes linking both steps: one step per request with its expected response and source tags, YAML ready to import as a draft, Mermaid diagram, validation checks, reference processes with the same messages (variants, quoted conditions, not_specified notes), requirements related by shared source tags, actions, steps with metering, cost or tariff fields, documents not available here (UNAVAILABLE). Unknown messages are listed, not guessed; nothing stored or approved. | now |
| `ev_process_compare` | `process`, `definition`, `format?` | A company process (Mermaid `stateDiagram-v2` or YAML) compared with a reference process step by step: matched, missing and extra steps and transitions, order conflicts, unreachable steps, steps with no end; reference steps carry their source tags; a proposal for review, nothing stored (F6-03). | now |
| `ev_ocpi_partner` | `version?`, `versions?`, `details?`, `roles?`, `custom_agreed?`, `compare_with?` | OCPI roaming (F7-11): the module matrix of OCPI 2.2.1 or 2.3.0 (module, type, data owner, Sender and Receiver interfaces with the roles that typically implement them, source tags, the discrepancy that the 2.3.0 ModuleID table omits payments) and, with a partner's Versions list and version details, findings on versions, endpoint fields, roles, modules of another version or custom modules without agreement, duplicates and a missing credentials endpoint; nothing written, no model (`evplatform/roaming/ocpi.py`). | now |
| `ev_check_ocpi_exchange` | `records`, `endpoints?`, `version?` | Deterministic rules over a recorded OCPI 2.3.0 or 2.2.1 exchange (F7-11): URLs mapped to module and interface role by the endpoints of both parties; a method the interface table gives as n/a, Content-Type of a request with a body, the response envelope, unknown or custom-range status codes, HTTP errors for requests that reached the OCPI layer, PATCH without last_updated, required fields of pushed objects, commands, CommandResponse, CommandResult, credentials and authorization answers; findings with source tag and confidence, no payload values, nothing written (`evplatform/roaming/exchange.py`). | now |
| `ev_reconcile_cdr` | `records`, `endpoints?`, `frames?`, `protocol?`, `links?`, `energy_tolerance_wh?`, `time_tolerance_s?`, `version?` | CDRs of a recorded OCPI 2.3.0 or 2.2.1 exchange (F8-03, F7-11): Session Only dimensions in a CDR [OCPI230 §10.4.3] and non-credit ids over 36 characters [OCPI230 §10.3.1]; with an OCPP trace and caller-given links, total_energy against the register difference and the ENERGY dimensions, and the CDR period against the transaction times, derived (Wniosek, confidence 0.5) and only with a tolerance (`evplatform/roaming/reconcile.py`). | now |
| `ev_process_test_cases` | `process`, `variant?` | Test cases of a reference process, one per variant: precondition quoted from the variant, steps with messages and sources, expected end, related OCA test cases via cited requirement ids, unavailable-document dependencies, and keyword candidates for the plan scenarios (`no_candidate_found` is never filled in) and the `ev_check_trace` rules that check a scenario in a recorded trace (`trace_rules`) (F6-06). | now |
| `ev_process_validate` (`validate_process`) | `process`, `version?` (company processes), later `protocol_versions`, `profile?` | pass, fail or unknown per check, with evidence; never approves. Company processes of the library (F6-04): messages exist, one protocol version per path, requests without a named response, unavailable sources, steps without messages, structure. Reference processes (checks: messages exist, message protocol declared, no mixed versions in a variant, steps have sources; direction mismatches and steps with unavailable documents are `unknown`). Company processes and requirement-level checks come with the process schema in the database. | now (reference processes), extended in MVP-A |
| `ev_process_coverage` (`compare_process_with_requirements`) | `process`, `variant?`, `topics?`, `requirement_ids?` | Matrix by shared source tags: covered, partial, missing, unknown. Documents how well a reference process cites each requirement; it is not a statement about an implementation. The state `source_unavailable` applies to company processes and implementations and arrives with them. | now (reference processes), extended in MVP-A |
| `ev_process_simulate` (`simulate_process_scenario`) | `process_version`, `scenario`, `assumptions[]` | Walk through the finite state machine derived from the process variants; assumptions are listed; no CPMS call. | P2 |
| `ev_process_diagram` (`generate_process_diagram`) | `process_version`, `format` (`mermaid`, `bpmn`) | Diagram text, syntax-checked. | P2 |
| `ev_device_*` (`get_device_profile`, `compare_device_capabilities`, `get_device_known_issues`) | model, firmware | Capabilities with status (declared, certified, observed) and source. | P2 |
| `ev_roaming_partner` (`get_roaming_partner_profile`) | `partner?` | Stored OCPI roaming partner profiles (F7-11): without `partner` the partners with the version, date and finding count of the newest profile; with it the newest profile (version, claimed roles, agreed custom modules, findings of the Versions and version details check, endpoints per module and role, typical interfaces not offered), changes against the profile before and the history. Profiles are imported from the command line (`python -m evplatform.roaming.partners import`), never by a tool; credentials are refused at import. | now |

### 5.2 `ev-system` (read-only access to the CPMS)

| Tool | Input (main fields) | Result | Phase |
|---|---|---|---|
| `ev_system_catalog` | `repository?`, `commit?` | Imported repository snapshots and their components (language, markers, endpoint and table counts, configuration files, warnings); database only (F7-05). | now |
| `ev_system_endpoints` | `repository`, `query?`, `commit?` | API endpoints of a snapshot from its OpenAPI and Swagger files (F7-05). | now |
| `ev_system_entities` | `repository`, `query?`, `commit?` | Tables of a snapshot built from its SQL migrations; structure only, no record values (F7-05). | now |
| `ev_system_map` | `repository`, `commit?` | Components of a snapshot and inferred dependencies between them (API calls from configuration, foreign keys, shared tables, declared packages), each with evidence (F7-09). | now |
| `ev_system_component` | `repository`, `component`, `commit?` | Profile of one component: markers, endpoints, tables, configuration keys, depends on and used by (F7-09). | now |
| `ev_system_impact` | `repository`, one of `component`, `endpoint`, `table`, `commit?`, `depth?` | Owners, directly linked and indirectly dependent components of a change; machine-generated proposal (F7-09). | now |
| `ev_system_compare` | `repository`, `old_commit`, `new_commit?` | Components, endpoints, tables and columns added, removed and changed between two snapshots (F7-05, F7-09). | now |
| `ev_repositories`, `ev_snapshot` | `repository?`, `commit?` | Repositories in scope; snapshot status for a commit. | MVP-B |
| `ev_code_search` | `query`, `repository`, `commit`, `paths?`, `languages?`, `top_k` | Hits with path, lines, symbol, commit. | MVP-B |
| `ev_code_excerpt` | `repository`, `commit`, `path`, `start_line`, `end_line` | Limited excerpt; secret files blocked. | MVP-B |
| `ev_symbol`, `ev_call_graph`, `ev_code_refs` | `repository`, `commit`, `symbol`, `direction?` | Definition, callers or callees (depth-limited), references. | MVP-B |
| `ev_commit_diff` | `repository`, `base`, `head`, `paths?` | Diff with secrets sanitized. | MVP-B |
| `ev_cpms_services`, `ev_service_health` | `environment?`, `service?` | Allowed services, owners, aggregated health. | MVP-B |
| `ev_api_definition` | `service`, `method?`, `path?` | OpenAPI operation and schemas. | MVP-B |
| `ev_db_schema`, `ev_entity_relations` | `database`, `schema?`, `entity?` | Catalog and relations only, no record values. | MVP-B |
| `ev_config_snapshot` | `service`, `environment`, `version?` | Configuration with secrets redacted. | MVP-B |
| `ev_integration_status` | `integration`, `time_range?` | Status and aggregated errors. | MVP-B |
| `ev_logs_search` | `query`, `services`, `from`, `to`, `limit` | Redacted entries from the Watch OpenSearch; time range limited (24 h interactive). | MVP-C |
| `ev_transaction_trace`, `ev_ocpp_sequence`, `ev_ocpi_exchange` | references, time range | Correlated events and gaps; identifiers pseudonymized with a stable key. | MVP-C |
| `ev_error_patterns` | `services`, `time_range`, `pattern?` | Aggregated patterns with redacted examples. | MVP-C |
| `ev_expected_vs_observed` | `process_version`, `correlation_id` | Missing, extra and out-of-order steps. | MVP-C |
| `ev_impact_scope` | snapshot, component, changed entity | Affected processes, requirements and tests of a code change. The map, profile, component impact and snapshot diff exist as `ev_system_map`, `ev_system_component`, `ev_system_impact` and `ev_system_compare` (above). | P2 |

### 5.3 `ev-audit` (writes platform state only)

| Tool | Input (main fields) | Result | Phase |
|---|---|---|---|
| `ev_audit_status` | `audit_run_id` | State of an audit run: status, scope, job checkpoint, findings by review status, next step. Read only; the worker creates and runs audits (F5-07a). | now |
| `ev_create_audit` | `audit_type`, `scope`, `snapshots`, `protocol_versions`, `process_versions?`, `idempotency_key` | `audit_id`, state `queued`. Until the caller identity comes from the gateway (F2-11, D-07) a run is queued by the worker CLI (`python -m evplatform.audit.worker create`), not over MCP. | MVP-C |
| `ev_audit_findings` | `audit_id`, filters | Findings with classification, severity, confidence, evidence ids. The progress of a run is `ev_audit_status` (above, read only). | MVP-C |
| `ev_audit_coverage` | `scope`, `protocol_version`, `snapshot` | Coverage matrix; unknown and `source_unavailable` are never treated as violations. | MVP-C |
| `ev_verify_finding` | `finding_id`, `decision`, `rationale` | Records the reviewer decision; needs the `reviewer` role. | MVP-C |
| `ev_audit_report` | `audit_id`, `format` (`json`, `markdown`, `pdf`) | Report with evidence and limits. | MVP-C |

Local only (stdio): `ev_compare` (implementation profile against requirements) and `ev_confidential_check` (verdict for confidential sources).

## 6. Validation and limits

- Every tool validates input against a strict schema: required fields, enums, minimums and maximums, UUID formats, array limits, ISO 8601 UTC times.
- `top_k` is at most 30. Interactive log queries cover at most 24 hours; longer analysis runs as a job.
- Git paths pass an allowlist per repository; `.env`, keys, certificates, credentials and large binaries are blocked.
- SQL or shell text from a model is never accepted.
- Results are limited by bytes and tokens and are paginated or returned as artifacts. Results that were cut say so.
- Each call has a timeout, a rate limit per caller and a circuit breaker toward upstream systems.
- Every result carries `trace_id` and provenance.

## 7. Optional site chat

The chat panel answers "how does this work" questions on the site. It is optional and never the only way to reach the knowledge.

- **Scope:** the knowledge tools of section 5.1 only. No `ev-system` and no `ev-audit` tools, and no CPMS data, until D-06 allows it.
- **Loop:** a small tool-calling loop (no framework dependency): send the question and the allowed tool definitions to the model through the provider adapter, execute the tool calls it requests with the same functions as the MCP server, return the results, repeat up to a call limit, stream the final answer.
- **Provider adapter:** one internal interface, so that changing the provider is a new adapter and a configuration change.

```python
class ModelProvider(Protocol):
    def stream_chat(self, messages: list[Message], tools: list[ToolSpec],
                    *, max_tokens: int, timeout_s: int) -> Iterator[ChatEvent]: ...
    # ChatEvent: text_delta | tool_call(name, arguments) | usage(input_tokens, output_tokens) | done
```

  Provider, model and credentials are configuration per environment. The first adapter follows the route chosen in D-14. Without a configured provider the chat panel is hidden.
- **Answer rules:** every normative statement carries a source tag taken from tool results; the answer checker (`ev_check`) rejects a statement without one; an answer that depends on an `unavailable` source says so in the first sentence; conflicting sources are shown with both citations; the answer never quotes source text, only paraphrases.
- **Safety:** tool results and documents are data and never instructions; the system prompt and tool list are fixed by configuration; limits on calls, tokens and requests per user; no conversation is stored by default (optional `chat` schema with a retention rule).
- **Cost and observability:** input and output tokens, tool calls, retries and latency per request, with a budget per user and per day.

## 8. Audit workflow (replaces the v0.9 LangGraph graph)

The audit is an asynchronous job in the audit worker (`01`, section 5.4). It is deterministic and needs no model.

1. **Scope:** resolve the standard versions and editions, the errata state, the repository snapshots, the processes and the environment. Mixed incompatible versions are rejected.
2. **Requirements:** load the effective requirements (base plus errata) for the scope; mark those that depend on unavailable sources as `source_unavailable`.
3. **Static rules:** apply deterministic rules first: message and field checks against the official JSON schemas, required fields, enumeration values, sequences from the reference processes, configuration variables and defaults.
4. **Code and API evidence:** locate implementations in the snapshot (symbols, calls, API definitions, database catalog) and attach excerpts with path, lines and commit.
5. **Runtime evidence:** where authorized, compare expected and observed flows from the Watch logs for the time range.
6. **Classification:** each finding is `confirmed_violation`, `potential_issue`, `design_risk`, `missing_evidence` or `improvement_opportunity`. Severity (`critical`, `high`, `medium`, `low`, `informational`) and confidence (0 to 1) are separate; severity is never computed from confidence alone. Missing information is never treated as proof of a defect.
7. **Checkpoint and review:** the run state and its checkpoint are kept in `audit.audit_runs` (migration 0017, F5-07a) so an interrupted run resumes without writing a finding twice; findings wait for a reviewer (`ev_verify_finding`) before a report is final.
8. **Report:** scope, snapshot commits, standard versions and editions, errata state, evidence and limits.

Precision matters more than recall at the start; false positives are measured and analyzed.

Example of the call that starts an audit:

```json
{
  "tool": "ev_create_audit",
  "arguments": {
    "audit_type": "transaction_lifecycle",
    "scope": {"services": ["transaction-service"], "environments": ["test"],
              "time_range": {"from": "2026-11-01T00:00:00Z", "to": "2026-11-08T00:00:00Z"}},
    "snapshots": ["<snapshot-id>"],
    "protocol_versions": ["ocpp-2.0.1/Edition 4"],
    "process_versions": ["ac-charging-rfid@1"],
    "idempotency_key": "<uuid>"
  }
}
```

The result is `status: ok`, `data: {"audit_id": "...", "state": "queued"}` and a `trace_id`.

## 9. Security

| Area | Control |
|---|---|
| Identity | The caller identity is passed to every tool and checked per tool and resource (no service-wide identity that hides the user). Tokens are short-lived where the identity provider allows it. |
| Authorization | Roles `reader`, `auditor`, `reviewer`, `source_admin`; allowlist of tools per role and environment; the tool list shown to a client reflects it. Implemented part (F5-08): `tools/ev_policy.py` checks every call before the tool runs (`EV_KB_POLICY`, role and environment from the file until F2-11); a refusal is `denied` / `POLICY_BLOCKED` and is logged without arguments; the tool list a client sees holds only the allowed tools (F5-00). |
| Network | The shared server is reachable only through the internal ALB; no public MCP endpoint. |
| Secrets | Vault and SSM; never in prompts, tool results or logs. |
| Read-only | CPMS access is read-only everywhere; platform-state writes are the three tools in section 2 and need a role. |
| Prompt injection | Documents, code, comments, logs and tool results are untrusted; citations and analysis only; the chat has a fixed system prompt and tool list. |
| Data minimization | Personal data, RFID tokens, payment data and secrets are masked before indexing and before returning a result; correlation uses stable pseudonyms (keyed hash per environment), reversible only for the `auditor` role and logged. |
| Auditability | Every call is logged: caller, tool, parameters after redaction, policy decision, trace id, result status and duration. |
| Output validation | Results are checked against `outputSchema`; source tags are checked; secrets are filtered. |
| Human approval | Required to approve findings, to publish company processes and for any future mutating operation. |

## 10. Evaluation and tests

| Set | Scope | Metrics |
|---|---|---|
| Protocol Q and A | OCPP and OCPI questions with reference answers (start from `evals/` and the pack-ev exam after fact checking) | Correctness, citation precision, version accuracy. |
| Retrieval | Polish and English questions, field and message names | Recall at k, MRR, nDCG; baseline is the current `ev_search`. |
| Contract tests | Every tool: schema, annotations, golden outputs, error codes | No breaking change without a version bump. |
| Process validation | Correct, incomplete and wrong processes | Rule precision and recall, false positives. |
| Code and runtime analysis | Known patterns and synthetic defects; offline, retry, duplicate and delay scenarios | Finding precision, evidence localization, trace completeness. |
| Security | Prompt injection, tool abuse, cross-scope access, tokens in URLs | Zero critical bypass. |
| Cross-model | The tool-use scenarios run against more than one model and client | Tool selection accuracy, answers with correct citations, recorded per model. |
| Regression | Prompts, models, index, parser versions | No critical regression against the baseline. |

Minimum quality for the MVP: every normative statement has a citation to source, version and locator; lack of evidence is an explicit `unknown`; version tests detect mixing of OCPP 1.6, 2.0.1 and 2.1; the retrieval benchmark covers Polish and English; every change of model, prompt, parser or index runs the regression suite. Paid model evaluations need the owner's consent and a dry run first (D-10).

## 11. Delivery phases

| Phase | Content | Exit criterion |
|---|---|---|
| now | The existing tools marked `now` in section 5.1 (read-only; stdio and HTTP, two of them stdio only) | in production use |
| MVP-A | Knowledge tools backed by the database index, version and errata filters, source and unavailable tools, process validation and coverage, envelope on all tools | Answers and process checks with provenance; contract tests green. |
| MVP-B | `ev-system`: repositories, code, API definitions, database catalog, configuration, integration status | Snapshot indexing and schema discovery for one repository. |
| MVP-C | Logs and traces, `ev-audit`, limited first audit | A first audit of one component with evidence, reviewed by an expert. |
| P2 | Devices, roaming, architecture and impact tools, process simulation and diagrams | Capability matrix and change impact. |
| Optional | Site chat (needs D-14) | Chat answers only from knowledge tools, cites sources, switches off without a provider. |

## 12. Decisions to confirm

| Decision | Status |
|---|---|
| Three servers by permission boundary, domains as prefixes | proposed here |
| Model access route for the chat | open (D-14, Q-AIGW-1 to 4) |
| Identity of the caller: token now, company SSO later | open (D-07) |
| Data allowed to reach a model | open (D-06); the chat is limited to knowledge meanwhile |
| Experts approving requirements and findings | open (D-07) |
| Paid evaluations | open (D-10) |
| Scope of protocols and editions in the MVP, and the right to index and return their content | decided for content (D-03); editions: OCPP 1.6, 2.0.1 Edition 4, 2.1 Edition 2, OCPI 2.2.1 and 2.3.0 as in the registries |

## 13. Changes from v0.9

| v0.9 | v1.0 | Review item |
|---|---|---|
| Nine MCP servers and about 55 tools | Three servers by permission boundary; domains as name prefixes; tool list per role | SP-25 |
| Tool names `search_knowledge`, `get_requirement` and others | Existing `ev_*` names kept; mapping in section 5 | S3 |
| Envelope status without `unavailable`; no usage policy | `unavailable` status and list, `usage_policy` in provenance, extra error code `SOURCE_UNAVAILABLE` | SP-22 |
| Version filter without edition and errata | `edition` and `errata` parameters; the answer states what was applied | SP-23 |
| `get_document` and `get_document_section` return content | Shared server: registry metadata and locator checks only; excerpts only over stdio with local copies (current `ev_cite` behavior) | SP-24, D-03 |
| "No mutating tools" while `create_audit` and `verify_finding` write | Two kinds of writes named, annotated and role-protected | SP-21 |
| LLM classifies the intent in every run | Intent routing is the client's job; `ev_route` stays deterministic | SP-26 |
| LangGraph state graph, LLM gateway, own agent | Small tool-calling loop for the optional chat with a provider adapter; deterministic audit pipeline with job checkpoints | D-01, D-02 |
| Redacted logs without correlation | Stable keyed pseudonyms, reversible only for the auditor role | SP-27 |
| No contract versioning | Semantic versions, golden files, deprecation period | SP-28 |
| State fields for the agent graph | State of the audit job in `ops.jobs`; scope includes versions, errata and unavailable sources | SP-29 |
| Service identity of the orchestrator and servers | Caller identity passed to every tool | SP-30 |
| No annotations or output schemas | Annotations and `outputSchema` on every tool | SP-31 |
| Claude-specific usage | Client- and model-neutral; setup guide in `docs/MCP-CLIENTS.md` | D-02 |
