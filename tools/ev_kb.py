#!/usr/bin/env python3
"""ev_kb — dostęp do wiedzy EV Intelligence z kontrolą źródeł.

Polecenia:
  route  <zadanie>        domeny taksonomii i skille pasujące do zadania
  search <pytanie>        fragmenty skilli i knowledge/ razem ze znacznikami źródeł
  cite   <znacznik>       dokument z rejestru sources/*.yaml (URL, data, SHA-256, licencja) i tekst sekcji z lokalnej kopii
  check  [plik|-]         sprawdza znaczniki `[ID §…]`: czy dokument jest w rejestrze i czy sekcja istnieje w tekście
  skill  [nazwa [plik]]   lista skilli albo treść SKILL.md / pliku z references/
  index  <pliki…>         dodaje lokalne kopie dokumentów do pamięci podręcznej; dopasowanie wyłącznie po SHA-256

Teksty dokumentów nie są w repozytorium (licencje, rozmiar). Pamięć podręczna: --docs, zmienna EV_KB_DOCS albo
.cache/ev-kb/ w katalogu repozytorium. `index` przyjmuje plik tylko wtedy, gdy jego SHA-256 jest w rejestrze.

Wynik: tekst albo JSON (--json). Kod wyjścia `check`: 1, gdy jest nieznany dokument albo nieznaleziona sekcja
(z --require-text także brak lokalnej kopii); w pozostałych przypadkach 0.
"""
from __future__ import annotations

import argparse
import hashlib
import html
import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent

# ───────────────────────────── rejestr źródeł ─────────────────────────────


@dataclass
class Source:
    id: str
    title: str = ""
    url: str = ""
    sha256: str = ""
    sha_kind: str = ""          # "file" albo "html"
    date: str = ""
    licence: str = ""
    registry: str = ""
    package: str = ""
    file: str = ""
    note: str = ""
    delivery: str = ""          # "manual": the file was delivered by a person (`dostarczenie: reczne` in the registry)
    superseded_by: str = ""     # a newer snapshot of the same data set; this entry stays citable but is not synced
    published: str = ""         # the document's own date (`date` in the registry); empty when the registry gives none
    retrieved: str = ""         # when it was retrieved: of the entry, else of its package, else of the registry file


def _walk(node, out: list, ctx: dict, registry: str) -> None:
    if isinstance(node, dict):
        if "id" in node and isinstance(node["id"], (str, int)) and ("title" in node or "file" in node or "url" in node):
            sha, kind = "", ""
            if node.get("sha256"):
                sha, kind = str(node["sha256"]), "file"
            elif node.get("sha256_html"):
                sha, kind = str(node["sha256_html"]), "html"
            is_package = "documents" in node
            if not is_package:
                out.append(Source(
                    id=str(node["id"]), title=str(node.get("title", "")), url=str(node.get("url") or ctx.get("url", "")),
                    sha256=sha, sha_kind=kind, date=str(node.get("date") or node.get("retrieved") or ctx.get("retrieved", "")),
                    licence=str(ctx.get("licence", "")), registry=registry, package=str(ctx.get("package", "")),
                    file=str(node.get("file", "")), note=str(node.get("note", "")).strip(),
                    delivery="manual" if node.get("dostarczenie") == "reczne" else "",
                    superseded_by=str(node.get("superseded_by") or ""),
                    published=str(node.get("date") or ""),
                    retrieved=str(node.get("retrieved") or ctx.get("retrieved", ""))))
            if is_package:
                sub = dict(ctx, url=node.get("url", ""), package=str(node["id"]),
                           retrieved=node.get("retrieved") or ctx.get("retrieved", ""))
                _walk(node["documents"], out, sub, registry)
            return
        for k, v in node.items():
            if k in ("licence", "retrieved", "owner", "source_class"):
                continue
            _walk(v, out, ctx, registry)
    elif isinstance(node, list):
        for item in node:
            _walk(item, out, ctx, registry)


def load_sources(root: Path = ROOT) -> dict[str, Source]:
    sources: dict[str, Source] = {}
    for path in sorted((root / "sources").glob("*.yaml")):
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        ctx = {"licence": data.get("licence", ""), "retrieved": data.get("retrieved", "")}
        found: list[Source] = []
        _walk(data, found, ctx, path.name)
        for s in found:
            if s.id in sources:
                raise SystemExit(f"Zduplikowany identyfikator źródła {s.id} ({sources[s.id].registry}, {path.name})")
            sources[s.id] = s
    return sources


# ───────────────────────────── pamięć podręczna tekstów ─────────────────────────────


def docs_dir(arg: str | None, root: Path = ROOT) -> Path:
    return Path(arg or os.environ.get("EV_KB_DOCS") or root / ".cache" / "ev-kb")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def html_to_text(raw: str) -> str:
    raw = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", raw)
    raw = re.sub(r"(?i)<br\s*/?>|</(p|div|tr|li|h[1-6]|table)>", "\n", raw)
    raw = re.sub(r"<[^>]+>", " ", raw)
    text = html.unescape(raw)
    lines = [re.sub(r"[ \t\xa0]+", " ", ln).strip() for ln in text.splitlines()]
    return "\n".join(ln for ln in lines if ln) + "\n"


def to_text(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        if not shutil.which("pdftotext"):
            raise RuntimeError("brak programu pdftotext (poppler-utils)")
        res = subprocess.run(["pdftotext", "-layout", str(path), "-"], capture_output=True, check=True)
        return res.stdout.decode("utf-8", errors="replace")
    if suffix in (".html", ".htm"):
        return html_to_text(path.read_text(encoding="utf-8", errors="replace"))
    return path.read_text(encoding="utf-8", errors="replace")


def cmd_index(files: list[str], ddir: Path, sources: dict[str, Source]) -> list[dict]:
    by_sha = {s.sha256: s for s in sources.values() if s.sha256}
    ddir.mkdir(parents=True, exist_ok=True)
    results = []
    for name in files:
        path = Path(name)
        if not path.is_file():
            results.append({"file": name, "status": "BRAK_PLIKU"})
            continue
        digest = sha256_file(path)
        src = by_sha.get(digest)
        if not src:
            results.append({"file": name, "sha256": digest, "status": "NOT_IN_REGISTRY"})
            continue
        try:
            text = to_text(path)
        except (RuntimeError, subprocess.CalledProcessError) as exc:
            results.append({"file": name, "id": src.id, "status": "BLAD", "detail": str(exc)})
            continue
        (ddir / f"{src.id}.txt").write_text(text, encoding="utf-8")
        (ddir / f"{src.id}.json").write_text(json.dumps({"id": src.id, "sha256": digest, "file": path.name}), encoding="utf-8")
        results.append({"file": name, "id": src.id, "status": "OK"})
    return results


def load_text(doc_id: str, ddir: Path) -> str | None:
    path = ddir / f"{doc_id}.txt"
    return path.read_text(encoding="utf-8") if path.is_file() else None


# ───────────────────────────── znaczniki i lokalizacja sekcji ─────────────────────────────

TAG_BACKTICK = re.compile(r"`\[([^\]`\n]+)\]`")
TAG_BARE = re.compile(r"(?<![`\w])\[([^\]\[\n]+)\](?!\()")
ID_LIKE = re.compile(r"^[A-Z0-9][A-Z0-9-]+$")
# Start of a locator after the document id: a bare [XYZ §1.2] with an unknown XYZ is a tag too (UNKNOWN_DOCUMENT),
# while brackets without a locator ([RFC6455], [A-Z]) stay plain text. "ID" is the placeholder of the docs ([ID §…]).
LOCATOR_START = re.compile(r"^(§|art\.|Annex\b|aneks\b|rozdz\.|cz\.|#\S|[A-Z]\d{2}(\.FR\.\d{2,3})?\b|[A-Z]\s+§|"
                           r"(Messages|Datatypes|Enumerations|Variables|General)\s+§)")
PLACEHOLDER_IDS = {"ID"}
ROMAN = r"[IVXLC]+"


@dataclass
class PartResult:
    part: str
    status: str             # OK | SECTION_NOT_FOUND | AMBIGUOUS_SECTION | NIESPRAWDZONE | NO_TEXT
    line: int | None = None
    excerpt: str = ""


@dataclass
class TagResult:
    tag: str
    doc_id: str
    status: str             # OK | UNKNOWN_DOCUMENT | SECTION_NOT_FOUND | AMBIGUOUS_SECTION | NO_TEXT | NIESPRAWDZONE
    where: str = ""
    parts: list[PartResult] = field(default_factory=list)


def split_tag(tag: str) -> tuple[str, str]:
    tag = tag.strip()
    head, _, rest = tag.partition(" ")
    return head, rest.strip()


TOC_LINE = re.compile(r"(\.\s){3,}|\.{4,}")


def _find_line(text_lines: list[str], pattern: re.Pattern, start: int = 0, stop: int | None = None) -> int | None:
    """Pierwsza pasująca linia poza spisem treści (linie z kropkami prowadzącymi są pomijane)."""
    stop = len(text_lines) if stop is None else stop
    for i in range(start, stop):
        if pattern.search(text_lines[i]) and not TOC_LINE.search(text_lines[i]):
            return i
    return None


def _excerpt(lines: list[str], i: int, n: int = 4) -> str:
    out = [re.sub(r"\s+", " ", ln).strip() for ln in lines[i:i + 12]]
    return "\n".join([ln for ln in out if ln][:n])


def _section_pattern(num: str) -> re.Pattern:
    """Nagłówek „10.3.1. Tytuł”; rozdział najwyższego poziomu także jako „Chapter 2.” (dokumenty OCA)."""
    if "." not in num:       # a top-level chapter needs a title: a line with the number alone is a page number
        return re.compile(r"^\s*" + re.escape(num) + r"\.\s+[A-Z]|^\s*Chapter\s+" + re.escape(num) + r"\b")
    return re.compile(r"^\s*" + re.escape(num) + r"\.?(\s|$)")


# Named areas of OCPP 2.x part 2 after the functional blocks. Their chapters restart at 1, so „§2.7.4” alone can match a
# section of the introduction; the qualifier limits the search to the area: [201-P2 Enumerations §3.67],
# [201-P2 Variables §2.7.4]. Messages, Datatypes and Enumerations are chapters 1, 2 and 3 of one area. „General” is the
# introduction before block A: [201-P2 General §2.1.2].
PART2_AREAS = {"Messages": "Messages, Datatypes & Enumerations", "Datatypes": "Messages, Datatypes & Enumerations",
               "Enumerations": "Messages, Datatypes & Enumerations", "Variables": "Referenced Components and Variables"}


def _has_areas(lines: list[str]) -> bool:
    """True for a document with the named areas of OCPP 2.x part 2 (only there a bare number is ambiguous)."""
    pat = _area_pattern(PART2_AREAS["Variables"])
    return any(pat.match(ln) for ln in lines)


def _area_pattern(title: str) -> re.Pattern:
    """Title line of an area (alone on its line; page headers carry the same words after other text)."""
    return re.compile(r"^\s*" + re.escape(title) + r"\s*$")


def _block_pattern(letter: str) -> re.Pattern:
    """Nagłówek bloku OCPP 2.x w części 2: „E. Transactions” (litera, kropka, tytuł od wielkiej litery)."""
    return re.compile(r"^" + letter + r"\.\s+[A-Z][A-Za-z]")


def _definition_patterns(uc: str) -> list[re.Pattern]:
    """Where an OCPP 2.x use case or requirement is defined, not only mentioned, strongest first: the heading „K13 -
    Reset / Release External Charging Limit” of a use case, or the row of the requirements table that starts with
    „K11.FR.04”. A row is laid out in columns: the ID stands alone on its line or a gap of two or more spaces follows
    somewhere after it. The text extraction sometimes collapses that gap to one space, so the second pattern takes any
    line that starts with the ID, except a prose line that wraps onto it („K11.FR.04 and K13.FR.03)”, „A02.FR.28) AND
    …”). A mention inside a sentence („See K11 - …”) does not start the line."""
    if ".FR." in uc:
        e = re.escape(uc)
        return [re.compile(r"^\s*" + e + r"(?:\s*$|\s{2,}\S|\s\S.*?\s{2,}\S)"),
                re.compile(r"^\s*" + e + r"(?:\s*$|\s+(?!(?:and|or)\b)\S)")]
    # A heading starts at the left margin; an indented line is a table of contents entry or a table cell.
    return [re.compile(r"^" + re.escape(uc) + r"\s+-\s+\S")]


def locate(rest: str, text: str) -> list[PartResult]:
    """Rozbija lokalizator (np. '§10.3.1, §11.4.2', 'art. 5 ust. 4', 'I03.FR.04') i szuka każdej części."""
    lines = text.splitlines()
    results: list[PartResult] = []
    if not rest:
        return results
    for raw in [p.strip() for p in rest.split(",") if p.strip()]:
        part = raw
        found: int | None = None
        checked = False
        # Artykuł i ustęp (akty UE): art. 5 ust. 4 lit. f
        m = re.match(r"^art\.\s*(\d+[a-z]?)(?:\s+ust\.\s*(\d+[a-z]?)(?:\s*[–-]\s*(\d+[a-z]?))?)?", part)
        if m:
            checked = True
            a = _find_line(lines, re.compile(r"^\s*Article\s+" + m.group(1) + r"\s*$"))
            art_next = re.compile(r"^\s*Article\s+\d+\s*$")
            if a is None:                                   # akt polski: „Art. 42. 1. …”
                a = _find_line(lines, re.compile(r"^\s*Art\.\s*" + m.group(1) + r"\.(\s|$)"))
                art_next = re.compile(r"^\s*Art\.\s*\d+[a-z]*\.(\s|$)")
            if a is not None:
                found = a
                if m.group(2):
                    nxt = _find_line(lines, art_next, a + 1)
                    first = re.search(r"Art\.\s*\d+[a-z]*\.\s*(\d+)\.", lines[a])   # ust. 1 w wierszu artykułu
                    paras = [m.group(2)] + ([m.group(3)] if m.group(3) else [])
                    for p in paras:
                        if first and first.group(1) == p:
                            found = a
                            continue
                        u = _find_line(lines, re.compile(r"^\s*" + p + r"\.\s*"), a + 1, nxt)
                        if u is None:
                            found = None
                            break
                        found = u
        # Aneks: Annex II [pkt 1.2]; „Annex” bez numeru (akt z jednym załącznikiem)
        if not checked:
            m = re.match(r"^(?:Annex|aneks)(?:\s+(" + ROMAN + r"))?\b", part, re.I)
            if m:
                checked = True
                num = r"\s+" + m.group(1) if m.group(1) else ""
                found = _find_line(lines, re.compile(r"^\s*ANNEX" + num + r"\s*$"))
        # Rozdział: rozdz. 8 → „Chapter 8.”
        if not checked:
            m = re.match(r"^rozdz\.\s*(\d+)(?:\s|$)", part)
            if m:
                checked = True
                found = _find_line(lines, re.compile(r"^\s*Chapter\s+" + m.group(1) + r"\b"))
        # Część i punkt wytycznych: cz. 2 pkt 6 → „Part 2:”, potem „6. …”
        if not checked:
            m = re.match(r"^cz\.\s*(\d+)(?:\s+pkt\s*(\d+))?", part)
            if m:
                checked = True
                found = _find_line(lines, re.compile(r"^\s*Part\s+" + m.group(1) + r"\b"))
                if found is not None and m.group(2):
                    nxt = _find_line(lines, re.compile(r"^\s*Part\s+\d+\b"), found + 1)
                    found = _find_line(lines, re.compile(r"^" + m.group(2) + r"\.\s+\S"), found + 1, nxt)
        # Blok OCPP 2.x: „I” → „I. Tariff And Cost”
        if not checked:
            m = re.match(r"^([A-Z])$", part)
            if m:
                checked = True
                found = _find_line(lines, _block_pattern(m.group(1)))
        # Kotwica AsciiDoc (OICP): #eRoamingAuthorizeStart → wiersz „[[eRoamingAuthorizeStart]]”;
        # nagłówek Markdown (OCHP): #CDRInfo → „### CDRInfo *class*”, #Live Status Interface → „## Live Status Interface”
        if not checked:
            m = re.match(r"^#(\S.*)$", part)
            if m:
                checked = True
                name = m.group(1).strip()
                found = _find_line(lines, re.compile(r"^\s*\[\[" + re.escape(name) + r"(,[^\]]*)?\]\]\s*$"))
                if found is None:
                    found = _find_line(lines, re.compile(r"^#{1,6}\s+" + re.escape(name) + r"(\s+\*\w+\*)?\s*$"))
        # Nazwany fragment: Preface
        if not checked and part in ("Preface",):
            checked = True
            found = _find_line(lines, re.compile(r"^\s*" + part + r"\s*$"))
        # Paragraf kodu NIST Handbook 44: A.1, S.2.4.3, T.2.2, UR.3.3, N.3 (wiersz „S.2.4.3. Tytuł”)
        if not checked:
            m = re.match(r"^((?:A|S|N|T|UR)\.\d+(?:\.\d+)*)\.?(?:\s*\(\w+\))*$", part)
            if m:
                checked = True
                found = _find_line(lines, re.compile(r"^\s*" + re.escape(m.group(1)) + r"\.(\s|$)"))
        # OCA test case: TC_B_01_CS (part 6 heading „TC_B_01_CS: …”), TC_B_01 (row of the profile tables in part 5)
        if not checked:
            m = re.match(r"^(TC_[A-Z]_\d+(?:_(?:CS|CSMS))?)$", part)
            if m:
                checked = True
                found = _find_line(lines, re.compile(r"^\s*" + re.escape(m.group(1)) + r"(?::|\s|$)"))
        # Wymaganie OCPP 2.x: I03.FR.04, F02.FR.07; przypadek użycia: E13, F02
        if not checked:
            m = re.search(r"\b([A-Z]\d{2}\.FR\.\d{2,3})\b", part) or \
                re.match(r"^([A-Z]\d{2})(?:\s*[–-]\s*([A-Z]\d{2}))?(?:\s|$)", part)
            if m:
                checked = True
                for uc in [g for g in m.groups() if g]:
                    found = next((f for pat in _definition_patterns(uc) if (f := _find_line(lines, pat)) is not None),
                                 None)
                    if found is None:               # no heading or requirement row: the first mention
                        found = _find_line(lines, re.compile(r"(?<![\w.])" + re.escape(uc) + r"(?![\w])"))
                    if found is None:
                        break
        # Sekcja numerowana: §10.3.1, §8.4.5–8.4.6, App. §3.1.17, E §1.3.2
        if not checked:
            m = re.search(r"§\s*(\d+(?:\.\d+)*)(?:\s*[–-]\s*(\d+(?:\.\d+)*))?", part)
            if m:
                checked = True
                nums = [m.group(1)] + ([m.group(2)] if m.group(2) else [])
                lo, hi = 0, None
                blk = re.match(r"^([A-Z])\s+§", part)        # blok OCPP 2.x: „E §1.3.2” → tylko w bloku E
                area = re.match(r"^(" + "|".join(PART2_AREAS) + r"|General)\s+§", part)
                if area and area.group(1) == "General":   # introduction: from the start to the heading of block A
                    blk = area
                    hi = _find_line(lines, re.compile(r"^A\.\s+[A-Z][\w ]*$"))
                elif area:                                     # named area of OCPP 2.x part 2, e.g. „Enumerations §3.67”
                    blk = area
                    lo = _find_line(lines, _area_pattern(PART2_AREAS[area.group(1)]))
                    if lo is None:
                        nums = []
                    else:
                        nxt = [x for x in (_find_line(lines, _area_pattern(t), lo + 1) for t in set(PART2_AREAS.values()))
                               if x is not None]
                        hi = min(nxt) if nxt else None
                elif blk:
                    lo = _find_line(lines, _block_pattern(blk.group(1)))
                    if lo is None:
                        nums = []
                    else:
                        hi = _find_line(lines, _block_pattern("[A-Z]"), lo + 1)
                ambiguous = False
                for num in nums:
                    found = _find_line(lines, _section_pattern(num), lo, hi)
                    if found is None and not blk:           # paragraf aktu PL/DE: „§ 17.” albo „§ 33”
                        found = _find_line(lines, re.compile(r"^\s*§\s*" + re.escape(num) + r"\.?(\s|$)"))
                    if found is None:
                        break
                    if not blk and "." in num and _has_areas(lines) and \
                            _find_line(lines, _section_pattern(num), found + 1) is not None:
                        ambiguous = True                    # OCPP 2.x part 2: the number repeats in another area
                if found is not None and ambiguous:
                    results.append(PartResult(part=raw, status="AMBIGUOUS_SECTION", line=found + 1,
                                              excerpt=_excerpt(lines, found)))
                    continue
        if not checked:
            results.append(PartResult(part=raw, status="NIESPRAWDZONE"))
        elif found is None:
            results.append(PartResult(part=raw, status="SECTION_NOT_FOUND"))
        else:
            results.append(PartResult(part=raw, status="OK", line=found + 1, excerpt=_excerpt(lines, found)))
    return results


# ───────────────────────────── źródła niedostępne ─────────────────────────────

_UNAVAILABLE_NAMES = re.compile(r"\b(\d{4,5}(?:[-.]\d+)*|MID|PSD2|PCI DSS|Eichrecht|CHAdeMO|OpenADR|EEBUS|SunSpec|Modbus|"
                                r"Prawo o miarach|MessEV|PTB|OCMF|EDL|BNetzA|"
                                r"DATEX|DNP3|2014/32|2015/2366|2019/944|2019/882)\b")


def load_unavailable(root: Path = ROOT) -> list[dict]:
    """Wpisy z sources/niedostepne.yaml z kluczami do dopasowania (numery norm, nazwy). Nie są źródłami."""
    path = root / "sources" / "niedostepne.yaml"
    if not path.is_file():
        return []
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    publishers = data.get("wydawcy") or {}
    purchase = (data.get("decyzja_platne") or {}).get("zakup", "")
    out = []
    for section in ("normy_platne", "niezarejestrowane"):
        for e in data.get(section, []) or []:
            name = str(e.get("norma") or e.get("dokument") or "")
            raw = [] if e.get("tylko_klucze") else [m.group(1).lower() for m in _UNAVAILABLE_NAMES.finditer(name)]
            raw += [re.sub(r"-(19|20)\d\d$", "", k) for k in raw]          # „2030.5-2018” pasuje też do „2030.5”
            raw += [str(k).lower() for k in (e.get("klucze") or [])]       # jawne klucze, np. nazwa protokołu
            keys = sorted({k for k in raw if not re.fullmatch(r"(19|20)\d\d", k)})   # same lata to nie klucze
            out.append({"nazwa": name, "dostep": e.get("dostep", ""), "temat": e.get("temat", ""),
                        "uwaga": e.get("uwaga", ""), "keys": keys,
                        "zakup": purchase if e.get("dostep") == "platna" else "",
                        "wydawcy": [dict(publishers[k], klucz=k) for k in e.get("wydawcy") or [] if k in publishers],
                        "linki": list(e.get("linki") or []),
                        "przywolana_przez": list(e.get("przywolana_przez") or []),
                        "przywolana_w": list(e.get("przywolana_w") or [])})
    return out


# Errata documents of the registry (F3-12): an errata sheet changes the specification documents of its own package.
# The ids are those of sources/oca-ocpp.yaml whose file is an errata sheet; tests/test_errata_import.py checks them.
ERRATA_DOCS = ("16E", "J16E", "201-E", "21-E")


# Protocol version of a requirement, taken from the document it cites first (document id prefix).
PROTOCOL_BY_DOC = (
    (re.compile(r"^201-"), ("OCPP", "2.0.1", "Edition 4")),
    (re.compile(r"^21-"), ("OCPP", "2.1", "Edition 2")),
    (re.compile(r"^(16|J16|S16|SWP4)"), ("OCPP", "1.6", "Edition 2")),
    (re.compile(r"^OCPI230"), ("OCPI", "2.3.0", None)),
    (re.compile(r"^OCPI221"), ("OCPI", "2.2.1", None)),
)


def protocol_version_of(tags: list[str]) -> tuple[str, str, str | None]:
    """(protocol, version, edition) for the first cited document with a known protocol; else the document id."""
    first = None
    for tag in tags:
        doc = split_tag(str(tag).strip().strip("[]"))[0]
        first = first or doc
        for rx, pv in PROTOCOL_BY_DOC:
            if rx.match(doc):
                return pv
    return (first or "unspecified", "unversioned", None)


# Authority of a registry file (`source.sources.authority_level`, ev_check). The mapping is by file name and is a proposal for the owner to confirm.
AUTHORITY = {"oca-ocpp": "official_standard", "evrf-ocpi": "official_standard", "hubject-oicp": "official_standard",
             "eclearing-ochp": "official_standard", "oasis-mqtt": "official_standard", "modbus": "official_standard",
             "sunspec": "official_standard", "safe-ocmf": "official_standard", "urzadzenia-polowe": "vendor_official"}


def authority_of(registry: str) -> str:
    stem = registry.rsplit(".", 1)[0]
    if stem in AUTHORITY:
        return AUTHORITY[stem]
    if stem.startswith(("eu-", "de-", "pl-", "us-")):
        return "regulator"
    return "official_standard"


def unavailable_matches(text: str, root: Path = ROOT, entries: list[dict] | None = None) -> list[dict]:
    """Normy i dokumenty niedostępne, o których mowa w tekście (pytaniu, znaczniku, odpowiedzi). `entries`: wpisy
    w postaci z `load_unavailable` z innego miejsca (np. z bazy platformy); bez nich czyta plik."""
    low = text.lower()
    hits = []
    for e in (load_unavailable(root) if entries is None else entries):
        if any(re.search(r"(?<![\w.])" + re.escape(k) + r"(?![\w])", low) for k in e["keys"]):
            hits.append({k: e[k] for k in ("nazwa", "dostep", "temat", "uwaga", "zakup", "wydawcy", "linki") if e[k]})
    return hits


DOSTEP_OPIS = {"platna": "normą płatną", "niezarejestrowana": "dokumentem jeszcze niepobranym",
               "zablokowany": "dokumentem z niedostępnego hosta",
               "licencja_poufna": "dokumentem objętym licencją z klauzulą poufności"}
UNAVAILABLE_NOTICE = ("Tej części nie da się sprawdzić w źródłach: {nazwa} jest {opis} i nie mamy treści tego dokumentu "
                      "(sources/niedostepne.yaml). Powiedz to na początku odpowiedzi i nie uzupełniaj z pamięci.")


CONFIDENTIAL_NOTICE = ("{nazwa} jest dokumentem poufnym: licencja zakazuje ujawniania treści. Baza nie opisuje go w "
                       "skillach; zgodność nazw komunikatów i pól sprawdzisz tylko werdyktem narzędzia "
                       "ev_confidential_check (tools/ev_kb_poufne.py). Powiedz to na początku odpowiedzi i nie "
                       "uzupełniaj treści z pamięci.")


PAID_NOTICE = " Projekt nie przewiduje zakupu norm płatnych (decyzja właściciela); zakup wymaga osobnej akceptacji."


def where_to_find(m: dict) -> str:
    """Linki do wydawcy i strony normy z wpisu niedostępnego (do komunikatów); adres niesprawdzony jest oznaczony."""
    parts = [f"{x['tytul']}: {x['url']}" + ("" if x.get("sprawdzony") else " [adres niesprawdzony]") for x in m.get("linki") or []]
    parts += [f"{x['nazwa']}: {x['url']}" + ("" if x.get("sprawdzony") else " [adres niesprawdzony]") for x in m.get("wydawcy") or []]
    return " Gdzie szukać: " + "; ".join(parts) + "." if parts else ""


def unavailable_notice(missing: list[dict]) -> str:
    return " ".join(CONFIDENTIAL_NOTICE.format(nazwa=m["nazwa"]) if m.get("dostep") == "licencja_poufna" else
                    UNAVAILABLE_NOTICE.format(nazwa=m["nazwa"], opis=DOSTEP_OPIS.get(m.get("dostep", ""), "niedostępny"))
                    + (PAID_NOTICE if m.get("zakup") == "nie-planowany" else "") + where_to_find(m)
                    for m in missing)


def check_tag(tag: str, sources: dict[str, Source], ddir: Path, texts: dict) -> TagResult:
    doc_id, rest = split_tag(tag)
    if doc_id not in sources:
        if unavailable_matches(tag):
            return TagResult(tag=tag, doc_id=doc_id, status="UNAVAILABLE")
        return TagResult(tag=tag, doc_id=doc_id, status="UNKNOWN_DOCUMENT")
    if not rest:
        return TagResult(tag=tag, doc_id=doc_id, status="OK")
    if doc_id not in texts:
        texts[doc_id] = load_text(doc_id, ddir)
    text = texts[doc_id]
    if text is None:
        return TagResult(tag=tag, doc_id=doc_id, status="NO_TEXT",
                         parts=[PartResult(part=p.strip(), status="NO_TEXT") for p in rest.split(",") if p.strip()])
    parts = locate(rest, text)
    statuses = {p.status for p in parts}
    if "SECTION_NOT_FOUND" in statuses:
        status = "SECTION_NOT_FOUND"
    elif "AMBIGUOUS_SECTION" in statuses:
        status = "AMBIGUOUS_SECTION"
    elif statuses == {"NIESPRAWDZONE"}:
        status = "NIESPRAWDZONE"
    else:
        status = "OK"
    return TagResult(tag=tag, doc_id=doc_id, status=status, parts=parts)


def extract_tags(text: str, sources: dict[str, Source]) -> list[tuple[int, str]]:
    found: list[tuple[int, str]] = []
    for n, line in enumerate(text.splitlines(), 1):
        spans = []
        for m in TAG_BACKTICK.finditer(line):
            head, _ = split_tag(m.group(1))
            if ID_LIKE.match(head) or head in sources:
                found.append((n, m.group(1).strip()))
                spans.append(m.span())
        for m in TAG_BARE.finditer(line):
            if any(a <= m.start() < b for a, b in spans):
                continue
            head, rest = split_tag(m.group(1))
            if head in sources or (ID_LIKE.match(head) and head not in PLACEHOLDER_IDS and LOCATOR_START.match(rest or "")):
                found.append((n, m.group(1).strip()))
    return found


# ───────────────────────────── wyszukiwanie i routing ─────────────────────────────

WORD = re.compile(r"[\wąćęłńóśźżĄĆĘŁŃÓŚŹŻ][\w.\-ąćęłńóśźżĄĆĘŁŃÓŚŹŻ]*")
STOP = {"jak", "czy", "jest", "się", "dla", "przy", "oraz", "albo", "który", "która", "które", "the", "and", "for",
        "with", "what", "how", "jaki", "jaka", "jakie", "nie", "tak", "też", "ile", "kiedy", "gdy", "aby", "żeby"}
# słowa pytań zadanych zwykłym językiem, które nie niosą treści (wyszukiwanie, 2026-12-10)
QUESTION_STOP = {"dzieje", "trakcie", "dalej", "przez", "jego", "jej", "ich", "ten", "tego", "tej", "już", "może",
                 "można", "należy", "trzeba", "sposób", "go", "when", "during", "does", "happens", "happen", "its",
                 "from", "into", "about", "this", "that", "there", "will", "after", "before", "often", "should", "which",
                 "who", "why", "where", "then", "than", "has", "have", "had", "was", "were", "been", "being", "our",
                 "your", "their", "them", "they", "his", "her", "asks", "ask"}
SHORT_TERMS = {"qr", "ac", "dc"}       # skróty dwuliterowe, które coś znaczą w pytaniu
GLOSSARY_FILE = Path(__file__).with_name("search_glossary.yaml")
_GLOSSARY: list[tuple[str, list[str]]] | None = None


def terms(text: str) -> list[str]:
    out = []
    for w in WORD.findall(text.lower()):
        w = w.strip(".-")
        if (len(w) >= 3 or w in SHORT_TERMS) and w not in STOP:
            out.append(w)
    return out


def glossary() -> list[tuple[str, list[str]]]:
    """Słownik zapytań (tools/search_glossary.yaml): (początek słowa, słowa dodawane do zapytania), dłuższe klucze
    najpierw. To nie jest wiedza: tylko poszerza pytanie o słowa, których używają rekordy."""
    global _GLOSSARY
    if _GLOSSARY is None:
        data = yaml.safe_load(GLOSSARY_FILE.read_text(encoding="utf-8")) if GLOSSARY_FILE.is_file() else {}
        _GLOSSARY = sorted(((str(k).lower(), [str(w).lower() for w in v or []]) for k, v in (data or {}).get("expand", {}).items()),
                           key=lambda kv: -len(kv[0]))
    return _GLOSSARY


def query_terms(text: str) -> list[tuple[str, float]]:
    """Słowa zapytania z wagami: słowa pytania (bez słów pytających) z wagą 1, słowa ze słownika zapytań z wagą 0,7.
    Gdy po usunięciu słów pytających nic nie zostaje, zostają słowa z `terms`."""
    base = terms(text)
    words = [w for w in base if w not in QUESTION_STOP] or base
    out: dict[str, float] = {}
    for w in words:
        out.setdefault(w, 1.0)
    for w in words:
        for key, extra in glossary():
            if w.startswith(key):
                for e in extra:
                    out.setdefault(e, 0.7)
                break
    return list(out.items())


def _stem(w: str) -> str:
    return w if len(w) <= 5 or not w.isalpha() else w[:max(5, len(w) - 3)]


def score(query_terms: list[str], text: str) -> int:
    low = text.lower()
    s = 0
    for t in set(query_terms):
        if t in low:
            s += 3
        elif _stem(t) != t and _stem(t) in low:
            s += 1
    return s


def blocks(path: Path) -> list[tuple[int, str]]:
    """Akapity i wypunktowania (z kontynuacjami) jako jednostki wyszukiwania; zwraca (pierwsza linia, tekst)."""
    out, cur, start, heading = [], [], 0, ""
    lines = path.read_text(encoding="utf-8").splitlines()
    skip = 0
    if lines and lines[0] == "---":                      # frontmatter skilla to opis, nie fakty
        skip = next((i for i in range(1, len(lines)) if lines[i] == "---"), 0) + 1
    for n, line in enumerate(lines, 1):
        if n <= skip:
            continue
        if line.startswith("#"):
            if cur:
                out.append((start, heading + "\n" + "\n".join(cur)))
            cur, heading = [], line.lstrip("# ").strip()
            continue
        new_item = bool(re.match(r"^\s{0,1}(- |\d+\. |\|)", line)) or not line.strip()
        if new_item and cur:
            out.append((start, heading + "\n" + "\n".join(cur)))
            cur = []
        if line.strip():
            if not cur:
                start = n
            cur.append(line)
    if cur:
        out.append((start, heading + "\n" + "\n".join(cur)))
    return out


def corpus(root: Path = ROOT) -> list[Path]:
    files = sorted((root / "skills").glob("*/SKILL.md")) + sorted((root / "skills").glob("*/references/*.md"))
    files += sorted(p for p in (root / "knowledge").rglob("*") if p.suffix in (".md", ".yaml") and p.is_file())
    unavailable = root / "sources" / "niedostepne.yaml"   # normy płatne i niedostępne: wyszukiwalne, nie cytowalne
    if unavailable.is_file():
        files.append(unavailable)
    return [p for p in files if "taksonomia-" not in p.name]


YAML_ITEM = re.compile(r"^\s{0,4}- (id|name|topic|norma|dokument):")
YAML_TOP = re.compile(r"^[A-Za-z_][\w-]*:")


def yaml_blocks(path: Path) -> list[tuple[int, str]]:
    """Plik YAML z wiedzą jako jednostki wyszukiwania: nagłówek pliku (klucze najwyższego poziomu przed pierwszą listą
    rekordów) i każdy rekord listy (krok procesu, wariant, wymaganie). Nagłówkiem bloku jest tytuł pliku, żeby rekord
    niósł temat pliku."""
    lines = path.read_text(encoding="utf-8").splitlines()
    title = next((ln.split(":", 1)[1].strip().strip("'\"") for ln in lines if re.match(r"^(title|name):", ln)), path.stem)
    out, cur, start = [], [], 1
    for n, line in enumerate(lines, 1):
        if (YAML_ITEM.match(line) or (YAML_TOP.match(line) and cur and YAML_ITEM.match(cur[0]))) and cur:
            out.append((start, title + "\n" + "\n".join(cur)))
            cur = []
        if not cur:
            start = n
        cur.append(line)
    if cur:
        out.append((start, title + "\n" + "\n".join(cur)))
    return out


_BLOCKS: dict[str, tuple[float, list[tuple[Path, int, str, str]]]] = {}
BM25_K1, BM25_B = 1.2, 0.75


def search_blocks(root: Path = ROOT) -> list[tuple[Path, int, str, str]]:
    """Wszystkie jednostki wyszukiwania korpusu: (plik, linia, tekst, tekst małymi literami); pamiętane do zmiany plików."""
    files = corpus(root)
    stamp = sum(p.stat().st_mtime_ns for p in files) + len(files)
    cached = _BLOCKS.get(str(root))
    if cached and cached[0] == stamp:
        return cached[1]
    out = []
    for path in files:
        for line, text in (yaml_blocks(path) if path.suffix == ".yaml" else blocks(path)):
            out.append((path, line, text, text.lower()))
    _BLOCKS[str(root)] = (stamp, out)
    return out


NAME_BOOST = 1.5


def _names_file(path: Path, words: set[str]) -> bool:
    """Czy zapytanie nazywa plik: wszystkie słowa nazwy pliku (HeartbeatInterval -> heartbeat, interval;
    send-local-authorization-list -> send, local, authorization, list) albo nazwa sklejona są wśród słów zapytania."""
    parts = [w.lower() for w in re.findall(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|\d+", path.stem)]
    if not parts or path.name in ("SKILL.md",):
        return False
    return "".join(parts) in words or all(p in words for p in parts)


def cmd_search(query: str, limit: int, sources: dict[str, Source], root: Path = ROOT) -> list[dict]:
    """Bloki najlepiej pasujące do pytania (BM25): każde słowo zapytania (z wagą z `query_terms`) liczy się tym mocniej,
    im rzadziej występuje w korpusie (idf), więc słowa ogólne („stacja”, „OCPP”) nie przeważają nad treścią pytania,
    a długi blok nie wygrywa samą długością."""
    import math
    q = query_terms(query)
    if not q:
        return []
    units = search_blocks(root)
    n = len(units) or 1
    idf: dict[str, float] = {}
    for t, _ in q:
        for form in {t, _stem(t)}:
            if form not in idf:
                df = sum(1 for u in units if form in u[3])
                idf[form] = math.log(1 + n / (1 + df))
    avg = sum(len(u[3]) for u in units) / n
    words = {t for t, _ in q}
    hits = []
    for path, line, text, low in units:
        s = 0.0
        norm = BM25_K1 * (1 - BM25_B + BM25_B * len(low) / avg)
        for t, w in q:
            tf, form, f = low.count(t), t, 1.0
            if not tf and _stem(t) != t:
                tf, form, f = low.count(_stem(t)), _stem(t), 0.5
            if tf:
                s += f * w * idf[form] * tf * (BM25_K1 + 1) / (tf + norm)
        if s:
            if _names_file(path, words):
                s *= NAME_BOOST
            body = text.split("\n", 1)[1] if "\n" in text else text
            s += 0.5 if TAG_BACKTICK.search(body) else 0
            hits.append({"score": round(s, 2), "file": path.relative_to(root).as_posix(), "line": line,
                         "section": text.split("\n", 1)[0], "text": body.strip()[:1500],
                         "tags": sorted({t for _, t in extract_tags(body, sources)})})
    hits.sort(key=lambda h: (-h["score"], h["file"], h["line"]))
    seen: dict[str, int] = {}
    first, rest = [], []
    for h in hits:                     # najwyżej 2 bloki jednego pliku przed blokami innych plików
        seen[h["file"]] = seen.get(h["file"], 0) + 1
        (first if seen[h["file"]] <= 2 else rest).append(h)
    return (first + rest)[:limit]


def _frontmatter(path: Path) -> dict:
    txt = path.read_text(encoding="utf-8")
    m = re.match(r"^---\n(.*?)\n---\n", txt, re.S)
    return yaml.safe_load(m.group(1)) if m else {}


def cmd_route(task: str, limit: int, root: Path = ROOT) -> dict:
    tax = yaml.safe_load((root / "taxonomy" / "taxonomy.yaml").read_text(encoding="utf-8"))
    skills = [(path.parent.name, _frontmatter(path)) for path in sorted((root / "skills").glob("*/SKILL.md"))]
    return route(task, limit, tax, skills)


def route(task: str, limit: int, tax: dict, skills: list[tuple[str, dict]]) -> dict:
    """Dopasowanie zadania do skilli i poddomen. `tax`: treść taxonomy.yaml, `skills`: (katalog, frontmatter SKILL.md)
    w kolejności katalogów. Te same dane mogą pochodzić z plików albo z bazy platformy."""
    q = terms(task)
    domains = []
    for d in tax.get("domains", []):
        for sd in d.get("subdomains", []) or [{}]:
            blob = " ".join(str(x) for x in [d.get("name"), d.get("name_en"), d.get("description"), d.get("key"),
                                               sd.get("name"), sd.get("key")] + list(sd.get("topics", []) or []))
            s = score(q, blob)
            if s:
                domains.append({"score": s, "domain": d["id"], "domain_name": d.get("name"),
                                "subdomain": sd.get("id"), "subdomain_name": sd.get("name"),
                                "priority": sd.get("priority") or d.get("priority"),
                                "skills": sd["skills"] if "skills" in sd else d.get("skills", [])})
    domains.sort(key=lambda x: (-x["score"], x["subdomain"] or x["domain"]))
    found = []
    for _dir, fm in skills:
        meta = fm.get("metadata", {}) or {}
        blob = " ".join([str(fm.get("description", "")), str(meta.get("slowa", ""))])
        s = score(q, blob)
        if s:
            found.append({"score": s, "skill": fm.get("name"), "description": fm.get("description")})
    found.sort(key=lambda x: (-x["score"], x["skill"]))
    built = {d for d, _fm in skills}
    for d in domains:
        d["skills_missing"] = [s for s in d["skills"] if s not in built]
    return {"skills": found[:limit], "domains": domains[:limit]}


# ───────────────────────────── treść skilli ─────────────────────────────


def list_skills(root: Path = ROOT) -> list[dict]:
    out = []
    for path in sorted((root / "skills").glob("*/SKILL.md")):
        fm = _frontmatter(path)
        refs = sorted(p.name for p in (path.parent / "references").glob("*.md")) if (path.parent / "references").is_dir() else []
        out.append({"skill": fm.get("name", path.parent.name), "description": fm.get("description", ""), "references": refs})
    return out


def read_skill(name: str, file: str | None = None, root: Path = ROOT) -> dict:
    """SKILL.md albo plik z references/; nazwy sprawdzane wobec listy plików (bez ścieżek z zewnątrz)."""
    skills = {s["skill"]: s for s in list_skills(root)}
    if name not in skills:
        return {"error": f"nieznany skill: {name}", "skills": sorted(skills)}
    base = root / "skills" / name
    if not file or file == "SKILL.md":
        path = base / "SKILL.md"
    else:
        fname = Path(file).name
        if fname not in skills[name]["references"]:
            return {"error": f"brak pliku {file} w {name}/references", "references": skills[name]["references"]}
        path = base / "references" / fname
    return {"skill": name, "file": path.relative_to(root).as_posix(), "references": skills[name]["references"],
            "content": path.read_text(encoding="utf-8")}


# ───────────────────────────── CLI ─────────────────────────────


def _print_check(results: list[tuple[str, int, TagResult]], verbose: bool) -> None:
    counts: dict[str, int] = {}
    for where, line, r in results:
        counts[r.status] = counts.get(r.status, 0) + 1
        if r.status in ("UNKNOWN_DOCUMENT", "SECTION_NOT_FOUND", "AMBIGUOUS_SECTION", "UNAVAILABLE") or verbose:
            bad = [p.part for p in r.parts if p.status in ("SECTION_NOT_FOUND", "AMBIGUOUS_SECTION")]
            extra = f" (brak: {', '.join(bad)})" if bad else ""
            print(f"{r.status:18} {where}:{line}  [{r.tag}]{extra}")
    summary = ", ".join(f"{k} {v}" for k, v in sorted(counts.items()))
    print(f"Znaczniki: {len(results)} ({summary})" if results else "Znaczniki: 0")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--docs", help="katalog pamięci podręcznej tekstów (domyślnie EV_KB_DOCS albo .cache/ev-kb)")
    ap.add_argument("--json", action="store_true", help="wynik jako JSON")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("route"); p.add_argument("task", nargs="+"); p.add_argument("--limit", type=int, default=5)
    p = sub.add_parser("search"); p.add_argument("query", nargs="+"); p.add_argument("--limit", type=int, default=5)
    p = sub.add_parser("cite"); p.add_argument("tag", nargs="+")
    p = sub.add_parser("check"); p.add_argument("paths", nargs="*", default=["-"])
    p.add_argument("--require-text", action="store_true", help="brak lokalnej kopii dokumentu to błąd")
    p.add_argument("-v", "--verbose", action="store_true", help="pokaż także znaczniki poprawne")
    p = sub.add_parser("index"); p.add_argument("files", nargs="+")
    p = sub.add_parser("skill"); p.add_argument("name", nargs="?"); p.add_argument("file", nargs="?")
    p = sub.add_parser("process", help="proces z knowledge/processes/ (bez argumentów: lista)"); p.add_argument("id", nargs="?"); p.add_argument("--query"); p.add_argument("--variant")
    p = sub.add_parser("action", help="akcja z knowledge/actions/"); p.add_argument("name", nargs="?"); p.add_argument("--protocol"); p.add_argument("--version"); p.add_argument("--category")
    p = sub.add_parser("message", help="komunikat protokołu z knowledge/messages/"); p.add_argument("name", nargs="?"); p.add_argument("--protocol"); p.add_argument("--version")
    p = sub.add_parser("requirements", help="wymagania z knowledge/requirements/"); p.add_argument("--topic"); p.add_argument("--artifact"); p.add_argument("--kind"); p.add_argument("--query")
    p = sub.add_parser("variable", help="zmienna konfiguracji z knowledge/variables/"); p.add_argument("id", nargs="?"); p.add_argument("--query")
    p = sub.add_parser("type", help="data type of message fields from knowledge/types/ (enumeration or class)")
    p.add_argument("name", nargs="?"); p.add_argument("--protocol"); p.add_argument("--query")
    p = sub.add_parser("equipment", help="site equipment from knowledge/equipment/ (OCPP Device Model components)")
    p.add_argument("id", nargs="?"); p.add_argument("--query"); p.add_argument("--category")
    p = sub.add_parser("site", help="charging site configuration from knowledge/site-configurations/")
    p.add_argument("id", nargs="?"); p.add_argument("--query")
    p = sub.add_parser("sources", help="registered sources (sources/*.yaml): summary, one source, or a filtered list"); p.add_argument("source", nargs="?"); p.add_argument("--registry"); p.add_argument("--query"); p.add_argument("--limit", type=int, default=50); p.add_argument("--offset", type=int, default=0)
    p = sub.add_parser("process-coverage", help="requirement coverage of a reference process by shared source tags"); p.add_argument("process"); p.add_argument("--variant"); p.add_argument("--topic", action="append"); p.add_argument("--requirement", action="append")
    p = sub.add_parser("process-validate", help="deterministic checks of a reference process definition"); p.add_argument("process")
    p = sub.add_parser("tests", help="OCA test cases (knowledge/tests/): summary, one test case or a filtered list")
    p.add_argument("id", nargs="?"); p.add_argument("--requirement"); p.add_argument("--use-case"); p.add_argument("--profile")
    p.add_argument("--system", choices=("evse", "csms")); p.add_argument("--query"); p.add_argument("--limit", type=int, default=50); p.add_argument("--offset", type=int, default=0)
    p = sub.add_parser("requirement-tests", help="OCA test cases linked to requirements by shared requirement ids")
    p.add_argument("--topic", action="append"); p.add_argument("--requirement", action="append")
    p = sub.add_parser("unavailable", help="register of unavailable standards and documents (sources/niedostepne.yaml)"); p.add_argument("--query"); p.add_argument("--access")
    args = ap.parse_args(argv)

    sources = load_sources()
    ddir = docs_dir(args.docs)
    out = lambda obj: print(json.dumps(obj, ensure_ascii=False, indent=2))  # noqa: E731

    if args.cmd == "route":
        res = cmd_route(" ".join(args.task), args.limit)
        if args.json:
            out(res)
        else:
            print("Skille:")
            for s in res["skills"] or [{"skill": "—", "description": "brak dopasowania", "score": 0}]:
                print(f"  {s['skill']}  ({s['score']})  {s['description']}")
            print("Domeny:")
            for d in res["domains"]:
                miss = f"; nieopracowane: {', '.join(d['skills_missing'])}" if d["skills_missing"] else ""
                print(f"  {d['subdomain'] or d['domain']} {d['domain_name']} / {d['subdomain_name']} "
                      f"[{d['priority']}] → {', '.join(d['skills']) or 'brak skilla'}{miss}")
        return 0

    if args.cmd == "search":
        res = cmd_search(" ".join(args.query), args.limit, sources)
        missing = unavailable_matches(" ".join(args.query))
        if args.json:
            out({"unavailable": missing, "hits": res} if missing else res)
        else:
            if missing:
                print("UWAGA: " + unavailable_notice(missing) + "\n")
            for h in res:
                print(f"── {h['file']}:{h['line']}  ({h['section']}; trafność {h['score']})")
                print(h["text"])
                print()
            if not res:
                print("Brak trafień. Baza może tego nie obejmować — nie uzupełniaj z pamięci (CLAUDE.md).")
        return 0

    if args.cmd == "cite":
        tag = " ".join(args.tag).strip().strip("`").strip("[]")
        doc_id, _ = split_tag(tag)
        src = sources.get(doc_id)
        if not src:
            missing = unavailable_matches(tag)
            if missing:
                msg = {"tag": tag, "status": "UNAVAILABLE", "unavailable": missing}
                out(msg) if args.json else print("UNAVAILABLE: " + unavailable_notice(missing))
                return 1
            msg = {"tag": tag, "status": "UNKNOWN_DOCUMENT"}
            out(msg) if args.json else print(f"UNKNOWN_DOCUMENT: {doc_id} nie ma w sources/*.yaml")
            return 1
        r = check_tag(tag, sources, ddir, {})
        if args.json:
            out({"source": asdict(src), "result": asdict(r)})
        else:
            print(f"{src.id}: {src.title}")
            print(f"  rejestr: sources/{src.registry}" + (f" (pakiet {src.package})" if src.package else ""))
            for k in ("url", "file", "date", "licence"):  # date: data dokumentu albo pobrania
                if getattr(src, k):
                    print(f"  {k}: {getattr(src, k)}")
            if src.sha256:
                print(f"  sha256{'' if src.sha_kind == 'file' else ' (html)'}: {src.sha256}")
            if src.note:
                print(f"  uwaga: {src.note}")
            print(f"  wynik: {r.status}")
            for p in r.parts:
                print(f"  · {p.part}: {p.status}" + (f" (linia {p.line})" if p.line else ""))
                if p.excerpt:
                    print("    " + p.excerpt.replace("\n", "\n    "))
        return 0 if r.status not in ("SECTION_NOT_FOUND",) else 1

    if args.cmd == "check":
        texts: dict = {}
        results: list[tuple[str, int, TagResult]] = []
        paths: list[Path | str] = []
        for p in args.paths:
            if p == "-":
                paths.append("-")
            elif Path(p).is_dir():
                paths += sorted(x for x in Path(p).rglob("*") if x.is_file() and x.suffix in (".md", ".yaml"))
            else:
                paths.append(Path(p))
        for p in paths:
            text = sys.stdin.read() if p == "-" else Path(p).read_text(encoding="utf-8")
            where = "stdin" if p == "-" else str(p)
            for line, tag in extract_tags(text, sources):
                results.append((where, line, check_tag(tag, sources, ddir, texts)))
        failing = {"UNKNOWN_DOCUMENT", "SECTION_NOT_FOUND", "AMBIGUOUS_SECTION", "UNAVAILABLE"} | ({"NO_TEXT"} if args.require_text else set())
        rc = 1 if any(r.status in failing for _, _, r in results) else 0
        if args.json:
            out({"ok": rc == 0, "results": [dict(asdict(r), where=w, line=n) for w, n, r in results]})
        else:
            _print_check(results, args.verbose)
            print("Werdykt: OK" if rc == 0 else "Werdykt: BŁĘDY")
        return rc

    if args.cmd == "skill":
        res = read_skill(args.name, args.file) if args.name else list_skills()
        if args.json:
            out(res)
        elif isinstance(res, list):
            for x in res:
                print(f"{x['skill']}: {x['description']}" + (f"\n  references: {', '.join(x['references'])}" if x["references"] else ""))
        elif "error" in res:
            print(res["error"])
            return 1
        else:
            print(res["content"])
        return 0

    if args.cmd == "index":
        res = cmd_index(args.files, ddir, sources)
        if args.json:
            out(res)
        else:
            for r in res:
                print(f"{r['status']:15} {r.get('id', '—'):10} {r['file']}" + (f"  {r['detail']}" if r.get("detail") else ""))
            print(f"Katalog: {ddir}")
        return 0 if all(r["status"] == "OK" for r in res) else 1

    if args.cmd in ("tests", "requirement-tests"):          # OCA test cases (G-021)
        import ev_test_links
        res = (ev_test_links.cmd_tests(args.id, args.requirement, args.use_case, args.profile, args.system, args.query,
                                       args.limit, args.offset) if args.cmd == "tests"
               else ev_test_links.cmd_requirement_tests(args.topic, args.requirement))
        out(res)
        return 1 if "error" in res else 0

    if args.cmd in ("process", "action", "message", "requirements", "variable", "type", "equipment", "site", "sources", "unavailable", "process-coverage", "process-validate"):   # wiedza ustrukturyzowana (docs/KNOWLEDGE-MODEL.md)
        import ev_kb_model
        if args.cmd in ("process-coverage", "process-validate"):
            import ev_process_check
            res = (ev_process_check.cmd_process_coverage(args.process, args.variant, args.topic, args.requirement)
                   if args.cmd == "process-coverage" else ev_process_check.cmd_process_validate(args.process))
        elif args.cmd == "sources":
            res = ev_kb_model.cmd_sources(args.source, args.registry, args.query, args.limit, args.offset)
        elif args.cmd == "unavailable":
            res = ev_kb_model.cmd_unavailable(args.query, args.access)
        elif args.cmd == "process":
            res = ev_kb_model.cmd_process(args.id, args.query, args.variant)
        elif args.cmd == "action":
            res = ev_kb_model.cmd_action(args.name, args.protocol, args.version, args.category)
        elif args.cmd == "message":
            res = ev_kb_model.cmd_message(args.protocol, args.name, args.version)
        elif args.cmd == "requirements":
            res = ev_kb_model.cmd_requirements(args.topic, args.artifact, args.kind, args.query)
        elif args.cmd == "type":
            res = ev_kb_model.cmd_type(args.name, args.protocol, args.query)
        elif args.cmd == "equipment":
            res = ev_kb_model.cmd_equipment(args.id, args.query, args.category)
        elif args.cmd == "site":
            res = ev_kb_model.cmd_site_configuration(args.id, args.query)
        else:
            res = ev_kb_model.cmd_variable(args.id, args.query)
        out(res)
        return 1 if "error" in res else 0
    return 2


if __name__ == "__main__":
    import sys as _sys
    for _stream in (_sys.stdin, _sys.stdout, _sys.stderr):   # Windows: konsola/rura bywa w cp125x, a narzędzia mówią UTF-8
        if _stream is not None and hasattr(_stream, "reconfigure"):
            _stream.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
