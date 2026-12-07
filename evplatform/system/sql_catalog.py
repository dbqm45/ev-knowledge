"""A catalog of tables and columns from SQL migrations applied in order (plan F7-04).

Covers the DDL a migration usually holds: CREATE / ALTER / DROP TABLE, CREATE INDEX, CREATE TYPE ... AS ENUM, CREATE
SCHEMA. Statements that carry records (INSERT, UPDATE, DELETE, COPY) are counted and skipped, their values are never
read into the result. A statement the reader does not understand is listed as a warning with its file and number, not
guessed. Names are compared as PostgreSQL does: unquoted names fold to lower case, quoted names keep their case.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Iterable

DATA = ("insert", "update", "delete", "copy", "merge", "truncate")
IGNORED = ("comment", "grant", "revoke", "set", "begin", "commit", "create extension", "create function",
           "create or replace function", "create trigger", "create constraint trigger", "create view", "create or replace view", "create sequence",
           "alter sequence", "create policy", "alter default privileges", "create role", "do", "select",
           "drop index", "drop function", "drop view", "drop trigger", "alter type", "drop type", "alter schema")
CONSTRAINT_WORDS = ("constraint", "primary", "foreign", "unique", "check", "exclude")
NAME = r'(?:"[^"]+"|[A-Za-z_][\w$]*)'
QNAME = rf"{NAME}(?:\s*\.\s*{NAME})?"


def split_statements(text: str) -> list[str]:
    """Statements of a script without comments; `;` inside quotes, dollar quotes and comments does not split."""
    out, buf, i, n = [], [], 0, len(text)
    while i < n:
        c = text[i]
        if text.startswith("--", i):
            j = text.find("\n", i)
            i = n if j < 0 else j
            continue
        if text.startswith("/*", i):
            j = text.find("*/", i + 2)
            i = n if j < 0 else j + 2
            buf.append(" ")
            continue
        if c in "'\"":
            j = i + 1
            while j < n:
                if text[j] == c and text.startswith(c * 2, j):
                    j += 2
                    continue
                if text[j] == c:
                    break
                j += 1
            buf.append(text[i:j + 1])
            i = j + 1
            continue
        m = re.match(r"\$[A-Za-z_]*\$", text[i:]) if c == "$" else None
        if m:
            tag = m.group(0)
            j = text.find(tag, i + len(tag))
            j = n if j < 0 else j + len(tag)
            buf.append(text[i:j])
            i = j
            continue
        if c == ";":
            out.append("".join(buf).strip())
            buf = []
        else:
            buf.append(c)
        i += 1
    out.append("".join(buf).strip())
    return [s for s in out if s]


def ident(name: str) -> str:
    name = name.strip()
    return name[1:-1].replace('""', '"') if name.startswith('"') else name.lower()


def qualified(name: str) -> str:
    parts = re.findall(NAME, name)
    return ".".join(ident(p) for p in parts)


def split_top(body: str, sep: str = ",") -> list[str]:
    """Splits on `sep` outside parentheses and quotes."""
    parts, depth, buf, quote = [], 0, [], None
    for c in body:
        if quote:
            buf.append(c)
            if c == quote:
                quote = None
            continue
        if c in "'\"":
            quote = c
        elif c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
        if c == sep and depth == 0:
            parts.append("".join(buf).strip())
            buf = []
        else:
            buf.append(c)
    parts.append("".join(buf).strip())
    return [p for p in parts if p]


def _paren(text: str, start: int) -> tuple[str, int]:
    """The text inside the parentheses that open at `start`, and the index after them."""
    depth, quote = 0, None
    for i in range(start, len(text)):
        c = text[i]
        if quote:
            if c == quote:
                quote = None
            continue
        if c in "'\"":
            quote = c
        elif c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                return text[start + 1:i], i + 1
    raise ValueError("unbalanced parentheses")


def _names(text: str) -> list[str]:
    return [ident(x) for x in re.findall(NAME, text)]


class Catalog:
    def __init__(self) -> None:
        self.tables: dict[str, dict] = {}
        self.enums: dict[str, list[str]] = {}
        self.schemas: set[str] = set()
        self.warnings: list[dict] = []
        self.data_statements = 0
        self.statements = 0

    # -- columns and constraints ------------------------------------------------------------------------------------
    def _column(self, table: dict, text: str) -> None:
        m = re.match(rf"\s*({NAME})\s+(.*)$", text, re.S)
        if not m:
            raise ValueError(f"cannot read the column definition {text[:40]!r}")
        name, rest = ident(m.group(1)), m.group(2)
        words = re.split(r"\s+(?=(?:NOT\s+NULL|NULL|DEFAULT|PRIMARY|REFERENCES|UNIQUE|CHECK|CONSTRAINT|GENERATED|COLLATE)\b)",
                         rest, maxsplit=1, flags=re.I)
        col = {"name": name, "type": re.sub(r"\s+", " ", words[0].strip()).lower(), "nullable": True,
               "primary_key": False, "has_default": False, "references": None}
        tail = rest[len(words[0]):]
        if re.search(r"\bNOT\s+NULL\b", tail, re.I):
            col["nullable"] = False
        if re.search(r"\bPRIMARY\s+KEY\b", tail, re.I):
            col["primary_key"], col["nullable"] = True, False
            table["primary_key"] = [name]
        if re.search(r"\b(DEFAULT|GENERATED)\b", tail, re.I) or re.search(r"serial\b", col["type"]):
            col["has_default"] = True
        ref = re.search(rf"\bREFERENCES\s+({QNAME})\s*(\(([^)]*)\))?", tail, re.I)
        if ref:
            col["references"] = {"table": qualified(ref.group(1)), "columns": _names(ref.group(3) or "")}
        table["columns"] = [c for c in table["columns"] if c["name"] != name] + [col]

    def _constraint(self, table: dict, text: str) -> None:
        body = re.sub(rf"^\s*CONSTRAINT\s+{NAME}\s+", "", text, flags=re.I)
        pk = re.match(r"PRIMARY\s+KEY\s*\(([^)]*)\)", body, re.I)
        if pk:
            table["primary_key"] = _names(pk.group(1))
            for c in table["columns"]:
                if c["name"] in table["primary_key"]:
                    c["primary_key"], c["nullable"] = True, False
            return
        fk = re.match(rf"FOREIGN\s+KEY\s*\(([^)]*)\)\s*REFERENCES\s+({QNAME})\s*(\(([^)]*)\))?", body, re.I)
        if fk:
            table["foreign_keys"].append({"columns": _names(fk.group(1)), "table": qualified(fk.group(2)),
                                          "ref_columns": _names(fk.group(4) or "")})
            return
        uq = re.match(r"UNIQUE\s*\(([^)]*)\)", body, re.I)
        if uq:
            table["unique"].append(_names(uq.group(1)))
        # CHECK and EXCLUDE describe allowed values; they are DDL, the catalog keeps only that one exists
        elif re.match(r"(CHECK|EXCLUDE)\b", body, re.I):
            table["checks"] += 1

    # -- statements --------------------------------------------------------------------------------------------------
    def apply(self, stmt: str) -> None:
        low = re.sub(r"\s+", " ", stmt.strip().lower())
        self.statements += 1
        if low.split(" ", 1)[0] in DATA or low.startswith("with "):
            self.data_statements += 1
            return
        m = re.match(rf"create\s+(?:(?:global\s+|local\s+)?(?:temp|temporary|unlogged)\s+)?table\s+(?:if\s+not\s+exists\s+)?({QNAME})\s*\(",
                     stmt, re.I | re.S)
        if m:
            name = qualified(m.group(1))
            body, _ = _paren(stmt, m.end() - 1)
            table = {"columns": [], "primary_key": [], "foreign_keys": [], "unique": [], "checks": 0, "indexes": []}
            for part in split_top(body):
                if part.split(None, 1)[0].lower() in CONSTRAINT_WORDS:
                    self._constraint(table, part)
                elif part.split(None, 1)[0].lower() == "like":
                    raise ValueError("CREATE TABLE ... LIKE is not read")
                else:
                    self._column(table, part)
            if re.search(r"\)\s*(INHERITS|PARTITION\s+OF)\b", stmt[m.end():], re.I) or re.search(r"\bPARTITION\s+OF\b", stmt, re.I):
                self.warnings.append({"reason": f"{name}: inherited or partition columns are not added"})
            self.tables[name] = table
            return
        m = re.match(rf"alter\s+table\s+(?:if\s+exists\s+)?(?:only\s+)?({QNAME})\s+(.*)$", stmt, re.I | re.S)
        if m:
            self._alter(qualified(m.group(1)), m.group(2))
            return
        m = re.match(rf"drop\s+table\s+(?:if\s+exists\s+)?(.*?)(?:\s+(?:cascade|restrict))?\s*$", stmt, re.I | re.S)
        if m:
            for n in split_top(m.group(1)):
                self.tables.pop(qualified(n), None)
            return
        m = re.match(rf"create\s+(unique\s+)?index\s+(?:concurrently\s+)?(?:if\s+not\s+exists\s+)?({NAME})?\s*on\s+(?:only\s+)?({QNAME})"
                     r"\s*(?:using\s+\w+\s*)?\(", stmt, re.I | re.S)
        if m:
            name = qualified(m.group(3))
            cols, _ = _paren(stmt, m.end() - 1)
            if name not in self.tables:
                raise ValueError(f"index on an unknown table {name}")
            self.tables[name]["indexes"].append({"name": ident(m.group(2)) if m.group(2) else None,
                                                 "unique": bool(m.group(1)),
                                                 "columns": [re.sub(r"\s+", " ", c) for c in split_top(cols)]})
            return
        m = re.match(rf"create\s+type\s+({QNAME})\s+as\s+enum\s*\(", stmt, re.I)
        if m:
            labels, _ = _paren(stmt, m.end() - 1)
            self.enums[qualified(m.group(1))] = [x.strip()[1:-1].replace("''", "'") for x in split_top(labels)]
            return
        m = re.match(rf"create\s+schema\s+(?:if\s+not\s+exists\s+)?({NAME})", stmt, re.I)
        if m:
            self.schemas.add(ident(m.group(1)))
            return
        if any(low.startswith(w) for w in IGNORED):
            return
        raise ValueError(f"statement not read: {low[:40]!r}")

    def _alter(self, name: str, actions: str) -> None:
        m = re.match(rf"rename\s+to\s+({NAME})\s*$", actions, re.I)
        if m:
            schema = name.rsplit(".", 1)[0] + "." if "." in name else ""
            self.tables[schema + ident(m.group(1))] = self._table(name)
            del self.tables[name]
            return
        table = self._table(name)
        for act in split_top(actions):
            a = act.strip()
            if (m := re.match(r"add\s+(constraint\b.*|primary\s+key.*|foreign\s+key.*|unique\s*\(.*|check\b.*)$", a, re.I | re.S)):
                self._constraint(table, m.group(1))
            elif (m := re.match(r"add\s+(?:column\s+)?(?:if\s+not\s+exists\s+)?(.*)$", a, re.I | re.S)):
                self._column(table, m.group(1))
            elif (m := re.match(rf"drop\s+(?:column\s+)?(?:if\s+exists\s+)?({NAME})(?:\s+(?:cascade|restrict))?\s*$", a, re.I)) \
                    and not re.match(r"drop\s+constraint\b", a, re.I):
                col = ident(m.group(1))
                table["columns"] = [c for c in table["columns"] if c["name"] != col]
            elif (m := re.match(rf"rename\s+(?:column\s+)?({NAME})\s+to\s+({NAME})\s*$", a, re.I)):
                for c in table["columns"]:
                    if c["name"] == ident(m.group(1)):
                        c["name"] = ident(m.group(2))
            elif (m := re.match(rf"alter\s+(?:column\s+)?({NAME})\s+(.*)$", a, re.I | re.S)):
                col = next((c for c in table["columns"] if c["name"] == ident(m.group(1))), None)
                if col is None:
                    raise ValueError(f"{name}: unknown column {m.group(1)}")
                what = m.group(2)
                if (t := re.match(r"(?:set\s+data\s+)?type\s+(.*?)(?:\s+using\b.*)?$", what, re.I | re.S)):
                    col["type"] = re.sub(r"\s+", " ", t.group(1).strip()).lower()
                elif re.match(r"set\s+not\s+null", what, re.I):
                    col["nullable"] = False
                elif re.match(r"drop\s+not\s+null", what, re.I):
                    col["nullable"] = True
                elif re.match(r"set\s+default", what, re.I):
                    col["has_default"] = True
                elif re.match(r"drop\s+default", what, re.I):
                    col["has_default"] = False
            elif re.match(r"(drop\s+constraint|enable|disable|force|no\s+force|owner|set|reset|validate|cluster|replica)\b", a, re.I):
                continue
            else:
                raise ValueError(f"{name}: ALTER action not read: {a[:40]!r}")

    def _table(self, name: str) -> dict:
        if name not in self.tables:
            raise ValueError(f"unknown table {name}")
        return self.tables[name]

    def as_dict(self) -> dict:
        return {"tables": {k: self.tables[k] for k in sorted(self.tables)}, "enums": dict(sorted(self.enums.items())),
                "schemas": sorted(self.schemas), "statements": self.statements,
                "data_statements_skipped": self.data_statements, "warnings": self.warnings}


def build(files: Iterable[Path]) -> dict:
    """Applies the migrations in the given order (sort them first, by the migration tool's rule)."""
    cat = Catalog()
    for f in files:
        for i, stmt in enumerate(split_statements(Path(f).read_text(encoding="utf-8")), 1):
            try:
                cat.apply(stmt)
            except ValueError as exc:
                cat.warnings.append({"file": Path(f).name, "statement": i, "reason": str(exc)})
    return cat.as_dict()
