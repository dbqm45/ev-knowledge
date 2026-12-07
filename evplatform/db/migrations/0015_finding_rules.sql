-- Step 15: rules for audit findings and their evidence (todo/plan-extended.md F8-01; specification 01 section 6,
-- specification 03 section 8).
--
-- Evidence is located and hashed: every piece has a locator; evidence from the system (code, API, configuration, log,
-- test) has the SHA-256 of the excerpt that was seen; normative evidence names its source tag ([ID locator]).
--
-- Missing information is never proof of a defect: a finding is 'confirmed_violation' only with supporting normative
-- evidence (standard) and supporting evidence from the system. Only a person decides: a finding leaves 'open' only after
-- a review, and its status follows the latest decision ('confirmed', 'fixed', 'accepted_risk' after 'approve';
-- 'rejected' after 'reject'). The finding rules are deferred to the end of the transaction, so a finding and its
-- evidence can be written together.

ALTER TABLE audit.finding_evidence
  ADD CONSTRAINT finding_evidence_located CHECK (locator <> '{}'::jsonb),
  ADD CONSTRAINT finding_evidence_hash_format CHECK (excerpt_hash IS NULL OR excerpt_hash ~ '^[0-9a-f]{64}$'),
  ADD CONSTRAINT finding_evidence_hashed CHECK (evidence_type IN ('standard', 'document') OR excerpt_hash IS NOT NULL),
  ADD CONSTRAINT finding_evidence_standard_tag CHECK (evidence_type <> 'standard'
                                                      OR coalesce(source_ref->>'tag', '') ~ '^\[\S+ [^]]+\]$');

CREATE INDEX finding_evidence_finding_idx ON audit.finding_evidence (finding_id);
CREATE INDEX finding_reviews_finding_idx ON audit.finding_reviews (finding_id, decided_at DESC);

CREATE FUNCTION audit.check_finding(fid uuid) RETURNS void LANGUAGE plpgsql AS $$
DECLARE
  f audit.audit_findings%ROWTYPE;
  last_decision text;
BEGIN
  SELECT * INTO f FROM audit.audit_findings WHERE id = fid;
  IF NOT FOUND THEN
    RETURN;
  END IF;
  IF f.classification = 'confirmed_violation' AND NOT (
       EXISTS (SELECT 1 FROM audit.finding_evidence e WHERE e.finding_id = fid AND e.supports_or_refutes = 'supports'
                 AND e.evidence_type = 'standard')
       AND EXISTS (SELECT 1 FROM audit.finding_evidence e WHERE e.finding_id = fid AND e.supports_or_refutes = 'supports'
                     AND e.evidence_type IN ('code', 'api', 'configuration', 'log', 'test'))) THEN
    RAISE EXCEPTION 'finding %: confirmed_violation needs supporting evidence from a standard and from the system',
      f.finding_key USING ERRCODE = 'check_violation', CONSTRAINT = 'finding_violation_evidenced';
  END IF;
  SELECT decision INTO last_decision FROM audit.finding_reviews WHERE finding_id = fid
    ORDER BY decided_at DESC, id DESC LIMIT 1;
  IF f.status <> 'open' AND (last_decision IS NULL
       OR (f.status IN ('confirmed', 'fixed', 'accepted_risk') AND last_decision <> 'approve')
       OR (f.status = 'rejected' AND last_decision <> 'reject')) THEN
    RAISE EXCEPTION 'finding %: status % needs a review by a person that decided so (latest decision: %)',
      f.finding_key, f.status, coalesce(last_decision, 'none')
      USING ERRCODE = 'check_violation', CONSTRAINT = 'finding_status_reviewed';
  END IF;
END $$;

CREATE FUNCTION audit.check_finding_trigger() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_TABLE_NAME = 'audit_findings' THEN
    PERFORM audit.check_finding(NEW.id);
  ELSIF TG_OP = 'DELETE' THEN
    PERFORM audit.check_finding(OLD.finding_id);
  ELSE
    PERFORM audit.check_finding(NEW.finding_id);
    IF TG_OP = 'UPDATE' AND OLD.finding_id <> NEW.finding_id THEN
      PERFORM audit.check_finding(OLD.finding_id);
    END IF;
  END IF;
  RETURN NULL;
END $$;

CREATE CONSTRAINT TRIGGER audit_findings_rules AFTER INSERT OR UPDATE ON audit.audit_findings
  DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION audit.check_finding_trigger();
CREATE CONSTRAINT TRIGGER finding_evidence_rules AFTER INSERT OR UPDATE OR DELETE ON audit.finding_evidence
  DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION audit.check_finding_trigger();
CREATE CONSTRAINT TRIGGER finding_reviews_rules AFTER INSERT OR UPDATE OR DELETE ON audit.finding_reviews
  DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION audit.check_finding_trigger();
