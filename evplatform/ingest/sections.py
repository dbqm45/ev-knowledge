"""Section index of a document text, version diff and impact analysis (plan tasks F3-04, F3-05, F3-07).

Pure functions on the extracted text of a document (the same text `tools/ev_kb.py index` writes to `.cache/ev-kb/`).
Nothing here stores or returns document text: a section is a locator, a heading (document structure only) and a hash of
its normalized text, so a change can be detected and located, but the text cannot be reproduced (decision D-03).

Locators use the syntax of the source tags used in the knowledge base:
  numbered heading   §1.48        (also OCPI and OCPP 1.6 style "6.3. BootNotification.req")
  use case           B11          (OCPP 2.x: "B11 - Reset - Without Ongoing Transaction")
  requirement        B11.FR.06    (OCPP 2.x requirement tables)
A section spans from its anchor to the next anchor of any kind (flat spans), so the hash of a heading covers only its
own text and a change below it is reported at the lower locator.

OCPP 2.x part 2 restarts its chapter numbers in every functional block and in the areas after the blocks, so there a
numbered heading also gets a scoped locator, as in the source tags: "E §1.3" (block E), "Messages §1.6",
"Datatypes §2.10", "Enumerations §3.3", "Variables §2.7.4" and "General §2.1.2" (introduction before block A). The bare
"§1.3" stays as well for the first occurrence of the number, so older tags keep resolving.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from typing import Iterable

TOC_LINE = re.compile(r"(\.\s*){4,}|\s\d+\s*$")          # dot leaders of a table of contents, or a trailing page number
DOT_LEADERS = re.compile(r"(\. ?){4,}")
NOISE = (
    re.compile(r"^\s*OCPP\s+\d(\.\d+)*\s+Edition\s+\d+"),                # "OCPP 2.0.1 Edition 4 - © Open Charge Alliance 2025 375/491 ..."
    re.compile(r"^\s*Edition\s+\d+,\s+\d{4}-\d{2}-\d{2}"),               # "Edition 4, 2025-12-03   Messages, Datatypes ..."
    re.compile(r"^\s*(OCPI|OCPP)\s+\d(\.\d+)*\s*$"),                       # running header of OCPI and OCPP 1.6
    re.compile(r"^\s*Copyright\b.*Open Charge Alliance", re.I),
    re.compile(r"^\s*©?\s*Open Charge Alliance\b", re.I),
    re.compile(r"^\s*\d{1,4}\s*$"),                                        # lone page number
    re.compile(r"^\s*(Part\s+\d+\s*-\s*\S.*)?\s*\d+/\d+\s*$"),             # "12/491"
)
HEADING = re.compile(r"^\s*(\d{1,3}(?:\.\d{1,3})*)\.?\s+([A-Z0-9(][^\n]{1,110})$")
HEADING_LOWER = re.compile(r"^\s*(\d{1,3}(?:\.\d{1,3})+)\.\s+([a-z][^\n]{1,80})$")      # "17.7. number type"
USE_CASE = re.compile(r"^\s*([A-Z]\d{2})\s+-\s+(\S.{0,110})$")
REQUIREMENT = re.compile(r"^\s*([A-Z]\d{2}\.FR\.\d{2,3})\b")


@dataclass(frozen=True)
class Section:
    locator: str
    title: str | None          # heading text (structure of the document); none for requirement rows
    level: int
    line: int                  # first line of the anchor in the text (1-based)
    hash: str                  # SHA-256 of the normalized text of the span
    length: int                # number of normalized characters (a size hint, not the text)


@dataclass
class Diff:
    added: list[str]
    removed: list[str]
    changed: list[str]
    renumbered: list[tuple[str, str]]       # (old locator, new locator) with identical text
    unchanged: int

    def empty(self) -> bool:
        return not (self.added or self.removed or self.changed or self.renumbered)

    def as_dict(self) -> dict:
        return {"added": self.added, "removed": self.removed, "changed": self.changed,
                "renumbered": [list(p) for p in self.renumbered], "unchanged": self.unchanged,
                "note": "machine-generated: locators and hashes only"}


def is_noise(line: str) -> bool:
    return any(rx.search(line) for rx in NOISE)


def normalize(lines: Iterable[str]) -> str:
    kept = [ln for ln in lines if not is_noise(ln) and not DOT_LEADERS.search(ln)]
    return re.sub(r"\s+", " ", " ".join(kept)).strip()


MAX_TITLE = 200
_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f\u200b-\u200f\u202a-\u202e\u2060-\u2064\ufeff]")


def clean_title(title: str) -> str:
    """A heading as stored and shown: without control and invisible formatting characters, at most MAX_TITLE
    characters. Headings come from untrusted documents (F3-11); they are data, never instructions."""
    text = re.sub(r"\s+", " ", _CONTROL.sub(" ", title)).strip()
    return text if len(text) <= MAX_TITLE else text[:MAX_TITLE - 1].rstrip() + "…"


def _anchor(line: str) -> tuple[str, str | None, int] | None:
    if DOT_LEADERS.search(line):
        return None                                     # table of contents
    m = REQUIREMENT.match(line)
    if m:
        return m.group(1), None, 3
    m = USE_CASE.match(line)
    if m:
        return m.group(1), clean_title(m.group(2)), 2
    m = HEADING.match(line) or HEADING_LOWER.match(line)
    if m:
        num, title = m.group(1), m.group(2).strip()
        if re.search(r"\s{3,}", title):
            return None                                   # a table row, not a heading
        # A single number ("2. The station sends ...") with closing punctuation is a list sentence; a dotted
        # locator ("5.16.3. Setting a profile.") is a heading. Later duplicates of a locator are ignored anyway.
        if "." not in num and title.endswith((".", ":", ",", ";")) and not title.endswith((".req", ".conf")):
            return None
        return "§" + num, clean_title(title), num.count(".") + 1
    return None


AREA_MESSAGES = "Messages, Datatypes & Enumerations"
AREA_VARIABLES = "Referenced Components and Variables"
BLOCK = re.compile(r"^([A-Z])\.\s+[A-Z][\w &,/()-]*$")          # "E. Transactions" (not the table of contents)


def _is_area(line: str, title: str) -> bool:
    return line.strip() == title                                  # alone on its line; page headers carry more text


def _scoped(scope: str | None, locator: str) -> str | None:
    """Scoped locator of a numbered heading in OCPP 2.x part 2 ("E §1.3", "Enumerations §3.3"), or None."""
    if scope is None or not locator.startswith("§"):
        return None
    if scope == AREA_MESSAGES:
        scope = {"1": "Messages", "2": "Datatypes", "3": "Enumerations"}.get(locator[1:].split(".")[0])
        if scope is None:
            return None
    return f"{scope} {locator}"


def index_text(text: str) -> list[Section]:
    """Sections of a document text. A locator that appears again later (a scenario list "1. ...", a table row) is
    ignored: the first occurrence outside the table of contents is the heading. In OCPP 2.x part 2 a heading also
    gets its scoped locator (module docstring)."""
    lines = text.splitlines()
    scoped_doc = any(_is_area(ln, AREA_VARIABLES) for ln in lines)
    scope: str | None = "General" if scoped_doc else None
    anchors: list[tuple[int, list[str], str | None, int]] = []
    seen: set[str] = set()
    for i, ln in enumerate(lines):
        if scoped_doc and not DOT_LEADERS.search(ln):
            if _is_area(ln, AREA_MESSAGES):
                scope = AREA_MESSAGES
                continue
            if _is_area(ln, AREA_VARIABLES):
                scope = "Variables"
                continue
            m = BLOCK.match(ln)
            if m and scope not in (AREA_MESSAGES, "Variables"):
                scope = m.group(1)
                continue
        a = _anchor(ln)
        if not a:
            continue
        locs = [x for x in (a[0], _scoped(scope, a[0])) if x and x not in seen]
        if locs:
            seen.update(locs)
            anchors.append((i, locs, a[1], a[2]))
    out = []
    for n, (i, locs, title, level) in enumerate(anchors):
        end = anchors[n + 1][0] if n + 1 < len(anchors) else len(lines)
        # the number of the heading is not part of the hash, so a renumbered section keeps its hash
        first = re.sub(r"^\s*(\d{1,3}(?:\.\d{1,3})*)\.?\s+", "", lines[i], count=1) if locs[0].startswith("§") or \
            " §" in locs[0] else lines[i]
        body = normalize([first] + lines[i + 1:end])
        h = hashlib.sha256(body.encode("utf-8")).hexdigest()
        out.extend(Section(loc, title, level, i + 1, h, len(body)) for loc in locs)
    return out


def diff(old: list[Section], new: list[Section]) -> Diff:
    o = {s.locator: s for s in old}
    n = {s.locator: s for s in new}
    removed = [loc for loc in o if loc not in n]
    added = [loc for loc in n if loc not in o]
    changed = [loc for loc in o if loc in n and o[loc].hash != n[loc].hash]
    unchanged = sum(1 for loc in o if loc in n and o[loc].hash == n[loc].hash)
    # a section that moved to another number with the same text is renumbered, not removed and added
    by_hash_removed: dict[str, list[str]] = {}
    for loc in removed:
        by_hash_removed.setdefault(o[loc].hash, []).append(loc)
    renumbered: list[tuple[str, str]] = []
    still_added = []
    for loc in added:
        pool = by_hash_removed.get(n[loc].hash)
        if pool:
            renumbered.append((pool.pop(0), loc))
        else:
            still_added.append(loc)
    gone = {a for a, _ in renumbered}
    return Diff(still_added, [x for x in removed if x not in gone], changed, renumbered, unchanged)


# ───────────────────────────── impact on the knowledge base ─────────────────────────────

def _relation(cited: str, changed: str) -> str | None:
    """How a cited locator relates to a changed one: same, the cited one contains the changed one, or the reverse."""
    if cited == changed:
        return "exact"
    c = cited.lstrip("§")
    x = changed.lstrip("§")
    if cited.startswith("§") != changed.startswith("§"):
        return None
    if x.startswith(c + "."):
        return "cites_a_parent"          # the record cites a use case or section that contains the changed one
    if c.startswith(x + "."):
        return "cites_a_child"
    return None


def impact(d: Diff, doc_key: str, cited: Iterable[tuple[str, str, str, str | None]]) -> list[dict]:
    """Records of the knowledge base to re-check after a change of document `doc_key`.

    `cited` holds (kind, key, doc, locator) for every source tag of every record. The result is deterministic: it
    follows the tags only (no model is involved) and says how each record is connected to the change."""
    changes = ([(loc, "changed") for loc in d.changed] + [(loc, "removed") for loc in d.removed] +
               [(loc, "added") for loc in d.added] + [(old, "renumbered") for old, _ in d.renumbered])
    seen: set[tuple] = set()
    out = []
    for kind, key, doc, locator in cited:
        if doc != doc_key or not locator:
            continue
        for loc, change in changes:
            rel = _relation(locator, loc)
            if rel and (kind, key, locator, loc) not in seen:
                seen.add((kind, key, locator, loc))
                out.append({"kind": kind, "key": key, "cites": locator, "changed_section": loc, "change": change, "relation": rel})
    out.sort(key=lambda r: (r["kind"], r["key"], r["changed_section"]))
    return out


def parts_of(locator: str) -> list[str]:
    """Single locators in a cited one: "B05.FR.01–B05.FR.02" and "§6.49–6.50" give both ends, "§10.1, §10.2" both parts,
    "§6.45 StartTransaction.req" the section only."""
    out: list[str] = []
    for raw in locator.split(","):
        raw = raw.strip()
        if not raw:
            continue
        ends = [e.strip() for e in re.split(r"\s*[–-]\s*(?=[§A-Z\d])", raw) if e.strip()]
        for i, e in enumerate(ends):
            m = re.match(r"^((?:(?:[A-Z]|Messages|Datatypes|Enumerations|Variables|General)\s+)?§\d+(?:\.\d+)*|\d+(?:\.\d+)*"
                         r"|[A-Z]\d{2}(?:\.FR\.\d{2,3})?)", e)
            if not m:
                continue
            loc = re.sub(r"\s+§", " §", m.group(1))
            if i > 0 and loc[0].isdigit() and "§" in ends[0]:
                loc = ends[0].split("§")[0] + "§" + loc      # "§6.49–6.50", "E §1.3–1.4": the second end shares the prefix
            if i > 0 and re.fullmatch(r"\d{2,3}", loc) and "." in ends[0]:
                loc = ends[0].rsplit(".", 1)[0] + "." + loc          # "B03.FR.07–08"
            out.append(loc)
    return list(dict.fromkeys(out))


def resolve(sections: list[Section], locators: Iterable[str]) -> tuple[list[str], list[str]]:
    """Which cited locators exist in the index (found) and which do not (missing). A cited locator that names several
    sections (a list or a range) is found when every part is."""
    have = {s.locator for s in sections}
    found, missing = [], []
    for loc in dict.fromkeys(locators):
        parts = parts_of(loc) or [loc]
        (found if all(p in have for p in parts) else missing).append(loc)
    return found, missing
