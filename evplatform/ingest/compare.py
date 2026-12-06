"""Compare two versions of a document text and list the records of the knowledge base to re-check.

    python -m evplatform.ingest.compare OLD.txt NEW.txt --doc 201-P2 [--json]

Reads text files only, writes nothing and calls no model. The output holds locators and hashes, never source text
(decision D-03).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from evplatform.db import importer
from evplatform.ingest import sections


def compare_files(old: Path, new: Path, doc: str, root: Path) -> dict:
    a = sections.index_text(old.read_text(encoding="utf-8", errors="replace"))
    b = sections.index_text(new.read_text(encoding="utf-8", errors="replace"))
    d = sections.diff(a, b)
    plan = importer.build_plan(root)
    kinds = {e.id: (e.kind, e.key) for e in plan.entities}
    cited = [(*kinds[es["entity"]], es["doc"], es["locator"]) for es in plan.entity_sources if es["entity"] in kinds]
    # a cited locator can name several sections ("§6.49–6.50"): check every part
    flat = [(k, key, dc, part) for k, key, dc, loc in cited if loc for part in (sections.parts_of(loc) or [loc])]
    hits = sections.impact(d, doc, flat)
    return {"document": doc, "old_sections": len(a), "new_sections": len(b), "diff": d.as_dict(), "impact": hits,
            "records_to_recheck": sorted({(h["kind"], h["key"]) for h in hits})}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("old", type=Path)
    ap.add_argument("new", type=Path)
    ap.add_argument("--doc", required=True, help="document id in sources/*.yaml (for example 201-P2)")
    ap.add_argument("--root", type=Path, default=Path("."))
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    for p in (args.old, args.new):
        if not p.is_file():
            print(f"no such file: {p}", file=sys.stderr)
            return 2
    res = compare_files(args.old, args.new, args.doc, args.root)
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return 0
    d = res["diff"]
    print(f"{res['document']}: {res['old_sections']} -> {res['new_sections']} sections; added {len(d['added'])}, "
          f"removed {len(d['removed'])}, changed {len(d['changed'])}, renumbered {len(d['renumbered'])}, "
          f"unchanged {d['unchanged']}")
    for kind, key in res["records_to_recheck"]:
        print(f"  re-check {kind} {key}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
