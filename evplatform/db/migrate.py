"""Plain SQL migrations for the EV Intelligence database (docs/specs/02-database-design.md, section 10).

The migrations are numbered `.sql` files in `migrations/`. They are applied in order, each in one transaction, and
recorded in `public.schema_migrations` with a checksum. A change to an applied file is an error: a change is a new
migration (expand, migrate, contract). Optional migrations (`0090_optional_vector.sql`) run only with `--vector`.

Usage:
    EV_DB_URL=postgresql://user:password@host:5432/ev_intelligence python -m evplatform.db.migrate [--vector] [--dry-run]

Plain SQL was chosen over Alembic to avoid an ORM dependency for a schema that is DDL only. Alembic can still be
adopted later: its revisions could execute these files unchanged.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path

MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"
NAME = re.compile(r"^(\d{4})_([a-z0-9_]+)\.sql$")
OPTIONAL_MARKERS = ("optional_vector",)
LOCK_KEY = 727274          # advisory lock: two runners must not migrate at the same time


class MigrationError(RuntimeError):
    pass


@dataclass(frozen=True)
class Migration:
    version: str            # file name without the extension, e.g. "0002_source"
    path: Path
    optional: bool

    @property
    def sql(self) -> str:
        return self.path.read_text(encoding="utf-8")

    @property
    def checksum(self) -> str:
        return checksum_of(self.path.read_bytes())


def checksum_of(data: bytes) -> str:
    """SHA-256 of the file with normalized line endings, so Windows and Linux checkouts agree."""
    return hashlib.sha256(data.replace(b"\r\n", b"\n")).hexdigest()


def discover(directory: Path = MIGRATIONS_DIR) -> list[Migration]:
    found = []
    seen: set[str] = set()
    for path in sorted(directory.glob("*.sql")):
        m = NAME.match(path.name)
        if not m:
            raise MigrationError(f"{path.name}: the name must look like 0001_name.sql")
        if m.group(1) in seen:
            raise MigrationError(f"{path.name}: duplicate number {m.group(1)}")
        seen.add(m.group(1))
        found.append(Migration(path.stem, path, any(x in path.stem for x in OPTIONAL_MARKERS)))
    return found


def migrate(url: str, *, with_vector: bool = False, dry_run: bool = False,
            directory: Path = MIGRATIONS_DIR) -> list[str]:
    """Applies the pending migrations and returns the versions that were (or, with `dry_run`, would be) applied."""
    import psycopg

    todo = [m for m in discover(directory) if with_vector or not m.optional]
    applied_now: list[str] = []
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute("SELECT pg_advisory_lock(%s)", (LOCK_KEY,))
        try:
            conn.execute("CREATE TABLE IF NOT EXISTS public.schema_migrations ("
                         "version text PRIMARY KEY, checksum text NOT NULL, applied_at timestamptz NOT NULL DEFAULT now())")
            done = dict(conn.execute("SELECT version, checksum FROM public.schema_migrations").fetchall())
            for m in todo:
                if m.version in done:
                    if done[m.version] != m.checksum:
                        raise MigrationError(f"{m.version}: the file changed after it was applied; add a new migration")
                    continue
                applied_now.append(m.version)
                if dry_run:
                    continue
                with conn.transaction():
                    conn.execute(m.sql)
                    conn.execute("INSERT INTO public.schema_migrations (version, checksum) VALUES (%s, %s)",
                                 (m.version, m.checksum))
        finally:
            conn.execute("SELECT pg_advisory_unlock(%s)", (LOCK_KEY,))
    return applied_now


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Apply the EV Intelligence database migrations.")
    ap.add_argument("--url", default=os.environ.get("EV_DB_URL"), help="database URL (default: $EV_DB_URL)")
    ap.add_argument("--vector", action="store_true", help="also apply the optional pgvector migration")
    ap.add_argument("--dry-run", action="store_true", help="list the pending migrations without applying them")
    args = ap.parse_args(argv)
    if not args.url:
        print("No database URL: set EV_DB_URL or pass --url.", file=sys.stderr)
        return 2
    try:
        applied = migrate(args.url, with_vector=args.vector, dry_run=args.dry_run)
    except MigrationError as e:
        print(f"Migration error: {e}", file=sys.stderr)
        return 1
    verb = "Would apply" if args.dry_run else "Applied"
    print(f"{verb}: {', '.join(applied) if applied else 'nothing (up to date)'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
