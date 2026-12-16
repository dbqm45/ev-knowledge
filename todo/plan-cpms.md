# Plan: what a company that builds its own CPMS would add

Opened on 2026-12-16 at the owner's request, after the question "what else would help a company that builds its own CPMS".
Nothing here is started. Each stage is one PR and starts only on the owner's go-ahead.

Rules (from `CLAUDE.md`), for every stage:
- The expected behaviour in a generated test, an alarm or a report comes only from requirements and process steps that carry a source tag `[ID §section]`. A test never encodes an interpretation from memory.
- What the sources do not define is written as such, and the test or the check says "not specified", not pass or fail.
- Steps on paid standards (`sources/niedostepne.yaml`) stay `UNAVAILABLE`: no test, no alarm.
- Company data (code, logs, tariffs, partner details) stays in the platform database and the company repositories, never in `knowledge/`, `skills/` or the public repository.
- A generated test or an automatic check is a proposal until a person accepts it, as audit findings are today.

## Starting point (checked in the repository on 2026-12-16)

| Already there | Where |
|---|---|
| Processes with scenarios, steps, messages and sources | `knowledge/processes/`, process pages |
| Requirements with strength, artifact and sources; checklist export | `knowledge/requirements/`, Requirements, Checklist |
| Mapping of requirements to OCA test cases (part 6) and certification profiles (part 5) | `tools/oca_tests.py` |
| Sequence automaton of a process; validation of a company process against the model | `tools/ev_process_fsm.py`, `evplatform/process/` |
| Audit of a recorded OCPP trace, findings as proposals, regression test proposals | `evplatform/audit/` (worker, rules, regression F8-07) |
| Catalog of company repositories: components, endpoints, tables, inferred dependencies | `evplatform/system/` (F5-14a) |
| Impact of a new document version on processes, requirements and OCA tests | Knowledge updates view |
| OCPI partner profiles; CDR checks and reconciliation with OCPP transactions | `evplatform/roaming/partners.py` (F7-11), `reconcile.py` (F8-03) |
| Tariff calculator for OCPI tariffs | `skills/ev-billing-tariff-expert/scripts/ocpi_tariff_calc.py` |
| Frame check against OCA schemas, log analysis, register of charger deviations (D21) | `skills/ev-evse-diagnostics-expert/scripts/`, taxonomy D21 |
| Masking of personal data, tokens, payment data and secrets | `evplatform/privacy/masking.py` (F7-08) |
| Design review of a story, epic or screen | skill `ev-design-review` |
| A charger simulator to start from | `todo/tf-pack-ev/zrodlo/tests/test_charge_sim.py` |

## Stages, in the recommended order

### C1. Requirements as executable tests
Export process scenarios and requirements as tests that run against a test CSMS. Includes a station simulator that plays the variants of a process (for example "cable first", "token rejected after start") and checks the order of messages and the required fields.
- Output: generated test files (pytest first; Gherkin as an option). Each test has the tags of its requirement, scenario and source. A requirement the sources do not make checkable gets no test and is listed as such.
- Builds on: processes, `ev_process_fsm.py`, OCA schemas, the simulator in `todo/tf-pack-ev`.
- Not a replacement for OCA certification (OCTT). It finds problems earlier, at every release.
- Needs: the address of a test CSMS and the station identities to use there.

### C2. Traceability: requirement → code → test, with a release report
Link requirements to the components and code locations that implement them, and to the tests that cover them (from C1 or the company's own tests). For each release, report which OCPP, OCPI and AFIR requirements are implemented, tested, or not touched.
- Builds on: the systems catalog (`evplatform/system/`), `ev_compare` (company profile), requirement ids.
- Links are proposals with evidence (a test name, a code marker or a person's decision), the same as inferred dependencies today.
- Needs: read access to the company repositories and a marker convention in code or tests (owner's decision).

### C3. Interoperability card per charger model
A register per model and firmware: OCPP version, supported features (PICS from the OCA certificate), observed deviations with evidence and confidence, and the workarounds in our code. Shown in the application and usable by the NOC and by onboarding of new stations.
- Builds on: the D21 deviation register, `ocpp_frame_check.py`, `ocpp_log_analyze.py`, OCA certified products.
- Company observations stay in the platform database; only the official certificate data may be cited with a source tag.
- What can differ between a charger model with its firmware and the protocol it supports (added 2026-12-16; checked in the documents named in the tags):
  - scope: only the Core profile is mandatory for OCPP 2.0.1 certification, the other profiles are optional [201-P5 §2], so a certified charger can lawfully lack, for example, Smart Charging;
  - certificate: the certificate type (Full, Subset, Core), the certified profiles and the software version the certificate covers [OCA-LIST]; another firmware version is not covered;
  - the vendor's declaration (PICS): selected profiles and optional features, vendor-specific settings and performance figures [PICS-CS];
  - values the specification leaves to the implementation, for example the message timeout [J16 §4.1.1];
  - SHOULD-level behaviour the vendor may leave out;
  - vendor extensions: own DataTransfer messages and unusual message sequences (D21.01);
  - real non-conformance seen in traffic, for example wrong error codes, repeated message ids, inconsistent meter values.
- The first four come from documents. The last three need observations from deployments (D21 register with model, firmware and evidence; an entry without evidence is a hypothesis) and from C6. The OCA certified products table is loaded by a script and cannot be fetched automatically [OCA-LIST]: it is checked by hand.

### C4. Tariff and CDR test vectors
Turn the tariff calculator into test vectors: tariff + session timeline → expected cost and CDR. Compare them with the output of the CPMS billing, including the AFIR ad hoc price display.
- Builds on: `ocpi_tariff_calc.py`, `reconcile.py` (F8-03), the billing skill.
- Needs: anonymised examples of real tariffs (owner's decision on what can be used).

### C5. Impact of standard changes on our code
Extend the impact of a new document version (Knowledge updates) from processes, requirements and OCA tests to the company components and tests linked in C2. After an OCA erratum it shows which components to review.
- Depends on: C2.

### C6. Continuous audit of OCPP traffic from production
Sample production OCPP traffic and check it against the schemas and the sequence automaton. A deviation becomes an alarm or a finding, by station model and firmware (feeds C3).
- Builds on: the audit worker and rules, masking (F7-08).
- Needs: a decision on personal data in logs (GDPR: card identifiers, session data), retention and who sees the alarms; access to the logs.

### C7. Roaming partner onboarding
Extend the partner profiles with a test of the partner's endpoints before go-live (versions, credentials handshake, the modules in the profile) and a checklist from the OCPI requirements.
- Builds on: `evplatform/roaming/partners.py` (F7-11), the roaming processes.
- Needs: a test endpoint of at least one partner or hub.

### C8. Review of new Jira stories
Run `ev-design-review` automatically on new stories: a comment with the requirements a story touches and the edge cases it misses.
- Needs: a Jira connector and the owner's consent to the access; a model call per story is paid (D-10).

### C9. How our CPMS handles each process (added 2026-12-16)
Next to each reference process (for example authorization, transaction, smart charging) show a second layer: how each step is done in our CPMS, the components and tests that implement it, and the gaps between the standard and our implementation.
- Builds on: C2 (requirement → code → test), the systems catalog (`evplatform/system/`), the validation of a company process against the model (`tools/ev_process_fsm.py`, `evplatform/process/`), the Workspace space.
- Company data stays in the platform database; the process pages show it only to signed-in users of the company.
- Depends on: C2 and D-C6.

### Later: regulatory reporting
Validate the data sent to EIPA and the AFIR data published to the national access point before sending. Full EIPA data needs a reader account (owner's decision, `docs/DO-ZROBIENIA.md`).

## Recommended start
C1 and C2: they give a measurable result at every release and use what the base already has. C3 and C4 pay back fastest in production.

## Decisions for the owner
- D-C1: the test CSMS and the station identities for C1.
- D-C2: read access to the company repositories and the marker convention linking code or tests to requirements.
- D-C3: which real tariffs may be used, anonymised, as test vectors (C4).
- D-C4: production logs: GDPR basis, retention, masking level and who sees the alarms (C6).
- D-C5: Jira connector and paid model calls for C8 (with D-10).
- D-C6: which company systems and documents may be loaded to describe how our CPMS handles each process (C9).
