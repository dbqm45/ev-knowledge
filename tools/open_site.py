#!/usr/bin/env python3
"""Generuje przeglądarkę wiedzy (site/ev-intelligence.html) i otwiera ją w domyślnej przeglądarce.

  python3 tools/open_site.py            # wygeneruj i otwórz
  python3 tools/open_site.py --no-open  # tylko wygeneruj
"""
from __future__ import annotations

import argparse
import sys
import webbrowser
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import render_site  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--no-open", action="store_true", help="nie otwieraj przeglądarki")
    a = ap.parse_args(argv)
    code = render_site.main([])
    if code == 0 and not a.no_open:
        webbrowser.open(render_site.DEFAULT_OUT.resolve().as_uri())
    return code


if __name__ == "__main__":
    for _stream in (sys.stdin, sys.stdout, sys.stderr):
        if _stream is not None and hasattr(_stream, "reconfigure"):
            _stream.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())