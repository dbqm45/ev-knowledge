-- Step 17: the audit worker (plan F5-07a). An audit run is a job of its own: it waits in the queue, a worker claims
-- it, writes the findings in batches and records a checkpoint after each batch, so a run whose worker died continues
-- where it stopped. Everything stays in the `audit` schema (phase 8 code writes nowhere else).
--   created_at    when the run was queued (the order of the queue)
--   heartbeat_at  the last checkpoint; a running run with no heartbeat for an hour was interrupted
--   checkpoint    stage, findings written, totals
--   error         why a run failed (missing or changed input, a rule that refused to run)

ALTER TABLE audit.audit_runs ADD COLUMN created_at timestamptz NOT NULL DEFAULT now();
ALTER TABLE audit.audit_runs ADD COLUMN heartbeat_at timestamptz;
ALTER TABLE audit.audit_runs ADD COLUMN checkpoint jsonb;
ALTER TABLE audit.audit_runs ADD COLUMN error text;
CREATE INDEX audit_runs_queue_idx ON audit.audit_runs (status, created_at);
