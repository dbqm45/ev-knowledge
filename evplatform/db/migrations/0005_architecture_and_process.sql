-- Step 5: CPMS architecture snapshots and company processes (specification 02, section 6).

CREATE TABLE architecture.repositories (
  id                uuid PRIMARY KEY,
  name              text NOT NULL,
  provider          text NOT NULL DEFAULT 'github',
  external_repo_id  text,
  clone_url         text NOT NULL,
  access_policy     jsonb NOT NULL DEFAULT '{}'
);

CREATE TABLE architecture.repository_snapshots (
  id                uuid PRIMARY KEY,
  repository_id     uuid NOT NULL REFERENCES architecture.repositories(id),
  commit_sha        text NOT NULL,
  branch_name       text,
  indexed_at        timestamptz NOT NULL DEFAULT now(),
  indexer_version   text NOT NULL,
  status            text NOT NULL CHECK (status IN ('queued','indexing','ready','failed')),
  UNIQUE (repository_id, commit_sha)
);

CREATE TABLE architecture.components (
  id              uuid PRIMARY KEY,
  snapshot_id     uuid NOT NULL REFERENCES architecture.repository_snapshots(id),
  stable_key      text NOT NULL,
  name            text NOT NULL,
  component_type  text NOT NULL,
  path            text,
  language        text,
  metadata        jsonb NOT NULL DEFAULT '{}',
  UNIQUE (snapshot_id, stable_key)
);

CREATE TABLE architecture.component_dependencies (
  snapshot_id          uuid NOT NULL REFERENCES architecture.repository_snapshots(id),
  source_component_id  uuid NOT NULL REFERENCES architecture.components(id),
  target_component_id  uuid NOT NULL REFERENCES architecture.components(id),
  dependency_type      text NOT NULL,
  evidence             jsonb NOT NULL DEFAULT '{}',
  PRIMARY KEY (snapshot_id, source_component_id, target_component_id, dependency_type)
);
CREATE INDEX component_dependencies_reverse_idx
  ON architecture.component_dependencies (target_component_id, dependency_type);

CREATE TABLE architecture.api_endpoints (
  id            uuid PRIMARY KEY,
  component_id  uuid NOT NULL REFERENCES architecture.components(id),
  method        text NOT NULL,
  path          text NOT NULL,
  schema        jsonb NOT NULL DEFAULT '{}',
  UNIQUE (component_id, method, path)
);

-- Catalog only: structure of entities, never record values.
CREATE TABLE architecture.database_entities (
  id                 uuid PRIMARY KEY,
  component_id       uuid NOT NULL REFERENCES architecture.components(id),
  entity_name        text NOT NULL,
  schema_definition  jsonb NOT NULL DEFAULT '{}',
  UNIQUE (component_id, entity_name)
);

CREATE TABLE process.processes (
  id          uuid PRIMARY KEY,
  stable_key  text NOT NULL UNIQUE,
  name        text NOT NULL,
  domain      text NOT NULL,
  scope       text NOT NULL CHECK (scope IN ('reference','company')),
  owner_team  text,
  created_at  timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE process.process_versions (
  id           uuid PRIMARY KEY,
  process_id   uuid NOT NULL REFERENCES process.processes(id),
  version      integer NOT NULL,
  status       text NOT NULL CHECK (status IN ('draft','review','approved','retired')),
  definition   jsonb NOT NULL,
  diagram_uri  text,
  valid_from   timestamptz,
  valid_to     timestamptz,
  UNIQUE (process_id, version)
);

-- Traceability links share one shape: a status and evidence; inferred links are never "confirmed".
CREATE TABLE process.process_requirement_links (
  process_version_id  uuid NOT NULL REFERENCES process.process_versions(id),
  requirement_id      uuid NOT NULL REFERENCES knowledge.requirements(id),
  link_status         text NOT NULL CHECK (link_status IN ('confirmed','inferred','proposed','rejected')),
  evidence            jsonb NOT NULL DEFAULT '{}',
  reviewed_by         uuid REFERENCES iam.users(id),
  reviewed_at         timestamptz,
  PRIMARY KEY (process_version_id, requirement_id)
);

CREATE TABLE process.process_component_links (
  process_version_id  uuid NOT NULL REFERENCES process.process_versions(id),
  component_id        uuid NOT NULL REFERENCES architecture.components(id),
  link_status         text NOT NULL CHECK (link_status IN ('confirmed','inferred','proposed','rejected')),
  evidence            jsonb NOT NULL DEFAULT '{}',
  reviewed_by         uuid REFERENCES iam.users(id),
  reviewed_at         timestamptz,
  PRIMARY KEY (process_version_id, component_id)
);

CREATE TABLE process.requirement_component_links (
  requirement_id  uuid NOT NULL REFERENCES knowledge.requirements(id),
  component_id    uuid NOT NULL REFERENCES architecture.components(id),
  link_status     text NOT NULL CHECK (link_status IN ('confirmed','inferred','proposed','rejected')),
  evidence        jsonb NOT NULL DEFAULT '{}',
  reviewed_by     uuid REFERENCES iam.users(id),
  reviewed_at     timestamptz,
  PRIMARY KEY (requirement_id, component_id)
);

-- A test lives in a repository, so it is referenced by a stable reference, not by a table row.
CREATE TABLE process.requirement_test_links (
  requirement_id  uuid NOT NULL REFERENCES knowledge.requirements(id),
  test_ref        text NOT NULL,
  link_status     text NOT NULL CHECK (link_status IN ('confirmed','inferred','proposed','rejected')),
  evidence        jsonb NOT NULL DEFAULT '{}',
  reviewed_by     uuid REFERENCES iam.users(id),
  reviewed_at     timestamptz,
  PRIMARY KEY (requirement_id, test_ref)
);