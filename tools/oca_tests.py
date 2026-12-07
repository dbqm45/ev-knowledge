#!/usr/bin/env python3
"""Index of the OCA test cases for OCPP 2.0.1 (todo/plan-gaps.md G-021).

Reads the local text copies of part 6 (test cases, `201-P6`), part 5 (certification profiles, `201-P5`) and the errata
(`201-E`) from the ev_kb cache and writes `knowledge/tests/ocpp-2.0.1.yaml`: for each test case its id, name, system
under test, use cases and the requirement ids (`X00.FR.NN`) that OCA lists in the test case header, the certification
profiles that contain it and the errata sections that change it. Only header facts are taken over; scenario steps and
descriptions are not copied (licence CC BY-ND, docs/KNOWLEDGE-MODEL.md).

What is not extracted: whether a test case is mandatory or conditional within a profile (the column layout of the
part 5 tables does not survive text extraction reliably), and the conditions of conditional test cases.

  python3 tools/oca_tests.py build     # regenerate the index from the cached texts
  python3 tools/oca_tests.py check     # compare the index with the cached texts (skipped without texts)
"""
from __future__ import annotations

import argparse
import datetime as dt
import re
import sys
from pathlib import Path

import yaml

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import ev_kb  # noqa: E402

OUT = ROOT / "knowledge" / "tests" / "ocpp-2.0.1.yaml"
TC_ID = re.compile(r"^TC_[A-Z]_\d+_(?:CS|CSMS)$")
FR_ID = re.compile(r"^[A-Z]\d{2}\.FR\.\d{2,3}$")
HEADER = re.compile(r"^\s*(Test case name|Test case Id|Use case Id\(s\)|Requirement\(s\)|System under test|Description)"
                    r"\s{2,}(.*)$")
CONT = re.compile(r"^\s{15,}(\S.*)$")
# A requirement id as printed in the headers: C09.FR.02, C09_FR_02, „L 01.FR.23” and „A00.FR.50 8” (broken by the PDF
# layout). A trailing digit group is joined only when a comma or the end of the text follows it.
FR_RAW = re.compile(r"\b([A-Z])\s?(\d{2})[._]FR[._](\d+)(?: (\d+)(?=\s*(?:,|$)))?")
PROFILES = {"4.2": "Core", "4.3": "Advanced Security", "4.4": "Smart Charging", "4.5": "ISO 15118 Support"}
SUT = {"Charging Station": "evse", "CSMS": "csms"}


def _texts(ddir: Path) -> dict[str, str] | None:
    out = {}
    for doc in ("201-P6", "201-P5", "201-E"):
        t = ev_kb.load_text(doc, ddir)
        if t is None:
            return None
        out[doc] = t
    return out


def parse_cases(text: str) -> list[dict]:
    """Headers of the test cases in part 6, in document order."""
    cases: list[dict] = []
    cur: dict | None = None
    key: str | None = None
    for ln in text.splitlines():
        m = HEADER.match(ln)
        if m:
            k, v = m.group(1), m.group(2).strip()
            if k == "Test case name":
                cur = {}
                cases.append(cur)
            if cur is None:
                continue
            key = None if k == "Description" else k
            if key:
                cur[key] = v
            continue
        c = CONT.match(ln)
        if cur is not None and key in ("Test case name", "Use case Id(s)", "Requirement(s)") and c:
            cur[key] += " " + c.group(1).strip()
        else:
            key = None
    return cases


def requirement_ids(raw: str) -> list[str]:
    out = []
    for m in FR_RAW.finditer(raw or ""):
        rid = f"{m.group(1)}{m.group(2)}.FR.{m.group(3)}{m.group(4) or ''}"
        if rid not in out:
            out.append(rid)
    return out


def requirement_note(raw: str, ids: list[str]) -> str | None:
    """Explains headers that are not a plain list of requirement ids."""
    raw = (raw or "").strip()
    if not ids:
        if raw.lower() in ("", "n/a"):
            return "the test case header lists no requirement ids (N/a)"
        return "no requirement ids; the header refers to another part of the specification"
    if re.search(r"\bOR\b", raw):
        return "alternatives: the header joins requirement ids with OR"
    return None


def parse_profiles(text: str) -> dict[str, list[str]]:
    """Profile of each test case id (without the _CS or _CSMS suffix) from the tables of part 5, chapter 4."""
    lines = text.splitlines()
    starts = []
    for num, name in PROFILES.items():
        i = next((n for n, ln in enumerate(lines) if re.match(r"^" + re.escape(num) + r"\.\s+Test Cases", ln)
                  and not ev_kb.TOC_LINE.search(ln)), None)
        if i is not None:
            starts.append((i, name))
    starts.sort()
    first = starts[0][0] if starts else 0
    end = next((n for n, ln in enumerate(lines) if n > first and re.match(r"^5\.\s+OCPP 2\.0\.1 Mandatory", ln)
                and not ev_kb.TOC_LINE.search(ln)), len(lines))
    out: dict[str, list[str]] = {}
    for k, (i, name) in enumerate(starts):
        stop = starts[k + 1][0] if k + 1 < len(starts) else end
        for ln in lines[i:stop]:
            m = re.match(r"^(TC_[A-Z]_\d+)\b", ln)
            if m and name not in out.setdefault(m.group(1), []):
                out[m.group(1)].append(name)
    return out


def parse_errata(text: str) -> tuple[dict[str, list[str]], set[str]]:
    """Errata sections that name a test case (from the table of contents, which keeps each heading on one line), and the
    test cases an errata entry removes."""
    by_case: dict[str, list[str]] = {}
    removed: set[str] = set()
    lines = text.splitlines()
    for i, ln in enumerate(lines):
        if not ev_kb.TOC_LINE.search(ln) and not (i + 1 < len(lines) and ev_kb.TOC_LINE.search(lines[i + 1])):
            continue
        m = re.match(r"^\s*(\d+(?:\.\d+)+)\.\s+(.*)$", ln)
        if not m:
            continue
        heading = m.group(2)
        if i + 1 < len(lines) and not re.match(r"^\s*\d+(?:\.\d+)+\.\s", lines[i + 1]):
            heading += " " + lines[i + 1].strip()
        for tc in re.findall(r"TC_[A-Z]_\d+_(?:CS|CSMS)\b", heading):
            tag = f"[201-E §{m.group(1)}]"
            if tag not in by_case.setdefault(tc, []):
                by_case[tc].append(tag)
            if re.search(r"Test case removed", heading):
                removed.add(tc)
    return by_case, removed


def build(texts: dict[str, str], today: str) -> dict:
    profiles = parse_profiles(texts["201-P5"])
    errata, removed = parse_errata(texts["201-E"])
    cases = []
    seen = set()
    for c in parse_cases(texts["201-P6"]):
        tid = c.get("Test case Id", "").strip()
        if not TC_ID.match(tid) or tid in seen:
            continue
        seen.add(tid)
        raw = c.get("Requirement(s)", "")
        ids = requirement_ids(raw)
        entry: dict = {"id": tid, "name": re.sub(r"\s+", " ", c.get("Test case name", "")).strip(),
                       "system_under_test": SUT.get(c.get("System under test", "").strip(), "unknown"),
                       "use_cases": re.findall(r"\b[A-Z]\d{2}\b", c.get("Use case Id(s)", "")),
                       "requirements": ids}
        note = requirement_note(raw, ids)
        if note:
            entry["requirements_note"] = note
        base = re.sub(r"_(CS|CSMS)$", "", tid)
        if base in profiles:
            entry["profiles"] = profiles[base]
        if tid in errata:
            entry["errata"] = errata[tid]
        if tid in removed:
            entry["removed"] = True
        cases.append(entry)
    return {"protocol": "ocpp-2.0.1",
            "title": "OCA test cases for OCPP 2.0.1 (part 6) with certification profiles (part 5)",
            "generated_by": "tools/oca_tests.py",
            "note": ("Generated from the headers of the test cases; scenario steps are not copied. Requirement ids are "
                     "as listed by OCA in each test case. Whether a test case is mandatory or conditional in a profile "
                     "is not extracted."),
            "sources": ["[201-P6]", "[201-P5 §4.1]", "[201-P5 §4.2]", "[201-P5 §4.3]", "[201-P5 §4.4]", "[201-P5 §4.5]",
                        "[201-E §6.2]", "[201-E §6.3]"],
            "confidence": "official",
            "last_verified": today,
            "test_cases": cases}


def _dump(data: dict) -> str:
    return yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=1000)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("cmd", choices=("build", "check"))
    ap.add_argument("--docs", default=None, help="cache of texts (default EV_KB_DOCS or .cache/ev-kb)")
    args = ap.parse_args(argv)
    ddir = ev_kb.docs_dir(args.docs)
    texts = _texts(ddir)
    if texts is None:
        print("NO_TEXT: 201-P6, 201-P5 or 201-E is not in the text cache; nothing to compare")
        return 0 if args.cmd == "check" else 1
    if args.cmd == "build":
        data = build(texts, dt.date.today().isoformat())
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_text(_dump(data), encoding="utf-8")
        print(f"written {OUT.relative_to(ROOT)}: {len(data['test_cases'])} test cases")
        return 0
    current = yaml.safe_load(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
    fresh = build(texts, current.get("last_verified", ""))
    if _dump(fresh) != _dump(current):
        print(f"DIFFERS: {OUT.relative_to(ROOT)} does not match the cached texts; run `python3 tools/oca_tests.py build`")
        return 1
    print(f"OK: {len(fresh['test_cases'])} test cases match the cached texts")
    return 0


if __name__ == "__main__":
    sys.exit(main())
