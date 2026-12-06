-- Step 10: the registers become records of the index build (MVP-1), so the MCP tools read sources, unavailable
-- documents, the taxonomy and the skills from one consistent build instead of from the files.
--   source_document       one entry of sources/*.yaml (key = document id), as tools/ev_kb.py reads it
--   unavailable_document  one entry of sources/niedostepne.yaml (key = name); never citable
--   taxonomy              taxonomy/taxonomy.yaml as one record (key = 'taxonomy')
-- These records are not searchable (empty search vector) and carry no source links.

ALTER TABLE knowledge.entities DROP CONSTRAINT entities_kind_check;
ALTER TABLE knowledge.entities ADD CONSTRAINT entities_kind_check CHECK (kind IN
  ('process','action','message','variable','requirement','skill','skill_reference',
   'source_document','unavailable_document','taxonomy'));
