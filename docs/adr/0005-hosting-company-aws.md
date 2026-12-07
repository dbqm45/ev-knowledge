# ADR 0005: Hosting on the existing company AWS setup

- Status: accepted
- Date: 2026-12-04

## Context

The company already runs the company services on AWS with established accounts, network, database and CI conventions (decision D-05, repository `infrastructure-repo`).

## Decision

AWS `eu-central-1`, one account per environment, ECS Fargate in the existing cluster, the internal ALB, a new database on the shared RDS PostgreSQL instance, Vault and SSM for secrets, OpenTelemetry to the Watch accounts.

## Consequences

Open questions go to the infrastructure team (Q-INF): outbound internet from private subnets, database extensions and capacity, SSO on the ALB.

## References

Plan section 3, D-05; `docs/specs/01-technical-architecture.md` §3.
