# Architecture decision records

One file per decision: context, decision, consequences, references. Status is `accepted` (decided by the owner or
recorded from the existing infrastructure) or `proposed` (waiting for the owner). An accepted record is not rewritten:
a change is a new record that supersedes it. Decisions are made by the owner (`todo/plan-extended.md` section 3), not by
these files.

| ADR | Decision | Status |
|---|---|---|
| [0001](0001-git-source-of-truth.md) | Git is the source of truth; the database is a derived index | accepted |
| [0002](0002-scope-variant-b-plus.md) | Product scope: variant B+ (D-01) | accepted |
| [0003](0003-no-model-vendor-dependency.md) | No dependency on one model vendor (D-02) | accepted |
| [0004](0004-locators-and-paraphrases-only.md) | Only locators and paraphrases of source content (D-03) | accepted |
| [0005](0005-hosting-company-aws.md) | Hosting on the existing company AWS setup (D-05) | accepted |
| [0006](0006-terraform-in-infrastructure-repo.md) | Terraform of the platform lives in the company infrastructure repository (D-13) | accepted |
| [0007](0007-plain-sql-migrations.md) | Plain SQL migrations with a small runner | accepted |
| [0008](0008-platform-code-in-this-repository.md) | Platform code lives in this repository | accepted |
| [0009](0009-scheduled-task-jobs.md) | Jobs as a scheduled ECS task, queues later | accepted |
| [0010](0010-mcp-servers-by-permission.md) | MCP servers split by permission boundary | proposed |
| [0011](0011-vector-search-after-benchmark.md) | Vector search only after a benchmark | proposed |
| [0012](0012-open-owner-decisions.md) | Open owner decisions D-04, D-06, D-07, D-08, D-10, D-14 | proposed |
