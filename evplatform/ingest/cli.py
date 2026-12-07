"""Administrator commands for document versions (MVP-3). No S3 and no network: a person supplies the file.

    python -m evplatform.ingest.cli add FILE --doc 201-P2 [--label "Edition 4"]   # candidate version + impact report
    python -m evplatform.ingest.cli promote VERSION_ID --to verified --actor NAME  # then --to current
    python -m evplatform.ingest.cli versions --doc 201-P2

The database URL comes from --url or EV_DB_URL. `add` stores sections as locators and hashes only (decision D-03).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from evplatform.ingest import pipeline, queries


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--url", default=os.environ.get("EV_DB_URL"))
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("add")
    a.add_argument("file", type=Path)
    a.add_argument("--doc", required=True)
    a.add_argument("--label")
    p = sub.add_parser("promote")
    p.add_argument("version_id")
    p.add_argument("--to", required=True, choices=sorted(pipeline.TRANSITIONS))
    p.add_argument("--actor", required=True)
    v = sub.add_parser("versions")
    v.add_argument("--doc", required=True)
    sub.add_parser("metrics", help="job status and changes waiting for a person (F3-10)")
    args = ap.parse_args(argv)
    if not args.url:
        print("No database URL: set EV_DB_URL or pass --url.", file=sys.stderr)
        return 2
    import psycopg

    with psycopg.connect(args.url, autocommit=True) as conn:
        try:
            if args.cmd == "add":
                if not args.file.is_file():
                    print(f"no such file: {args.file}", file=sys.stderr)
                    return 2
                out = pipeline.ingest(conn, args.doc, args.file.read_text(encoding="utf-8", errors="replace"),
                                      version_label=args.label)
            elif args.cmd == "promote":
                out = pipeline.promote(conn, args.version_id, args.to, args.actor)
            elif args.cmd == "metrics":
                out = queries.job_metrics(conn)
            else:
                out = {"document": args.doc, "versions": queries.versions_of(conn, args.doc)}
        except pipeline.PipelineError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
    print(json.dumps(out, indent=2, ensure_ascii=False, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
