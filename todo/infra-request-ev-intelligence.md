# Draft: infrastructure request for the EV Intelligence service

Status: draft for the owner. Nothing here has been sent or created. It is meant to become a Jira story (project ARP) and a pull request to the company infrastructure repository, and it follows what that repository and the company naming convention already do.

Decisions behind it (`todo/plan-extended.md`): variant B (MCP servers, ingestion, asynchronous audit, no own chat), Claude through MCP (no model access from the AWS accounts), only locators and paraphrases of source content (small data), Terraform in the infrastructure repository (D-13).

## 1. What the service is

One internal web and MCP service (`/` browser, `/mcp` MCP endpoint, `/healthz`), read only toward the CPMS. A second, scheduled task fetches public standards documents and writes metadata. No public endpoint. Containers listen on one port.

## 2. Resources per environment (test first, then qa and prod)

Names follow the pattern already used by `charger-infrastructure` (`<product>-<env>-<app>`). Application name: `ev-intelligence`.

| Resource | Name | Notes |
|---|---|---|
| ECR repository | `<product>-<env>-ev-intelligence` | lifecycle policy like the existing one |
| ECS service, task definition family | `<product>-<env>-ev-intelligence` | Fargate in the existing cluster `<product>-<env>`, subnets `Tier=private`, no public IP, dummy task definition and `ignore_changes` on `task_definition` and `desired_count` like `charger-infrastructure` |
| Sizing at start | 0.5 vCPU, 1 GB, 1 task | autoscaling later if needed |
| Security group | `<product>-<env>-ev-intelligence-ecs` | ingress only from the private ALB; egress as the existing services |
| ALB target group | `<product>-<env>-ev-intelligence` (25 characters, under the 32 limit) | health check `/healthz` |
| ALB listener rule | on the existing `<product>-<env>-alb-private`, HTTPS 443 | host-based, certificate already on the listener |
| Route53 record | `ev-intelligence-<env>-private` | same pattern as `charger-infrastructure-<env>-private` |
| IAM roles | `<product>-<env>-ev-intelligence-ecs-task-exec`, `<product>-<env>-ev-intelligence-ecs-task` | task role: read parameters, write the own bucket, read the own queue (if any) |
| Database | name `ev_intelligence`, role `ev_intelligence`, schemas `["public"]`, extensions `["vector"]` | one entry in `service_databases` of `databases-alpaque-<env>`, on the shared instance `<product>-<env>` |
| Secrets | SSM `/<product>/<env>/ev-intelligence/...`, Vault `<product>/private/<env>/ev-intelligence/...` | DB credentials are created by the existing database module; the MCP access token is added by hand |
| S3 bucket | `<product>-<env>-ev-intelligence-reports` | SSE with the shared KMS key, public access blocked, lifecycle rule; used for audit reports (small) |
| KMS | existing `alias/<product>-<env>` | no new key |
| Logs and metrics | log group `awslogs-ecs` pattern, OpenTelemetry collector scrape of the metrics path | same path to the Watch accounts as `charger-infrastructure` |
| Scheduled task (later) | EventBridge Scheduler to ECS RunTask, same task definition with another command | for the document fetcher (plan phase 3); needs outbound internet |
| Repository for CI | CodeBuild project `ev-knowledge-<account_type>-gha` | per the naming convention; image build and ECS update workflow, see question 4 |

## 3. Questions for the infrastructure team

1. **Outbound internet.** Do the subnets tagged `Tier=private` route to a NAT gateway (the existing service has unrestricted egress and calls external partners, so we assume yes)? The fetcher needs HTTPS to `openchargealliance.org`, `evroaming.org` and a few regulator hosts. Is an allowlist or proxy required?
2. **Database extension and capacity.** May we put `vector` in `extensions` for our database (pgvector 0.8.1 is available for PostgreSQL 18.3 on RDS)? The instance has 40 GB allocated with a 50 GB limit: is there room for a database of a few hundred MB, or should the limit be raised?
3. **Access control.** Today the private ALB and the VPN are the only access control. Is OIDC with the company SSO on the ALB acceptable later, and who would configure it?
4. **Deployment pattern.** The infrastructure repository keeps a dummy task definition and leaves image deployment to the application repository. Which reusable workflow should our repository use to build the image, push to ECR and update the ECS service, and which CodeBuild runner label?
5. **Naming and product id.** We assume product id `<product>` and application name `ev-intelligence` (names above). Please confirm or correct.
6. **Review and tracking.** We will open a Jira story in ARP and a PR from a `feature/ARP-xxxx-...` branch. Anything else required by the two admin teams (they are code owners of the whole repository)?
7. **Read access for the audit (later phases).** Read-only access to the Watch accounts (OpenSearch and Prometheus), via a cross-account role, and a read-only GitHub App for the company GitHub organization's repositories. Who owns those requests?

## 3a. Questions for the AIGW (Claude apps gateway) product owner

Context: the gateway lets Claude Code and Claude Desktop users sign in with the company SSO and use Claude without an own key. The optional chat panel of the EV Intelligence site would need model access too. MCP access by developers through their own gateway-signed Claude Code or Desktop needs nothing from the gateway owner.

- **Q-AIGW-1:** Can an application (our site, running in the company AWS accounts) call the gateway on behalf of a signed-in user, with that user's token, or does the gateway accept only the Claude Code and Desktop clients?
- **Q-AIGW-2:** Is there a service identity (for example a client credentials flow in the identity provider) for server-side applications, with model allowlist and spend limits per application?
- **Q-AIGW-3:** Is the gateway reachable from the private subnets of the company accounts (the page says the company network only), and is the `-private` address resolvable there?
- **Q-AIGW-4:** If neither is possible, may the application call Bedrock directly from its ECS task role, and who approves that, given that it bypasses the group-based access and spend policy of the gateway?
## 4. What we do not need

No public endpoint, no new VPC, no new RDS instance, no model access (Bedrock), no Cognito, no Direct Connect or VPN for the application.

## 5. Next steps after answers

1. Jira story in ARP and a feature branch in the infrastructure repository.
2. Terraform for `test` only (files `service-ev-intelligence-*.tf`, `service_databases` entry), checkov and tflint clean, plan reviewed.
3. Application pipeline in this repository (image to ECR, ECS update), then the same for `qa` and `prod`.
