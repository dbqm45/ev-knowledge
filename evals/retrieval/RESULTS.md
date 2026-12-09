# Retrieval benchmark results

Questions: `evals/retrieval/questions.yaml` (26 questions, 16 in English and 10 in Polish; draft, not yet approved by an
expert, F4-08). A hit counts when one of the expected records of the base is in the first five results. Command:
`python -m evplatform.knowledge.benchmark --configs` with `EV_DB_URL`. No model is called.

## 2026-12-07: text search configuration (plan F4-03)

Same entity text as the importer; only the PostgreSQL text search configuration changes. On that day `fts:simple` gave
the same results as the platform search (`database`); since the name ranking below it is the text-only baseline.

| Arm | recall@5 all | MRR all | recall@5 en | recall@5 pl | MRR pl |
|---|---|---|---|---|---|
| files (`ev_search`) | 0.500 | 0.363 | 0.375 | 0.700 | 0.487 |
| database (`simple`) | 0.462 | 0.417 | 0.312 | 0.700 | 0.700 |
| fts:english | 0.385 | 0.346 | 0.188 | 0.700 | 0.650 |
| fts:simple+english | 0.385 | 0.365 | 0.188 | 0.700 | 0.700 |

Ordering by score only, without the authority order of record kinds (F4-06), was also tried: recall@5 0.346
(`simple`), 0.385 (`english`), 0.385 (`simple+english`), so the kind order is not what holds the numbers down.

PostgreSQL ships no Polish configuration, so Polish text is only lower-cased and split in every arm.

`EXPLAIN ANALYZE` over the 1767 records of the current build: a sequential scan, about 0.7 ms per query; at this size
the GIN index is not used and not needed.

**Wniosek:** keep `simple`. English stemming lowers recall here, because more records match a stemmed term and push
the expected record out of the first five. The misses (for example "BootNotification request fields", "TransactionEvent
message") point at matching on record names and titles, not at stemming; that is ranking work for F4-06 and F4-01.
The vector arm (F4-04) is still open and needs D-10 for paid embeddings.

## 2026-12-07: record names and named versions (plan F4-06)

The platform search (`evplatform/knowledge/search.py`) now puts first the records the question names: every word of the
record name is in the question (the topic of a requirement, a message or variable name split at capitals, the key
otherwise; "bootnotification" also names BootNotification). Records whose key contains a question word join the
candidates even when the text rank leaves them out. A version written in the question ("OCPP 2.1") puts records of
that version before the others; it does not filter. Then the authority order of kinds and the text score, as before.

| Arm | recall@5 all | MRR all | recall@5 en | MRR en | recall@5 pl | MRR pl |
|---|---|---|---|---|---|---|
| fts:simple (text only, the earlier search) | 0.462 | 0.417 | 0.312 | 0.240 | 0.700 | 0.700 |
| database (with name and version ranking) | 0.808 | 0.788 | 0.875 | 0.844 | 0.700 | 0.700 |

Misses left: q06 "reserve a connector" (the record is named reservation), q16 "retry of transaction related messages",
q17, q23 and q24 (Polish words that are not in the records; there is no Polish stemming).

**Wniosek:** the gain is on English questions that name messages, variables and topics. The rules were tuned on these
26 draft questions, so the numbers overstate what a new question set will show; F4-08 (questions approved by an expert)
should confirm them. Polish questions need either Polish words in the records or another matching method (vectors, D-10).

## 2026-12-07: held-out questions and nDCG (plan F4-08)

`evals/retrieval/questions-heldout.yaml`: 24 new draft questions (16 en, 8 pl), written after the F4-06 tuning and
before any search ran on them; not to be tuned on. `--held-out` runs them. nDCG@5 uses binary relevance and counts each
expected file once.

| Set | Arm | recall@5 | MRR | nDCG@5 | recall@5 en | recall@5 pl |
|---|---|---|---|---|---|---|
| tuning (26) | fts:simple | 0.462 | 0.417 | 0.276 | 0.312 | 0.700 |
| tuning (26) | database | 0.808 | 0.788 | 0.583 | 0.875 | 0.700 |
| held-out (24) | files (`ev_search`) | 0.458 | 0.242 | 0.236 | 0.562 | 0.250 |
| held-out (24) | fts:simple | 0.500 | 0.431 | 0.310 | 0.500 | 0.500 |
| held-out (24) | database | 0.708 | 0.660 | 0.511 | 0.812 | 0.500 |

Held-out misses of the database arm: h06 (EV side disconnect, phrased without the record name), h12 and h13 (variables:
requirements of the same topic rank first), h17, h19, h22, h24 (Polish).

**Wniosek:** the name ranking carries over to questions it was not tuned on (recall@5 0.500 → 0.708, MRR 0.431 →
0.660); the gain is again English only. Polish questions remain the weak side. Both sets are drafts until an expert
approves a reference set (F4-08).

## Regression gate (plan F9-05)

`evals/retrieval/baseline.json` holds recall@5, MRR, nDCG@5 and the missed questions of the `files` and `database` arms
on both question sets (tuning and held-out). `tests/test_retrieval_benchmark.py::TestArms::test_no_regression_against_the_baseline`
runs in CI on a database built from Git and fails when a metric falls more than 0.02 below the baseline (less than one
question) or when a question found before is missed now. An intended change of the questions, the ranking or the parser
rewrites the baseline on purpose and the diff is reviewed in the pull request:

    python -m evplatform.knowledge.benchmark --check-baseline
    python -m evplatform.knowledge.benchmark --write-baseline

Baseline changes:

- 2026-12-09, owner approved: the 40 OCPI 2.2.1 messages (English titles with "credentials" and "registration") rank
  above the expected requirement file for Q09 "OCPI credentials registration handshake" (rank 1 to 3) in the `files`
  arm. Tuning set, `files` arm: MRR 0.363 to 0.338, nDCG@5 0.294 to 0.282; recall@5, the misses, the held-out set and
  the `database` arm are unchanged.
- 2026-12-09, owner approved: the OCPP 2.1 message cards rank first for held-out questions that name no version, h02
  "get composite schedule" and h03 "security event notification", above the expected 2.0.1 cards (rank 1 to 2) in the
  `database` arm. Held-out set, `database` arm: MRR 0.660 to 0.618, nDCG@5 0.511 to 0.484; recall@5, the misses, the
  tuning set and the `files` arm are unchanged.

A change of model, prompt or embedding (also named in F9-05) is not covered: the platform calls no model in retrieval
today, and answer metrics need one (D-10).
