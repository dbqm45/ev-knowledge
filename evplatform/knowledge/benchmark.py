"""Retrieval benchmark (plan F4-04): the same questions against each search arm, with recall@k and MRR.

    python -m evplatform.knowledge.benchmark [--url postgresql://...] [--k 5] [--json]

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


def load_questions(path: Path = QUESTIONS) -> list[dict]:
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return data.get("questions") or []


def rank_of(files: list[str], expect: list[str]) -> int | None:
    """1-based rank of the first hit whose file ends with an expected path; None when there is none."""
    for i, f in enumerate(files, 1):
        if any(f.replace("\\", "/").endswith(e) for e in expect):
            return i
    return None


def evaluate(search: Callable[[str, int], list[str]], questions: list[dict], k: int = 5) -> dict:
    """`search(question, k)` returns the files of the hits in rank order."""
    rows = []
    for q in questions:
        r = rank_of(search(q["q"], k)[:k], q["expect"])
        rows.append({"id": q["id"], "lang": q["lang"], "rank": r})

    def agg(sel: list[dict]) -> dict:
        n = len(sel) or 1
        return {"questions": len(sel), f"recall@{k}": round(sum(1 for r in sel if r["rank"]) / n, 3),
                "mrr": round(sum(1 / r["rank"] for r in sel if r["rank"]) / n, 3)}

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


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--url", default=os.environ.get("EV_DB_URL"))
    ap.add_argument("--k", type=int, default=5)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    qs = load_questions()
    arms = {"files": files_arm()}
    if args.url:
        arms["database"] = database_arm(args.url)
    out = {name: evaluate(fn, qs, args.k) for name, fn in arms.items()}
    if args.json:
        print(json.dumps(out, indent=2))
    else:
        for name, res in out.items():
            print(f"{name}: " + "; ".join(f"{k} {v['questions']}q recall {v[f'recall@{args.k}']} mrr {v['mrr']}"
                                          for k, v in res.items() if k != "misses") + f"; misses {res['misses']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
