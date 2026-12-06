#!/usr/bin/env python3
"""Uruchamia aplikację lokalnie (strona wiedzy i MCP pod jednym adresem) i otwiera ją w przeglądarce. Ctrl+C kończy.

  python3 tools/run_app.py [--port 8765] [--no-open]
Strona: http://127.0.0.1:<port>/   MCP: http://127.0.0.1:<port>/mcp
Serwer działa w tym samym procesie (bez podprocesów i bez zapytań HTTP); nasłuchuje tylko na 127.0.0.1.
"""
from __future__ import annotations

import argparse
import sys
import threading
import time
import webbrowser
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))


def port_arg(value: str) -> int:
    port = int(value)
    if not 1024 <= port <= 65535:
        raise argparse.ArgumentTypeError("port musi być liczbą od 1024 do 65535")
    return port


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--port", type=port_arg, default=8765)
    ap.add_argument("--no-open", action="store_true")
    a = ap.parse_args(argv)
    import uvicorn
    import ev_kb_mcp
    host = "127.0.0.1"                       # stały adres: lokalna aplikacja bez tokenu nie wychodzi poza ten komputer
    server = uvicorn.Server(uvicorn.Config(ev_kb_mcp.http_app(None, host), host=host, port=a.port, log_level="info"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    end = time.time() + 60
    while not server.started and thread.is_alive() and time.time() < end:
        time.sleep(0.2)
    if not server.started:
        print("Serwer nie wystartował (zajęty port? użyj --port).", file=sys.stderr)
        return 1
    url = f"http://{host}:{a.port}"
    print(f"EV Intelligence: {url}/   MCP: {url}/mcp   (Ctrl+C kończy)")
    if not a.no_open:
        webbrowser.open(url + "/")
    try:
        while thread.is_alive():
            thread.join(0.5)
    except KeyboardInterrupt:
        pass
    finally:
        server.should_exit = True
        thread.join(5)
    return 0


if __name__ == "__main__":
    for _s in (sys.stdin, sys.stdout, sys.stderr):
        if _s is not None and hasattr(_s, "reconfigure"):
            _s.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())