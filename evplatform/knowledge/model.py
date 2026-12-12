"""The knowledge model read from the derived index (MVP-1).

`build_model(conn)` returns the same structure as `tools/ev_kb_model.load_model` (processes, actions, messages,
requirements by topic, variables, data types), built from the records of the current index build. The MCP tools then answer from the
database with the same code as from the files, so both backends give the same answers (the test compares them).

`provider(url)` is what `ev_kb_model.set_model_provider` takes: it reloads only when a new build becomes current.
`build_registers(conn)` and `registers_provider(url)` do the same for the registers (sources, unavailable documents,
taxonomy, skills): the structure of `ev_kb_model.registers_from_files`, for `ev_kb_model.set_registers_provider`.
"""
from __future__ import annotations

import datetime as dt
from typing import Any, Callable

KIND_TO_MODEL = {"process": "processes", "action": "actions", "message": "messages", "variable": "variables",
                 "data_type": "types", "equipment": "equipment", "site_configuration": "site-configurations"}


class ModelUnavailable(RuntimeError):
    """The database cannot be reached or holds no current build."""


def build_model(conn: Any) -> dict[str, dict[str, dict]]:
    build = conn.execute("SELECT id FROM knowledge.index_builds WHERE status = 'current'").fetchone()
    if build is None:
        raise ModelUnavailable("the database has no current index build; run python -m evplatform.db.importer")
    model: dict[str, dict[str, dict]] = {k: {} for k in ("processes", "actions", "messages", "requirements", "variables", "types",
                                                       "equipment", "site-configurations")}
    rows = conn.execute("SELECT kind, key, body, confidence, last_verified FROM knowledge.entities "
                        "WHERE build_id = %s AND kind IN ('process','action','message','variable','requirement','data_type','equipment','site_configuration') "
                        "ORDER BY path COLLATE \"C\", key COLLATE \"C\"", (build[0],)).fetchall()
    topics: dict[str, dict] = {}
    for kind, key, body, confidence, verified in rows:
        if kind != "requirement":
            model[KIND_TO_MODEL[kind]][key] = body
            continue
        body = dict(body)
        topic = body.pop("topic")
        title = body.pop("topic_title", None)
        pos = body.pop("position", 0)
        t = topics.setdefault(topic, {"topic": topic, "title": title, "confidence": confidence,
                                      "last_verified": verified.isoformat() if isinstance(verified, (dt.date, dt.datetime)) else verified,
                                      "_items": []})
        t["_items"].append((pos, body))
    for topic, t in topics.items():
        items = [b for _, b in sorted(t.pop("_items"), key=lambda x: x[0])]
        model["requirements"][topic] = {k: v for k, v in t.items() if v is not None} | {"requirements": items}
    return model


def _current_build(conn: Any) -> Any:
    row = conn.execute("SELECT id FROM knowledge.index_builds WHERE status = 'current'").fetchone()
    if row is None:
        raise ModelUnavailable("the database has no current index build; run python -m evplatform.db.importer")
    return row[0]


def build_registers(conn: Any) -> dict[str, Any]:
    """Sources, unavailable documents, taxonomy and skills of the current build, as `registers_from_files` gives them."""
    from ev_kb import Source                                         # tools/ is on the path of every caller

    build = _current_build(conn)
    rows = conn.execute("SELECT kind, key, body, path FROM knowledge.entities WHERE build_id = %s AND kind IN "
                        "('source_document','unavailable_document','taxonomy','skill','skill_reference')", (build,)).fetchall()
    by_kind: dict[str, list] = {}
    for kind, key, body, path in rows:
        by_kind.setdefault(kind, []).append((key, body, path))
    if not by_kind.get("taxonomy"):
        raise ModelUnavailable("the current index build has no registers; import it again (python -m evplatform.db.importer)")
    fields = set(Source.__dataclass_fields__)
    sources = [Source(**{k: v for k, v in b.items() if k in fields})
               for _k, b, _p in sorted(by_kind.get("source_document", []), key=lambda r: r[1]["position"])]
    unavailable = [{k: v for k, v in b.items() if k != "position"}
                   for _k, b, _p in sorted(by_kind.get("unavailable_document", []), key=lambda r: r[1]["position"])]
    files: dict[str, dict[str, str]] = {}
    for _k, b, _p in by_kind.get("skill_reference", []):
        files.setdefault(b["skill"], {})[b["file"]] = b["content"]
    skills = [{"skill": b["name"], "dir": b["dir"], "description": b["description"], "references": b["references"],
               "front_matter": b["front_matter"], "path": path, "content": b["content"], "files": files.get(b["name"], {})}
              for _k, b, path in sorted(by_kind.get("skill", []), key=lambda r: r[1]["position"])]
    return {"sources": sources, "unavailable": unavailable, "taxonomy": by_kind["taxonomy"][0][1], "skills": skills}


def _cached(url: str, build: Callable[[Any], Any]) -> Callable[[], Any]:
    """A loader that rebuilds only when another build becomes current; every failure is ModelUnavailable."""
    state: dict[str, Any] = {"build": None, "value": None}

    def load() -> Any:
        try:
            import psycopg
            # a read-only session: the knowledge tools never write (F5-06a)
            with psycopg.connect(url, autocommit=True, connect_timeout=5,
                                 options="-c default_transaction_read_only=on") as conn:
                current = _current_build(conn)
                if state["build"] != current:
                    state["value"] = build(conn)
                    state["build"] = current
        except ModelUnavailable:
            raise
        except Exception as exc:                                      # connection, authentication, missing table
            raise ModelUnavailable(f"{type(exc).__name__}: {exc}") from exc
        return state["value"]

    return load


def registers_provider(url: str) -> Callable[[], dict]:
    """A loader for `ev_kb_model.set_registers_provider`."""
    return _cached(url, build_registers)


def provider(url: str) -> Callable[[], dict]:
    """A loader for `ev_kb_model.set_model_provider`; keeps the model until the current build changes."""
    return _cached(url, build_model)
