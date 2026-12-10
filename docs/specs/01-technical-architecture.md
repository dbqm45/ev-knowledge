# Technical Architecture Specification: EV Intelligence Platform

Version 1.0 (draft for architecture review) · 2026-12-04 · supersedes v0.9 (`todo/specs/01_Technical_Architecture_Specification.docx`)

Companion documents: `02-database-design.md` and `03-mcp-and-agent.md` (to follow), plan `todo/plan-extended.md`, infrastructure request `todo/infra-request-ev-intelligence.md`.

## 1. Purpose and scope

The platform extends the existing EV Intelligence knowledge base (Git repository with processes, actions, messages, requirements, skills, source registries and a read-only MCP server) with:

1. automatic fetching and change detection of official sources;
2. a derived search index and a runtime store (ingestion state, repository snapshots, audits, findings, evidence);
3. additional MCP servers (process, code, CPMS, observability, audit);
4. an asynchronous, evidence-based audit of the existing CPMS.

Decisions that fix the scope (owner, 2026-12-04, `todo/plan-extended.md` section 3):

| Decision | Result |
|---|---|
| D-01 (revised 2026-12-04) | Variant B+: MCP servers, ingestion and asynchronous audit with reports on the site, **plus an optional chat panel on the site** for questions about how things work. The chat is a convenience on top of the same tools, not the only way in. |
| D-02 (revised 2026-12-04) | **No dependency on one model vendor.** MCP is an add-on that lets any MCP-capable client (console, IDE, Claude, Gemini CLI, Codex and others) use the tools. The site chat uses a provider adapter, so the model can be chosen per deployment. Access to the knowledge never requires a model. |
| D-03 | Only metadata, locators and our own paraphrases of source content are stored and returned. No verbatim source text (licence CC BY-ND 4.0, confidential and paid sources). |
| D-05 | Hosting is the existing company AWS setup (section 3). |
| D-13 | Terraform lives in the company infrastructure repository, following its conventions. |

Out of scope for the MVP: modifying the CPMS in any way, running production commands, a full audit of every service, full coverage of every EVSE vendor, paid standards (they stay `UNAVAILABLE`, see `sources/niedostepne.yaml`), chat answers based on CPMS data (the chat is limited to the knowledge base until D-06 is decided), multi-tenancy (open decision D-08).

**Overriding principle.** EV Intelligence is a separate analytical system. The CPMS stays the operational system and the source of runtime data.

## 2. Principles

1. **Git is the source of truth for curated knowledge** (`knowledge/`, `skills/`, `sources/`, `taxonomy/`). The database is a derived, rebuildable index of it. The database is the system of record only for data that does not exist in Git: ingestion state, repository snapshots, observations, audits, findings, evidence, approvals and job state.
2. **Nothing is removed or renamed.** Taxonomy domains and facets, skills, source registries with their document ids, the unavailable-sources register, confidential sources, processes, actions, messages, variables and requirements keep their identifiers. The platform adds to them (plan section 0a). A CI gate compares ids with the previous release and fails on a drop.
3. **Source rule.** Every fact has a source tag `[id §section]` verified in the document text. Extraction by a model only produces `candidate` records; publishing requires a passing `ev_kb check` and expert review. Recommendations derived from facts are marked as such.
4. **Unavailable is not unknown.** A requirement that depends on a paid or blocked source has the coverage state `source_unavailable` and is reported as UNAVAILABLE. It is never reported as compliant or non-compliant.
5. **Read-only toward the CPMS.** No component can write to CPMS systems. Writes to the platform's own state (starting an audit, recording a reviewer decision) are allowed, role-checked and idempotent.
6. **Treat content as data.** Documents, code, comments, logs and tool results are untrusted input and are never executed as instructions.
7. **No dependency on a model vendor.** The site, the API and every MCP tool work without any model configured. A model is needed only for the optional chat panel, and it is reached through an adapter, so changing the provider is a configuration change. Tool descriptions and schemas are written for any tool-calling model, not for one product.
8. **Confidential sources stay local.** eMIP and the implementation profile are handled only over stdio (`ev_confidential_check`, `ev_compare`) and never enter the shared database, index or any remote call.

## 3. Platform decisions (aligned with the existing infrastructure)

Source of the infrastructure facts: the company infrastructure repository (read on 2026-12-04). Names follow the company naming convention.

| Area | Decision |
|---|---|
| Cloud | AWS, region `eu-central-1`, one AWS account per environment (test, qa, perf, prod). The platform runs in test, qa and prod. |
| Compute | One Fargate service per environment in the existing ECS cluster `<product>-<env>` (site, MCP, API in one container) and one scheduled Fargate task for ingestion and audit jobs. No EKS. |
| Network | Existing VPC `<region>-<env>`, subnets tagged `Tier=private`, no public IP. Access only through the existing internal ALB `<product>-<env>-alb-private` (HTTPS 443, ACM certificate) and the company VPN. |
| API | FastAPI, REST/JSON, OpenAPI as the contract. Errors follow RFC 9457 (Problem Details). |
| MCP | Python MCP SDK. Streamable HTTP for the shared server (clients send a bearer token in a header; verified for Gemini CLI `httpUrl` with `headers` and Codex CLI `url` with `bearer_token_env_var`), stdio for local and confidential use. Client setup is described in `docs/MCP-CLIENTS.md`. The server is stateless: each request carries its own metadata, matching the current MCP specification (2026-07-28 revision). |
| Database | A new database `ev_intelligence` on the shared RDS PostgreSQL instance `<product>-<env>` (PostgreSQL 18.3, Multi-AZ on prod, KMS encryption, IAM authentication). Created through `service_databases` of the shared database module of the infrastructure repository. Extension `vector` (pgvector 0.8.1 is available for PostgreSQL 18.3 on RDS) only if the retrieval benchmark justifies it. |
| Object storage | One S3 bucket `<product>-<env>-ev-intelligence-reports` for audit reports and exports (SSE with the shared KMS key, public access blocked, lifecycle rule). No stored source documents (D-03). |
| Search | PostgreSQL full-text search over our own knowledge records first. pgvector only after the benchmark with three arms: the current `ev_search`, full-text search, full-text plus vectors (plan F4-04). OpenSearch is not planned. |
| Jobs | EventBridge Scheduler starts an ECS task (RunTask). Job state is a database table. SQS with a dead-letter queue is added when a second kind of worker appears, following the pattern used by the existing service. |
| Secrets | HashiCorp Vault (`<product>/private/<env>/ev-intelligence/...`) and SSM Parameter Store (`/<product>/<env>/ev-intelligence/...`), as the existing services. Not AWS Secrets Manager. |
| Model access (chat only) | A provider adapter with one internal interface (chat with tool calling and streaming). Today Claude is available through the company Claude apps gateway: an SSO gateway for Claude Code and Claude Desktop clients that issues short-lived user tokens, holds the provider credential and applies group-based model and spend policy. Its documentation describes interactive clients, not server applications with their own identity, so how the chat panel obtains model access is open (D-14: user token through the gateway, a service identity at the gateway, Bedrock directly from the task role, or no chat at first; questions Q-AIGW-1 to Q-AIGW-4). This may change, so the interface stays vendor independent and the first adapter follows the route chosen in D-14. Further adapters can be added, for example for the OpenAI-compatible chat completions protocol that several vendors offer (the Gemini API documents such an endpoint with tool calling, in beta). Provider, model and credentials are configuration (SSM and Vault) per environment. Which providers are allowed is open (D-14). Without a configured provider the chat panel is hidden. |
| Identity | Access by network (internal ALB, VPN) plus an MCP access token. Company SSO through AWS IAM Identity Center is the expected company identity provider; OIDC login on the ALB is a later request (D-07, Q-INF-3). |
| Observability | OpenTelemetry collector to the Prometheus workspace and logs through the existing path to OpenSearch, both in the Watch accounts. CloudWatch only for the container log group. |
| IaC | Terraform (>= 1.14, AWS provider ~> 6.30) in the infrastructure repository, files `service-ev-intelligence-*.tf` per environment. checkov and tflint must pass. |
| CI and CD | GitHub Actions. Infrastructure through the shared workflow `arp-global-workflow-run-terraform` with OIDC roles and the `<env>-plan` and `<env>-apply` GitHub environments. Application image: build, push to ECR, update the ECS service (pattern to be agreed, Q-INF-5). |
| Code location | Platform code lives in this repository, next to the knowledge it serves: `evplatform/` (packages `db`, `ingest`, `knowledge`, later `api`, `audit`), while the knowledge tools and the MCP server stay in `tools/`. One release then carries the knowledge and the code that indexes it, and the gates (`skill_check.py`, tests) run on both. A separate repository is reconsidered when a team other than the knowledge owners maintains the platform. |
| Backups | Existing AWS Backup vaults for RDS (retention 30 days on prod). The index is rebuildable from Git; only runtime data needs backup. |

## 4. Logical architecture

```
Any MCP client (console, IDE, Claude, Gemini CLI, Codex, ...)      Browser (site and chat panel)
        |  MCP (stdio local, Streamable HTTP shared)                          |  HTTPS
        v                                                                      v
+---------------------------- ev-intelligence service (ECS Fargate) -----------------------------+
|  Site (Explore, Processes, Actions, Actors, Technical, Updates, Audit reports, optional Chat)   |
|  Chat panel -> provider adapter (any tool-calling model) -> the same tool functions as MCP      |
|  MCP servers:  ev-knowledge  |  ev-system (code, cpms, architecture, observability)  | ev-audit |
|  API (FastAPI): sources, documents, requirements, impact, audits, approvals, health             |
+----------------------------------------------+-------------------------------------------------+
                                               |
        +--------------------+-----------------+------------------+----------------------+
        v                    v                                    v                      v
 Knowledge index        Runtime store                        Reports (S3)        Scheduled task
 (derived from Git)     (PostgreSQL)                                              ingestion + audit
        ^                                                                              |
        |  importer (on release)                                    +------------------+-----------+
   Git: knowledge/, skills/, sources/, taxonomy/                    v                  v           v
                                                           official sources     GitHub (read)   Watch (read)
                                                           (locators, hashes)   CPMS repos       logs, metrics
```

| Component | Responsibility | Technology |
|---|---|---|
| Site and MCP service | Browser, MCP endpoint, API, health. Same container as today, extended. | Python, FastAPI, Python MCP SDK, ECS Fargate |
| Chat panel and provider adapter | Optional "ask how it works" panel on the site. A small tool-calling loop calls the same tool functions as the MCP server (one implementation), through an adapter for the configured model provider. Knowledge scope only; no CPMS data until D-06. No framework dependency; rate limits per user. | Python, provider adapter (OpenAI-compatible protocol first) |
| Knowledge importer | Builds the derived index from the Git checkout in the image; test that rebuilding gives identical results. | Python, PostgreSQL |
| Ingestion task | Source registry, fetch, change detection, extraction, diff, impact analysis. | Scheduled ECS task |
| Audit worker | Runs audit jobs with checkpoints, produces findings and evidence, waits for reviewer approval. | Scheduled or on-demand ECS task |
| CPMS connectors | GitHub (read-only app), CPMS API (allowlist), database catalog (metadata only), Watch OpenSearch and Prometheus (read-only role). | Python |
| Runtime store | Ingestion state, snapshots, observations, audits, findings, evidence, approvals, job state. | RDS PostgreSQL |

## 5. Data flows

### 5.1 Knowledge sync (Git to index)
1. A release of this repository publishes the image containing `knowledge/`, `skills/`, `sources/` and `taxonomy/`.
2. At start-up and on demand the importer rebuilds the index and checks counts and ids against the registries (gate "no losses").
3. `ev_*` MCP tools and the site read the index; the file based tools keep working without the database.

### 5.2 Source ingestion
1. The scheduler starts the ingestion task. The source registry (generated from `sources/*.yaml`) gives URL, licence, update frequency and fetch method. Sources marked unavailable or confidential are never fetched.
2. The fetcher respects licence, robots rules and rate limits. It never bypasses a login or paywall. A host that refuses automatic download ends in the status `needs human` (examples in `docs/DO-ZROBIENIA.md`), not in endless retries.
3. The platform stores, per source, a **storage mode**: `metadata_only`, `locator_only`, `paraphrase`. The default for OCA, EVRoaming and regulator sources is `locator_only` (D-03). The parser and publisher refuse to store content beyond the mode.
4. Change detection compares ETag, Last-Modified and the SHA-256 of the file. For dynamically generated pages (the registry records that each download has a different hash) it compares a normalized extract, for example the list of items and versions, not the bytes.
5. A manual drop (administrator endpoint) accepts a file delivered by a person, records its hash and metadata, and marks the source `delivery: manual`.
6. The diff step compares the section structure of the old and new version and reports added, removed and changed sections, marked machine-generated.
7. Impact analysis maps changed sections to requirements, messages, variables and processes **by source tags**, deterministically, and produces a report of items to re-check. A model is not used for this step.
8. New versions are `candidate`. They become `current` after parser validation and, for high-impact changes, expert approval. Old versions stay available as `superseded`.

### 5.3 CPMS snapshot
1. A push or merge webhook (signature verified) or a nightly job selects a commit SHA of a configured repository.
2. The indexer reads allowed files only, honours `.gitignore` and a secret exclusion list, and parses symbols, calls, OpenAPI documents, migrations and configuration with Tree-sitter or language parsers.
3. A snapshot is immutable and pinned to the commit SHA. Results of analysis always reference a snapshot.

### 5.4 Question and audit
1. **Question through MCP:** any MCP client (console, IDE, desktop or web client, with any model) calls the tools. Tools return provenance (source id, version, locator, hash), warnings and, where relevant, `unavailable`. The client composes the answer; the platform provides data and rules, not prose.
   **Question through the site chat:** the panel sends the question to the provider adapter; the model may call the knowledge tools; the answer is streamed with citations built from tool results. A check rejects a normative statement without a source tag, and the answer must state when it depends on an `UNAVAILABLE` source. If no model is configured the panel is hidden and the site search still works.
2. **Audit:** `ev_create_audit` queues a job with scope (components, snapshot, standard versions and editions, errata state, environment, time range). The worker applies deterministic rules first (schemas, required fields, sequences, requirement coverage), then uses evidence from code, API definitions and logs. Findings are classified (`confirmed_violation`, `potential_issue`, `design_risk`, `missing_evidence`, `improvement_opportunity`) with severity and confidence as separate dimensions. A reviewer approves or rejects findings.
3. Lack of evidence yields `unknown`, `potential_issue` or `missing_evidence`, never `confirmed_violation`.

## 6. Platform API (contract summary)

| Endpoint | Method | Purpose |
|---|---|---|
| `/v1/chat` | POST | Optional, behind a feature flag: streamed answer from the configured model with tool calls limited to the knowledge scope. No conversation is stored by default. |
| `/v1/knowledge/search` | POST | Search the derived index; filters for domain, facet, protocol, version, edition, errata state. |
| `/v1/sources` | GET, POST | List registered sources (POST for administrators, never for sources marked unavailable). |
| `/v1/sources/{id}/sync` | POST | Start a synchronization; returns `job_id`. |
| `/v1/sources/{id}/drop` | POST | Manual delivery of a file (administrator). |
| `/v1/documents/{id}/versions` | GET | Version history and diffs. |
| `/v1/requirements` | GET | Requirements with coverage state and links. |
| `/v1/impact` | POST | Impact report for a changed source version or snapshot. |
| `/v1/processes` | GET, POST | Process versions (company processes next to reference processes). |
| `/v1/audits` | POST, GET | Create and list audits; `/v1/audits/{id}` for status, findings, evidence, report. |
| `/v1/approvals` | POST | Reviewer decisions on source versions, requirements and findings. |
| `/v1/evals` | GET, POST | Evaluation runs and results. |
| `/v1/jobs/{id}` | GET | State of a job created by another operation (the `Location` of every `202`). |
| `/v1/webhooks/git` | POST | Git events (signature verified). |
| `/v1/health` | GET | Liveness and readiness. |

Conventions: RFC 9457 errors, cursor pagination, idempotency keys for operations that create jobs or write platform state. The contract is written first, in `docs/api/openapi.yaml` (draft 1.0.0, plan F2-06), and the API code must match it; `tests/test_openapi_contract.py` keeps it in step with this table, the database states and the error codes of the MCP envelope. The chat endpoint exists only when a model provider is configured (D-01 revised, D-14).

## 7. Integration contracts

| System | Contract |
|---|---|
| GitHub | A GitHub App with read-only access to contents, metadata and pull requests for the company GitHub organization's repositories in scope. Webhook signature verification is mandatory. A comparable read-only app already exists in the organization. |
| CPMS API | One configuration per environment, allowlist of endpoints, rate limit, timeout, retries only for safe idempotent calls. The CPMS runs in the same AWS account and VPC; access is through security group rules, no VPN. |
| CPMS databases | Read-only accounts, catalog and metadata only, no record values. SQL generated by a model is forbidden. |
| Logs and metrics | Read-only queries to OpenSearch and Prometheus in the Watch accounts through a cross-account role. The platform does not build its own log pipeline. Personal data, RFID tokens, payment data and secrets are masked before indexing or return. |
| External documents | Licence and robots rules respected; no login or paywall bypass; `needs human` for blocked hosts. |

## 8. Security and reliability

Threat model: prompt injection in documents, code and logs; data exfiltration; confused deputy in MCP (the caller identity is passed to the tool and checked per tool and resource); credential leakage; cross-tenant access (only if D-08 introduces tenants). Threats mapped to controls, tests and gaps: `docs/THREAT-MODEL.md`.

Controls:
- Tool allowlist per role, schema validation, size and time limits, rate limits, circuit breakers.
- Two kinds of write operations: platform-state writes (role and idempotency key required, annotated in MCP) and CPMS writes (do not exist).
- Masking with a stable pseudonym (keyed hash per environment) so correlation across logs keeps working; reversal only for the auditor role and logged.
- Secret and personal-data scanning before indexing and before returning a result.
- Chat: tool results and documents are untrusted data that the model may quote but must not obey; the chat can call only knowledge tools; the system prompt and tool list are fixed by configuration; rate and size limits per user; no conversation storage unless a retention rule is set; nothing from the CPMS is sent to a model until D-06 allows it.
- Every tool call is logged: caller, tool, parameters after redaction, policy decision, trace id, result, duration.
- RDS backups and point-in-time recovery from the existing setup; restore test at least once per quarter; incident procedure owned by the infrastructure team and the service owner.

## 9. Service levels (initial proposal, to be measured)

| Area | Target |
|---|---|
| Knowledge search | p95 up to 1.5 s for a typical query. |
| MCP tool calls | p95 up to 2 s for read tools; audits are asynchronous. |
| Ingestion | 100% of jobs end in a terminal state; retry and dead-letter handling; a change is never skipped silently. |
| Availability | 99.5% monthly for the MVP; revisit after real usage is known. |
| Traceability | 100% of audit results carry evidence ids or an explicit statement that evidence is missing. |
| Recovery | Initially RPO 15 minutes (point-in-time recovery) and RTO 4 hours; confirm with the infrastructure team. |

## 10. Architecture decisions

Each decision is recorded in `docs/adr/` (index `docs/adr/README.md`); the open owner decisions are collected in ADR 0012.

| Decision | Status |
|---|---|
| Platform scope: variant B+ (MCP, ingestion, audit, optional site chat) | decided, revised 2026-12-04 (D-01) |
| No dependency on one model vendor; provider adapter; MCP usable from any client | decided, revised 2026-12-04 (D-02) |
| Model provider(s) allowed for the chat and how they are reached from AWS | open (D-14, Q-INF-4) |
| Source content policy (locators and paraphrases) | decided (D-03) |
| Hosting on the existing company AWS setup | decided (D-05) |
| Terraform location | decided (D-13) |
| Use `vector` extension | open: benchmark first |
| Identity: OIDC login on the ALB | open (D-07, Q-INF-3) |
| Data allowed to leave the CPMS network for any model | open (D-06); the chat is limited to the knowledge base meanwhile |
| Multi-tenancy | open (D-08); assumed single organization |
| Paid evaluations | open (D-10) |
| Outbound internet from the private subnets for fetching sources | open (Q-INF-1) |
| Cost model (AWS, model calls, embeddings) and a budget per environment | open: plan F2-13b (SP-19) |
| Platform gate in CI next to `skill_check.py` (MCP and API contract tests, migration tests, index rebuild from Git, licence and secret checks) | partly done: `.github/workflows/checks.yml` runs the commit check, secret scan, `skill_check.py`, the "no losses" gate and the tests on PostgreSQL (migrations, import, rebuild from Git); API contract tests against running code come with the API (plan F2-13a, SP-20) |

## 11. MVP acceptance criteria

1. OCA and EVRoaming sources and at least one regulator source synchronize automatically, are versioned, and report failures (including `needs human`).
2. Every index record has a source id, a source version and a locator, and none contains verbatim source text.
3. Rebuilding the index from Git gives the same ids and counts as the previous release.
4. A CPMS repository is indexed by commit SHA with secrets excluded.
5. A user can start an audit of one selected component and receive findings with evidence, classification, severity and confidence.
6. No component of the MVP writes to the production CPMS.
7. Infrastructure code passes checkov and tflint and is deployed to test through the shared workflow.
8. The MCP server is documented and tested with at least two different MCP clients and models (see `docs/MCP-CLIENTS.md`), and every tool works with no model configured on the platform.
9. If the chat panel is enabled: it answers only from knowledge tools, cites sources, states `UNAVAILABLE` dependencies, and is switched off cleanly when no provider is configured.

## 12. Open questions

Infrastructure team (see `todo/infra-request-ev-intelligence.md`): outbound internet from `Tier=private` subnets, `vector` extension and database capacity on the shared instance, deployment pattern for application images, naming confirmation, review process, read-only roles for Watch and GitHub.
Owner: D-06 (data from the CPMS and models), D-08 (tenancy), D-10 (paid evaluations), D-14 (model provider for the chat), D-11 (volumes: repositories, daily log volume, users; retention; RPO and RTO).

## 13. Changes from v0.9

| v0.9 | v1.0 | Reason |
|---|---|---|
| Amazon Cognito | Network access, MCP token, company SSO later | existing identity setup |
| AWS Secrets Manager | Vault and SSM | existing secret handling |
| CloudWatch, X-Ray, CloudTrail as the main stack | OpenTelemetry and the Watch accounts | existing observability |
| AWS CodePipeline | GitHub Actions with the shared workflow | existing CI/CD |
| Separate Multi-AZ RDS | New database on the shared instance | existing infrastructure, lower cost; plan SP-17 |
| EventBridge, SQS and Step Functions or Temporal | EventBridge Scheduler and RunTask; SQS later | simplicity for a few sources; plan SP-18 |
| Site-to-site VPN or Direct Connect to the CPMS | Same VPC and security groups | CPMS is in the same account |
| `/v1/chat`, LangGraph, LLM gateway | optional chat panel with a small tool-calling loop and a provider adapter; no LangGraph dependency; no vendor lock | D-01 and D-02 revised |
| Source documents stored in S3 | not stored; metadata and locators only | D-03 |
| Change detection by hash only | normalized extract for dynamic pages; manual drop; storage modes | registry notes, blocked hosts, licences; plan SP-13, SP-14 |
| Missing resources in the API | approvals, requirements, impact, evals, git webhook, manual drop | plan SP-16 |
| "Unknown" only | additional state `source_unavailable` | plan SP-15 |
