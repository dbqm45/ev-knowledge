-- Step 9: a typed requirement outlives the index build that created it.
-- Requirement rows keep their ids across imports (audits and traceability links reference them); the row points to the
-- entity of the latest build. When a requirement disappears from Git, its old entity is pruned and the row is kept as
-- withdrawn with no entity.

ALTER TABLE knowledge.requirements ALTER COLUMN entity_id DROP NOT NULL;