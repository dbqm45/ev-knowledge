#!/usr/bin/env python3
"""Secret scan of the tracked files (plan F2-13a, platform gate). Standard library only, no network.

  python3 scripts/secret_scan.py            # every file tracked by git
  python3 scripts/secret_scan.py FILE ...   # only these files

Looks for credential shapes that must never be committed: private key blocks, AWS access key ids, GitHub and Slack
tokens, Anthropic and OpenAI style API keys, and URLs with a password in them. A line that has the marker
`secret-scan: allow` is skipped (for test fixtures that need a fake value). Binary files and files above 2 MB are
skipped. The scan prints file, line and rule, never the matched value. Exit code: 0 clean, 1 findings.
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MAX_BYTES = 2_000_000
ALLOW = "secret-scan: allow"

RULES: list[tuple[str, re.Pattern[str]]] = [
    ("private key block", re.compile(r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |PGP |ENCRYPTED )?PRIVATE KEY(?: BLOCK)?-----")),
    ("AWS access key id", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("GitHub token", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{36,}\b|\bgithub_pat_[A-Za-z0-9_]{60,}\b")),
    ("Slack token", re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}\b")),
    ("Anthropic API key", re.compile(r"\bsk-ant-[A-Za-z0-9_-]{20,}\b")),
    ("OpenAI style API key", re.compile(r"\bsk-(?:proj-)?[A-Za-z0-9]{32,}\b")),
    ("password in URL", re.compile(r"\b[a-z][a-z0-9+.-]*://[^/\s:@'\"]+:([^/\s@'\"$<{]{3,})@([^\s/:'\"]+)", re.I)),
]
# Documented examples: a local or placeholder host, or a placeholder password, is not a credential.
PLACEHOLDER_HOSTS = {"localhost", "127.0.0.1", "host", "db", "postgres", "example.com", "example.org"}
PLACEHOLDER_PASSWORDS = {"password", "postgres", "local", "pass", "secret", "changeme", "example", "xxx"}


def tracked_files() -> list[Path]:
    out = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-z"], capture_output=True, check=True).stdout
    return [ROOT / p for p in out.decode("utf-8").split("\0") if p]


def scan_text(text: str) -> list[tuple[int, str]]:
    """(line number, rule name) for every finding."""
    found = []
    for n, line in enumerate(text.split("\n"), start=1):
        if ALLOW in line:
            continue
        for name, rx in RULES:
            m = rx.search(line)
            if not m:
                continue
            if name == "password in URL" and (m.group(2).lower() in PLACEHOLDER_HOSTS
                                              or m.group(1).lower() in PLACEHOLDER_PASSWORDS):
                continue
            found.append((n, name))
    return found


def scan_file(path: Path) -> list[tuple[int, str]]:
    try:
        if path.stat().st_size > MAX_BYTES:
            return []
        data = path.read_bytes()
    except OSError:
        return []
    if b"\0" in data[:8192]:
        return []
    return scan_text(data.decode("utf-8", errors="replace"))


def main(argv: list[str]) -> int:
    files = [Path(a).resolve() for a in argv] if argv else tracked_files()
    findings = 0
    for path in files:
        for line, rule in scan_file(path):
            findings += 1
            rel = path.relative_to(ROOT) if path.is_relative_to(ROOT) else path
            print(f"✗ {rel}:{line}: {rule}")
    print(f"secret scan: {len(files)} files, {findings} findings")
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
