# Retrieval benchmark results

Questions: `evals/retrieval/questions.yaml` (26 questions, 16 in English and 10 in Polish; draft, not yet approved by an
expert, F4-08). A hit counts when one of the expected records of the base is in the first five results. Command:
`python -m evplatform.knowledge.benchmark --configs` with `EV_DB_URL`. No model is called.

## 2026-12-07: text search configuration (plan F4-03)

Same entity text as the importer; only the PostgreSQL text search configuration changes. `fts:simple` gives the same
results as the platform search (`database`), which the test `tests/test_retrieval_benchmark.py` checks question by
question.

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
