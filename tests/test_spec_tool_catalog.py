"""Keeps the tool catalog of docs/specs/03-mcp-and-agent.md section 5 (plan F2-04) in step with tools/ev_kb_mcp.py
(stdlib unittest; reads the source text, so the MCP SDK is not needed).

- every tool the server registers has a row in the section of its group (tools/ev_servers.py, F5-00) whose phase
  starts with "now";
- every row of section 5 marked "now" names a tool the server registers;
- every registered tool carries the READ_ONLY annotations (no platform-state write exists yet);
- the tools the spec calls stdio only are the ones the server hides over HTTP.
"""
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import ev_servers  # noqa: E402

SERVER = ROOT / "tools" / "ev_kb_mcp.py"
SPEC = ROOT / "docs" / "specs" / "03-mcp-and-agent.md"


def registered_tools() -> dict[str, str]:
    """Tool name → decorator line, for every function decorated with @server.tool."""
    out: dict[str, str] = {}
    decorator = None
    for line in SERVER.read_text(encoding="utf-8").split("\n"):
        if line.startswith("@server.tool"):
            decorator = line
        m = re.match(r"def (ev_\w+)\(", line)
        if m and decorator is not None:
            out[m.group(1)] = decorator
            decorator = None
    return out


def catalog() -> dict[str, tuple[str, str]]:
    """Tool name → (server section, phase) from the tables of section 5."""
    out: dict[str, tuple[str, str]] = {}
    server = None
    for line in SPEC.read_text(encoding="utf-8").split("\n"):
        m = re.match(r"### 5\.\d `([\w-]+)`", line)
        if m:
            server = m.group(1)
        elif line.startswith("## ") and not line.startswith("## 5."):
            server = None
        if server and line.startswith("| `ev_"):
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            out[re.match(r"`(ev_[\w*]+)`", cells[0]).group(1)] = (server, cells[-1])
    return out


class ToolCatalog(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tools = registered_tools()
        cls.catalog = catalog()

    def test_every_registered_tool_is_in_the_catalog_as_now(self):
        self.assertGreater(len(self.tools), 10)
        wrong = {n: self.catalog.get(n) for n in self.tools
                 if self.catalog.get(n, ("", ""))[0] != ev_servers.group_of(n) or not self.catalog[n][1].startswith("now")}
        self.assertEqual(wrong, {})

    def test_every_tool_marked_now_exists(self):
        now = [n for n, (_, phase) in self.catalog.items() if phase.startswith("now")]
        self.assertEqual(sorted(n for n in now if n not in self.tools), [])

    def test_every_registered_tool_is_read_only(self):
        self.assertEqual(sorted(n for n, d in self.tools.items() if "annotations=READ_ONLY" not in d), [])

    def test_stdio_only_tools_match_the_server(self):
        text = SERVER.read_text(encoding="utf-8")
        m = re.search(r"LOCAL_ONLY_TOOLS\s*=\s*[\w(]*[\[{(]([^\]})]*)", text)
        self.assertIsNotNone(m, "LOCAL_ONLY_TOOLS not found")
        local = set(re.findall(r"\"(ev_\w+)\"", m.group(1)))
        spec_local = {n for n, (_, phase) in self.catalog.items() if "stdio only" in phase}
        self.assertEqual(spec_local, local)


class AdrIndex(unittest.TestCase):
    def test_index_lists_every_record_with_its_status(self):
        adr = ROOT / "docs" / "adr"
        index = (adr / "README.md").read_text(encoding="utf-8")
        files = sorted(p for p in adr.glob("[0-9][0-9][0-9][0-9]-*.md"))
        self.assertGreater(len(files), 0)
        for path in files:
            status = re.search(r"^- Status: (\w+)", path.read_text(encoding="utf-8"), re.M)
            self.assertIsNotNone(status, path.name)
            row = re.search(rf"^\| \[{path.name[:4]}\]\({re.escape(path.name)}\) \|.*\| (\w+) \|$", index, re.M)
            self.assertIsNotNone(row, f"{path.name} not in docs/adr/README.md")
            self.assertEqual(row.group(1), status.group(1), path.name)


if __name__ == "__main__":
    unittest.main()
