-- Step 7: evaluation, operations and the optional chat schema (specification 02, sections 7 and 11).

CREATE TABLE eval.eval_cases (
  id                 uuid PRIMARY KEY,
  suite              text NOT NULL,
  question           text NOT NULL,
  expected_evidence  jsonb NOT NULL DEFAULT '[]',
  expected_answer    text,
  tags               text[] NOT NULL DEFAULT '{}'
);

CREATE TABLE eval.eval_runs (
  id               uuid PRIMARY KEY,
  started_at       timestamptz NOT NULL DEFAULT now(),
  model            text,
  prompt_version   text,
  index_build_id   uuid REFERENCES knowledge.index_builds(id),
  parser_version   text,
  notes            text
);

CREATE TABLE eval.eval_results (
  eval_run_id   uuid NOT NULL REFERENCES eval.eval_runs(id),
  eval_case_id  uuid NOT NULL REFERENCES eval.eval_cases(id),
  score         numeric(5,4) NOT NULL CHECK (score BETWEEN 0 AND 1),
  details       jsonb NOT NULL DEFAULT '{}',
  PRIMARY KEY (eval_run_id, eval_case_id)
);

CREATE TABLE ops.jobs (
  id           uuid PRIMARY KEY,
  job_type     text NOT NULL,
  status       text NOT NULL CHECK (status IN
    ('queued','running','succeeded','failed','needs_human','cancelled')),
  payload      jsonb NOT NULL DEFAULT '{}',
  result       jsonb,
  error        text,
  created_at   timestamptz NOT NULL DEFAULT now(),
  started_at   timestamptz,
  finished_at  timestamptz
);
CREATE INDEX jobs_queue_idx ON ops.jobs (status, created_at);

CREATE TABLE ops.source_sync_runs (
  id           uuid PRIMARY KEY,
  source_id    uuid NOT NULL REFERENCES source.sources(id),
  job_id       uuid REFERENCES ops.jobs(id),
  started_at   timestamptz NOT NULL DEFAULT now(),
  finished_at  timestamptz,
  status       text NOT NULL CHECK (status IN ('running','ok','failed','needs_human')),
  detail       jsonb NOT NULL DEFAULT '{}'
);

CREATE TABLE ops.idempotency_keys (
  key           text PRIMARY KEY,
  request_hash  char(64) NOT NULL,
  response      jsonb,
  created_at    timestamptz NOT NULL DEFAULT now()
);

-- Empty and unused unless the site chat stores conversations (retention rule needed, see the specification).
CREATE TABLE chat.conversations (
  id          uuid PRIMARY KEY,
  user_id     uuid NOT NULL REFERENCES iam.users(id),
  created_at  timestamptz NOT NULL DEFAULT now(),
  expires_at  timestamptz NOT NULL
);

CREATE TABLE chat.messages (
  id               uuid PRIMARY KEY,
  conversation_id  uuid NOT NULL REFERENCES chat.conversations(id),
  role             text NOT NULL CHECK (role IN ('user','assistant','tool')),
  content          text NOT NULL,
  model            text,
  provider         text,
  created_at       timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX chat_messages_conversation_idx ON chat.messages (conversation_id, created_at);

CREATE TABLE chat.tool_calls (
  id          uuid PRIMARY KEY,
  message_id  uuid NOT NULL REFERENCES chat.messages(id),
  tool_name   text NOT NULL,
  arguments   jsonb NOT NULL DEFAULT '{}',
  status      text NOT NULL,
  duration_ms integer
);