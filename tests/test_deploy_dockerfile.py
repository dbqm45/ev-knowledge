"""The server image (deploy/Dockerfile) must contain the data files its tools read next to themselves.

The tools locate these files with `Path(__file__)` (e.g. `ev_kb.GLOSSARY_FILE`, `render_site.FONT_DIR`) and quietly
degrade when one is missing, so a forgotten COPY line shows up only as worse behaviour in the image.
"""
from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCKERFILE = ROOT / "deploy" / "Dockerfile"
# The modules the image runs whose run-time data files are checked here.
MODULES = ("ev_kb.py", "ev_kb_mcp.py", "ev_web.py", "render_site.py")

# Path(__file__).with_name("x") / Path(__file__).resolve().with_name("x")
_WITH_NAME = re.compile(r'Path\(__file__\)(?:\.resolve\(\))?\.with_name\(\s*"([^"]+)"\s*\)')
# Path(__file__).parent / "x" / Path(__file__).resolve().parent / "x" (one level: a file or folder inside tools/)
_PARENT = re.compile(r'Path\(__file__\)(?:\.resolve\(\))?\.parent\s*/\s*"([^"]+)"')


def runtime_files() -> dict[str, str]:
    """Paths relative to the repository root of tools/ data files the modules read, mapped to the module reading them."""
    found: dict[str, str] = {}
    for mod in MODULES:
        text = (ROOT / "tools" / mod).read_text(encoding="utf-8")
        for rx in (_WITH_NAME, _PARENT):
            for name in rx.findall(text):
                found[f"tools/{name}"] = mod
    return found


def copied_paths() -> list[tuple[str, str]]:
    """(source, destination) pairs of every COPY instruction, with line continuations joined."""
    text = re.sub(r"\\\n", " ", DOCKERFILE.read_text(encoding="utf-8"))
    pairs = []
    for line in text.splitlines():
        parts = line.split()
        if not parts or parts[0].upper() != "COPY":
            continue
        args = [p for p in parts[1:] if not p.startswith("--")]
        *sources, dest = args
        pairs.extend((s.rstrip("/"), dest) for s in sources)
    return pairs


def in_image(path: str, pairs: list[tuple[str, str]]) -> bool:
    """True when `path` ends up at /app/<path>, copied itself or inside a copied folder (Docker COPY rules:
    a folder's contents go into the destination; a file goes into a destination ending in `/` under its own name)."""
    want = "/app/" + path
    for src, dest in pairs:
        if (ROOT / src).is_dir():
            if path == src or path.startswith(src + "/"):
                if dest.rstrip("/") + path[len(src):] == want:
                    return True
        elif path == src:
            target = dest + Path(src).name if dest.endswith("/") else dest
            if target == want:
                return True
    return False


class DockerfileRuntimeFilesTest(unittest.TestCase):
    def test_scan_finds_known_files(self) -> None:
        # Guard against the scan silently matching nothing (which would make the main test pass vacuously).
        found = runtime_files()
        self.assertIn("tools/search_glossary.yaml", found)
        self.assertIn("tools/fonts", found)

    def test_runtime_files_exist_in_repo(self) -> None:
        for path, mod in runtime_files().items():
            with self.subTest(path=path):
                self.assertTrue((ROOT / path).exists(), f"{mod} reads {path}, which is not in the repository")

    def test_runtime_files_are_copied_into_image(self) -> None:
        pairs = copied_paths()
        for path, mod in runtime_files().items():
            with self.subTest(path=path):
                self.assertTrue(in_image(path, pairs),
                                f"{mod} reads {path} at run time, but deploy/Dockerfile does not copy it to /app/{path}")


if __name__ == "__main__":
    unittest.main()
