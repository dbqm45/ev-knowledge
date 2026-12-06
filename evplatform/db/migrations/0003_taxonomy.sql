-- Step 3: taxonomy (from taxonomy/taxonomy.yaml) and the mapping of subdomains to skills.

CREATE TABLE taxonomy.facets (
  facet  text NOT NULL,
  value  text NOT NULL,
  name   text,
  PRIMARY KEY (facet, value)
);

CREATE TABLE taxonomy.domains (
  key         text PRIMARY KEY,
  parent_key  text REFERENCES taxonomy.domains(key),
  name        text NOT NULL,
  level       integer NOT NULL CHECK (level IN (1, 2))
);

CREATE TABLE taxonomy.domain_skills (
  domain_key  text NOT NULL REFERENCES taxonomy.domains(key),
  skill_name  text NOT NULL,
  PRIMARY KEY (domain_key, skill_name)
);