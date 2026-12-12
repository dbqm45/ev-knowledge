-- Step 19: charging site equipment and site configurations become records of the index build (todo/plan-gaps.md G-059,
-- todo/plan-site-equipment.md S1 and S2).
--   equipment           one file of knowledge/equipment/<id>.yaml (key = id): a device or part of a charging site tied
--                       to an OCPP Device Model physical component
--   site_configuration  one file of knowledge/site-configurations/<id>.yaml (key = id): a site setup with its equipment,
--                       actors and processes
-- A site configuration links to its equipment (ref_type 'equipment') and its processes (ref_type 'process'); equipment
-- links to described variables through the existing ref_type 'variable'.

ALTER TABLE knowledge.entities DROP CONSTRAINT entities_kind_check;
ALTER TABLE knowledge.entities ADD CONSTRAINT entities_kind_check CHECK (kind IN
  ('process','action','message','variable','requirement','skill','skill_reference',
   'source_document','unavailable_document','taxonomy','data_type','test_case','test_index',
   'equipment','site_configuration'));

ALTER TABLE knowledge.entity_refs DROP CONSTRAINT entity_refs_ref_type_check;
ALTER TABLE knowledge.entity_refs ADD CONSTRAINT entity_refs_ref_type_check CHECK (ref_type IN
  ('message','variable','requirement','process_step','action','skill','data_type','equipment','process'));
