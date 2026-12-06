-- EV Intelligence database, step 1: schemas and the iam schema (docs/specs/02-database-design.md, sections 2 and 7).

CREATE SCHEMA IF NOT EXISTS iam;
CREATE SCHEMA IF NOT EXISTS source;
CREATE SCHEMA IF NOT EXISTS taxonomy;
CREATE SCHEMA IF NOT EXISTS knowledge;
CREATE SCHEMA IF NOT EXISTS device;
CREATE SCHEMA IF NOT EXISTS architecture;
CREATE SCHEMA IF NOT EXISTS process;
CREATE SCHEMA IF NOT EXISTS runtime;
CREATE SCHEMA IF NOT EXISTS audit;
CREATE SCHEMA IF NOT EXISTS eval;
CREATE SCHEMA IF NOT EXISTS ops;
CREATE SCHEMA IF NOT EXISTS chat;

-- Users come from the identity provider; no passwords are stored.
CREATE TABLE iam.users (
  id            uuid PRIMARY KEY,
  external_id   text NOT NULL UNIQUE,
  display_name  text,
  created_at    timestamptz NOT NULL DEFAULT now(),
  last_seen_at  timestamptz
);

CREATE TABLE iam.roles (
  id    uuid PRIMARY KEY,
  name  text NOT NULL UNIQUE
);

CREATE TABLE iam.permissions (
  id        uuid PRIMARY KEY,
  resource  text NOT NULL,
  action    text NOT NULL,
  UNIQUE (resource, action)
);

CREATE TABLE iam.role_permissions (
  role_id        uuid NOT NULL REFERENCES iam.roles(id),
  permission_id  uuid NOT NULL REFERENCES iam.permissions(id),
  PRIMARY KEY (role_id, permission_id)
);

CREATE TABLE iam.user_roles (
  user_id  uuid NOT NULL REFERENCES iam.users(id),
  role_id  uuid NOT NULL REFERENCES iam.roles(id),
  PRIMARY KEY (user_id, role_id)
);

CREATE TABLE iam.data_access_policies (
  id              uuid PRIMARY KEY,
  classification  text NOT NULL CHECK (classification IN ('public','internal','confidential','client-restricted')),
  role_id         uuid NOT NULL REFERENCES iam.roles(id),
  policy          text NOT NULL CHECK (policy IN ('allow','deny')),
  UNIQUE (classification, role_id)
);

INSERT INTO iam.roles (id, name) VALUES
  (gen_random_uuid(), 'reader'),
  (gen_random_uuid(), 'auditor'),
  (gen_random_uuid(), 'reviewer'),
  (gen_random_uuid(), 'source_admin');