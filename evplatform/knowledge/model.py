"""The knowledge model read from the derived index (MVP-1).

`build_model(conn)` returns the same structure as `tools/ev_kb_model.load_model` (processes, actions, messages,
requirements by topic, variables), built from the records of the current index build. The MCP tools then answer from the
database with the same code as from the files, so both backends give the same answers (the test compares them).

`provider(url)` is what `ev_kb_model.set_model_provider` takes: it reloads only when a new build becomes current.
"""
from __future__ import annotations

import datetime as dt
from typing import Any, Callable

KIND_TO_MODEL = {"process": "processes", "action": "actions", "message": "messages", "variable": "variables"}


class ModelUnavailable(RuntimeError):
    """The database cannot be reached or holds no current build."""


def build_model(conn: Any) -> dict[str, dict[str, dict]]:
    build = conn.execute("SELECT id FROM knowledge.index_builds WHERE status = 'current'").fetchone()
    if build is None:
        raise ModelUnavailable("the database has no current index build; run python -m evplatform.db.importer")
    model: dict[str, dict[str, dict]] = {k: {} for k in ("processes", "actions", "messages", "requirements", "variables")}
    rows = conn.execute("SELECT kind, key, body, confidence, last_verified FROM knowledge.entities "
                        "WHERE build_id = %s AND kind IN ('process','action','message','variable','requirement') "
                        "ORDER BY path, key", (build[0],)).fetchall()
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


def provider(url: str) -> Callable[[], dict]:
    """A loader for `ev_kb_model.set_model_provider`; keeps the model until the current build changes."""
    state: dict[str, Any] = {"build": None, "model": None}

    def load() -> dict:
        try:
            import psycopg
            with psycopg.connect(url, autocommit=True, connect_timeout=5) as conn:
                row = conn.execute("SELECT id FROM knowledge.index_builds WHERE status = 'current'").fetchone()
                if row is None:
                    raise ModelUnavailable("the database has no current index build")
                if state["build"] != row[0]:
                    state["model"] = build_model(conn)
                    state["build"] = row[0]
        except ModelUnavailable:
            raise
        except Exception as exc:                                      # connection, authentication, missing table
            raise ModelUnavailable(f"{type(exc).__name__}: {exc}") from exc
        return state["model"]

    return load
