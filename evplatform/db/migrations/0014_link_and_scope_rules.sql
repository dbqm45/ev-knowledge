-- Step 14: rules for traceability links (todo/plan-extended.md F6-02) and for the kinds of requirements (F6-08).
--
-- Every link says how it was found: evidence.basis. A link proposed by a language model (basis 'llm') is only ever
-- 'proposed' or 'rejected'; only a person confirms it. A link is 'confirmed' or 'rejected' only with the time of the
-- review (reviewed_at), so no import or tool can decide in a person's place.
--
-- A company (internal) requirement has no protocol version: it never poses as a requirement of a standard, and a
-- standard requirement always has one (0004). Standard and internal requirements are separate rows that can be related
-- (knowledge.requirement_relations), never merged.

DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['process_requirement_links', 'process_component_links', 'requirement_component_links',
                           'requirement_test_links'] LOOP
    EXECUTE format('ALTER TABLE process.%I ADD CONSTRAINT %I CHECK (evidence ? ''basis'')', t, t || '_basis');
    EXECUTE format('ALTER TABLE process.%I ADD CONSTRAINT %I CHECK (evidence->>''basis'' <> ''llm'' OR '
                   'link_status IN (''proposed'', ''rejected''))', t, t || '_llm_proposes');
    EXECUTE format('ALTER TABLE process.%I ADD CONSTRAINT %I CHECK (link_status NOT IN (''confirmed'', ''rejected'') OR '
                   'reviewed_at IS NOT NULL)', t, t || '_reviewed');
  END LOOP;
END $$;

ALTER TABLE knowledge.requirements ADD CONSTRAINT requirements_internal_unversioned
  CHECK (scope = 'standard' OR protocol_version_id IS NULL);
