-- Step 8: the taxonomy folder name (key in taxonomy.yaml) and the priority of a domain, for the importer.
-- A new migration instead of an edit of 0003: applied files never change.

ALTER TABLE taxonomy.domains ADD COLUMN slug text;
ALTER TABLE taxonomy.domains ADD COLUMN priority text CHECK (priority IN ('mvp','p2','p3'));