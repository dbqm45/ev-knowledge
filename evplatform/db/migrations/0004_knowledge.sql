-- Step 4: the knowledge index, derived from Git (specification 02, section 5).

CREATE TABLE knowledge.index_builds (
  id                uuid PRIMARY KEY,
  git_commit        text NOT NULL,
  built_at          timestamptz NOT NULL DEFAULT now(),
  taxonomy_version  text,
  counts            jsonb NOT NULL,
  status            text NOT NULL CHECK (status IN ('building','current','superseded','failed'))
);
-- At most one current build.
CREATE UNIQUE INDEX index_builds_one_current_idx ON knowledge.index_builds ((true)) WHERE status = 'current';

CREATE TABLE knowledge.entities (
  id             uuid PRIMARY KEY,
  build_id       uuid NOT NULL REFERENCES knowledge.index_builds(id),
  kind           text NOT NULL CHECK (kind IN
    ('process','action','message','variable','requirement','skill','skill_reference')),
  key            text NOT NULL,
  protocol       text,
  version        text,
  title          text,
  confidence     text CHECK (confidence IN ('official','verified','observed','hypothesis')),
  last_verified  date,
  body           jsonb NOT NULL,
  path           text NOT NULL,
  search_vector  tsvector,
  UNIQUE (build_id, kind, key)
);
CREATE INDEX entities_search_idx ON knowledge.entities USING gin (search_vector);
CREATE INDEX entities_kind_idx ON knowledge.entities (build_id, kind);

CREATE TABLE knowledge.entity_refs (
  build_id     uuid NOT NULL REFERENCES knowledge.index_builds(id),
  from_entity  uuid NOT NULL REFERENCES knowledge.entities(id),
  to_entity    uuid NOT NULL REFERENCES knowledge.entities(id),
  ref_type     text NOT NULL CHECK (ref_type IN
    ('message','variable','requirement','process_step','action','skill','boundary','actor')),
  PRIMARY KEY (from_entity, to_entity, ref_type)
);

CREATE TABLE knowledge.entity_sources (
  entity_id       uuid NOT NULL REFERENCES knowledge.entities(id),
  doc_key         text NOT NULL,
  locator         text,
  tag             text NOT NULL,
  section_id      uuid REFERENCES source.document_sections(id),
  unavailable_id  uuid REFERENCES source.unavailable_documents(id),
  PRIMARY KEY (entity_id, tag)
);
CREATE INDEX entity_sources_locator_idx ON knowledge.entity_sources (doc_key, locator);

CREATE TABLE knowledge.protocols (
  id    uuid PRIMARY KEY,
  name  text NOT NULL UNIQUE
);

CREATE TABLE knowledge.protocol_versions (
  id             uuid PRIMARY KEY,
  protocol_id    uuid NOT NULL REFERENCES knowledge.protocols(id),
  version_label  text NOT NULL,
  edition        text,
  released_at    date,
  status         text NOT NULL CHECK (status IN ('draft','current','superseded','withdrawn')),
  UNIQUE (protocol_id, version_label, edition)
);

CREATE TABLE knowledge.requirements (
  id                   uuid PRIMARY KEY,
  entity_id            uuid NOT NULL REFERENCES knowledge.entities(id),
  topic                text NOT NULL,
  req_key              text NOT NULL,
  scope                text NOT NULL DEFAULT 'standard' CHECK (scope IN ('standard','internal')),
  protocol_version_id  uuid REFERENCES knowledge.protocol_versions(id),
  paraphrase           text NOT NULL,
  kind                 text NOT NULL CHECK (kind IN ('must','should','may','undefined')),
  artifacts            text[] NOT NULL DEFAULT '{}' CHECK (artifacts <@ ARRAY['code','story','design']),
  check_hint           text,
  status               text NOT NULL DEFAULT 'candidate' CHECK (status IN
    ('candidate','verified','superseded','withdrawn')),
  CHECK (scope = 'internal' OR protocol_version_id IS NOT NULL)
);
CREATE UNIQUE INDEX requirements_standard_uq ON knowledge.requirements (protocol_version_id, req_key)
  WHERE scope = 'standard';
CREATE UNIQUE INDEX requirements_internal_uq ON knowledge.requirements (req_key)
  WHERE scope = 'internal';
CREATE INDEX requirements_topic_idx ON knowledge.requirements (topic);

CREATE TABLE knowledge.requirement_amendments (
  requirement_id  uuid NOT NULL REFERENCES knowledge.requirements(id),
  document_id     uuid NOT NULL REFERENCES source.documents(id),
  locator         text NOT NULL,
  change_type     text NOT NULL CHECK (change_type IN ('adds','changes','withdraws')),
  PRIMARY KEY (requirement_id, document_id, locator)
);

CREATE TABLE knowledge.requirement_relations (
  from_requirement  uuid NOT NULL REFERENCES knowledge.requirements(id),
  to_requirement    uuid NOT NULL REFERENCES knowledge.requirements(id),
  relation_type     text NOT NULL CHECK (relation_type IN ('requires','refines','conflicts','same_as','replaces')),
  PRIMARY KEY (from_requirement, to_requirement, relation_type)
);