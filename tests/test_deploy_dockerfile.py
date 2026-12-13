"""The server image (deploy/Dockerfile) must contain every module its tools import and every data file they read.

Modules: the server imports helper modules from tools/ and the evplatform package, some of them only inside a tool
call, so a missing one breaks the image at start or at the first call of that tool. Data files: the tools locate them
with `Path(__file__)` (e.g. `ev_kb.GLOSSARY_FILE`, `render_site.FONT_DIR`) and quietly degrade when one is missing, so
a forgotten COPY line shows up only as worse behaviour in the image.
"""
from __future__ import annotations

import ast
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCKERFILE = ROOT / "deploy" / "Dockerfile"
# The modules the image runs (ev_kb_mcp is its CMD); everything they import is followed from here.
ENTRY_MODULES = ("ev_kb", "ev_kb_mcp", "ev_web", "render_site")
PACKAGE = "evplatform"

# Path(__file__).with_name("x") / Path(__file__).resolve().with_name("x")
_WITH_NAME = re.compile(r'Path\(__file__\)(?:\.resolve\(\))?\.with_name\(\s*"([^"]+)"\s*\)')
# Path(__file__).parent / "x" / Path(__file__).resolve().parent / "x" (one level: a file or folder inside tools/)
_PARENT = re.compile(r'Path\(__file__\)(?:\.resolve\(\))?\.parent\s*/\s*"([^"]+)"')


def _imports(path: Path) -> set[str]:
    """Top-level names of the absolute imports in a file, including those inside functions."""
    tree = ast.parse(path.read_text(encoding="utf-8-sig"))  # utf-8-sig: some files start with a BOM
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            names.add(node.module.split(".")[0])
    return names


def imported_modules() -> tuple[dict[str, str], bool]:
    """tools/ modules reachable from ENTRY_MODULES, mapped to the module that first imports them, and whether the
    evplatform package is reached (when it is, the tools/ modules any of its files import are followed too)."""
    local = {p.stem for p in (ROOT / "tools").glob("*.py")}
    found = {m: "(entry)" for m in ENTRY_MODULES}
    todo = list(ENTRY_MODULES)
    package_seen = False
    while todo:
        mod = todo.pop()
        names = _imports(ROOT / "tools" / f"{mod}.py")
        if PACKAGE in names and not package_seen:
            package_seen = True
            for f in sorted((ROOT / PACKAGE).rglob("*.py")):
                for name in _imports(f) & local:
                    if name not in found:
                        found[name] = str(f.relative_to(ROOT))
                        todo.append(name)
        for name in names & local:
            if name not in found:
                found[name] = f"tools/{mod}.py"
                todo.append(name)
    return found, package_seen


def runtime_files() -> dict[str, str]:
    """Paths relative to the repository root of tools/ data files the modules read, mapped to the module reading them."""
    found: dict[str, str] = {}
    for mod in imported_modules()[0]:
        mod = f"{mod}.py"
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


class DockerfileModulesTest(unittest.TestCase):
    def test_scan_follows_imports(self) -> None:
        # Guard against a scan that stops early: ev_answer is imported by ev_kb_mcp at module level,
        # schema_check only by evplatform/audit/rules.py.
        modules, package_seen = imported_modules()
        self.assertTrue(package_seen)
        self.assertIn("ev_answer", modules)
        self.assertIn("schema_check", modules)

    def test_imported_modules_are_copied_into_image(self) -> None:
        pairs = copied_paths()
        for mod, importer in sorted(imported_modules()[0].items()):
            with self.subTest(module=mod):
                self.assertTrue(in_image(f"tools/{mod}.py", pairs),
                                f"{importer} imports {mod}, but deploy/Dockerfile does not copy tools/{mod}.py")

    def test_package_is_copied_into_image(self) -> None:
        if not imported_modules()[1]:
            self.skipTest(f"no copied tool imports {PACKAGE}")
        self.assertTrue(in_image(PACKAGE, copied_paths()),
                        f"the tools import {PACKAGE}, but deploy/Dockerfile does not copy {PACKAGE}/ to /app/{PACKAGE}/")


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
