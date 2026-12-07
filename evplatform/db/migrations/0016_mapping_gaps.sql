-- Step 16: two gaps of docs/KNOWLEDGE-DB-MAPPING.md (plan F2-02a).
--   gap 2  `boundary` and `actor` leave the allowed reference types: they are taxonomy facet values and process-local
--          names, not records, so no entity reference can point at them (filter by facets in `body` instead). The
--          importer never wrote them; if a row with either type exists, this migration fails instead of dropping it.
--   gap 4  test_index  one record per knowledge/tests/<protocol>.yaml (key = protocol) with the file-level fields
--          (title, note, generated_by, sources, confidence, last_verified) and the number of test cases; the test
--          cases stay records of their own (step 12). Not searchable, like the other registers.

ALTER TABLE knowledge.entity_refs DROP CONSTRAINT entity_refs_ref_type_check;
ALTER TABLE knowledge.entity_refs ADD CONSTRAINT entity_refs_ref_type_check CHECK (ref_type IN
  ('message','variable','requirement','process_step','action','skill','data_type'));

ALTER TABLE knowledge.entities DROP CONSTRAINT entities_kind_check;
ALTER TABLE knowledge.entities ADD CONSTRAINT entities_kind_check CHECK (kind IN
  ('process','action','message','variable','requirement','skill','skill_reference',
   'source_document','unavailable_document','taxonomy','data_type','test_case','test_index'));
