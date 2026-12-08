"""Dependencies between the components of one catalog snapshot (plan F7-09), inferred from what the catalog already
read. Every edge carries its evidence and is a proposal (`inferred`), never a confirmed fact about the running system.

- `calls_api`: a configuration value is a URL whose host names another component (`http://billing:8080`), or whose
  path matches an endpoint of exactly one other component (`/cdrs/{id}`);
- `references_table`: a foreign key of a table points at a table that only another component's migrations define;
- `shares_table`: the migrations of two components define a table of the same name (one direction per pair, the
  smaller key first);
- `declares_dependency`: a build manifest (`package.json`, `pyproject.toml`) of a component lists the package of
  another component.
Nothing is fetched and no code is run; configuration values were redacted before this step (F7-08).
"""
from __future__ import annotations

import re
from typing import Any

URL = re.compile(r"^[a-z][a-z0-9+.-]*://(?:[^@/?#]*@)?([^/:?#]+)(?::\d+)?(/[^?#]*)?", re.IGNORECASE)
TYPES = ("calls_api", "references_table", "shares_table", "declares_dependency")


def _template(path: str) -> re.Pattern:
    parts = [("[^/]+" if re.fullmatch(r"\{[^/}]+\}", p) else re.escape(p)) for p in path.strip("/").split("/")]
    return re.compile("^/" + "/".join(parts) + "/?$")


def _norm(name: str | None) -> str:
    return re.sub(r"[^a-z0-9]", "", (name or "").lower())


def _short_table(t: str) -> str:
    return t.split(".")[-1]


def infer(components: list[dict]) -> list[dict]:
    """Edges {source, target, type, evidence} between the components of `catalog.scan`."""
    names: dict[str, str] = {}
    for c in components:
        for n in {c["name"], (c.get("package") or {}).get("name")} - {None}:
            names.setdefault(_norm(n), c["key"])
    endpoints = [(c["key"], e["method"], e["path"], _template(e["path"])) for c in components for e in c["endpoints"]]
    tables: dict[str, set[str]] = {}
    for c in components:
        for t in c["tables"]:
            tables.setdefault(_short_table(t), set()).add(c["key"])
    edges: dict[tuple, dict] = {}

    def add(src: str, dst: str, typ: str, ev: dict) -> None:
        if src == dst:
            return
        e = edges.setdefault((src, dst, typ), {"source": src, "target": dst, "type": typ, "evidence": []})
        if ev not in e["evidence"]:
            e["evidence"].append(ev)

    for c in components:
        for f in c.get("config", []):
            for entry in f["entries"]:
                m = URL.match(str(entry.get("value") or ""))
                if not m:
                    continue
                host, path = m.group(1), m.group(2) or ""
                target = names.get(_norm(host.split(".")[0]))
                if target:
                    add(c["key"], target, "calls_api", {"file": f["file"], "key": entry["key"], "host": host})
                    continue
                hits = {k: (mt, p) for k, mt, p, rx in endpoints if path and k != c["key"] and rx.match(path)}
                if len(hits) == 1:
                    k, (mt, p) = next(iter(hits.items()))
                    add(c["key"], k, "calls_api", {"file": f["file"], "key": entry["key"], "endpoint": f"{mt} {p}"})
        for t, d in c["tables"].items():
            refs = [(col["name"], col["references"]["table"]) for col in d.get("columns", []) if col.get("references")]
            refs += [(",".join(fk["columns"]), fk["table"]) for fk in d.get("foreign_keys", [])]
            for col, ref in refs:
                owners = tables.get(_short_table(ref), set())
                if c["key"] in owners:
                    continue
                for o in sorted(owners):
                    add(c["key"], o, "references_table", {"table": t, "column": col, "references": ref})
        for dep in (c.get("package") or {}).get("dependencies", []):
            target = names.get(_norm(dep))
            if target:
                add(c["key"], target, "declares_dependency", {"manifest": c["package"]["file"], "package": dep})
    for t, owners in tables.items():
        ks = sorted(owners)
        for i, a in enumerate(ks):
            for b in ks[i + 1:]:
                add(a, b, "shares_table", {"table": t})
    for e in edges.values():
        e["link_status"] = "inferred"
    return sorted(edges.values(), key=lambda e: (e["source"], e["target"], e["type"]))


def package_of(d: Any) -> dict | None:
    """Name and dependency names of the build manifest of a component folder (versions are not kept)."""
    import json
    pj, pp = d / "package.json", d / "pyproject.toml"
    try:
        if pj.is_file():
            doc = json.loads(pj.read_text(encoding="utf-8"))
            deps = sorted({k for s in ("dependencies", "devDependencies", "peerDependencies") for k in (doc.get(s) or {})})
            return {"file": "package.json", "name": doc.get("name"), "dependencies": deps}
        if pp.is_file():
            import tomllib
            doc = tomllib.loads(pp.read_text(encoding="utf-8"))
            proj = doc.get("project") or {}
            deps = sorted({re.split(r"[\s<>=!~;\[(]", s, maxsplit=1)[0] for s in proj.get("dependencies") or [] if s.strip()})
            return {"file": "pyproject.toml", "name": proj.get("name"), "dependencies": deps}
    except (ValueError, OSError):
        return None
    return None
