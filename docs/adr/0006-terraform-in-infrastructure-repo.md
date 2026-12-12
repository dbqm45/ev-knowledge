# ADR 0006: Terraform of the platform lives in the company infrastructure repository

- Status: accepted
- Date: 2026-12-04

## Context

Infrastructure code of the company services is kept in one repository with shared workflows and checks (decision D-13).

## Decision

Platform infrastructure is written as `service-ev-intelligence-*.tf` files in the environment directories of the infrastructure repository, submitted by pull request to the infrastructure team; checkov and tflint must pass.

## Consequences

Plan items F2-08 and F10-02 follow this layout. Who approves those pull requests is open (Q-INF-6).

## References

Plan section 3, D-13; `docs/specs/01-technical-architecture.md` §3.
