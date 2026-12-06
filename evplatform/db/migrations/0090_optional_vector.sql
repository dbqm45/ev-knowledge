-- Optional: embeddings. Applied only with `--vector` and only if the retrieval benchmark justifies it
-- (plan task F4-04). Needs the pgvector extension, which is available for PostgreSQL 18 on Amazon RDS.

CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE knowledge.entity_embeddings (
  entity_id      uuid NOT NULL REFERENCES knowledge.entities(id),
  model_name     text NOT NULL,
  model_version  text NOT NULL,
  dimensions     integer NOT NULL,
  content_hash   char(64) NOT NULL,
  embedding      vector(1536),
  PRIMARY KEY (entity_id, model_name, model_version)
);