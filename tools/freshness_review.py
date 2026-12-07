#!/usr/bin/env python3
"""Monthly freshness review of the knowledge base (plan F9-04).

Lists what a person should check again:
- files in `knowledge/` whose `last_verified` is older than the threshold (default 12 months), missing or not a date;
- sources in `sources/*.yaml` whose `retrieved` date (of the document, its package or the registry file) is older than
  the threshold or missing.

It reads files only and changes nothing. A stale entry is not wrong: it is due for a check against its source. Templates
(files starting with `_`) and the confidential registry (`sources/poufne/`, checked only locally) are not listed; entries
of `sources/niedostepne.yaml` are not sources and have no retrieval date.

    python3 tools/freshness_review.py [--months 12] [--today YYYY-MM-DD] [--json] [--fail-on-stale]
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MONTHS = 12
NOT_SOURCES = {"niedostepne.yaml"}


def months_before(day: dt.date, months: int) -> dt.date:
    y, m = divmod(day.year * 12 + day.month - 1 - months, 12)
    m += 1
    last = (dt.date(y + (m == 12), m % 12 + 1, 1) - dt.timedelta(days=1)).day
    return dt.date(y, m, min(day.day, last))


def _date(value: Any) -> dt.date | None:
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    if isinstance(value, str):
        try:
            return dt.date.fromisoformat(value.strip())
        except ValueError:
            return None
    return None


def knowledge_entries(root: Path) -> list[dict]:
    out = []
    for path in sorted((root / "knowledge").rglob("*.yaml")):
        if path.name.startswith("_"):
            continue
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        raw = data.get("last_verified") if isinstance(data, dict) else None
        out.append({"path": path.relative_to(root).as_posix(), "last_verified": None if raw in (None, "") else str(raw),
                    "date": _date(raw)})
    return out


def _walk_sources(node: Any, retrieved: Any, registry: str, out: list[dict]) -> None:
    if isinstance(node, dict):
        retrieved = node.get("retrieved", retrieved)
        if "id" in node and isinstance(node["id"], (str, int)) and "documents" not in node \
                and ("title" in node or "file" in node or "url" in node):
            out.append({"id": str(node["id"]), "registry": registry,
                        "retrieved": None if retrieved in (None, "") else str(retrieved), "date": _date(retrieved)})
            return
        for k, v in node.items():
            if k != "retrieved":
                _walk_sources(v, retrieved, registry, out)
    elif isinstance(node, list):
        for item in node:
            _walk_sources(item, retrieved, registry, out)


def source_entries(root: Path) -> list[dict]:
    out: list[dict] = []
    for path in sorted((root / "sources").glob("*.yaml")):
        if path.name in NOT_SOURCES:
            continue
        _walk_sources(yaml.safe_load(path.read_text(encoding="utf-8")) or {}, None, path.name, out)
    return out


def review(root: Path = ROOT, today: dt.date | None = None, months: int = DEFAULT_MONTHS) -> dict:
    today = today or dt.date.today()
    cutoff = months_before(today, months)

    def split(entries: list[dict], field: str) -> dict:
        stale = [dict((k, v) for k, v in e.items() if k != "date") for e in entries if e["date"] and e["date"] < cutoff]
        missing = [dict((k, v) for k, v in e.items() if k != "date") for e in entries if e["date"] is None]
        for e in missing:
            e["problem"] = f"no {field}" if e[field] is None else f"{field} is not a date"
        stale.sort(key=lambda e: e[field])
        return {"checked": len(entries), "stale": stale, "missing_or_invalid": missing}

    k = split(knowledge_entries(root), "last_verified")
    s = split(source_entries(root), "retrieved")
    return {"as_of": today.isoformat(), "threshold_months": months, "older_than": cutoff.isoformat(),
            "knowledge": k, "sources": s,
            "due": len(k["stale"]) + len(k["missing_or_invalid"]) + len(s["stale"]) + len(s["missing_or_invalid"]),
            "note": ("Stale means due for a check against the source, not wrong. Check each entry in its source and update "
                     "`last_verified` or `retrieved` only after the check.")}


def markdown(r: dict) -> str:
    lines = [f"# Freshness review {r['as_of']}", "",
             f"Threshold: {r['threshold_months']} months (older than {r['older_than']}). Entries due: {r['due']}.", ""]
    for title, part, field, name in (("Knowledge files", r["knowledge"], "last_verified", "path"),
                                     ("Sources", r["sources"], "retrieved", "id")):
        lines.append(f"## {title} ({part['checked']} checked)")
        lines.append("")
        if not part["stale"] and not part["missing_or_invalid"]:
            lines += ["Nothing due.", ""]
            continue
        for e in part["stale"]:
            where = f" ({e['registry']})" if "registry" in e else ""
            lines.append(f"- `{e[name]}`{where}: {field} {e[field]}")
        for e in part["missing_or_invalid"]:
            where = f" ({e['registry']})" if "registry" in e else ""
            lines.append(f"- `{e[name]}`{where}: {e['problem']}")
        lines.append("")
    lines.append(r["note"])
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--months", type=int, default=DEFAULT_MONTHS)
    ap.add_argument("--today", type=dt.date.fromisoformat)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--fail-on-stale", action="store_true", help="exit 1 when anything is due")
    a = ap.parse_args(argv)
    if a.months < 1:
        ap.error("--months must be at least 1")
    r = review(ROOT, a.today, a.months)
    sys.stdout.write(json.dumps(r, ensure_ascii=False, indent=2) + "\n" if a.json else markdown(r))
    return 1 if a.fail_on_stale and r["due"] else 0


if __name__ == "__main__":
    sys.exit(main())
