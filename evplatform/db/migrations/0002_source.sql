-- Step 2: registered sources, their versions, documents and sections (specification 02, section 4).
-- Document text is never stored (decision D-03): sections carry a locator and a hash only.

CREATE TABLE source.sources (
  id                       uuid PRIMARY KEY,
  source_key               text NOT NULL UNIQUE,
  registry_file            text NOT NULL,
  name                     text NOT NULL,
  source_type              text NOT NULL,
  canonical_url            text,
  authority_level          text NOT NULL CHECK (authority_level IN
    ('official_standard','regulator','vendor_official','partner','internal','community')),
  license_policy           text NOT NULL,
  storage_mode             text NOT NULL DEFAULT 'locator_only' CHECK (storage_mode IN
    ('metadata_only','locator_only','paraphrase')),
  classification           text NOT NULL DEFAULT 'public' CHECK (classification IN
    ('public','internal','confidential','client-restricted')),
  delivery                 text NOT NULL DEFAULT 'fetched' CHECK (delivery IN ('fetched','manual')),
  update_frequency         text NOT NULL,
  sync_status              text NOT NULL DEFAULT 'idle' CHECK (sync_status IN
    ('idle','running','ok','failed','needs_human')),
  last_checked_at          timestamptz,
  last_successful_sync_at  timestamptz,
  enabled                  boolean NOT NULL DEFAULT true,
  created_at               timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE source.source_versions (
  id              uuid PRIMARY KEY,
  source_id       uuid NOT NULL REFERENCES source.sources(id),
  version_label   text,
  published_at    timestamptz,
  fetched_at      timestamptz NOT NULL,
  hash_kind       text NOT NULL CHECK (hash_kind IN ('bytes','normalized')),
  content_hash    char(64) NOT NULL,
  object_uri      text,
  status          text NOT NULL CHECK (status IN
    ('candidate','verified','current','superseded','withdrawn','failed')),
  parser_version  text,
  UNIQUE (source_id, hash_kind, content_hash)
);
CREATE INDEX source_versions_latest_idx ON source.source_versions (source_id, fetched_at DESC);

CREATE TABLE source.documents (
  id                 uuid PRIMARY KEY,
  source_version_id  uuid NOT NULL REFERENCES source.source_versions(id),
  doc_key            text NOT NULL,
  title              text NOT NULL,
  document_type      text NOT NULL,
  language           text,
  canonical_url      text,
  metadata           jsonb NOT NULL DEFAULT '{}',
  UNIQUE (source_version_id, doc_key)
);

CREATE TABLE source.document_sections (
  id            uuid PRIMARY KEY,
  document_id   uuid NOT NULL REFERENCES source.documents(id),
  parent_id     uuid REFERENCES source.document_sections(id),
  locator       text NOT NULL,
  title         text,
  section_hash  char(64) NOT NULL,
  page_number   integer,
  UNIQUE (document_id, locator)
);
CREATE INDEX document_sections_hash_idx ON source.document_sections (section_hash);

CREATE TABLE source.source_relations (
  from_document_id  uuid NOT NULL REFERENCES source.documents(id),
  to_document_id    uuid NOT NULL REFERENCES source.documents(id),
  relation_type     text NOT NULL CHECK (relation_type IN ('amends','supersedes','references','translates')),
  PRIMARY KEY (from_document_id, to_document_id, relation_type)
);

-- From sources/niedostepne.yaml: no id in the registry sense, cannot be cited.
CREATE TABLE source.unavailable_documents (
  id                 uuid PRIMARY KEY,
  title              text NOT NULL UNIQUE,
  access             text NOT NULL CHECK (access IN ('paid','unregistered','blocked','confidential_license')),
  topic              text,
  referenced_by      jsonb NOT NULL DEFAULT '[]',
  referenced_in      jsonb NOT NULL DEFAULT '[]',
  links              jsonb NOT NULL DEFAULT '[]',
  purchase_decision  text NOT NULL DEFAULT 'not-planned'
);