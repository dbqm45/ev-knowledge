"""The "no losses" gate against an earlier state of the repository (plan task F2-10e, rule 0a of todo/plan-extended.md).

The inventory is every identifier the importer derives from Git: records of the index (processes, actions, messages,
requirements, variables, skills and their reference files, registry documents, unavailable documents, the taxonomy),
taxonomy domains, facet values and source groups. The gate compares the working tree with a base revision (by default
`origin/main`, in CI the target branch of the pull request) and fails when an identifier of the base is missing, unless
`docs/approved-removals.yaml` approves that removal with a reason. Additions never fail. A renamed identifier is a
removal plus an addition, so it needs an approval too.

    python -m evplatform.db.inventory [--base origin/main] [--root .]

No database is needed: both inventories come from `importer.build_plan`.
"""
from __future__ import annotations

import argparse
import io
import json
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

import yaml

from evplatform.db import importer as imp

APPROVALS = Path("docs") / "approved-removals.yaml"


def inventory(root: Path) -> dict[str, set[str]]:
    """{kind: identifiers} of everything the importer would store for the tree at `root`."""
    plan = imp.build_plan(root)
    inv = {kind: set(keys) for kind, keys in plan.keys().items()}
    inv["taxonomy_domain"] = {d["key"] for d in plan.domains}
    inv["facet_value"] = {f"{facet}:{value}" for facet, value, _ in plan.facets}
    inv["source_group"] = {s["key"] for s in plan.sources}
    return inv


def tree_at(revision: str, root: Path, target: Path) -> Path:
    """Writes the files of `revision` (committed state, as git archive gives it) into `target`."""
    data = subprocess.run(["git", "-C", str(root), "archive", "--format=tar", revision], check=True,
                          capture_output=True).stdout
    with tarfile.open(fileobj=io.BytesIO(data)) as tar:
        tar.extractall(target, filter="data")
    return target


def approvals(root: Path) -> set[tuple[str, str]]:
    """(kind, key) pairs approved for removal. Every entry needs kind, key and a non-empty reason."""
    path = root / APPROVALS
    if not path.is_file():
        return set()
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    out: set[tuple[str, str]] = set()
    for i, e in enumerate(data.get("removals") or []):
        if not (isinstance(e, dict) and e.get("kind") and e.get("key") and str(e.get("reason") or "").strip()):
            raise SystemExit(f"{APPROVALS}: entry {i + 1} needs kind, key and reason")
        out.add((str(e["kind"]), str(e["key"])))
    return out


def compare(base: dict[str, set[str]], head: dict[str, set[str]], approved: set[tuple[str, str]]) -> dict:
    removed = sorted((k, key) for k in base for key in base[k] - head.get(k, set()))
    return {"removed": [{"kind": k, "key": key} for k, key in removed if (k, key) not in approved],
            "approved": [{"kind": k, "key": key} for k, key in removed if (k, key) in approved],
            "added": {k: len(head[k] - base.get(k, set())) for k in sorted(head) if head[k] - base.get(k, set())}}


def check(root: Path, base_revision: str) -> dict:
    root = Path(root).resolve()
    head = inventory(root)
    with tempfile.TemporaryDirectory() as tmp:
        base = inventory(tree_at(base_revision, root, Path(tmp)))
    return dict(compare(base, head, approvals(root)), base=base_revision)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Fail when identifiers of the knowledge disappear without an approval.")
    ap.add_argument("--base", default="origin/main", help="revision to compare with (default origin/main)")
    ap.add_argument("--root", default=str(imp.ROOT))
    args = ap.parse_args(argv)
    try:
        result = check(Path(args.root), args.base)
    except subprocess.CalledProcessError as exc:
        print(f"Cannot read revision {args.base!r}: {exc.stderr.decode(errors='replace').strip()}", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2, ensure_ascii=False))
    for r in result["removed"]:
        print(f"REMOVED without approval: {r['kind']} {r['key']} (add it to {APPROVALS} with a reason, or restore it)",
              file=sys.stderr)
    return 1 if result["removed"] else 0


if __name__ == "__main__":
    sys.exit(main())
