# Platform database (evplatform/db)

The platform keeps a derived knowledge index and its runtime data in PostgreSQL (specification `docs/specs/02-database-design.md`). The schema is created by plain SQL migrations in `evplatform/db/migrations/`.

## Running the migrations

```bash
pip install -r evplatform/requirements.txt
export EV_DB_URL=postgresql://user:password@localhost:5432/ev_intelligence
python -m evplatform.db.migrate --dry-run        # list pending migrations
python -m evplatform.db.migrate                  # apply them
python -m evplatform.db.migrate --vector         # also create the optional pgvector table (needs the extension)
```

Any PostgreSQL 14 or newer works for the required migrations. The shared database of the company infrastructure runs PostgreSQL 18.3, where pgvector 0.8.1 is available. Without a database, the knowledge tools keep working from the files in Git (file mode).

## Rules for migrations

- A migration is a numbered file `NNNN_name.sql`. It is applied once, in one transaction, and its SHA-256 (line endings normalized) is recorded in `public.schema_migrations`.
- An applied file is never edited: the runner stops with an error. A change is a new migration (expand, migrate, contract). Destructive statements (`DROP TABLE`, `TRUNCATE`) are refused by a test; removing something takes a reviewed exception.
- Every state is a `CHECK` constraint. Every table has a primary key and qualifies the schema of every foreign key target.
- Optional migrations (name contains `optional_vector`) run only with `--vector`.
- No verbatim source text goes into the database (decision D-03).

## Importing the knowledge

```bash
python -m evplatform.db.importer --dry-run     # read Git and print the counts, no database
python -m evplatform.db.importer               # import into EV_DB_URL (one new index build, the newest 2 are kept)
python -m evplatform.db.importer --verify      # check the current build against Git (the "no losses" gate)
python -m evplatform.db.inventory --base origin/main   # nothing that the base revision has may disappear (F2-10e)
```

Where each field of the knowledge files lands, and the known gaps against specification 02, is in `docs/KNOWLEDGE-DB-MAPPING.md` (kept in step with the files by `tests/test_knowledge_db_mapping.py`).

The importer reads `knowledge/`, `skills/`, `sources/` (also `sources/poufne/`, metadata only), `taxonomy/` and the register of unavailable documents. It writes the taxonomy, the sources with their documents and versions, the unavailable register, and one `knowledge.index_builds` row with its entities (processes, actions, messages, variables, requirements, skills and their references, since migration 0011 the data types of message fields as `data_type` records linked from the fields that use them, since migration 0012 the OCA test cases of `knowledge/tests/` as `test_case` records (not searchable), since migration 0019 the site equipment and site configurations of `knowledge/equipment/` and `knowledge/site-configurations/` as `equipment` and `site_configuration` records (a configuration links to its equipment and processes), and since migration 0010 the registers as the MCP tools read them: `source_document`, `unavailable_document` and one `taxonomy` record; these are not searchable and carry no source links), the references between them, every `[doc §locator]` tag of every record and the typed requirements. It also writes `process.requirement_test_links`: a requirement and an OCA test case that share a requirement id of OCPP 2.0.1 part 2 get a link with `link_status = 'inferred'`, `test_ref = 'oca:<protocol>:<test case id>'` and the shared ids as evidence. A link a person reviewed (`confirmed`, `rejected`) or proposed is never changed by an import; inferred links the files no longer give are removed. Since migration 0013 a requirement that cites an errata sheet gets `knowledge.requirement_amendments` rows (`change_type = 'unclassified'` until a person classifies them; a classified row is kept) and the errata sheet `amends` the documents of its package that the requirement cites (`source.source_relations`). Since migration 0014 every traceability link (`process.*_links`) carries `evidence.basis`; a link with basis `llm` is only `proposed` or `rejected`, and `confirmed` or `rejected` needs `reviewed_at`, so only a person decides; an `internal` (company) requirement has no protocol version. Document text is never stored: sections stay empty until ingestion (plan phase 3). Git stays the source of truth: a repeated import gives the same identifiers and counts, and `verify` fails when a record, a domain, a source or an unavailable entry that Git has is missing in the database.

Requirement protocol versions come from the first cited document (`201-*` is OCPP 2.0.1 Edition 4, `21-*` is OCPP 2.1 Edition 2, `16*` is OCPP 1.6 Edition 2, `OCPI230` and `OCPI221` are OCPI 2.3.0 and 2.2.1); another document gives a protocol with the version `unversioned`. The authority level of a source follows its registry file (a proposal for the owner to confirm).

## Impact of a change of a standard

`python -m evplatform.knowledge.impact 201-P2 [--locator B01.FR.01] [--depth 2]` and the MCP tool `ev_impact` (plan F9-01)
list what to re-check after a change. The change is the latest `ingest.compare` run of the document, or the locators a
person gives. The result lists:

- records that cite the changed sections (exact, parent or child section);
- records that use them through `knowledge.entity_refs`;
- the affected processes;
- OCA test cases linked to affected requirements (`process.requirement_test_links`, rejected links left out);
- linked components. There are none until the architecture is indexed (phase 7), and the result says so.

Every item is a candidate for a re-check, not a proof of a change.

## Audit findings

`evplatform/audit/findings.py` holds the finding model (plan F8-01) and writes a finding with its evidence in one
transaction (`record`). Migration 0015 enforces the same rules in the database, so a direct SQL client cannot bypass them:
every piece of evidence has a locator; evidence from the system (code, API, configuration, log, test) has the SHA-256 of
the excerpt that was seen (the excerpt is not stored); normative evidence names its source tag `[ID locator]`; a
`confirmed_violation` needs supporting evidence from a standard and from the system; a finding leaves `open` only after a
person's review, and its status follows the latest decision. The finding rules are checked at the end of the transaction.

`python -m evplatform.audit.coverage --topic cold-boot --evidence evidence.yaml` (F8-04) creates an audit run, gives
every requirement in scope a coverage status from the evidence given and records the findings:

- `source_unavailable`: the requirement depends on an unavailable document;
- `missing`: no evidence from the system; this records a `missing_evidence` finding, never a violation;
- `covered`: implementation and verification evidence;
- `partial`: one of the two;
- `unknown`: refuting evidence; this records a `potential_issue` finding for a person.

The run ends in `awaiting_review`.

`python -m evplatform.audit.review FINDING_ID --reviewer ID --decision approve --rationale "..."` (F8-05) records the
decision of a user with the role `reviewer` and sets the status (`approve` → `confirmed`, `reject` → `rejected`,
`needs_more_evidence` → `open`). There is no MCP tool for it until callers have an identity (D-07).

`python -m evplatform.audit.rules trace.json --protocol ocpp-2.0.1 --process cold-boot [--record]` (F8-02) checks an
OCPP-J trace with deterministic rules: frame shape, unknown action, required fields, types and enumeration values,
direction, unanswered calls, responses without a call and the order of the process messages against the variants of the
reference process. For OCPP 2.0.1 it also checks the transaction lifecycle (F8-03): event types in order
(`tx_event_type`), a transactionId used again (`tx_id_reuse`), missing or repeated seqNo (`tx_seqno`,
`tx_seqno_duplicate`), each citing the section of 201-P2 it follows; for OCPP 2.1 the same rules cite 21-P2, whose
text is the same (`[21-P2 Messages §1.84.1]`, `[21-P2 E01.FR.08]`, `[21-P2 E §1.3.2]`, `[21-P2 E §1.3.2.1]`). For OCPP 1.6 it checks that a StopTransaction
carries a transactionId given in a StartTransaction.conf (`tx16_stop_id`, [16 §6.49]). With the station's
MessageAttemptsTransactionEvent and MessageAttemptIntervalTransactionEvent (`retry`, CLI `--retry-attempts`,
`--retry-interval`, `--message-timeout`) and a time `ts` on the frames, the E13 rules of 2.0.1 and 2.1 check the resends
of a TransactionEvent the CSMS failed to process: a resend earlier than the interval times the preceding transmissions
(`tx_retry_interval`, [201-P2 E13.FR.03]), more transmissions than the attempts (`tx_retry_attempts`,
[201-P2 E13.FR.04]), and a failure followed by another TransactionEvent without a resend (`tx_retry_missing`,
[201-P2 E13.FR.02]); without those values they are reported as not checked. An identical repeat of the last message of
a transaction is a retry, not a new event. Connection events in the trace (`{"event": "disconnected" | "connected",
"ts"}`) enable `tx_offline_flag`: a TransactionEvent whose `timestamp` lies in a window without connection and that is
not sent with `offline` true ([201-P2 E04.FR.03]); frames sent inside such a window are counted as an inconsistency of
the trace. The same windows enable `tx_offline_drop`: an offline station low on memory may drop Updated messages
([201-P2 E12.FR.04]) and then drops intermediate messages first, not from the start of the queue and not by no longer
queueing ([201-P2 E12.FR.05]); a missing first or last position of a queue of at least three messages between the
events before and after the window is reported with confidence 0.5, since the trace shows neither the memory state
nor that a gap was a drop. With `clock` (TimeSource list with Heartbeat first and a tolerance in seconds; CLI `--time-source`,
`--clock-tolerance`) `clock_sync` compares the `timestamp` of later station messages with the currentTime of the
BootNotificationResponse carried forward by the frame times ([201-P2 B01.FR.06]); the source gives no tolerance, so the
caller does. Without these inputs both are reported as not checked. With `meter` (SampledDataTxUpdatedInterval in seconds,
SampledDataTxEndedMeasurands, optional tolerance; CLI `--meter-interval`, `--ended-measurands`, `--meter-tolerance`):
`meter_ended_missing`, an Ended event without each configured measurand with context Transaction.End
([201-P2 E06.FR.11]; an absent context or measurand takes the default of SampledValueType, [201-P2 Datatypes §2.41]);
`meter_value_window`, several meterValue elements of a Started or Updated event outside the sampling interval before
its timestamp ([201-P2 J02.FR.10]); `meter_periodic_gap`, consecutive meter samples further apart than the interval
([201-P2 J02.FR.11]), not judged across a window without connection ([201-P2 J02.FR.12]), once per transaction. With no
input, in OCPP 2.0.1, 2.1 and 1.6: `meter_register_decrease`, a ".Register" value of a transaction lower than an earlier
one of the same measurand, phase and location ([201-P2 J02.FR.16], [16 §7.31]; unit and multiplier from
[201-P2 Datatypes §2.49] and [16 §7.45]; in 1.6 meterStart and meterStop too, [16 §6.45], [16 §6.49]), once per
transaction, confidence 0.7 because 2.0.1 and 2.1 allow a decrease after a meter replacement. After a
BootNotificationResponse that is not Accepted the registration rules apply until the next response: while Pending a
station CALL other than BootNotification without a TriggerMessage, GetBaseReport or GetReport first
(`boot_pending_call`, [201-P2 B02.FR.02]) and a CSMS answer to it other than CALLERROR SecurityError
(`boot_pending_error`, [201-P2 B02.FR.09]); while Rejected a CSMS CALL (`boot_rejected_csms_call`, [201-P2 B03.FR.03]),
a CSMS answer other than SecurityError (`boot_rejected_error`, [201-P2 B03.FR.07]) and, with frame times, a station
message before the interval (`boot_rejected_call`, [201-P2 B03.FR.02]); a BootNotification before the interval
(`boot_early_retry`, [201-P2 B02.FR.04]); while Pending a station answer other than Rejected to RequestStartTransaction
or RequestStopTransaction (`boot_pending_remote`, [201-P2 B02.FR.05]). From a BootNotification until its response no
other station request (`boot_in_flight`, [201-P2 B01.FR.08]); after Accepted at least one StatusNotification (2.1: or
NotifyEvent with AvailabilityState) when the station sends anything else (`boot_no_status`, [201-P2 B01.FR.05],
[21-P2 B01.FR.05], confidence 0.5, the number of connectors is not known). OCPP 1.6 [16 §4.2]: `boot_in_flight`,
`boot_rejected_call`, `boot_pending_call` (TriggerMessage is the only instruction) and `boot_pending_remote` (the Central
System sends RemoteStartTransaction or RemoteStopTransaction while Pending). For OCPP 1.6 the transaction-related messages (StartTransaction, StopTransaction,
MeterValues with a transactionId) are checked for chronological order (`tx16_order`, [16 §3.7]) and, with `retry`
(TransactionMessageAttempts, TransactionMessageRetryInterval), for retries (`tx16_retry_*`, [16 §3.7.1], confidence 0.5
because the section says SHOULD). Remote start and stop (OCPP 2.0.1 and 2.1): the first transaction event of an
accepted RequestStartTransaction (for the transactionId of the response, else the first Started event on the requested
EVSE) has triggerReason RemoteStart (`remote_start_trigger`, [201-P2 F01.FR.19]), the remoteStartId of the request
(`remote_start_id`, [201-P2 F01.FR.25]) and no other idToken than the request (`remote_start_token`, [201-P2 F01.FR.04]);
an EVSE whose connectors all last reported Unavailable or Faulted is not started remotely (`remote_start_unavailable`,
[201-P2 F01.FR.23]); RequestStopTransaction is Accepted for a transaction active in the trace and Rejected for one that
ended (`remote_stop_answer`, [201-P2 F03.FR.07], [201-P2 F03.FR.08]); after Accepted the transaction has an event with
triggerReason RemoteStop before or in its Ended event, and an Ended event with that trigger has stoppedReason Remote
(`remote_stop_trigger`, [201-P2 F03.FR.02], [201-P2 F03.FR.03]); the same sections in 21-P2. OCPP 1.6: the
StartTransaction.req after an accepted RemoteStartTransaction.req uses its idTag (`remote_start_token`, [16 §5.11]);
RemoteStopTransaction is not Accepted for a transaction already stopped in the trace (`remote_stop_answer`) and is
followed by StopTransaction.req (`remote_stop_missing`, confidence 0.5) [16 §5.12]. Reservations and availability, from the
connector states the trace reports: a ReserveNow for an EVSE that is all Reserved or Occupied, Faulted or Unavailable
is answered Occupied, Faulted or Unavailable, or Rejected (`reserve_answer`, [201-P2 H01.FR.11], [201-P2 H01.FR.12],
[201-P2 H01.FR.14]); an accepted reservation of an Available EVSE is reported as Reserved (`reserve_status`,
[201-P2 H01.FR.23], confidence 0.5); the transaction of the reserved idToken carries the reservationId
(`reserve_id_missing`, [201-P2 H01.FR.15]); a reserved EVSE that becomes Faulted or Unavailable is followed by
ReservationStatusUpdate Removed (`reserve_not_removed`, [201-P2 H01.FR.16], [201-P2 H01.FR.17], confidence 0.5); a
ChangeAvailability to the current state is Accepted (`availability_answer`, [201-P2 G03.FR.03], [201-P2 G04.FR.04]),
to Inoperative during a transaction Scheduled (`availability_scheduled`, [201-P2 G03.FR.05], [201-P2 G04.FR.06]), and
an accepted change is followed by a status report (`availability_status`, [201-P2 G03.FR.04], [201-P2 G04.FR.05],
confidence 0.5); the same sections in 21-P2; OCPP 1.6: `reserve_answer` and `reserve_id_missing` [16 §5.13], the
three availability rules [16 §5.2]. Reset, trigger message and deauthorisation: a Reset while a transaction runs is
answered Scheduled when OnIdle and not Scheduled when Immediate (`reset_answer`, [201-P2 B12.FR.01], [201-P2 B12.FR.02]);
after an accepted Immediate reset the transaction ends with triggerReason ResetCommand and stoppedReason ImmediateReset
(`reset_tx_end`, [201-P2 B12.FR.04], [201-P2 B12.FR.08]; 1.6: StopTransaction.req before the BootNotification of a soft
reset, [16 §5.14]); the TriggerMessage response precedes the requested message (`trigger_order`, [201-P2 F06.FR.04],
[16 §5.17], confidence 0.5); a trigger for BootNotification after Accepted is Rejected (`trigger_boot`,
[201-P2 F06.FR.17]); an accepted trigger is followed by its message (`trigger_missing`, [201-P2 F06.FR.10], confidence
0.5); a refused idToken that ends a transaction gives both triggerReason Deauthorized and stoppedReason DeAuthorized
(`deauth_stop`, [201-P2 E05.FR.10], confidence 0.7); the same sections in 21-P2. Device model, firmware and configuration, from the
request and its response: GetVariables and SetVariables return one result per requested element with the requested
component, variable and attributeType (`variables_count`, `variables_match`, [201-P2 B05.FR.01] to [201-P2 B05.FR.03],
[201-P2 B05.FR.12], [201-P2 B06.FR.01] to [201-P2 B06.FR.03], [201-P2 B06.FR.11]) and no attributeValue for unknown
components, variables or attribute types (`variables_value`, [201-P2 B06.FR.06] to [201-P2 B06.FR.08]); no NotifyReport
after GetBaseReport NotSupported (`report_not_supported`, [201-P2 B07.FR.05]) and the requestId of the request in
NotifyReport (`report_request_id`, [201-P2 B07.FR.04], confidence 0.7); requestId in FirmwareStatusNotification other
than Idle (`firmware_request_id`, [201-P2 L01.FR.20]) and the status of a triggered one (`firmware_trigger`,
[201-P2 L01.FR.25], [201-P2 L01.FR.26]); the same sections in 21-P2. OCPP 1.6: the keys of GetConfiguration.conf
(`config_keys`, [16 §5.8]) and the answer to ChangeConfiguration of an unknown or readonly key (`config_answer`,
[16 §5.3]). GetVariables, SetVariables, GetBaseReport, GetReport, NotifyReport (OCPP 2.0.1 and 2.1),
GetConfiguration and ChangeConfiguration (OCPP 1.6) are in the knowledge base since 2026-12-09, so the required and type
rules check their fields. Where a local copy of the official JSON schemas and the `jsonschema` package are present, the schema
replaces the required and type rules for a message (rule `schema`). Every finding is a `potential_issue` with severity
`informational`; its log evidence holds the locator and the SHA-256 of the frame, not the frame. `--record` writes an
audit run of type `message_trace` ending in `awaiting_review`. The MCP tool `ev_check_trace` runs the same rules and
writes nothing.

`python -m evplatform.audit.regression AUDIT_RUN_ID` (F8-07) writes one regression test proposal per finding of a run
to `audit.audit_test_cases` with status `proposed`: what to assert, where the problem was observed, the test cases of the
reference process that carry the message (F6-06) and the OCA test cases they link to. Nothing is run; a person and the
CI/CD of the system under audit decide.

`python -m evplatform.audit.report AUDIT_RUN_ID --format markdown` (F8-06) prints the report of a run: scope, code
snapshots with commit SHA, protocol versions, coverage, findings with evidence references (never excerpts), the review
history, proposed tests, documents the base cannot check and the limitations. It writes nothing. `--format pdf --out
FILE` writes the same content as PDF with reportlab (in `evplatform/requirements.txt`); without that package the command
says so and exits with 3, and JSON and Markdown work as before. The PDF is built with fixed metadata, so the same report
gives the same bytes.

`python -m evplatform.audit.compare EARLIER_RUN LATER_RUN` (F9-02, local part) compares two runs: findings are matched by
signature (rule, message and field path for a trace; the finding key otherwise), so the same problem in another trace
counts as staying. It lists new, gone and staying signatures with the earlier review decisions (a problem rejected before
is marked) and the requirements whose coverage status changed. Scheduling and notification are not part of it.

`python -m evplatform.audit.synthetic --protocol ocpp-2.0.1` (F8-08) measures the rules on synthetic traces: a clean
trace per process variant built from the base and ten injected defects. It reports false alarms on clean traces,
precision and recall per defect, and `tests/test_audit_rules.py` requires zero false alarms for OCPP 1.6, 2.0.1 and
2.1 (2.1 uses the process steps that list 2.1 messages). The traces come from the
base itself, so the result measures the rules against the base, not the base against the standard or real stations.

`python -m evplatform.roaming.synthetic` measures the OCPI rules the same way. A clean exchange of OCPI 2.3.0 and 2.2.1
is a set of scenarios (Token, Session, Tariff and CDR pushed, a Token updated, a StartSession command with its result,
credentials, a real-time authorization, a GET of an unknown object) whose bodies hold the required fields of the
message cards. Eleven defects are injected one at a time (a required field dropped, a method that is n/a, the
Content-Type, the envelope, status codes, HTTP status, last_updated of a PATCH, a malformed record). The CDR
reconciliation is measured on a CDR linked to a transaction of OCPP 1.6, 2.0.1 and 2.1 with five defects (id length,
a Session Only dimension, total energy against the periods and against the meter, a transaction outside the CDR).
It also counts findings whose tag is not of the OCPI version checked. `tests/test_ocpi_synthetic.py` requires zero false
alarms, precision and recall 1.0 and no tag mismatch, and checks that a broken rule lowers the result.

## Comparing two versions of a document

`python -m evplatform.ingest.compare OLD.txt NEW.txt --doc 201-P2 [--json]` indexes both texts into sections (locator,
level, hash of the normalized text), lists added, removed, changed and renumbered sections, and names the records of the
knowledge base that cite them (exact, cite a parent, cite a child). It reads text files only, calls no model and prints
locators and hashes, never source text (decision D-03). The module is `evplatform/ingest/sections.py`.

## Documents into the pipeline

`evplatform/ingest/documents.py` (plan F3-04) extracts the text of a PDF, HTML or text file with `ev_kb.to_text`, the
same function `ev_kb.py index` uses (`pdftotext -layout` for PDF), and passes it to `pipeline.ingest`. On the four OCPP 1.6
documents of the registry the text equals the cached text of `ev_kb.py index` byte for byte, so the sections are the
ones `ev_kb.py cite` reads (`tests/test_ingest_documents.py`, with `EV_KB_PDF_DIR` naming the folder of the files). Every
attempt is an `ops.jobs` row `ingest.extract` with the file name, its SHA-256 and counts, never the text. A missing
`pdftotext`, a damaged or encrypted PDF, or a PDF without a text layer (fewer than 200 characters; OCR is not used) ends
the job as `failed` with the reason. `failed_jobs` lists them until a retry succeeds; `retry` checks that the file is
the same (SHA-256).

## Schema packages in ZIP archives

`evplatform/ingest/schema_zip.py` reads the JSON schema packages (plan F3-04). `parse` walks every `.json` member, also
in archives inside the archive (two levels at most), and keeps the member name, `$id`, `title`, the protocol (by the
`$id` prefix, as `tools/schema_check.py`) and the SHA-256 of each schema, never its text (D-03). Nothing is extracted
to disk. Limits on member count, member size, total size and depth stop archives that expand far beyond their size. A
member that is not UTF-8, not valid JSON or not an object is listed with the reason; the rest of the package is still
read. `record(conn, source_key, data)` stores the outcome as an `ops.jobs` row of type `ingest.schemas`: an archive that
cannot be read, or one without a readable schema, ends as `failed` with the reason. `failed_jobs(conn)` lists those
jobs (the queue a person looks at) until a retry succeeds; `retry(conn, job_id, data)` parses the same archive again (its
SHA-256 must match) under a new job that names the failed one in `retry_of`. Confidential sources are refused.
## Reading system artifacts

`evplatform/system/` turns artifacts of a company system into plain structures for the code and CPMS servers of phase 7
(plan F7-04). It reads only files it is given and reaches no network.

- `openapi.parse(openapi.load(text))`: OpenAPI 3.x or Swagger 2.0 into endpoints (method, path, operationId, tags,
  parameters with location and required flag, request body media types and schema, response codes, whether security
  applies) and schema names with their properties. Only references inside the document are followed; an external one is
  a warning. Descriptions and examples are not kept.
- `sql_catalog.build(files)`: migrations applied in the given order into tables, columns (type, nullable, default
  present, references), primary, foreign and unique keys, indexes, enums and schemas. Statements that carry records are
  counted and skipped, so no value is read; a statement it does not understand is a warning with file and number.
  Applied to `evplatform/db/migrations` it gives the same tables, columns, nullability and primary keys as the database.
- `config.parse(text, fmt, masker)` / `config.parse_file(path, masker)`: JSON, YAML, TOML, `.env`, `.properties` and INI
  into flat keys with redacted values. It needs a `Masker` (no default key, F7-08); a key ending with a secret word
  (`password`, `secret`, `token`, `api_key`, ...) loses its value, and so does the password of a URL or connection string.

## Catalog snapshots of company repositories

`evplatform/system/catalog.py` (plan F7-05) stores what the parsers above read from one repository at one commit:
`python -m evplatform.system.catalog import ROOT --name NAME --commit SHA [--masking-env ENV]`. Components are the
top-level directories with a build marker (`pyproject.toml`, `package.json`, `pom.xml`, `go.mod`, ...; the root when there
is none); `node_modules`, `.git`, build and vendor directories are skipped, and key and secret files (`.pem`, `.key`,
`.env.*` with values, keystores) are never opened. A snapshot goes `indexing` → `ready` (or `failed`, which the next
import redoes) in `architecture.repository_snapshots`; importing a commit that is already ready changes nothing.
Endpoints go to `architecture.api_endpoints` and tables with columns to `architecture.database_entities`; configuration
keys are kept in `components.metadata` only after redaction by the masker (no masker key: configuration is skipped
with a warning). Record values are never read.

`evplatform/system/queries.py` reads the catalog for the MCP tools `ev_system_catalog`, `ev_system_endpoints`,
`ev_system_entities` and `ev_system_compare` (read-only session; newest ready snapshot unless a commit or a unique prefix
is given). `compare` lists components, endpoints, tables and columns added, removed and changed between two snapshots.
Not built yet: the Git connector that fetches a repository (F7-02), code symbols (Tree-sitter) and a real CPMS repository.

`evplatform/system/dependencies.py` (F7-09) infers dependencies between the components of a snapshot at import and
stores them in `architecture.component_dependencies` with their evidence and the status `inferred`: `calls_api` (a
configuration URL names another component as host, or its path matches an endpoint of exactly one other component),
`references_table` (a foreign key to a table only another component defines), `shares_table` (two components define the
same table) and `declares_dependency` (a `package.json` or `pyproject.toml` lists another component's package). The MCP
tools `ev_system_map`, `ev_system_component` and `ev_system_impact` read them: impact lists the owners of a changed
component, endpoint or table, the components linked to it directly (with how sure the link is) and those that depend on
them up to five steps. `ev_system_compare` also lists dependencies added and removed. The site shows the latest snapshot
of each repository (Company systems) and the audit runs (Audit runs), rendered per request from the database (F5-14a).

## OCPI roaming partner profiles

`python -m evplatform.roaming.partners import FILE.json --key KEY --version 2.3.0 --actor WHO [--role CPO]
[--custom-agreed ID]` (F7-11, migration 0018) checks a partner's Versions list and version details answers with
`evplatform.roaming.ocpi.check_partner` and stores the input and the result in `architecture.roaming_partner_profiles`.
A profile is never overwritten; an input with the same SHA-256 as the newest profile is UNCHANGED. An input with a key
or URL query parameter named like a token, password, secret or authorization is refused: the credentials of OCPI do not
belong in the platform. `show KEY` and the read-only MCP tool `ev_roaming_partner` give the newest profile, its changes
against the profile before (endpoints added and removed, findings new and gone) and the history. Findings are potential
issues for a person to judge.

## The audit worker

`evplatform/audit/worker.py` (plan F5-07a, variant B of D-01) runs a trace audit as a job:
`create TRACE --protocol P [--process X] --by USER` queues a run in `audit.audit_runs` with the input's name and
SHA-256 (not its content), `run` claims the oldest queued run (or one whose checkpoint is older than an hour) with
`FOR UPDATE SKIP LOCKED`, refuses an input whose SHA-256 changed, writes the findings in batches with a checkpoint after
each, proposes regression tests (F8-07) and leaves the run `awaiting_review`. A run whose worker died resumes from its
checkpoint and does not write a finding twice. `complete` needs the role `reviewer` and no open finding; `cancel` needs
the person who cancels. Migration 0017 adds `created_at`, `heartbeat_at`, `checkpoint` and `error` to `audit.audit_runs`,
so the worker writes only to the `audit` schema. MCP `ev_audit_status` shows a run; no MCP tool starts or completes one.

Besides an OCPP trace (`--type message_trace`, the default) the worker runs two OCPI audits
(`evplatform/audit/roaming_audit.py`):

- `--type ocpi_exchange --protocol ocpi-2.3.0|ocpi-2.2.1`: the rules of `ev_check_ocpi_exchange` over a JSON object
  `{"records": [...], "endpoints": [...]}`;
- `--type cdr_reconciliation`: the rules of `ev_reconcile_cdr` over `{"records", "endpoints", "frames", "links"}`, with
  `--ocpp-protocol` and the tolerances `--energy-tolerance-wh` and `--time-tolerance-s` kept in the scope as `options`.
  Without a tolerance the derived rules (energy, time window) are not run, as in the MCP tool.

Each finding has the source tag of its rule as standard evidence and the record as log evidence: a locator and the
SHA-256 of the record, never the record, because a recorded exchange can hold tokens. The findings start as
`potential_issue` and go through the same review, report (JSON, Markdown, PDF) and comparison as those of a trace.

The site served with the MCP server (`tools/ev_web.py`) links each run of the Audit runs view to its report
(`#audit-report--<run id>`): scope, standards cited, findings with evidence references, reviews, proposed tests and
limitations, rendered per request from the database, and the downloads `/site/reports/<run id>.json`, `.md` and `.pdf`
(the same report as `python -m evplatform.audit.report`, behind the same token as the page). The page and the downloads
leave out the server path of the input; they only read.

## A common event model for logs

`evplatform/events/model.py` (plan F7-06) gives every log source the same event: time (UTC, or none when the source has
no zone), source, type, station, direction, frame type, level, a masked message, the SHA-256 of the original line, and the
keys `charge_point_id`, `evse_id`, `connector_id`, `transaction_id`, `correlation_id`, `message_id`, `session_id` and
`cdr_id`. Adapters read OCPP-J frames (the transaction id of 1.6 and 2.x, `evse.id`, the 1.6 `connectorId`, a response
named after its request), JSON log records (known field names at any depth, a frame inside a field) and text lines
(a pattern with named groups). Transaction, correlation, session and CDR ids become keyed pseudonyms of the masker
(F7-08) before an event exists, so they still correlate within one environment. An input that is not an event is listed
with the reason, not guessed. `correlate` joins events that share one of those ids, and a response with its request by
station and message id; a station id alone never joins. `reference_row` gives the columns of `runtime.event_references`.

Event references are written by `evplatform/events/store.py`: `log_source` registers a log source, `store` writes one
row of `runtime.event_references` per timed event (a pointer to the raw line in the observability stack, the event type,
time, message id and the pseudonymized correlation id and transaction reference; storing the same event twice adds
nothing), and `chain` returns the rows of one correlation id or transaction reference, following rows that carry both.

## Company processes

`evplatform/process/` keeps company processes next to the reference processes of `knowledge/processes/` (plan F6-01,
F6-03). `definition.parse(text, "mermaid" | "yaml")` reads a Mermaid `stateDiagram-v2` or a YAML file in the shape of a
reference process into a graph of steps and transitions; constructs whose meaning would have to be guessed (composite
states, choice, fork, join) are refused with the line. `library.import_version` stores a new `draft` version in
`process.process_versions` under a `company` process whose domain is a key of `taxonomy.domains`; the same structure
again is UNCHANGED, and an older version is never overwritten. `library.set_status` follows draft → review → approved →
retired (review may return to draft); `approved` needs the role `reviewer` and retires the earlier approved version.
`compare.compare` (MCP `ev_process_compare`, nothing stored) matches the steps of a company process with a reference
process by id, name or messages and lists missing and extra steps and transitions, order conflicts, unreachable steps
and steps without an end, each reference step with its source tags; the result is a proposal for review.

`validate.validate_version` (F6-04, MCP `ev_process_validate` with the key of a company process) checks a stored version
against the knowledge model: every message exists, no path from start to end uses two versions of OCPP or OCPI
(separate branches may), OCPP requests whose response (`...Response`, `...Conf` in 1.6) no step names (unknown), messages
that depend on unavailable documents (unknown), steps without messages (unknown; a Mermaid definition has none) and
unreachable steps or steps with no end (fail). Each check is pass, fail or unknown with evidence; nothing is approved.

`automaton.for_version` (F5-02, MCP `ev_process_automaton` with the key of a company process and an optional
`version`) turns a stored version into a finite automaton: the states are the steps, the transitions are the edges with
their labels, the accepting states are the steps with a transition to the end, and the branch points list their next
steps. It also gives a Mermaid `stateDiagram-v2` and, with a trace of step ids, a simulation: `complete` (and whether
the process may continue), `incomplete` with the possible next steps, or `deviates` at the first move that is not a
transition, with the steps allowed there; step ids unknown to the version are listed. The assumptions are listed in the
result (a move is allowed only where the stored definition has a transition; Mermaid holds no branch conditions).
Nothing is stored.

The site view Company processes (`ev_web`, rendered per request from the database, like Company systems and Audit runs)
lists every company process with its domain, owner team, versions (status, valid from, steps, format, who imported)
and the checks of the newest version that did not pass. It shows structure and verdicts only, never document text.

## Monthly report

`python -m evplatform.ops.monthly [--month YYYY-MM] [--format markdown|json] [--out FILE] [--record]` (F3-08) writes
the report of one calendar month (UTC; default the previous full month) in English: source checks by outcome and the
public sources needing a person, new document versions with their status, document comparisons with changed sections
and the impact analysis, audit runs created with their findings by severity and review status, review decisions, company
process versions approved, failed jobs by type and what waits for a person now. It holds counts, keys, labels and
statuses only, never document text, code, logs or finding descriptions. Nothing is sent: the channel (Git issue, Jira,
e-mail) is not decided. `--record` stores the report as one `ops.jobs` row `report.monthly`.

## Designing a new process

`design.design(model, protocol, messages)` (F6-05, MCP `ev_process_design`) drafts a process from records already in
the base: one step per request with its expected response, sender, receiver and source tags, in the order given; a YAML
definition that `library.import_version(..., "yaml")` stores as a `draft`; a Mermaid diagram; the checks of
`validate.validate_graph`; the reference processes that use the same messages with their variants, quoted conditions
and `not_specified` notes (the branches and exceptions to consider); requirements related by shared source tags;
actions; steps whose messages carry metering, cost or tariff fields (billing and CDR); and the documents this base
cannot check, for which the parts are UNAVAILABLE. Several protocols can be combined, one version of each (OCPP 2.0.1
and OCPI 2.3.0, never OCPP 2.0.1 and 1.6); a name found in two of them must carry its protocol. `handoffs` lists the
points where the pair of parties changes between consecutive steps (station and CSMS, then CPO and eMSP), with the
reference processes that use the messages of both steps; how the parties synchronise there is for the designer.
Unknown messages and messages of another protocol are listed, not guessed. Nothing is stored or approved.

## The job runner

`python -m evplatform.ops.runner` (F3-09) is the one entry point for scheduled work: a scheduler (EventBridge Scheduler
starting an ECS task in phase 10, cron locally) starts it, and one run closes interrupted jobs, syncs the sources not
checked for `--sync-due` hours, runs the impact analysis of every new document comparison (F9-01:
`impact.record_pending` stores each as an `ops.jobs` row `impact.analysis`, shown in Knowledge updates), processes queued
and interrupted audit runs within `--max-audits` and `--budget`, compares each finished audit run with the previous run
of the same scope (F9-02, `risks.record_pending`: one `ops.jobs` row `audit.regression` per run with the new
signatures and those back after a rejection; the scope key is the audit type, protocol, process and repository or
component, not the input file; shown in the Audit runs view and the New risks section of the monthly report), and reports what waits for a person (sources
`needs_human`, candidate versions, failed extractions, audits awaiting review). A failing step is recorded and the next
one still runs; a PostgreSQL advisory lock keeps two runs from overlapping; each run is an `ops.jobs` row `ops.run`.
`--dry-run` lists what would run. Notifications are not sent (F3-08).

## Fetching sources

`evplatform/ingest/fetcher.py` checks whether a registered document changed. `Policy.from_registry` allows only the hosts
of documents in `sources/*.yaml`, treats `hosty_zablokowane` (in `sources/niedostepne.yaml`) and `dostarczenie: reczne`
documents as `NEEDS_HUMAN` (never retried, never bypassed), and refuses redirects to another host. `fetch` sends
`If-None-Match` / `If-Modified-Since`, hashes the bytes (SHA-256), and for HTML compares a normalized text extract so
that scripts and markup do not count as changes. The result carries hashes and validators only; the original bytes go
to an optional `keep` callback (the S3 store is configured in phase 10). The transport is injected, so tests need no
network.
## Adding and approving a version by hand

No S3 and no network are needed: an administrator supplies the text file.

    python -m evplatform.ingest.cli add 201-P2.txt --doc 201-P2 --label "Edition 4"   # candidate + impact report
    python -m evplatform.ingest.cli promote <version_id> --to verified --actor "Name"
    python -m evplatform.ingest.cli promote <version_id> --to current  --actor "Name"
    python -m evplatform.ingest.cli versions --doc 201-P2
    python -m evplatform.ingest.cli metrics                    # jobs per type and status, changes waiting (F3-10)

Statuses: `candidate` → `verified` → `current` → `superseded`, or `withdrawn` / `failed`; a new version is a new row
and never overwrites an old one. When the comparison of a version marked records of the base for a new check, making it
`current` needs an actor who is a user with the role `reviewer` (`--actor` is then the user's external id, F3-06); other
promotions need a named actor.

`add` stores sections (locators, titles, hashes), never the text, and writes the report to `ops.jobs`. A version becomes
`current` only through `verified` and a named actor; the previous current version is kept as `superseded`. The MCP tools
`ev_compare_versions`, `ev_document_changes` and `ev_related_requirements` read the result (they need `EV_DB_URL`).

### Source sync job

    python -m evplatform.ingest.sync --dry-run                 # which sources are due (not checked for 24 h)
    python -m evplatform.ingest.sync                           # check the due sources
    python -m evplatform.ingest.sync --all                     # check every fetched source now
    python -m evplatform.ingest.sync --source OCPI230 --source AFIR

The job checks every enabled public source delivered by fetching (`delivery = 'fetched'`) with the fetcher
(`evplatform/ingest/fetcher.py`): only registry hosts, one request at a time (`--pause`, default 1 s), blocked hosts
and manual documents are never fetched. Each document is compared with the state accepted by an earlier run, or with
the SHA-256 in `sources/*.yaml` (a page registered by an HTML hash gets its first state recorded and is compared by its
normalized text from the next run). Outcome per source:

| Outcome | When | `last_successful_sync_at` |
|---|---|---|
| `ok` | every document unchanged, or its first state recorded | set to now |
| `needs_human` | a document changed, or the host refuses automated access | unchanged |
| `failed` | network or HTTP error, redirect to another host | unchanged |

`last_checked_at` is set in every case. A changed document needs a person: ingest the new version with `cli add`,
then update `sources/*.yaml` (hash, date) and re-import; the next run compares with the new registry hash. Each run is
one `ops.jobs` row (`source.sync`) and one `ops.source_sync_runs` row per source with hashes and HTTP validators only
(no text); runs left `running` for over an hour are closed as `failed`, so every run ends in a terminal status.
Manual sources are not checked. The page shows the result in Knowledge updates and the Knowledge synced indicator.
Scheduling is outside the job: locally a cron entry, on AWS a scheduled ECS task (F3-09). Exit code 1 when a source
failed.
## Tests
`tests/test_db_migrations.py`:
- always: file names and numbering, checksums, no destructive statements;
- with `pglast` (the PostgreSQL parser): every file parses, every table has a primary key, every foreign key points to a table created earlier;
- with `EV_DB_URL` (a server where the user can create databases): applies the migrations to a temporary database, checks idempotency, the refusal of a changed file, seeded roles, constraints, partial unique indexes, the single current index build and full-text search. CI runs these on a `pgvector/pgvector:pg18` service container (job `database` in `.github/workflows/checks.yml`).

Local runs without a server skip the database checks. Docker is not needed if you already have a PostgreSQL; with Docker:

```bash
docker run --rm -e POSTGRES_PASSWORD=postgres -p 5432:5432 pgvector/pgvector:pg18
EV_DB_URL=postgresql://postgres:postgres@localhost:5432/postgres python -m unittest tests.test_db_migrations -v
```

## "No losses" against an earlier revision (F2-10e)

`--verify` compares the database with Git at the same commit. `python -m evplatform.db.inventory --base <revision>` compares
Git with an earlier revision: it builds the importer plan for the working tree and for the files of the base revision
(`git archive`, no database) and lists every identifier of the base that is missing now, per kind (records of the index,
registry documents, unavailable documents, taxonomy domains, facet values, source groups). Additions pass. A removal or
a rename fails the gate unless `docs/approved-removals.yaml` lists it with a reason, so a drop is always an explicit,
reviewed decision. In CI, run it with the target branch of the pull request as the base. Exit codes: 0 nothing lost,
1 a removal without approval, 2 the base revision cannot be read.
