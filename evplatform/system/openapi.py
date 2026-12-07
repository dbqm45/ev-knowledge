"""OpenAPI 3.x and Swagger 2.0 definitions into a list of endpoints and schema names (plan F7-04).

Only references inside the document (`#/...`) are followed; an external reference is listed as a warning and never
fetched. The result keeps names, locations, required flags, media types, response codes and schema names, which is what
a catalog of services needs; descriptions and examples are not kept.
"""
from __future__ import annotations

import json
from typing import Any

import yaml

METHODS = ("get", "put", "post", "delete", "options", "head", "patch", "trace")


def load(text: str) -> Any:
    """JSON or YAML text of a definition."""
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return yaml.safe_load(text)


def _ref_name(ref: str) -> str:
    return ref.rsplit("/", 1)[-1]


def _resolve(doc: dict, node: Any, warnings: list[str], where: str) -> Any:
    """One level of a local `$ref`; an external one is reported and left out."""
    if isinstance(node, dict) and isinstance(node.get("$ref"), str):
        ref = node["$ref"]
        if not ref.startswith("#/"):
            warnings.append(f"{where}: external reference {ref!r} not followed")
            return None
        cur: Any = doc
        for part in ref[2:].split("/"):
            part = part.replace("~1", "/").replace("~0", "~")
            if not isinstance(cur, dict) or part not in cur:
                warnings.append(f"{where}: reference {ref!r} does not resolve")
                return None
            cur = cur[part]
        return cur
    return node


def _schema_label(schema: Any) -> str | None:
    if not isinstance(schema, dict):
        return None
    if isinstance(schema.get("$ref"), str):
        return _ref_name(schema["$ref"])
    if schema.get("type") == "array":
        inner = _schema_label(schema.get("items"))
        return f"array[{inner}]" if inner else "array"
    for combo in ("oneOf", "anyOf", "allOf"):
        if isinstance(schema.get(combo), list):
            return f"{combo}[" + ", ".join(filter(None, (_schema_label(s) for s in schema[combo]))) + "]"
    return schema.get("type")


def _parameters(doc: dict, items: Any, warnings: list[str], where: str) -> dict[tuple[str, str], dict]:
    out: dict[tuple[str, str], dict] = {}
    for p in items if isinstance(items, list) else []:
        p = _resolve(doc, p, warnings, where)
        if not isinstance(p, dict) or "name" not in p or "in" not in p:
            continue
        out[(p["in"], p["name"])] = {"name": p["name"], "in": p["in"],
                                     "required": bool(p.get("required")) or p["in"] == "path",
                                     "schema": _schema_label(p.get("schema") if "schema" in p else {"type": p.get("type")})}
    return out


def parse(doc: Any) -> dict:
    """{"spec", "title", "version", "endpoints": [...], "schemas": [...], "warnings": [...]} of a parsed definition."""
    if not isinstance(doc, dict):
        raise ValueError("the definition is not an object")
    if str(doc.get("openapi", "")).startswith("3."):
        spec, v3 = f"openapi {doc['openapi']}", True
    elif str(doc.get("swagger", "")) == "2.0":
        spec, v3 = "swagger 2.0", False
    else:
        raise ValueError("neither OpenAPI 3.x nor Swagger 2.0 (no `openapi` or `swagger` field)")
    warnings: list[str] = []
    info = doc.get("info") if isinstance(doc.get("info"), dict) else {}
    global_security = bool(doc.get("security"))
    endpoints = []
    for path, item in sorted((doc.get("paths") or {}).items()):
        item = _resolve(doc, item, warnings, path)
        if not isinstance(item, dict):
            warnings.append(f"{path}: not a path item")
            continue
        shared = _parameters(doc, item.get("parameters"), warnings, path)
        for method in METHODS:
            op = item.get(method)
            if not isinstance(op, dict):
                continue
            where = f"{method.upper()} {path}"
            params = {**shared, **_parameters(doc, op.get("parameters"), warnings, where)}
            body = None
            if v3:
                rb = _resolve(doc, op.get("requestBody"), warnings, where)
                if isinstance(rb, dict):
                    body = {"required": bool(rb.get("required")),
                            "content": {m: _schema_label((c or {}).get("schema")) for m, c in sorted((rb.get("content") or {}).items())}}
            else:
                b = next((p for p in (op.get("parameters") or []) if isinstance(p, dict) and p.get("in") == "body"), None)
                if b:
                    body = {"required": bool(b.get("required")),
                            "content": {m: _schema_label(b.get("schema")) for m in (op.get("consumes") or doc.get("consumes") or ["application/json"])}}
                params = {k: v for k, v in params.items() if k[0] != "body"}
            for (where_in, name) in params:
                if where_in == "path" and "{" + name + "}" not in path:
                    warnings.append(f"{where}: path parameter {name!r} is not in the path")
            endpoints.append({
                "method": method.upper(), "path": path, "operation_id": op.get("operationId"),
                "tags": [t for t in op.get("tags") or [] if isinstance(t, str)],
                "deprecated": bool(op.get("deprecated")),
                "secured": bool(op["security"]) if "security" in op else global_security,
                "parameters": sorted(params.values(), key=lambda p: (p["in"], p["name"])),
                "request_body": body,
                "responses": sorted(str(c) for c in (op.get("responses") or {})),
            })
    raw = ((doc.get("components") or {}).get("schemas") if v3 else doc.get("definitions")) or {}
    schemas = []
    for name, s in sorted(raw.items()):
        s = s if isinstance(s, dict) else {}
        schemas.append({"name": name, "type": s.get("type"), "properties": sorted((s.get("properties") or {}).keys()),
                        "required": sorted(r for r in s.get("required") or [] if isinstance(r, str))})
    ids = [e["operation_id"] for e in endpoints if e["operation_id"]]
    for dup in sorted({i for i in ids if ids.count(i) > 1}):
        warnings.append(f"operationId {dup!r} is used more than once")
    return {"spec": spec, "title": info.get("title"), "version": info.get("version"),
            "endpoints": endpoints, "schemas": schemas, "warnings": warnings}
