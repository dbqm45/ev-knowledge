-- Step 13: errata of a requirement (todo/plan-extended.md F3-12, SP-03).
-- The importer writes knowledge.requirement_amendments for every requirement that cites an errata sheet (16E, J16E,
-- 201-E, 21-E; tools/ev_kb.py ERRATA_DOCS), and source.source_relations 'amends' from the errata sheet to the other
-- documents of its package that the requirement cites. The tags say that an errata section applies; they do not say
-- whether it adds, changes or withdraws: the importer records 'unclassified' and a person classifies the row. A
-- classified row is never overwritten by an import.

ALTER TABLE knowledge.requirement_amendments DROP CONSTRAINT requirement_amendments_change_type_check;
ALTER TABLE knowledge.requirement_amendments ADD CONSTRAINT requirement_amendments_change_type_check
  CHECK (change_type IN ('adds','changes','withdraws','unclassified'));
