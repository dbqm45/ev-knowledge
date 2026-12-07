# Threat model (F2-13)

Status 2026-12-07. Scope: what runs today (the `ev-kb` MCP server over stdio and HTTP, the site `ev_web`, the
fetcher and ingest pipeline, the platform database, the CI gate) and what the specs plan (platform API, `ev-system`,
`ev-audit`, optional chat). The threat list comes from `docs/specs/01-technical-architecture.md` §8; the planned
controls come from `docs/specs/03-mcp-and-agent.md` §9 and the security test set in §10.

Every control below names the code and the test that holds it. `tests/test_threat_model.py` checks that each test
named here exists, so a renamed or deleted test breaks the gate instead of leaving this document stale.

## 1. Assets and trust boundaries

| Asset | Where | Why it matters |
|---|---|---|
| Source documents under licence (CC BY-ND, confidential, paid) | local copies (`EV_KB_DOCS`, `EV_KB_POUFNE`), never in the repository or the database | Licence terms forbid modified copies or disclosure (ADR 0004, D-03). |
| Knowledge base (`knowledge/`, `skills/`, `taxonomy/`) and the platform database | repository, PostgreSQL | Answers depend on its integrity; wrong facts propagate to users. |
| Credentials (`EV_KB_TOKEN`, `EV_DB_URL`, future identity provider and CPMS credentials) | environment, Vault/SSM (planned) | Access to the server, the database and, later, the CPMS. |
| CPMS data (planned `ev-system`) | not connected | Personal data, RFID tokens, payment data. |

Trust boundaries: (a) client or model ↔ MCP server; (b) MCP server ↔ local copies of documents; (c) fetcher ↔
the internet; (d) tools ↔ database; (e) pull request ↔ CI.

## 2. Threats, controls and tests

### T1. Prompt injection in documents, code and logs

An instruction hidden in a source document, a fetched page or a tool result steers the model or a tool.

| Control | Code | Test |
|---|---|---|
| The fetcher returns hashes and metadata, never the body | `evplatform/ingest/fetcher.py` | `tests/test_mcp_security.py::TestDocumentTextIsData::test_the_fetcher_returns_hashes_not_text`, `tests/test_ingest_fetcher.py::TestFetch::test_result_has_no_body` |
| The section index keeps locators and cleaned headings, no body text | `evplatform/ingest/sections.py` | `tests/test_mcp_security.py::TestDocumentTextIsData::test_the_section_index_keeps_no_body_text_and_cleans_headings` |
| Quoted document text is marked `untrusted_content` in the envelope | `tools/ev_envelope.py` | `tests/test_mcp_security.py::TestDocumentTextIsData::test_quoted_document_text_is_marked_untrusted` |
| An injected document becomes a candidate version only; nothing else changes | `evplatform/ingest/pipeline.py` | `tests/test_mcp_security.py::TestDatabase::test_an_injected_document_changes_nothing_but_a_candidate` |
| No tool can act on an instruction: every tool is read-only, nothing reaches a CPMS | `tools/ev_kb_mcp.py` | `tests/test_mcp_security.py::TestNoPathToCpms::test_every_tool_is_annotated_read_only_non_destructive_idempotent_closed` |

Residual risk: the model reading `untrusted_content` can still be misled in its own answer. The marker and the
citation rule reduce this; they do not remove it. The optional chat (spec 03 §7) does not exist yet; its fixed system
prompt and tool list are not built or tested.

### T2. Data exfiltration

Content leaves the system through a tool result, a network call or an oversized response.

| Control | Code | Test |
|---|---|---|
| Tools that return document excerpts or compare local copies are stdio-only and hidden over HTTP (`LOCAL_ONLY_TOOLS`) | `tools/ev_kb_mcp.py` | `tests/test_mcp_security.py::TestLocalOnlyTools::test_the_http_server_does_not_publish_local_tools`, `tests/test_mcp_security.py::TestLocalOnlyTools::test_local_tools_refuse_outside_stdio` |
| Confidential sources give a verdict, never content; their ids cannot be cited | `tools/ev_kb_poufne.py` | `tests/test_ev_kb_poufne.py::TestConfidential::test_verdict_without_content`, `tests/test_ev_kb_poufne.py::TestConfidential::test_confidential_ids_are_not_citable`, `tests/test_ev_kb_poufne.py::TestConfidential::test_no_skill_cites_confidential_ids` |
| Code reachable from the tools has no network client and runs only local programs | `tools/`, `evplatform/` | `tests/test_mcp_security.py::TestNoPathToCpms::test_reachable_code_has_no_network_client`, `tests/test_mcp_security.py::TestNoPathToCpms::test_reachable_code_runs_only_local_programs` |
| Result size cap and per-client rate limit | `tools/ev_limits.py` | `tests/test_ev_limits.py::TestMiddleware::test_a_large_result_becomes_an_error_in_the_envelope`, `tests/test_ev_limits.py::TestMiddleware::test_over_the_limit_gets_429_and_healthz_is_exempt` |
| The fetcher talks only to registered hosts and refuses redirects to other hosts | `evplatform/ingest/fetcher.py` | `tests/test_ingest_fetcher.py::TestPolicy::test_unregistered_host_is_denied`, `tests/test_ingest_fetcher.py::TestFetch::test_redirect_to_another_host_is_refused` |
| Skill files are read only from inside their `references/` folder | `tools/ev_kb_mcp.py` | `tests/test_ev_kb_mcp.py::TestServer::test_skill_rejects_paths_outside_references` |

| Personal data, id tokens, payment data and secrets are masked before indexing or sending to a model; tokens get a keyed pseudonym per environment; the token fields come from the knowledge base | `evplatform/privacy/masking.py` | `tests/test_masking.py::Masking::test_no_secret_survives_in_the_corpus`, `tests/test_masking.py::Fields::test_every_id_token_field_is_masked`, `tests/test_masking.py::Masking::test_there_is_no_default_key` |

Residual risk: masking is tested on synthetic data only and is not wired to any input, because no CPMS data enters the
system. Detection by field name and pattern misses a token in free text without either; reversal for the auditor role
and the key store (Vault or SSM) are not built (D-06).

### T3. Confused deputy

A tool acts with the server's authority on behalf of a caller who should not have it.

| Control | Code | Test |
|---|---|---|
| Database sessions of the tools and the site are read-only | `tools/ev_kb_mcp.py`, `evplatform/knowledge/model.py`, `tools/ev_web.py` | `tests/test_mcp_security.py::TestDatabase::test_tool_sessions_cannot_write` |
| Writing tools exist only as declared platform-state writes | `tools/ev_kb_mcp.py` | `tests/test_mcp_security.py::TestNoPathToCpms::test_writing_tools_are_only_declared_platform_writes` |
| No setting can point the server at a CPMS | `tools/ev_kb_mcp.py` | `tests/test_mcp_security.py::TestNoPathToCpms::test_no_setting_points_to_a_cpms` |
| The circuit breaker stops database tools when the database fails | `tools/ev_limits.py` | `tests/test_ev_limits.py::TestMiddleware::test_the_breaker_short_circuits_database_tools` |
| Every published tool, called with ordinary and hostile (SQL-like) arguments, leaves the whole database unchanged | `tools/ev_kb_mcp.py` | `tests/test_no_write_path.py::Database::test_no_tool_call_changes_the_database`, `tests/test_no_write_path.py::Coverage::test_every_tool_is_exercised` |
| Audit code writes only to the `audit` schema and reaches no network or program | `evplatform/audit/findings.py`, `evplatform/audit/rules.py`, `evplatform/audit/regression.py`, `evplatform/audit/report.py`, `evplatform/audit/compare.py` | `tests/test_no_write_path.py::AuditCode::test_sql_writes_only_to_the_audit_schema`, `tests/test_no_write_path.py::AuditCode::test_no_network_client_and_no_program` |

Gap: the caller identity is not passed to the tools (SP-30). Today every HTTP caller with the token has the same
rights. This is acceptable only while all tools are read-only and the server is not public. Role-based tool lists and
per-call identity depend on owner decision D-07 (ADR 0012) and plan item F2-11.

### T4. Credential leakage

A token or password ends up in the repository, a log, a URL or a tool result.

| Control | Code | Test |
|---|---|---|
| Secret scan on every CI run; findings report file, line and rule, never the value | `scripts/secret_scan.py`, `.github/workflows/checks.yml` | `tests/test_platform_gate.py::SecretScan::test_finds_credential_shapes`, `tests/test_platform_gate.py::SecretScan::test_repository_is_clean` |
| HTTP on a non-local address needs a token of at least 32 characters; comparison is constant-time | `tools/ev_kb_mcp.py` | `tests/test_ev_kb_mcp.py::TestHttpGuard::test_public_host_requires_long_token`, `tests/test_ev_kb_mcp.py::TestHttpGuard::test_bearer_auth_rejects_and_accepts` |
| DNS-rebinding protection with allowed hosts and origins | `tools/ev_kb_mcp.py` | `tests/test_ev_kb_mcp.py::TestHttpGuard::test_transport_security_for_public_host` |
| The site requires the token (basic or bearer) unless it runs behind a login proxy | `tools/ev_web.py` | `tests/test_ev_web.py::Web::test_token_required_for_the_page`, `tests/test_ev_web.py::Web::test_basic_and_bearer_with_token` |
| Untrusted pull-request text is passed through the environment, not into workflow scripts | `.github/workflows/` | `tests/test_platform_gate.py::Workflows::test_untrusted_pr_text_is_not_interpolated_into_scripts` |

Gap: the server also accepts the token in the path (`/<token>/mcp`) for connectors that cannot send headers. A token
in a URL can appear in proxy and access logs; spec 03 §10 lists "tokens in URLs" as a security test target.
**Wniosek:** keep the path form only for local or trusted-proxy use, and remove it once D-07 brings OIDC; until then,
access logs in front of the server must not record the path. Vault/SSM for secrets is planned, not built.

### T5. Cross-tenant access

One customer reads another customer's data.

Not applicable today: the platform serves a single organization (default of D-08, ADR 0012), and the knowledge base
is shared by design. If D-08 introduces tenants, `tenant_id` and Row Level Security must arrive with the first
migration that holds tenant data, with a test that a session of tenant A sees no row of tenant B.

### T6. Abuse of the CI gate and supply chain

A pull request changes the gate or injects code into a workflow.

| Control | Code | Test |
|---|---|---|
| Workflows run with `contents: read` and check every gate | `.github/workflows/checks.yml` | `tests/test_platform_gate.py::Workflows::test_checks_runs_every_gate` |
| Commit messages in the range and the PR title are linted | `scripts/check_commit_message.py`, `.github/workflows/pr-title.yml` | `tests/test_platform_gate.py::CommitRange::test_range_reports_each_bad_commit`, `tests/test_platform_gate.py::Workflows::test_pr_title_is_checked` |

Gap: actions are referenced by major version (`@v4`, `@v5`), not pinned to a commit.

## 3. Open items

| Item | Depends on | Plan |
|---|---|---|
| Caller identity passed to every tool, role-based tool lists (SP-30) | D-07 | F2-11 |
| Token in URL path removed | D-07 | F2-11, F5-03 |
| Tenant isolation | D-08 | F2-11 |
| Masking wired to CPMS inputs, key per environment in Vault or SSM, reversal for the auditor role | D-06 | F7-08, F7-05, F7-07 |
| Call log with caller, tool, redacted parameters, decision, trace id | D-07 | F2-11, F2-12 |
| Chat with fixed system prompt and tool list (optional) | D-14 | F5-17, F5-18 |
| Actions pinned to commits | owner | F2-13a |
