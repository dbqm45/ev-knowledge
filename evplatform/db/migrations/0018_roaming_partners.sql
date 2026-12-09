-- Step 18: OCPI roaming partner profiles (todo/plan-extended.md F7-11; specification 03 section 5, `ev_roaming_*`).
--
-- A partner is an external system the company exchanges OCPI data with, so it sits in the `architecture` schema next to
-- the repositories. A profile is what one check of the partner saw: the OCPI version checked, the market roles the
-- partner claims, the custom modules agreed with it, its Versions list and version details answers and the findings of
-- evplatform.roaming.ocpi.check_partner. Profiles are never overwritten: a new import adds a row, an input with the same
-- SHA-256 as the latest profile is not stored again. Credentials tokens are never stored (the importer refuses them).

CREATE TABLE architecture.roaming_partners (
  id uuid PRIMARY KEY,
  stable_key text NOT NULL UNIQUE CHECK (stable_key ~ '^[a-z0-9][a-z0-9._-]*$'),
  name text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  created_by text NOT NULL
);

CREATE TABLE architecture.roaming_partner_profiles (
  id uuid PRIMARY KEY,
  partner_id uuid NOT NULL REFERENCES architecture.roaming_partners(id),
  ocpi_version text NOT NULL CHECK (ocpi_version IN ('2.2.1', '2.3.0')),
  roles text[] NOT NULL DEFAULT '{}',
  custom_agreed text[] NOT NULL DEFAULT '{}',
  versions jsonb,                       -- the answer of the Versions endpoint, as given
  details jsonb,                        -- the answer of the version details endpoint, as given
  result jsonb NOT NULL,                -- findings, endpoints, typical interfaces, assumptions of check_partner
  input_sha256 text NOT NULL CHECK (input_sha256 ~ '^[0-9a-f]{64}$'),
  imported_at timestamptz NOT NULL DEFAULT now(),
  imported_by text NOT NULL CHECK (imported_by <> '')
);

CREATE INDEX roaming_partner_profiles_partner_idx ON architecture.roaming_partner_profiles (partner_id, imported_at DESC);
