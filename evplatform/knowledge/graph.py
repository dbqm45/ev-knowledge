"""Relation graph of the current index build (F4-07): recursive queries over `knowledge.entity_refs` in PostgreSQL.

Edges are the explicit references the importer records, each with its type (`ref_type`): a process or an action uses
a message or a variable, a message uses data types and other messages, a data type uses other data types. Nothing is
inferred. A graph database is not needed for this size (spec 02; Neo4j only on a measured need).

    python -m evplatform.knowledge.graph message ocpp-2.0.1/Reset --direction in --depth 2
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Any

DIRECTIONS = ("out", "in", "both")
MAX_DEPTH = 4
MAX_NODES = 500

WALK = """
WITH RECURSIVE b AS (SELECT id FROM knowledge.index_builds WHERE status = 'current'),
edges AS (
  SELECT r.from_entity AS a, r.to_entity AS z, r.ref_type FROM knowledge.entity_refs r JOIN b ON r.build_id = b.id
  WHERE %(types)s::text[] IS NULL OR r.ref_type = ANY(%(types)s::text[])),
walk(id, depth) AS (
  SELECT e.id, 0 FROM knowledge.entities e JOIN b ON e.build_id = b.id WHERE e.kind = %(kind)s AND e.key = %(key)s
  UNION
  SELECT CASE WHEN g.a = w.id THEN g.z ELSE g.a END, w.depth + 1
  FROM walk w JOIN edges g ON (%(out)s AND g.a = w.id) OR (%(in)s AND g.z = w.id)
  WHERE w.depth < %(depth)s)
SELECT e.id, e.kind, e.key, e.title, min(w.depth) AS depth
FROM walk w JOIN knowledge.entities e ON e.id = w.id
GROUP BY e.id, e.kind, e.key, e.title
ORDER BY depth, e.kind COLLATE "C", e.key COLLATE "C"
LIMIT %(limit)s
"""

EDGES = """
SELECT r.from_entity, r.to_entity, r.ref_type FROM knowledge.entity_refs r
JOIN knowledge.index_builds b ON b.id = r.build_id AND b.status = 'current'
WHERE r.from_entity = ANY(%(ids)s) AND r.to_entity = ANY(%(ids)s)
  AND (%(types)s::text[] IS NULL OR r.ref_type = ANY(%(types)s::text[]))
ORDER BY r.ref_type COLLATE "C"
"""


def related(conn: Any, kind: str, key: str, depth: int = 1, direction: str = "both",
            ref_types: list[str] | None = None) -> dict:
    """Records reachable from one record within `depth` steps. `direction`: out (what the record uses), in (what uses
    it) or both. `ref_types` limits the edge types. Returns the nodes with their distance and the edges between them."""
    if direction not in DIRECTIONS:
        return {"error": f"invalid direction {direction!r}; use one of {', '.join(DIRECTIONS)}"}
    if not 1 <= depth <= MAX_DEPTH:
        return {"error": f"invalid depth {depth}; use 1 to {MAX_DEPTH}"}
    args = {"kind": kind, "key": key, "depth": depth, "out": direction in ("out", "both"),
            "in": direction in ("in", "both"), "types": list(ref_types) if ref_types else None, "limit": MAX_NODES + 1}
    rows = conn.execute(WALK, args).fetchall()
    if not rows:
        return {"error": f"unknown record {kind}/{key} in the current index build", "kind": kind, "key": key}
    truncated = len(rows) > MAX_NODES
    rows = rows[:MAX_NODES]
    ids = {r[0]: f"{r[1]}:{r[2]}" for r in rows}
    edges = [{"from": ids[a], "to": ids[z], "type": t}
             for a, z, t in conn.execute(EDGES, {"ids": list(ids), "types": args["types"]}).fetchall()]
    nodes = [{"kind": r[1], "key": r[2], "title": r[3], "depth": r[4]} for r in rows]
    return {"start": f"{kind}:{key}", "direction": direction, "depth": depth, "ref_types": args["types"],
            "count": len(nodes), "truncated": truncated, "nodes": nodes, "edges": edges}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("kind")
    ap.add_argument("key")
    ap.add_argument("--depth", type=int, default=1)
    ap.add_argument("--direction", choices=DIRECTIONS, default="both")
    ap.add_argument("--type", action="append", dest="types")
    ap.add_argument("--db", default=os.environ.get("EV_DB_URL"))
    a = ap.parse_args(argv)
    if not a.db:
        sys.stderr.write("EV_DB_URL is not set\n")
        return 2
    import psycopg
    with psycopg.connect(a.db, options="-c default_transaction_read_only=on") as conn:
        out = related(conn, a.kind, a.key, a.depth, a.direction, a.types)
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 1 if "error" in out else 0


if __name__ == "__main__":
    raise SystemExit(main())
