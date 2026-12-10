# ADR 0012: Open owner decisions D-04, D-06, D-07, D-08, D-10, D-14

- Status: proposed (not decided; each item waits for the owner)
- Date: 2026-12-07

## Context

Plan item F2-01 asks to close the architecture decisions of specification 01 §10 and specification 03 §12 together with
the owner decisions D-02 to D-08. D-01, D-02, D-03, D-05 and D-13 are recorded in ADR 0002 to 0006. The decisions below
are still open. This record lists them in one place with what each blocks. It does not decide them.

## Open decisions

| Id | Question | Options named so far | Blocks | Current assumption |
|---|---|---|---|---|
| D-04 | Do EVSE vendor documents enter the source registry, and as what? | registered as class B (declared capabilities), or only class D observations with model and firmware | `ev_device_*` tools (P2), device profiles | not registered |
| D-06 | Which CPMS repositories, logs and database schemas may the platform read; how are personal data, RFID tokens and payment data masked; may any of it reach an external model? | — | `ev-system` server (MVP-B, MVP-C), audit | the chat is limited to the knowledge base |
| D-07 | Identity: company SSO through AWS IAM Identity Center, with OIDC login on the ALB or in the application; who are the experts approving requirements and findings? | OIDC on the ALB, OIDC in the application | F2-11, role-based tool lists, approvals | network access plus an MCP token |
| D-08 | One organization or several tenants? | single organization; or `tenant_id` in every table with Row Level Security from the first migration | `iam` schema, isolation | single organization |
| D-10 | Consent to the cost of paid evaluations and embeddings | — | ADR 0011 benchmark, model evaluations (`tools/skill_eval.py`, always `--dry-run` first) | no paid runs |
| D-14 | Model provider for the site chat | (A) the signed-in person's token through the company gateway; (B) a service identity in the gateway; (C) Bedrock from the ECS task role; (D) no chat in the first version | chat panel (F5-17, F5-18) | **Wniosek** from the plan: start with (D), add (A) or (B) after the gateway owner answers, (C) as a last resort |

Related open items without a D number: the infrastructure questions Q-INF (outbound internet, database extensions and
capacity, SSO on the ALB, approvers of infrastructure pull requests), D-09 (paid standards stay unavailable; confirm
that the auditor marks ISO 15118 and IEC 61851 requirements as UNAVAILABLE), D-11 (volumes, retention, RPO and RTO)
and D-12 (USA scope, glossary, new skills, CPMS or CSMS naming).

## Consequences

When the owner decides an item, it gets its own ADR with status `accepted` and the row here points to it.

## References

Plan section 3 (`todo/plan-extended.md`); `docs/specs/01-technical-architecture.md` §10 and §12;
`docs/specs/02-database-design.md` §12; `docs/specs/03-mcp-and-agent.md` §12.
