# Running the MVP locally

Everything runs on your machine: a PostgreSQL container, the importer, and the MCP server. No cloud account and no model
are needed. (The commands below were written for PowerShell; for bash replace `$env:X = "v"` with `export X=v`.)

## 1. Database

    docker compose -f deploy/local/compose.yaml up -d
    $env:EV_DB_URL = "postgresql://postgres:local@127.0.0.1:5433/evi"
    pip install -r evplatform/requirements.txt -r tools/requirements-mcp.txt
    python -m evplatform.db.migrate                # add --vector for the optional pgvector migration
    python -m evplatform.db.importer               # imports the knowledge from Git
    python -m evplatform.db.importer --verify      # checks the database against Git (no losses)

Run the importer again after every change in `knowledge/`, `skills/`, `sources/` or `taxonomy/`: Git stays the source of
truth, the database is a derived index.

## 2. MCP server on the database

    $env:EV_KB_BACKEND = "db"
    python tools/ev_kb_mcp.py                      # stdio; or: --transport http --port 8765

With `EV_KB_BACKEND=db` the model tools, the registers (`ev_sources`, `ev_unavailable`, `ev_skill`, `ev_route`), `ev_search` and the document tools read from the database. Without
`EV_KB_BACKEND` they read the files (the default and the fallback). If the database cannot be reached, a tool answers
`NOT_CONFIGURED`; it never answers from memory. Client configuration: `docs/MCP-CLIENTS.md`.

On the database, `ev_search` results are cached in the server process (`evplatform/knowledge/cache.py`). An entry is used
only while the current index build and every source version and its status are unchanged; the result's `cache` field says
`hit` or `miss`. `EV_SEARCH_CACHE=0` turns the cache off.

## 3. Check it

    python -m evplatform.knowledge.benchmark       # recall and MRR of the search arms (uses EV_DB_URL)
    python -m evplatform.knowledge.benchmark --configs   # also text search configurations (F4-03)
    python -m unittest tests.test_db_migrations tests.test_db_importer tests.test_ingest_pipeline tests.test_knowledge_search tests.test_knowledge_model tests.test_db_inventory tests.test_mvp_acceptance tests.test_retrieval_benchmark

These tests create and drop their own databases on the server in `EV_DB_URL`; use the local container, never a shared one.

## 4. Monthly freshness review

    python tools/freshness_review.py               # knowledge files and sources not checked for 12 months (--months, --json)

It lists files whose `last_verified` and sources whose `retrieved` date are older than the threshold, or missing. A listed
entry is due for a check against its source, not wrong. `--fail-on-stale` exits with 1 when anything is due.

## 5. Adding a new version of a document by hand

See "Adding and approving a version by hand" in `docs/PLATFORM-DB.md`.

## What is not here yet

CPMS access, the auditor, the site chat and the deployment to AWS (plan phases 6 to 10). The exit criterion of the MVP is
in `todo/plan-extended.md`, section 3a.
