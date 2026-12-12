"""Retrieval benchmark (plan F4-04): the same questions against each search arm, with recall@k and MRR.

    python -m evplatform.knowledge.benchmark [--url postgresql://...] [--k 5] [--json]
    python -m evplatform.knowledge.benchmark --check-baseline | --write-baseline     (plan F9-05)

Arms: `files` (the current `ev_search`) and `database` (PostgreSQL full-text search, only with a URL). The vector arm is
added only if these two leave a measurable gap (F4-04). Questions: evals/retrieval/questions.yaml (draft until an expert
approves them, F4-08). No model is called.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Callable

import yaml

ROOT = Path(__file__).resolve().parent.parent.parent
QUESTIONS = ROOT / "evals" / "retrieval" / "questions.yaml"
HELD_OUT = ROOT / "evals" / "retrieval" / "questions-heldout.yaml"
# natural-language questions (2026-12-10): phrased as people ask, without record names; one set for tuning, one held out
NATURAL = ROOT / "evals" / "retrieval" / "questions-natural.yaml"
NATURAL_HELD_OUT = ROOT / "evals" / "retrieval" / "questions-natural-heldout.yaml"
BASELINE = ROOT / "evals" / "retrieval" / "baseline.json"
SETS = {"tuning": QUESTIONS, "held_out": HELD_OUT, "natural": NATURAL, "natural_held_out": NATURAL_HELD_OUT}
METRICS = ("recall@5", "mrr", "ndcg@5")
TOLERANCE = 0.02            # less than one question of 24 to 26, so losing any question fails the check


def load_questions(path: Path = QUESTIONS) -> list[dict]:
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return data.get("questions") or []


def rank_of(files: list[str], expect: list[str]) -> int | None:
    """1-based rank of the first hit whose file ends with an expected path; None when there is none."""
    for i, f in enumerate(files, 1):
        if any(f.replace("\\", "/").endswith(e) for e in expect):
            return i
    return None


def ndcg(files: list[str], expect: list[str], k: int) -> float:
    """nDCG@k with binary relevance; each expected file counts once (several records of one file are one hit)."""
    import math
    seen: set[str] = set()
    dcg = 0.0
    for i, f in enumerate(files[:k], 1):
        e = next((x for x in expect if f.replace("\\", "/").endswith(x)), None)
        if e and e not in seen:
            seen.add(e)
            dcg += 1 / math.log2(i + 1)
    ideal = sum(1 / math.log2(i + 1) for i in range(1, min(len(expect), k) + 1))
    return dcg / ideal if ideal else 0.0


def evaluate(search: Callable[[str, int], list[str]], questions: list[dict], k: int = 5) -> dict:
    """`search(question, k)` returns the files of the hits in rank order."""
    rows = []
    for q in questions:
        files = search(q["q"], k)[:k]
        rows.append({"id": q["id"], "lang": q["lang"], "rank": rank_of(files, q["expect"]),
                     "ndcg": ndcg(files, q["expect"], k)})

    def agg(sel: list[dict]) -> dict:
        n = len(sel) or 1
        return {"questions": len(sel), f"recall@{k}": round(sum(1 for r in sel if r["rank"]) / n, 3),
                "mrr": round(sum(1 / r["rank"] for r in sel if r["rank"]) / n, 3),
                f"ndcg@{k}": round(sum(r["ndcg"] for r in sel) / n, 3)}

    return {"all": agg(rows), **{lang: agg([r for r in rows if r["lang"] == lang]) for lang in sorted({r["lang"] for r in rows})},
            "misses": [r["id"] for r in rows if not r["rank"]]}


def files_arm(root: Path = ROOT) -> Callable[[str, int], list[str]]:
    sys.path.insert(0, str(root / "tools"))
    import ev_kb
    sources = ev_kb.load_sources(root)
    return lambda q, k: [h["file"] for h in ev_kb.cmd_search(q, k, sources, root)]


def database_arm(url: str) -> Callable[[str, int], list[str]]:
    import psycopg
    from evplatform.knowledge import search as ks
    conn = psycopg.connect(url, autocommit=True)
    return lambda q, k: [h["file"] for h in ks.search(conn, q, k)["hits"]]


CONFIGS = {"simple": ("simple",), "english": ("english",), "simple+english": ("simple", "english")}


def config_arm(url: str, config: str) -> Callable[[str, int], list[str]]:
    """Full-text search over the same entity text as the importer, with another text search configuration (F4-03).
    Text rank and kind order only, without the name ranking of the platform search (F4-06).
    Builds a temporary table in its own session; the database is not changed. `simple+english` keeps both vectors and
    matches either. PostgreSQL has no Polish configuration, so Polish text is only lower-cased and split."""
    import psycopg
    from evplatform.db import importer
    from evplatform.knowledge import search as ks
    cfgs = CONFIGS[config]
    conn = psycopg.connect(url, autocommit=True)
    conn.execute("CREATE TEMP TABLE bench_entities (kind text, key text, path text, v tsvector)")
    vec = " || ".join(f"to_tsvector('{c}', %s)" for c in cfgs)
    with conn.cursor() as cur:
        cur.executemany(f"INSERT INTO bench_entities VALUES (%s, %s, %s, {vec})",
                        [(e.kind, e.key, e.path, *([e.text] * len(cfgs))) for e in importer.build_plan().entities])
    conn.execute("CREATE INDEX ON bench_entities USING gin (v)")
    conn.execute("ANALYZE bench_entities")

    def run(q: str, k: int) -> list[str]:
        toks = ks.terms(q)
        if not toks:
            return []
        tsq = " || ".join(f"plainto_tsquery('{c}', %s)" for _ in toks for c in cfgs)
        rows = conn.execute(f"WITH q AS (SELECT {tsq} AS q) SELECT kind, key, path, ts_rank_cd(v, q.q) FROM "
                            "bench_entities, q WHERE v @@ q.q ORDER BY 4 DESC, kind, key LIMIT %s",
                            (*[t for t in toks for _ in cfgs], ks.CANDIDATES)).fetchall()
        rows.sort(key=lambda r: (ks.KIND_RANK.get(r[0], 9), -float(r[3]), r[1]))
        return [r[2] for r in rows[:k]]

    run.conn = conn  # type: ignore[attr-defined]
    return run


def explain(arm: Callable, query: str) -> str:
    """EXPLAIN ANALYZE of one query of a config arm (planning and execution time lines)."""
    from evplatform.knowledge import search as ks
    toks = ks.terms(query)
    conn = arm.conn  # type: ignore[attr-defined]
    plan = conn.execute("EXPLAIN ANALYZE SELECT count(*) FROM bench_entities WHERE v @@ (" +
                        " || ".join("plainto_tsquery('english', %s)" for _ in toks) + ")", toks).fetchall()
    return "\n".join(r[0] for r in plan if "Time" in r[0] or "Scan" in r[0])


def question_ids(path: Path) -> list[str]:
    return sorted(q["id"] for q in load_questions(path))


def measure(arms: dict[str, Callable[[str, int], list[str]]]) -> dict:
    """{set: {arm: {"all": metrics, "misses": [...]}}, "questions": {set: [ids]}} at k = 5, the form of the baseline."""
    out: dict = {"questions": {name: question_ids(path) for name, path in SETS.items()}}
    for name, path in SETS.items():
        qs = load_questions(path)
        out[name] = {arm: {"all": {m: r["all"][m] for m in METRICS}, "misses": r["misses"]}
                     for arm, fn in arms.items() for r in [evaluate(fn, qs, 5)]}
    return out


def regressions(current: dict, baseline: dict, tolerance: float = TOLERANCE) -> list[str]:
    """What got worse than the baseline (plan F9-05). A changed question set is reported, not compared: the baseline is
    written again on purpose (`--write-baseline`) and the change is reviewed in the pull request."""
    problems = []
    for name in SETS:
        if current["questions"][name] != baseline.get("questions", {}).get(name):
            problems.append(f"{name}: the question set differs from the baseline; run --write-baseline and review the diff")
            continue
        for arm, now in current[name].items():
            before = baseline.get(name, {}).get(arm)
            if before is None:
                continue
            for m in METRICS:
                if now["all"][m] < before["all"][m] - tolerance:
                    problems.append(f"{name}/{arm}: {m} {now['all'][m]} < baseline {before['all'][m]}")
            lost = sorted(set(now["misses"]) - set(before["misses"]))
            if lost:
                problems.append(f"{name}/{arm}: questions no longer found in the top 5: {', '.join(lost)}")
    return problems


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--url", default=os.environ.get("EV_DB_URL"))
    ap.add_argument("--k", type=int, default=5)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--configs", action="store_true", help="also compare text search configurations (F4-03)")
    ap.add_argument("--held-out", action="store_true", help="the held-out questions instead (F4-08)")
    ap.add_argument("--set", choices=sorted(SETS), help="the question set to run (default tuning)")
    ap.add_argument("--check-baseline", action="store_true", help="exit 1 if a metric fell below the baseline (F9-05)")
    ap.add_argument("--write-baseline", action="store_true", help="write evals/retrieval/baseline.json from this run")
    args = ap.parse_args(argv)
    if args.check_baseline or args.write_baseline:
        if not args.url:
            ap.error("the baseline covers the database arm: give --url or set EV_DB_URL")
        current = measure({"files": files_arm(), "database": database_arm(args.url)})
        if args.write_baseline:
            BASELINE.write_text(json.dumps(current, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            print(f"written {BASELINE.relative_to(ROOT)}")
            return 0
        problems = regressions(current, json.loads(BASELINE.read_text(encoding="utf-8")))
        print("\n".join(problems) if problems else "OK: no metric below the baseline")
        return 1 if problems else 0
    qs = load_questions(SETS[args.set] if args.set else HELD_OUT if args.held_out else QUESTIONS)
    arms = {"files": files_arm()}
    if args.url:
        arms["database"] = database_arm(args.url)
        if args.configs:
            for c in CONFIGS:
                arms[f"fts:{c}"] = config_arm(args.url, c)
    out = {name: evaluate(fn, qs, args.k) for name, fn in arms.items()}
    if args.json:
        print(json.dumps(out, indent=2))
    else:
        for name, res in out.items():
            print(f"{name}: " + "; ".join(f"{k} {v['questions']}q recall {v[f'recall@{args.k}']} mrr {v['mrr']} "
                                          f"ndcg {v[f'ndcg@{args.k}']}"
                                          for k, v in res.items() if k != "misses") + f"; misses {res['misses']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
