"""A catalog snapshot of a repository in the `architecture` schema (plan F7-05; migration 0005).

    python -m evplatform.system.catalog import REPO_DIR --name csms --commit SHA [--clone-url URL]
        [--masking-env test]      (the key comes from EV_MASKING_KEY; without it configuration is skipped)

The checkout is only the input; the tools read the snapshot from the database, pinned to a commit. A snapshot is never
changed after it is `ready`; the same repository and commit again is UNCHANGED.

Components are the top-level folders of the repository that hold a marker of a service (build file, Dockerfile, API
definition or migrations), or the repository itself when its root holds one. Per component:
- API endpoints from OpenAPI 3.x and Swagger 2.0 files (`openapi.py`) → `architecture.api_endpoints`;
- tables from SQL migrations in a `migrations` folder, applied in name order (`sql_catalog.py`) →
  `architecture.database_entities` (structure only, no record values);
- configuration keys with redacted values (`config.py`) → `components.metadata.config`, only with a masker;
- dependencies between components inferred from configuration, migrations and manifests (`dependencies.py`, F7-09) →
  `architecture.component_dependencies`, each with its evidence and the status `inferred`.
Files that look like secrets stores (`*.pem`, `*.key`, `id_rsa*`, `*.p12`, `secrets*`) are never read. Problems are kept
as warnings of the component, never guessed away.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import uuid
from pathlib import Path
from typing import Any

from evplatform.system import config as cfg
from evplatform.system import dependencies as deps
from evplatform.system import openapi as oa
from evplatform.system import sql_catalog as sq

INDEXER_VERSION = "catalog-2"                     # 2: component dependencies (F7-09)
BUILD_MARKERS = {"pom.xml": "java", "build.gradle": "java", "build.gradle.kts": "kotlin", "package.json": "javascript",
                 "pyproject.toml": "python", "setup.py": "python", "requirements.txt": "python", "go.mod": "go",
                 "Cargo.toml": "rust", "Gemfile": "ruby", "composer.json": "php", "Dockerfile": None}
SKIP_DIRS = {".git", "node_modules", "vendor", "target", "build", "dist", ".venv", "venv", "__pycache__", ".idea", ".cache"}
SECRET_FILES = re.compile(r"(?i)(\.pem|\.key|\.p12|\.pfx|\.jks|\.keystore)$|^id_(rsa|ed25519|ecdsa)|^secrets?\b")
CONFIG_NAME = re.compile(r"(?i)^(application[\w.-]*\.(ya?ml|properties)|appsettings[\w.-]*\.json|config[\w.-]*\.(ya?ml|json|toml|ini)"
                         r"|settings[\w.-]*\.(ya?ml|toml|ini)|\.env(\.[\w-]+)?|[\w.-]+\.properties)$")
MAX_FILE = 2_000_000


def _files(base: Path):
    for p in sorted(base.rglob("*")):
        if any(part in SKIP_DIRS for part in p.relative_to(base).parts[:-1]) or not p.is_file():
            continue
        if SECRET_FILES.search(p.name) or p.stat().st_size > MAX_FILE:
            continue
        yield p


def _component_dirs(root: Path) -> list[Path]:
    def marked(d: Path) -> bool:
        return any((d / m).is_file() for m in BUILD_MARKERS) or (d / "migrations").is_dir() or \
            any(p.suffix in (".yaml", ".yml", ".json") and "openapi" in p.name.lower() for p in d.iterdir() if p.is_file())
    subs = [d for d in sorted(root.iterdir()) if d.is_dir() and d.name not in SKIP_DIRS and not d.name.startswith(".")]
    found = [d for d in subs if marked(d)]
    return found or ([root] if marked(root) else [])


def _is_api(p: Path) -> Any:
    if p.suffix.lower() not in (".yaml", ".yml", ".json"):
        return None
    text = p.read_text(encoding="utf-8", errors="replace")
    if p.suffix.lower() == ".json":
        if '"openapi"' not in text and '"swagger"' not in text:
            return None
        doc = json.loads(text)
        return doc if isinstance(doc, dict) and ("openapi" in doc or "swagger" in doc) else None
    if not re.search(r"""(?m)^["']?(openapi|swagger)["']?\s*:""", text):     # a top-level key of a YAML file
        return None
    return oa.load(text)


def scan(root: Path, masker: Any = None) -> list[dict]:
    """The components of a checkout with their endpoints, tables and configuration (nothing is written)."""
    root = Path(root).resolve()
    out = []
    for d in _component_dirs(root):
        rel = "." if d == root else d.relative_to(root).as_posix()
        comp: dict[str, Any] = {"key": rel, "name": d.name if d != root else root.name, "path": rel,
                                "language": next((lang for m, lang in BUILD_MARKERS.items() if lang and (d / m).is_file()), None),
                                "markers": sorted(m for m in BUILD_MARKERS if (d / m).is_file()),
                                "endpoints": [], "tables": {}, "enums": {}, "config": [], "warnings": [], "api_files": [],
                                "migration_files": 0, "package": deps.package_of(d)}
        migrations: list[Path] = []
        for p in _files(d):
            relp = p.relative_to(root).as_posix()
            if p.parent.name == "migrations" and p.suffix.lower() == ".sql":
                migrations.append(p)
                continue
            try:
                doc = _is_api(p)
            except Exception as exc:                          # an unreadable YAML or JSON file is a warning
                comp["warnings"].append(f"{relp}: not read ({type(exc).__name__})")
                continue
            if doc is not None:
                try:
                    api = oa.parse(doc)
                except ValueError as exc:
                    comp["warnings"].append(f"{relp}: {exc}")
                    continue
                comp["api_files"].append(relp)
                comp["endpoints"] += [dict(e, file=relp) for e in api["endpoints"]]
                comp["warnings"] += [f"{relp}: {w}" for w in api["warnings"]]
                continue
            if CONFIG_NAME.match(p.name) and cfg.format_of(p):
                if masker is None:
                    comp["warnings"].append(f"{relp}: configuration not read, no masking key")
                    continue
                try:
                    parsed = cfg.parse_file(p, masker)
                except Exception as exc:
                    comp["warnings"].append(f"{relp}: configuration not read ({type(exc).__name__})")
                    continue
                comp["config"].append({"file": relp, "format": parsed["format"], "entries": parsed["entries"]})
        if migrations:
            cat = sq.build(sorted(migrations, key=lambda p: p.name))
            comp["tables"], comp["enums"] = cat["tables"], cat["enums"]
            comp["migration_files"] = len(migrations)
            comp["warnings"] += [f"{w.get('file', '')}#{w.get('statement', '')}: {w['reason']}" for w in cat["warnings"]]
        out.append(comp)
    return out


def import_snapshot(conn: Any, name: str, root: Path, commit_sha: str, *, masker: Any = None,
                    clone_url: str | None = None, branch: str | None = None) -> dict:
    if not re.fullmatch(r"[0-9a-f]{7,64}", commit_sha or ""):
        raise ValueError("a snapshot is pinned to a commit: give its SHA (hexadecimal)")
    row = conn.execute("SELECT id FROM architecture.repositories WHERE name = %s", (name,)).fetchone()
    repo_id = str(row[0]) if row else str(uuid.uuid4())
    if not row:
        conn.execute("INSERT INTO architecture.repositories (id, name, clone_url) VALUES (%s, %s, %s)",
                     (repo_id, name, clone_url or f"local:{name}"))
    snap = conn.execute("SELECT id, status FROM architecture.repository_snapshots WHERE repository_id = %s AND commit_sha = %s",
                        (repo_id, commit_sha)).fetchone()
    if snap and snap[1] == "ready":
        return {"status": "UNCHANGED", "snapshot_id": str(snap[0])}
    sid = str(snap[0]) if snap else str(uuid.uuid4())
    if snap:                                       # an earlier attempt failed: index the commit again
        conn.execute("UPDATE architecture.repository_snapshots SET status = 'indexing', indexed_at = now(), indexer_version = %s "
                     "WHERE id = %s", (INDEXER_VERSION, sid))
    else:
        conn.execute("INSERT INTO architecture.repository_snapshots (id, repository_id, commit_sha, branch_name, indexer_version, status) "
                     "VALUES (%s, %s, %s, %s, %s, 'indexing')", (sid, repo_id, commit_sha, branch, INDEXER_VERSION))
    try:
        comps = scan(root, masker)
        edges = deps.infer(comps)
        ids: dict[str, str] = {}
        with conn.transaction():
            for c in comps:
                cid = str(uuid.uuid4())
                ids[c["key"]] = cid
                meta = {k: c[k] for k in ("markers", "config", "api_files", "migration_files", "enums", "package")}
                meta["warnings"] = list(c["warnings"])            # a copy: duplicates found below are added
                conn.execute("INSERT INTO architecture.components (id, snapshot_id, stable_key, name, component_type, path, language, metadata) "
                             "VALUES (%s, %s, %s, %s, 'service', %s, %s, %s)",
                             (cid, sid, c["key"], c["name"], c["path"], c["language"], json.dumps(meta)))
                seen = set()
                for e in c["endpoints"]:
                    if (e["method"], e["path"]) in seen:
                        c["warnings"].append(f"{e['method']} {e['path']} is defined in more than one file")
                        continue
                    seen.add((e["method"], e["path"]))
                    schema = {k: e[k] for k in ("operation_id", "tags", "deprecated", "secured", "parameters", "request_body",
                                                "responses", "file")}
                    conn.execute("INSERT INTO architecture.api_endpoints (id, component_id, method, path, schema) VALUES (%s, %s, %s, %s, %s)",
                                 (str(uuid.uuid4()), cid, e["method"], e["path"], json.dumps(schema)))
                for t, d in c["tables"].items():
                    conn.execute("INSERT INTO architecture.database_entities (id, component_id, entity_name, schema_definition) "
                                 "VALUES (%s, %s, %s, %s)", (str(uuid.uuid4()), cid, t, json.dumps(d)))
                if c["warnings"] != meta["warnings"]:
                    conn.execute("UPDATE architecture.components SET metadata = %s WHERE id = %s",
                                 (json.dumps({**meta, "warnings": c["warnings"]}), cid))
            for e in edges:
                conn.execute("INSERT INTO architecture.component_dependencies (snapshot_id, source_component_id, "
                             "target_component_id, dependency_type, evidence) VALUES (%s, %s, %s, %s, %s)",
                             (sid, ids[e["source"]], ids[e["target"]], e["type"],
                              json.dumps({"link_status": e["link_status"], "items": e["evidence"]})))
            conn.execute("UPDATE architecture.repository_snapshots SET status = 'ready' WHERE id = %s", (sid,))
    except Exception:
        conn.execute("UPDATE architecture.repository_snapshots SET status = 'failed' WHERE id = %s", (sid,))
        raise
    return {"status": "READY", "snapshot_id": sid, "components": len(comps),
            "endpoints": sum(len(c["endpoints"]) for c in comps), "tables": sum(len(c["tables"]) for c in comps),
            "config_files": sum(len(c["config"]) for c in comps), "dependencies": len(edges), "warnings": sum(len(c["warnings"]) for c in comps)}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    imp = sub.add_parser("import", help="import a checkout as a snapshot")
    imp.add_argument("root")
    imp.add_argument("--name", required=True)
    imp.add_argument("--commit", required=True, help="the commit SHA of the checkout")
    imp.add_argument("--branch")
    imp.add_argument("--clone-url")
    imp.add_argument("--masking-env", help="environment of the masking key (EV_MASKING_KEY); without it configuration is skipped")
    imp.add_argument("--url", default=os.environ.get("EV_DB_URL"))
    a = ap.parse_args(argv)
    if not a.url:
        ap.error("give --url or set EV_DB_URL")
    masker = None
    if a.masking_env:
        from evplatform.privacy.masking import Masker
        key = os.environ.get("EV_MASKING_KEY", "").encode()
        masker = Masker(key, a.masking_env)
    import psycopg
    with psycopg.connect(a.url, autocommit=True) as conn:
        print(json.dumps(import_snapshot(conn, a.name, Path(a.root), a.commit, masker=masker, clone_url=a.clone_url,
                                         branch=a.branch), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
