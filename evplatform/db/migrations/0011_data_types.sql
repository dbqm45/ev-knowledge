-- Step 11: data types of message fields become records of the index build (todo/plan-gaps.md G-015).
--   data_type  one file of knowledge/types/<protocol>/<Name>.yaml (key = protocol/Name): an enumeration with its values
--              or a class with its fields
-- A message or a class type links to the data types its fields use (ref_type 'data_type').

ALTER TABLE knowledge.entities DROP CONSTRAINT entities_kind_check;
ALTER TABLE knowledge.entities ADD CONSTRAINT entities_kind_check CHECK (kind IN
  ('process','action','message','variable','requirement','skill','skill_reference',
   'source_document','unavailable_document','taxonomy','data_type'));

ALTER TABLE knowledge.entity_refs DROP CONSTRAINT entity_refs_ref_type_check;
ALTER TABLE knowledge.entity_refs ADD CONSTRAINT entity_refs_ref_type_check CHECK (ref_type IN
  ('message','variable','requirement','process_step','action','skill','boundary','actor','data_type'));
