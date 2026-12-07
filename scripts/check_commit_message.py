#!/usr/bin/env python3
"""Sprawdza wiadomość commita lub tytuł PR wg Conventional Commits (docs/RELEASING.md).

  python3 scripts/check_commit_message.py "feat(ocpi): add OICP 2.3 reference"   # tytuł
  python3 scripts/check_commit_message.py --file .git/COMMIT_EDITMSG                         # hook commit-msg
  python3 scripts/check_commit_message.py --range origin/main..HEAD                          # CI: każdy commit zakresu
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import conventional as cc  # noqa: E402


def check_range(rev_range: str) -> int:
    """Sprawdza każdy commit zakresu git (np. `base..head`); commity scalające z GitHuba przechodzą (GENERATED)."""
    shas = subprocess.run(["git", "rev-list", "--reverse", rev_range], capture_output=True, text=True, check=True).stdout.split()
    bad = 0
    for sha in shas:
        message = subprocess.run(["git", "log", "-1", "--format=%B", sha], capture_output=True, text=True, encoding="utf-8",
                                 check=True).stdout
        problems = cc.lint_message(message)
        if problems:
            bad += 1
            print(f"✗ {sha[:12]} {cc.first_line(cc.clean(message))}\n" + "\n".join(f"  - {p}" for p in problems), file=sys.stderr)
    print(f"{len(shas) - bad}/{len(shas)} commitów zgodnych z Conventional Commits ({rev_range})")
    return 1 if bad else 0


def main(argv: list[str]) -> int:
    if "--range" in argv:
        i = argv.index("--range")
        if i + 1 >= len(argv):
            print("✗ --range wymaga zakresu, np. origin/main..HEAD", file=sys.stderr)
            return 2
        return check_range(argv[i + 1])
    if "--file" in argv:
        i = argv.index("--file")
        message = Path(argv[i + 1]).read_text(encoding="utf-8") if i + 1 < len(argv) else ""
    else:
        message = " ".join(argv)
    problems = cc.lint_message(message)
    if problems:
        print("✗ To nie jest Conventional Commit:\n" + "\n".join(f"  - {p}" for p in problems), file=sys.stderr)
        print(f"\n  Format: <typ>(<zakres>)!: <opis>   typy: {', '.join(cc.TYPES)}", file=sys.stderr)
        print("  Przykład: feat(ocpi): add OICP 2.3 reference   (docs/RELEASING.md)",
              file=sys.stderr)
        return 1
    print("✓ Conventional Commit")
    return 0


if __name__ == "__main__":
    import sys as _sys
    for _stream in (_sys.stdin, _sys.stdout, _sys.stderr):   # Windows: konsola/rura bywa w cp125x, a narzędzia mówią UTF-8
        if _stream is not None and hasattr(_stream, "reconfigure"):
            _stream.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main(sys.argv[1:]))
