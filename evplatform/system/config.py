"""Configuration files into a flat list of keys with redacted values (plan F7-04).

Formats: JSON, YAML, TOML, `.env`, `.properties` and INI. Every value passes the masker of `evplatform/privacy/masking.py`
(which needs a key per environment: there is no default), and on top of it a value is removed when:
- its key ends with a word that names a secret in configuration (`db_password`, `jwt_secret`, `stripe_api_key`, ...),
- it is a URL or connection string with a password in it (`postgres://user:pass@host`): only the password is removed.
The keys stay, so the catalog shows which settings exist; a removed value is `[REDACTED:secret]`.
"""
from __future__ import annotations

import configparser
import json
import re
import tomllib
from pathlib import Path
from typing import Any

import yaml

from evplatform.privacy.masking import Masker

SECRET_SUFFIXES = ("password", "passwd", "pwd", "secret", "token", "apikey", "privatekey", "secretkey", "accesskey",
                   "credential", "credentials", "connectionstring", "dsn", "signingkey", "encryptionkey", "passphrase")
URL_PASSWORD = re.compile(r"(?i)\b([a-z][a-z0-9+.-]*://[^\s:/@]+:)([^\s@/]+)(@)")
CONN_PASSWORD = re.compile(r"(?i)\b(password|pwd)\s*=\s*([^;\s]+)")
FORMATS = {".json": "json", ".yaml": "yaml", ".yml": "yaml", ".toml": "toml", ".env": "env", ".properties": "properties",
           ".ini": "ini", ".cfg": "ini", ".conf": "ini"}


def _norm(key: str) -> str:
    return re.sub(r"[^a-z0-9]", "", key.lower())


def format_of(path: Path) -> str | None:
    if path.name == ".env" or path.name.startswith(".env."):
        return "env"
    return FORMATS.get(path.suffix.lower())


def _env(text: str) -> dict:
    out = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        line = re.sub(r"^export\s+", "", line)
        if "=" not in line:
            continue
        k, v = line.split("=", 1)
        v = v.strip()
        if len(v) >= 2 and v[0] == v[-1] and v[0] in "'\"":
            v = v[1:-1]
        out[k.strip()] = v
    return out


def _properties(text: str) -> dict:
    out = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line[0] in "#!":
            continue
        m = re.match(r"([^=:\s]+)\s*[=:\s]\s*(.*)$", line)
        if m:
            out[m.group(1)] = m.group(2)
    return out


def _ini(text: str) -> dict:
    cp = configparser.ConfigParser(interpolation=None)
    cp.read_string(text)
    out: dict[str, Any] = {k: v for k, v in cp.defaults().items()}
    for s in cp.sections():
        out[s] = {k: v for k, v in cp.items(s, raw=True) if k not in cp.defaults() or cp.defaults()[k] != v}
    return out


def load(text: str, fmt: str) -> Any:
    if fmt == "json":
        return json.loads(text)
    if fmt == "yaml":
        return yaml.safe_load(text)
    if fmt == "toml":
        return tomllib.loads(text)
    if fmt == "env":
        return _env(text)
    if fmt == "properties":
        return _properties(text)
    if fmt == "ini":
        return _ini(text)
    raise ValueError(f"unknown configuration format {fmt!r}")


def _flatten(node: Any, prefix: str = "") -> list[tuple[str, str, Any]]:
    """(path, last key, value) of every leaf."""
    if isinstance(node, dict):
        out = []
        for k, v in node.items():
            out += _flatten(v, f"{prefix}.{k}" if prefix else str(k)) if isinstance(v, (dict, list)) and v else \
                [(f"{prefix}.{k}" if prefix else str(k), str(k), v)]
        return out
    if isinstance(node, list):
        out = []
        for i, v in enumerate(node):
            last = prefix.rsplit(".", 1)[-1]
            out += _flatten(v, f"{prefix}[{i}]") if isinstance(v, (dict, list)) and v else [(f"{prefix}[{i}]", last, v)]
        return out
    return [(prefix, prefix.rsplit(".", 1)[-1], node)]


def _kind(v: Any) -> str:
    return {bool: "boolean", int: "number", float: "number", str: "string", type(None): "null"}.get(type(v), "other") \
        if not isinstance(v, (list, dict)) else ("list" if isinstance(v, list) else "object")


def redact(entries: list[tuple[str, str, Any]], masker: Masker) -> tuple[list[dict], int]:
    out, removed = [], 0
    for path, last, value in entries:
        kind = _kind(value)
        if _norm(last).endswith(SECRET_SUFFIXES) and value not in (None, "", [], {}):
            new: Any = "[REDACTED:secret]"
        else:
            new = value
            if isinstance(new, str):          # before the masker, whose e-mail pattern would take `pass@host`
                new = URL_PASSWORD.sub(r"\1[REDACTED:secret]\3", new)
                new = CONN_PASSWORD.sub(lambda m: m.group(1) + "=[REDACTED:secret]", new)
            new = masker.mask(new, last)
        if new != value:
            removed += 1
        out.append({"key": path, "kind": kind, "value": new})
    return out, removed


def parse(text: str, fmt: str, masker: Masker) -> dict:
    """{"format", "entries": [{"key", "kind", "value"}], "redacted": n} of one configuration text."""
    entries, removed = redact(_flatten(load(text, fmt)), masker)
    return {"format": fmt, "entries": entries, "redacted": removed}


def parse_file(path: Path, masker: Masker) -> dict:
    fmt = format_of(path)
    if fmt is None:
        raise ValueError(f"{path.name}: unknown configuration format")
    return {"file": path.name, **parse(path.read_text(encoding="utf-8"), fmt, masker)}
