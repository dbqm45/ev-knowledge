"""Answer rules (F5-09, F5-10, F5-11; spec 03 §7 "Answer rules", CLAUDE.md "Zasada źródeł").

Pure functions over the text of an answer. `ev_check(answer=True)` calls `check_answer` after it has checked the tags.

* UNTAGGED_CLAIM: a normative sentence (must, shall, required, a requirement id …) carries no source tag. A sentence
  marked **Wniosek** / **Conclusion** is a recommendation and needs no tag; a sentence that says the source does not
  specify something is not a claim.
* UNAVAILABLE_NOT_FIRST: the answer depends on a document from `sources/niedostepne.yaml`, but its first sentence does
  not name that document.
* CONFLICT_ONE_SIDE: a sentence reports a conflict or discrepancy between documents with fewer than two tags. Both
  citations belong in the answer (CLAUDE.md), each with its authority level.
* VERSION_NOT_STATED (warning, does not fail): a protocol is named without a version and no tag gives one.

The checks are lexical. They catch a missing tag; they cannot judge whether the tag supports the sentence: `ev_check`
verifies that the document and section exist, a person verifies the content.
"""
from __future__ import annotations

import re
from typing import Callable

NORMATIVE = re.compile(
    r"\b(must|shall|required|is mandatory|must not|shall not|may not|"
    r"musi|muszą|musza|nie może|nie moze|nie mogą|powinien|powinna|powinno|powinny|wymaga|wymagane|wymagany|wymagana|"
    r"obowiązkow\w*|obowiazkow\w*|zabronion\w*|nie wolno)\b"
    r"|\b[A-Z]\d{2}\.FR\.\d{2,3}\b", re.I)
RECOMMENDATION = re.compile(r"\b(wniosek|conclusion)\b", re.I)
NOT_SPECIFIED = re.compile(r"(does not specify|do not specify|not specified|is silent|nie określa|nie okresla|"
                           r"nie precyzuje|nie da się sprawdzić|cannot be verified|UNAVAILABLE|NIEDOSTĘPN)", re.I)
CONFLICT = re.compile(r"\b(conflict\w*|discrepanc\w*|contradict\w*|rozbieżn\w*|rozbiezn\w*|sprzeczn\w*)\b", re.I)
PROTOCOL = re.compile(r"\b(OCPP|OCPI|OICP|OCHP)\b(?:\s*v?(\d+(?:\.\d+)+))?")
# Document id prefixes that fix a protocol version (the prefixes of evplatform.db.importer.PROTOCOL_BY_DOC).
VERSION_BY_DOC = ((re.compile(r"^(201-|21-|16|J16|S16|SWP4)"), "OCPP"), (re.compile(r"^OCPI2[23]"), "OCPI"))
SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-ZĄĆĘŁŃÓŚŹŻ*`\[(])")
FENCE = re.compile(r"^\s*(```|~~~)")


def sentences(text: str) -> list[tuple[int, str]]:
    """(line, sentence) for the prose of a Markdown text. Wrapped lines of one paragraph or list item are joined, so a
    tag on the next line still belongs to its sentence; code blocks, headings and table rules are skipped."""
    units: list[tuple[int, str]] = []
    in_code = False
    for n, line in enumerate(text.splitlines(), 1):
        if FENCE.match(line):
            in_code = not in_code
            units.append((n, ""))
            continue
        s = line.strip()
        if in_code or not s or s.startswith("#") or re.fullmatch(r"[|\s:-]+", s):
            units.append((n, ""))
            continue
        item = re.match(r"^([-*+]|\d+[.)])\s+", s)
        if item or s.startswith("|") or not units or not units[-1][1] or units[-1][1].startswith("|"):
            units.append((n, s[item.end():] if item else s))
        else:
            units[-1] = (units[-1][0], units[-1][1] + " " + s)
    return [(n, part.strip()) for n, u in units if u for part in SENTENCE_END.split(u) if part.strip()]


def check_answer(text: str, tags_found: list[str], missing: list[dict],
                 unavailable_in: Callable[[str], list[dict]], authority: Callable[[str], str | None]) -> dict:
    """`tags_found`: the tags `ev_kb.extract_tags` found in the text. `missing`: unavailable documents the answer
    depends on. `unavailable_in(text)`: unavailable documents named in a piece of text. `authority(tag)`: the
    authority level of the document of a tag, or None."""
    findings: list[dict] = []
    warnings: list[dict] = []
    sents = sentences(text)
    for line, s in sents:
        tags = [t for t in dict.fromkeys(tags_found) if t in s]
        if NORMATIVE.search(s) and not tags and not RECOMMENDATION.search(s) and not NOT_SPECIFIED.search(s):
            findings.append({"status": "UNTAGGED_CLAIM", "line": line, "sentence": s[:300]})
        if CONFLICT.search(s) and len(set(tags)) < 2 and not RECOMMENDATION.search(s):
            findings.append({"status": "CONFLICT_ONE_SIDE", "line": line, "sentence": s[:300],
                             "rule": "a conflict between documents is shown with both citations"})
        elif CONFLICT.search(s):
            warnings.append({"status": "CONFLICT", "line": line,
                             "citations": [{"tag": t, "authority": authority(t)} for t in dict.fromkeys(tags)]})
    if missing:
        first = sents[0][1] if sents else ""
        named = {m["nazwa"] for m in unavailable_in(first)}
        if not named & {m["nazwa"] for m in missing}:
            findings.append({"status": "UNAVAILABLE_NOT_FIRST", "line": sents[0][0] if sents else 1,
                             "documents": [m["nazwa"] for m in missing],
                             "rule": "the first sentence names the unavailable document the answer depends on"})
    tagged = {p for t in tags_found for rx, p in VERSION_BY_DOC if rx.match(t)}
    stated = {m.group(1).upper() for m in PROTOCOL.finditer(text) if m.group(2)}
    for proto in sorted({m.group(1).upper() for m in PROTOCOL.finditer(text)} - stated - tagged):
        warnings.append({"status": "VERSION_NOT_STATED", "protocol": proto,
                         "rule": "name the protocol version (OCPP 1.6, 2.0.1 or 2.1; OCPI 2.2.1 or 2.3.0 …)"})
    return {"ok": not findings, "sentences": len(sents), "findings": findings, "warnings": warnings}
