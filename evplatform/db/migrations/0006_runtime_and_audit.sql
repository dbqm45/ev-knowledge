-- Step 6: observations and audits (specification 02, sections 6 and 7).

CREATE TABLE runtime.log_sources (
  id           uuid PRIMARY KEY,
  name         text NOT NULL UNIQUE,
  source_type  text NOT NULL,
  location     text
);

CREATE TABLE runtime.event_references (
  id                 uuid PRIMARY KEY,
  log_source_id      uuid NOT NULL REFERENCES runtime.log_sources(id),
  external_event_id  text,
  event_type         text NOT NULL,
  event_time         timestamptz NOT NULL,
  observed_at        timestamptz NOT NULL DEFAULT now(),
  correlation_id     text,
  transaction_ref    text,
  storage_uri        text NOT NULL,
  redaction_profile  text NOT NULL
);
CREATE INDEX event_references_correlation_idx ON runtime.event_references (correlation_id, event_time);

CREATE TABLE audit.audit_runs (
  id            uuid PRIMARY KEY,
  audit_type    text NOT NULL,
  scope         jsonb NOT NULL,
  status        text NOT NULL CHECK (status IN
    ('queued','running','awaiting_review','completed','failed','cancelled')),
  requested_by  uuid REFERENCES iam.users(id),
  started_at    timestamptz,
  completed_at  timestamptz
);

CREATE TABLE audit.audit_run_snapshots (
  audit_run_id  uuid NOT NULL REFERENCES audit.audit_runs(id),
  snapshot_id   uuid NOT NULL REFERENCES architecture.repository_snapshots(id),
  PRIMARY KEY (audit_run_id, snapshot_id)
);

CREATE TABLE audit.audit_run_protocol_versions (
  audit_run_id         uuid NOT NULL REFERENCES audit.audit_runs(id),
  protocol_version_id  uuid NOT NULL REFERENCES knowledge.protocol_versions(id),
  errata_applied       boolean NOT NULL DEFAULT true,
  PRIMARY KEY (audit_run_id, protocol_version_id)
);

CREATE TABLE audit.audit_run_process_versions (
  audit_run_id        uuid NOT NULL REFERENCES audit.audit_runs(id),
  process_version_id  uuid NOT NULL REFERENCES process.process_versions(id),
  PRIMARY KEY (audit_run_id, process_version_id)
);

CREATE TABLE audit.requirement_coverage (
  audit_run_id     uuid NOT NULL REFERENCES audit.audit_runs(id),
  requirement_id   uuid NOT NULL REFERENCES knowledge.requirements(id),
  coverage_status  text NOT NULL CHECK (coverage_status IN
    ('covered','partial','missing','unknown','source_unavailable')),
  evidence         jsonb NOT NULL DEFAULT '{}',
  PRIMARY KEY (audit_run_id, requirement_id)
);

CREATE TABLE audit.audit_findings (
  id              uuid PRIMARY KEY,
  audit_run_id    uuid NOT NULL REFERENCES audit.audit_runs(id),
  finding_key     text NOT NULL,
  classification  text NOT NULL CHECK (classification IN
    ('confirmed_violation','potential_issue','design_risk','missing_evidence','improvement_opportunity')),
  severity        text NOT NULL CHECK (severity IN ('critical','high','medium','low','informational')),
  confidence      numeric(4,3) NOT NULL CHECK (confidence BETWEEN 0 AND 1),
  evidence_level  text NOT NULL CHECK (evidence_level IN ('official','verified','observed','hypothesis')),
  title           text NOT NULL,
  description     text NOT NULL,
  status          text NOT NULL CHECK (status IN ('open','confirmed','rejected','fixed','accepted_risk')),
  UNIQUE (audit_run_id, finding_key)
);
CREATE INDEX audit_findings_list_idx ON audit.audit_findings (audit_run_id, severity, status);

CREATE TABLE audit.finding_evidence (
  id                   uuid PRIMARY KEY,
  finding_id           uuid NOT NULL REFERENCES audit.audit_findings(id),
  evidence_type        text NOT NULL CHECK (evidence_type IN
    ('standard','code','api','configuration','log','test','document')),
  source_ref           jsonb NOT NULL,
  excerpt_hash         char(64),
  locator              jsonb NOT NULL DEFAULT '{}',
  supports_or_refutes  text NOT NULL CHECK (supports_or_refutes IN ('supports','refutes'))
);

CREATE TABLE audit.finding_reviews (
  id           uuid PRIMARY KEY,
  finding_id   uuid NOT NULL REFERENCES audit.audit_findings(id),
  reviewer_id  uuid NOT NULL REFERENCES iam.users(id),
  decision     text NOT NULL CHECK (decision IN ('approve','reject','needs_more_evidence')),
  rationale    text NOT NULL,
  decided_at   timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE audit.remediation_actions (
  id              uuid PRIMARY KEY,
  finding_id      uuid NOT NULL REFERENCES audit.audit_findings(id),
  recommendation  text NOT NULL,
  status          text NOT NULL DEFAULT 'proposed' CHECK (status IN ('proposed','accepted','done','rejected'))
);

CREATE TABLE audit.audit_test_cases (
  id               uuid PRIMARY KEY,
  finding_id       uuid NOT NULL REFERENCES audit.audit_findings(id),
  test_definition  jsonb NOT NULL,
  status           text NOT NULL DEFAULT 'proposed' CHECK (status IN ('proposed','accepted','implemented','rejected'))
);