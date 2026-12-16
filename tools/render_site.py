#!/usr/bin/env python3
"""Przeglądarka wiedzy EV Intelligence: jeden plik HTML do czytania offline (docs/UZYCIE.md, sekcja 7).

Tylko podgląd. Niczego nie zmienia w repozytorium i nie da się w niej edytować: treść zmienia się wyłącznie przez
pliki w `skills/`, `sources/` i `taxonomy/` oraz bramkę `tools/skill_check.py`.

Widoki: mapa pokrycia (taksonomia → skill → pliki, liczba cytatów, luki), skill, plik, źródło (metadane z rejestru
i wszystkie miejsca, które je cytują), normy niedostępne, wyszukiwanie. Znaczniki `[ID §…]` i odwołania do plików
stają się linkami. Teksty dokumentów źródłowych (`.cache/`) NIE trafiają do pliku — licencje (CC BY-ND, eMIP poufny).

  python3 tools/render_site.py                  # → site/ev-intelligence.html
  python3 tools/render_site.py --out plik.html
"""
from __future__ import annotations

import argparse
import base64
import html
import json
import re
import sys
import urllib.parse
from collections import Counter, defaultdict
from pathlib import Path

import yaml

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import ev_kb  # noqa: E402
import ev_kb_model  # noqa: E402
import export_structurizr  # noqa: E402

DEFAULT_OUT = ROOT / "site" / "ev-intelligence.html"


# ───────────────────────────── Markdown → HTML (podzbiór używany w skillach) ─────────────────────────────

def _frontmatter(text: str) -> tuple[dict, str]:
    m = re.match(r"^---\n(.*?)\n---\n(.*)$", text, re.S)
    return ((yaml.safe_load(m.group(1)) or {}), m.group(2)) if m else ({}, text)


class Linker:
    """Zamienia znaczniki źródeł, odwołania do plików i nazwy skilli na linki wewnętrzne."""

    def __init__(self, sources: dict, skills: dict[str, list[str]]):
        self.sources = sources
        self.skills = skills

    def tag_link(self, tag: str) -> str | None:
        head, _ = ev_kb.split_tag(tag)
        if head in self.sources:
            return f'<a class="tag" href="#zrodlo--{html.escape(head)}" title="{html.escape(self.sources[head].title)}">[{html.escape(tag)}]</a>'
        return None

    def code(self, content: str, skill: str) -> str:
        raw = html.unescape(content)
        if raw.startswith("[") and raw.endswith("]"):
            link = self.tag_link(raw[1:-1])
            if link:
                return link
        m = re.fullmatch(r"(?:skills/(ev-[\w-]+)/)?references/([\w.-]+\.md)", raw)
        if m:
            sk = m.group(1) or skill
            if m.group(2) in self.skills.get(sk, []):
                return f'<a class="file" href="#plik--{sk}--{m.group(2)}"><code>{content}</code></a>'
        m = re.fullmatch(r"([\w.-]+\.md)", raw)
        if m and m.group(1) != "SKILL.md":
            own = [s for s, fs in self.skills.items() if m.group(1) in fs]
            sk = skill if skill in own else (own[0] if len(own) == 1 else None)
            if sk:
                return f'<a class="file" href="#plik--{sk}--{m.group(1)}"><code>{content}</code></a>'
        m = re.fullmatch(r"(ev-[\w-]+)(?:\s*\(`?([\w.-]+\.md)`?\))?", raw)
        if m and m.group(1) in self.skills:
            return f'<a class="skill" href="#skill--{m.group(1)}"><code>{content}</code></a>'
        m = re.fullmatch(r"sources/([\w.-]+\.yaml)", raw)
        if m:
            return f'<a href="#zrodla"><code>{content}</code></a>'
        return f"<code>{content}</code>"

    def inline(self, text: str, skill: str) -> str:
        out, pos = [], 0
        for m in re.finditer(r"`([^`]+)`", text):
            out.append(self._plain(text[pos:m.start()], skill))
            out.append(self.code(html.escape(m.group(1)), skill))
            pos = m.end()
        out.append(self._plain(text[pos:], skill))
        return "".join(out)

    def _plain(self, text: str, skill: str) -> str:
        t = html.escape(text)
        t = re.sub(r"\[([^\]]+)\]\(([^)\s]+)\)", lambda m: self._md_link(m, skill), t)
        t = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", t)
        t = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", r"<em>\1</em>", t)

        def bare(m: re.Match) -> str:
            return self.tag_link(html.unescape(m.group(1))) or m.group(0)
        return re.sub(r"\[([A-Z0-9][\w.-]*(?: [^\]]+)?)\](?!\()", bare, t)

    def _md_link(self, m: re.Match, skill: str) -> str:
        label, url = m.group(1), html.unescape(m.group(2))
        if re.match(r"https?://", url):
            return f'<a href="{html.escape(url)}" rel="noopener noreferrer" target="_blank">{label}</a>'
        name = url.split("#")[0].rsplit("/", 1)[-1]
        if name in self.skills.get(skill, []):
            return f'<a class="file" href="#plik--{skill}--{name}">{label}</a>'
        return label


# ───────────────────────────── diagram sekwencji (blok ```diagram-sekwencji w Markdown) ─────────────────────────────
# Diagram jest tekstem w pliku z treścią, więc `ev_kb check` sprawdza jego znaczniki jak resztę. Tu rysujemy go jako SVG.

SQ_COL, SQ_PAD, SQ_HEAD = 290, 24, 46
_TAG_RE = re.compile(r"\[([A-Z0-9][\w.-]*)((?: [^\]]+)?)\]")


def _wrap(text: str, width_px: float, char_px: float = 7.1) -> list[str]:
    n = max(12, int(width_px / char_px))
    out, cur = [], ""
    for w in text.split():
        if cur and len(cur) + 1 + len(w) > n:
            out.append(cur)
            cur = w
        else:
            cur = f"{cur} {w}".strip()
    return out + ([cur] if cur else [])


def _chips(src: str, x: float, y: float, linker: Linker, max_w: float) -> tuple[str, float]:
    """Chipy znaczników źródeł; zwraca SVG i wysokość."""
    parts, cx, cy = [], x, y
    for m in _TAG_RE.finditer(src or ""):
        tag = (m.group(1) + m.group(2)).strip()
        w = len(tag) * 6.7 + 14
        if cx + w > x + max_w and cx > x:
            cx, cy = x, cy + 22
        label = html.escape(tag)
        if m.group(1) in linker.sources:
            parts.append(f'<a href="#zrodlo--{html.escape(m.group(1))}"><title>{html.escape(linker.sources[m.group(1)].title)}</title>'
                         f'<rect class="sq-chip" x="{cx:.1f}" y="{cy:.1f}" width="{w:.1f}" height="18" rx="5"/>'
                         f'<text class="sq-chipt" x="{cx + 7:.1f}" y="{cy + 13:.1f}">{label}</text></a>')
        else:
            parts.append(f'<text class="sq-bad" x="{cx:.1f}" y="{cy + 13:.1f}">{label} (brak w rejestrze)</text>')
        cx += w + 6
    return "".join(parts), (cy - y + 18) if parts else 0


def _FULL_BTN() -> str:
    """Przycisk „pełne okno” przy diagramie (JavaScript otwiera diagram w oknie dialogowym na cały ekran)."""
    return (f'<button type="button" class="seq-full js-on" title="{html.escape(_txt(L("Open the diagram in a full window", "Otwórz diagram w pełnym oknie"), "en"))}">'
            f'{L("Full window", "Pełne okno")}</button>')


def _sq_count(n: int, x: float, y: float) -> tuple[str, float]:
    """A plain "N tags" line in place of the chips (process page, UX v3.2 U8: the tags are in the step inspector)."""
    if not n:
        return "", 0
    return f'<text class="sq-cnt" x="{x:.1f}" y="{y + 13:.1f}">{n} {"tag" if n == 1 else "tags"}</text>', 18


def _sq_group(body: list, start: int, st: dict, n: int, box: tuple[float, float, float, float]) -> None:
    """Wrap the parts of one step drawn since `start` in a focusable group that names the step (key `krok`)."""
    if "krok" not in st:
        return
    x, y, w, h = box
    label = html.escape((f"Step {n}: " if n else "Note: ") + str(st.get("tekst") or st.get("notka") or ""))
    num = f' data-n="{n}"' if n else ""
    body[start:] = [f'<g class="sq-step" data-step="{html.escape(str(st["krok"]))}"{num} tabindex="0" role="button" aria-label="{label}">'
                    f'<rect class="sq-hit" x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="8"/>' + "".join(body[start:]) + "</g>"]


def render_sequence(src: str, linker: Linker, col: float = SQ_COL) -> str:
    try:
        spec = yaml.safe_load(src) or {}
        people = [(str(u["id"]), str(u["nazwa"])) for u in spec["uczestnicy"]]
        steps = spec["kroki"]
    except Exception as exc:                       # zły blok: pokaż tekst i błąd, nie przerywaj strony
        return f'<p class="gap">Diagram nieczytelny: {html.escape(str(exc))}</p><pre><code>{html.escape(src)}</code></pre>'
    xs = {pid: SQ_PAD + col * i + col / 2 for i, (pid, _) in enumerate(people)}
    width = SQ_PAD * 2 + col * len(people)
    body, y, n = [], SQ_HEAD + 34, 0
    for st in steps:
        start = len(body)
        if "notka" in st:
            lines = _wrap(str(st["notka"]), width - 2 * SQ_PAD - 28)
            if "ile" in st:
                chips, ch = _sq_count(int(st["ile"]), SQ_PAD + 14, y + 12 + 18 * len(lines))
            else:
                chips, ch = _chips(str(st.get("zrodla", "")), SQ_PAD + 14, y + 12 + 18 * len(lines), linker, width - 2 * SQ_PAD - 28)
            h = 16 + 18 * len(lines) + (ch + 8 if ch else 0)
            body.append(f'<rect class="sq-note" x="{SQ_PAD}" y="{y}" width="{width - 2 * SQ_PAD}" height="{h}" rx="8"/>')
            body += [f'<text class="sq-notet" x="{SQ_PAD + 14}" y="{y + 20 + 18 * k}">{html.escape(l)}</text>' for k, l in enumerate(lines)]
            body.append(chips)
            _sq_group(body, start, st, 0, (SQ_PAD - 4, y - 4, width - 2 * SQ_PAD + 8, h + 8))
            y += h + 18
            continue
        n += 1
        x1, x2 = xs[str(st["od"])], xs[str(st["do"])]
        left, span = min(x1, x2), abs(x2 - x1)
        lines = _wrap(str(st["tekst"]), span - 40)
        ty = y
        body.append(f'<circle class="sq-num" cx="{left + 14}" cy="{ty + 2}" r="10"/><text class="sq-numt" x="{left + 14}" y="{ty + 6}">{n}</text>')
        body += [f'<text class="sq-txt" x="{left + 30}" y="{ty + 7 + 18 * k}">{html.escape(l)}</text>' for k, l in enumerate(lines)]
        ay = ty + 18 * len(lines) + 4
        d = 1 if x2 > x1 else -1
        kl = " " + str(st["klasa"]) if st.get("klasa") else ""
        body.append(f'<line class="sq-arrow{kl}" x1="{x1 + 6 * d}" y1="{ay}" x2="{x2 - 9 * d}" y2="{ay}"/>'
                    f'<path class="sq-head{kl}" d="M{x2 - 2 * d} {ay} L{x2 - 12 * d} {ay - 5} L{x2 - 12 * d} {ay + 5} Z"/>')
        if "ile" in st:
            chips, ch = _sq_count(int(st["ile"]), left + 30, ay + 8)
        else:
            chips, ch = _chips(str(st.get("zrodla", "")), left + 30, ay + 8, linker, span - 40)
        body.append(chips)
        _sq_group(body, start, st, n, (left - 2, ty - 14, span + 4, ay + 8 + ch - ty + 22))
        y = ay + 8 + ch + 22
    bottom = y + 6                                  # nazwy uczestników także na dole (długie diagramy)
    height = bottom + SQ_HEAD + 6
    heads = []
    for pid, name in people:
        x = xs[pid]
        heads.append(f'<line class="sq-life" x1="{x}" y1="{SQ_HEAD + 8}" x2="{x}" y2="{bottom}"/>')
        for by in (4, bottom):
            heads.append(f'<rect class="sq-box" x="{x - col / 2 + 18}" y="{by}" width="{col - 36}" height="{SQ_HEAD}" rx="10"/>'
                         f'<text class="sq-boxt" x="{x}" y="{by + SQ_HEAD / 2 + 5}">{html.escape(name)}</text>')
    title = html.escape(str(spec.get("tytul", "Diagram sekwencji")))
    return (f'<figure class="seq"><figcaption>{title} {_FULL_BTN()}</figcaption><div class="seqwrap"><svg viewBox="0 0 {width:.0f} {height:.0f}" '
            f'width="{width:.0f}" role="img" aria-label="{title}" xmlns="http://www.w3.org/2000/svg">' + "".join(heads) + "".join(body)
            + "</svg></div></figure>")


CX_COL, CX_ROW, CX_W, CX_H = 340, 230, 200, 56


def render_context(src: str, linker: Linker) -> str:
    """Diagram kontekstu: węzły na siatce (kol, wiersz) i podpisane połączenia ze znacznikami źródeł."""
    try:
        spec = yaml.safe_load(src) or {}
        nodes = {str(n["id"]): n for n in spec["wezly"]}
        edges = spec.get("polaczenia", [])
    except Exception as exc:
        return f'<p class="gap">Diagram nieczytelny: {html.escape(str(exc))}</p><pre><code>{html.escape(src)}</code></pre>'
    pos = {k: (40 + CX_COL * float(n["kol"]) + CX_W / 2, 30 + CX_ROW * float(n["wiersz"]) + CX_H / 2) for k, n in nodes.items()}
    width = 80 + CX_COL * (max(float(n["kol"]) for n in nodes.values())) + CX_W
    height = 60 + CX_ROW * (max(float(n["wiersz"]) for n in nodes.values())) + CX_H

    def border(x1, y1, x2, y2):                  # punkt na krawędzi prostokąta węzła (x1, y1) w stronę (x2, y2)
        dx, dy = x2 - x1, y2 - y1
        if dx == 0 and dy == 0:
            return x1, y1
        s = min((CX_W / 2 + 6) / abs(dx) if dx else 1e9, (CX_H / 2 + 6) / abs(dy) if dy else 1e9)
        return x1 + dx * s, y1 + dy * s

    lines, labels = [], []
    for e in edges:
        (x1, y1), (x2, y2) = pos[str(e["od"])], pos[str(e["do"])]
        ax, ay = border(x1, y1, x2, y2)
        bx, by = border(x2, y2, x1, y1)
        cls = "cx-edge dashed" if e.get("przerywana") else "cx-edge"
        lines.append(f'<line class="{cls}" x1="{ax:.1f}" y1="{ay:.1f}" x2="{bx:.1f}" y2="{by:.1f}"/>')
        if e.get("strzalka"):
            import math
            ang = math.atan2(by - ay, bx - ax)
            pts = [(bx, by), (bx - 11 * math.cos(ang - .45), by - 11 * math.sin(ang - .45)), (bx - 11 * math.cos(ang + .45), by - 11 * math.sin(ang + .45))]
            lines.append('<path class="cx-head" d="M' + " L".join(f"{x:.1f} {y:.1f}" for x, y in pts) + ' Z"/>')
        mx, my = (ax + bx) / 2 + float(e.get("dx", 0)), (ay + by) / 2 + float(e.get("dy", 0))
        tl = _wrap(str(e["tekst"]), 190, 6.6)
        chips, ch = _chips(str(e.get("zrodla", "")), mx - 95, my + 6 + 15 * len(tl) - 8, linker, 190)
        bh = 10 + 15 * len(tl) + (ch + 6 if ch else 0)
        labels.append(f'<rect class="cx-lbl" x="{mx - 101:.1f}" y="{my - 14:.1f}" width="202" height="{bh:.1f}" rx="7"/>'
                      + "".join(f'<text class="cx-lblt" x="{mx:.1f}" y="{my + 15 * k:.1f}">{html.escape(l)}</text>' for k, l in enumerate(tl))
                      + chips)
    boxes = []
    for k, n in nodes.items():
        x, y = pos[k]
        cls = "cx-node muted-node" if n.get("wyszarz") else "cx-node"
        boxes.append(f'<rect class="{cls}" x="{x - CX_W / 2:.1f}" y="{y - CX_H / 2:.1f}" width="{CX_W}" height="{CX_H}" rx="12"/>')
        nl = _wrap(str(n["nazwa"]), CX_W - 20, 7.4)
        y0 = y + 5 - 8 * (len(nl) - 1)
        boxes += [f'<text class="cx-nodet" x="{x:.1f}" y="{y0 + 16 * i:.1f}">{html.escape(l)}</text>' for i, l in enumerate(nl)]
    title = html.escape(str(spec.get("tytul", "Diagram kontekstu")))
    return (f'<figure class="seq"><figcaption>{title} {_FULL_BTN()}</figcaption><div class="seqwrap"><svg viewBox="0 0 {width:.0f} {height:.0f}" '
            f'width="{width:.0f}" role="img" aria-label="{title}" xmlns="http://www.w3.org/2000/svg">' + "".join(lines) + "".join(boxes)
            + "".join(labels) + "</svg></div></figure>")


def md_to_html(text: str, linker: Linker, skill: str) -> str:
    lines = text.splitlines()
    out: list[str] = []
    i = 0
    para: list[str] = []

    def flush() -> None:
        if para:
            out.append("<p>" + linker.inline(" ".join(para), skill) + "</p>")
            para.clear()

    while i < len(lines):
        ln = lines[i]
        if ln.startswith("```"):
            flush()
            j = i + 1
            while j < len(lines) and not lines[j].startswith("```"):
                j += 1
            if ln.strip() == "```diagram-sekwencji":
                out.append(render_sequence("\n".join(lines[i + 1:j]), linker))
            elif ln.strip() == "```diagram-kontekstu":
                out.append(render_context("\n".join(lines[i + 1:j]), linker))
            else:
                out.append("<pre><code>" + html.escape("\n".join(lines[i + 1:j])) + "</code></pre>")
            i = j + 1
            continue
        m = re.match(r"^(#{1,6})\s+(.*)$", ln)
        if m:
            flush()
            lvl = min(len(m.group(1)) + 1, 6)
            out.append(f"<h{lvl}>{linker.inline(m.group(2), skill)}</h{lvl}>")
            i += 1
            continue
        if ln.startswith("|") and i + 1 < len(lines) and re.match(r"^\|[\s:|-]+\|\s*$", lines[i + 1]):
            flush()
            cells = lambda r: [c.strip() for c in r.strip().strip("|").split("|")]  # noqa: E731
            head = cells(ln)
            rows = []
            i += 2
            while i < len(lines) and lines[i].startswith("|"):
                rows.append(cells(lines[i]))
                i += 1
            t = ["<div class='tbl'><table><thead><tr>" + "".join(f"<th>{linker.inline(c, skill)}</th>" for c in head) + "</tr></thead><tbody>"]
            t += ["<tr>" + "".join(f"<td>{linker.inline(c, skill)}</td>" for c in r) + "</tr>" for r in rows]
            out.append("".join(t) + "</tbody></table></div>")
            continue
        m = re.match(r"^(\s*)([-*]|\d+\.)\s+(.*)$", ln)
        if m:
            flush()
            ordered = m.group(2)[0].isdigit()
            items: list[str] = []
            while i < len(lines):
                mm = re.match(r"^(\s*)([-*]|\d+\.)\s+(.*)$", lines[i])
                if mm:
                    depth = len(mm.group(1)) // 2
                    items.append(("  " * depth) + mm.group(3))
                    i += 1
                elif lines[i].startswith("  ") and lines[i].strip() and items:
                    items[-1] += " " + lines[i].strip()
                    i += 1
                else:
                    break
            tag = "ol" if ordered else "ul"
            body = "".join(f"<li class='d{(len(x) - len(x.lstrip(' '))) // 2}'>{linker.inline(x.strip(), skill)}</li>" for x in items)
            out.append(f"<{tag}>{body}</{tag}>")
            continue
        if ln.startswith(">"):
            flush()
            out.append("<blockquote>" + linker.inline(ln.lstrip("> "), skill) + "</blockquote>")
            i += 1
            continue
        if not ln.strip() or ln.strip().startswith("<!--"):
            flush()
            i += 1
            continue
        para.append(ln.strip())
        i += 1
    flush()
    return "\n".join(out)


# ───────────────────────────── dane ─────────────────────────────

def _plain_text(s: str) -> str:
    """Fragment do podglądu bez znaczników Markdown (**, `, tabele, nagłówki)."""
    s = re.sub(r"\*\*|__|`", "", s)
    s = re.sub(r"\s*\|\s*", " · ", s)
    s = re.sub(r"(^|\s)#{1,6}\s", r"\1", s)
    s = re.sub(r"(\s*·)+", " ·", re.sub(r"\s+", " ", s))
    return s.strip(" ·")


class Bi(str):
    """Fragment HTML, którego `_e` nie escapuje. Strona jest tylko po angielsku: wartość to angielski tekst, a atrybuty `en` i `pl`
    trzymają czysty tekst (`pl` to dawna polska wersja, używana już tylko do wskazania oryginału w danych)."""
    en: str = ""
    pl: str = ""


def L(en: str, pl: str = "", raw: bool = False) -> Bi:
    """Tekst interfejsu po angielsku. Drugi argument (polska wersja) jest ignorowany; zostaje do sprzątnięcia w osobnym kroku."""
    esc = (lambda s: s) if raw else html.escape
    b = Bi(esc(en))
    b.en, b.pl = en, pl or en
    return b


def LH(en: str, pl: str = "") -> Bi:
    return L(en, pl, raw=True)


def _txt(x, lang: str) -> str:
    """Czysty tekst w danym języku z wartości `Bi` albo zwykłego napisu."""
    return getattr(x, lang, None) or str(x or "") if isinstance(x, Bi) else str(x or "")


def _tr(en: str | None, pl):
    """Dwujęzyczna wartość, gdy jest tłumaczenie; inaczej oryginał (po polsku)."""
    return L(str(en), str(pl)) if en else pl


def load_i18n(root: Path) -> dict:
    """Warstwa angielska z i18n/en/*.yaml; polskie pliki są źródłem prawdy, tu tylko tłumaczenia metadanych."""
    base = root / "i18n" / "en"

    def y(name: str) -> dict:
        f = base / name
        return (yaml.safe_load(f.read_text(encoding="utf-8")) or {}) if f.exists() else {}
    return {"taxonomy": y("taxonomy.yaml"), "skills": y("skills.yaml"), "registers": y("registers.yaml"),
            "files": y("files.yaml")}


def build_data(root: Path = ROOT) -> dict:
    sources = ev_kb.load_sources(root)
    tax = yaml.safe_load((root / "taxonomy" / "taxonomy.yaml").read_text(encoding="utf-8"))
    i18n = load_i18n(root)
    en_tax, en_skills, en_reg = i18n["taxonomy"], i18n["skills"], i18n["registers"]
    en_titles = i18n["files"].get("titles") or {}
    skill_files: dict[str, list[str]] = {}
    for p in sorted((root / "skills").glob("*/SKILL.md")):
        refs = sorted(f.name for f in (p.parent / "references").glob("*.md")) if (p.parent / "references").is_dir() else []
        skill_files[p.parent.name] = ["SKILL.md"] + refs
    linker = Linker(sources, skill_files)

    files, cites = [], defaultdict(list)
    skills = {}
    for name, names in skill_files.items():
        sk_tags = 0
        for fname in names:
            path = root / "skills" / name / (fname if fname == "SKILL.md" else f"references/{fname}")
            text = path.read_text(encoding="utf-8")
            fm, body = _frontmatter(text) if fname == "SKILL.md" else ({}, text)
            if fname == "SKILL.md":
                meta = fm.get("metadata") or {}
                en_s = en_skills.get(name) or {}
                skills[name] = {"description": _tr(en_s.get("description"), fm.get("description", "")),
                                "katalog": _tr(en_s.get("katalog"), meta.get("katalog", "")),
                                "przeglad": str(meta.get("przeglad", "")), "files": names}
            tags = ev_kb.extract_tags(text, sources)
            sk_tags += len(tags)
            docs = sorted({ev_kb.split_tag(t)[0] for _, t in tags if ev_kb.split_tag(t)[0] in sources})
            for line, t in tags:
                head = ev_kb.split_tag(t)[0]
                if head in sources:
                    cites[head].append({"skill": name, "file": fname, "line": line, "tag": t})
            title = next((ln.lstrip("# ").strip() for ln in body.splitlines() if ln.startswith("# ")), fname)
            files.append({"skill": name, "file": fname, "title": _tr(en_titles.get(f"{name}/{fname}"), title),
                          "tags": len(tags), "docs": docs,
                          "html": md_to_html(body, linker, name), "text": re.sub(r"\s+", " ", body)})
        skills[name]["tags"] = sk_tags
        skills[name]["docs"] = sorted({d for f in files if f["skill"] == name for d in f["docs"]})

    domains = []
    for d in tax.get("domains", []):
        subs = []
        for s in d.get("subdomains", []) or []:
            owners = s["skills"] if "skills" in s else d.get("skills", [])
            topics = [t if isinstance(t, str) else "; ".join(f"{k}: {v}" for k, v in t.items()) for t in s.get("topics", [])]
            en_s = (en_tax.get("subdomains") or {}).get(s["id"]) or {}
            en_topics = en_s.get("topics") or []
            if len(en_topics) == len(topics):
                topics = [L(e, p) for e, p in zip(en_topics, topics)]
            subs.append({"id": s["id"], "name": _tr(en_s.get("name"), s["name"]), "priority": s.get("priority", ""),
                         "topics": topics, "skills": owners, "explicit": "skills" in s})
        domains.append({"id": d["id"], "name": _tr(d.get("name_en"), d["name"]), "priority": d.get("priority", ""),
                        "description": _tr((en_tax.get("domains") or {}).get(d["id"]), d.get("description", "")),
                        "skills": d.get("skills", []), "subdomains": subs})

    src = {}
    en_lic = {x["pl"]: x["en"] for x in en_reg.get("licences", [])}
    for sid, s in sources.items():
        src[sid] = {"title": _tr((en_reg.get("titles") or {}).get(sid), s.title), "url": s.url, "date": s.date, "published": s.published, "retrieved": s.retrieved,
                    "licence": _tr(en_lic.get(s.licence), s.licence), "registry": s.registry,
                    "package": s.package, "sha256": s.sha256, "file": getattr(s, "file", "") or "",
                    "superseded_by": getattr(s, "superseded_by", "") or "",
                    "note": _tr((en_reg.get("source_notes") or {}).get(sid), s.note), "cites": cites.get(sid, [])}
    unavailable = []
    data = yaml.safe_load((root / "sources" / "niedostepne.yaml").read_text(encoding="utf-8")) or {}
    en_un = {x["name"]: x for x in en_reg.get("unavailable", [])}
    en_access = en_reg.get("access") or {}
    publishers = data.get("wydawcy") or {}
    no_purchase = (data.get("decyzja_platne") or {}).get("zakup") == "nie-planowany"
    for section in ("normy_platne", "niezarejestrowane"):
        for e in data.get(section, []) or []:
            name = str(e.get("norma") or e.get("dokument") or "")
            en_e = en_un.get(name) or {}
            access = e.get("dostep", "")
            unavailable.append({"key": name, "name": _tr(en_e.get("name_en"), name), "access": _tr(en_access.get(access), access),
                                "topic": _tr(en_e.get("topic"), e.get("temat", "")),
                                "cited_by": [_tr((en_reg.get("cited_by") or {}).get(x), x) for x in e.get("przywolana_przez", []) or []],
                                "skills": e.get("przywolana_w", []) or [],
                                "paid": access == "platna", "no_purchase": access == "platna" and no_purchase,
                                "links": [{"title": x["tytul"], "url": x["url"], "verified": bool(x.get("sprawdzony"))}
                                          for x in e.get("linki") or []],
                                "publishers": [{"name": publishers[k]["nazwa"], "url": publishers[k]["url"],
                                                "verified": bool(publishers[k].get("sprawdzony"))}
                                               for k in e.get("wydawcy") or [] if k in publishers],
                                "note": _tr(en_e.get("note"), e.get("uwaga", ""))})
    skill_doc: dict[tuple[str, str], int] = defaultdict(int)
    for sid, cs in cites.items():
        for c in cs:
            skill_doc[(c["skill"], sid)] += 1
    skill_skill: dict[tuple[str, str], int] = defaultdict(int)
    for f in files:
        for other in skill_files:
            if other != f["skill"]:
                n = len(re.findall(r"(?<![\w-])" + re.escape(other) + r"(?![\w-])", f["text"]))
                if n:
                    skill_skill[(f["skill"], other)] += n
    graph = {"skill_doc": [[s, d, n] for (s, d), n in sorted(skill_doc.items())],
             "skill_skill": [[a, b, n] for (a, b), n in sorted(skill_skill.items())]}
    for f in files:                                   # linki zwrotne: które pliki wspominają ten plik (albo skill)
        needle = f["skill"] if f["file"] == "SKILL.md" else f["file"]
        back = []
        for g in files:
            if g is f or (f["file"] == "SKILL.md" and g["skill"] == f["skill"]):
                continue
            i = g["text"].find(needle)
            if i >= 0:
                back.append({"skill": g["skill"], "file": g["file"], "snippet": _plain_text(g["text"][max(0, i - 80):i + 80])})
        f["backlinks"] = back
    model = ev_kb_model.load_model(root)
    unav: dict[str, dict] = {}

    def collect(node):
        if isinstance(node, dict):
            for n in node.get("unavailable") or []:
                if isinstance(n, str) and n not in unav:
                    hits = ev_kb.unavailable_matches(n, root)
                    unav[n] = hits[0] if hits else {}
            for v in node.values():
                collect(v)
        elif isinstance(node, list):
            for v in node:
                collect(v)
    collect(model)
    kb = {k: model[k] for k in ("processes", "actions", "messages", "requirements", "variables")}
    kb["equipment"], kb["sites"] = model.get("equipment") or {}, model.get("site-configurations") or {}
    kb["unav"] = unav
    version = (root / "VERSION").read_text(encoding="utf-8").strip() if (root / "VERSION").exists() else ""
    return {"version": version, "taxonomy_version": str((tax.get("taxonomy") or {}).get("version", "")),
            "domains": domains, "skills": skills, "files": files, "sources": src, "unavailable": unavailable,
            "graph": graph, "kb": kb,
            "facets": {k: list((v or {}).get("values") or []) for k, v in (tax.get("facets") or {}).items()}}


# ───────────────────────────── strona: trzy panele (drzewo kategorii · notatka · kontekst) ─────────────────────────────
# Każdy widok to <section> w nieaktywnym <template data-view>; router w JavaScript wstawia widok do <main> dopiero przy
# pierwszym wejściu (decyzja właściciela 2026-12-06: strona może wymagać JavaScript). Dzięki temu DOM ma tylko otwarte
# widoki, a funkcja viewSource() jest szwem: później widoki i dane (F5-14, F5-15) może dostarczać serwer.

def _e(s) -> str:
    if isinstance(s, Bi):
        return str(s)
    return html.escape(str(s if s is not None else ""))


def _cut(t: str, n: int) -> str:
    """Skraca czysty tekst do n znaków na granicy słowa (gdy jest w drugiej połowie) i dodaje „…”."""
    if len(t) <= n:
        return t
    c = t[:n]
    sp = c.rfind(" ")
    if sp >= n // 2:
        c = c[:sp]
    return c.rstrip(" ,;:·—-(") + "…"


def _trunc(s, n: int):
    """Skraca tytuł do n znaków; dla tekstu dwujęzycznego skraca każdą wersję osobno (nie znaczniki HTML)."""
    return L(_cut(s.en, n), _cut(s.pl, n)) if isinstance(s, Bi) else _e(_cut(str(s), n))


def _n(k: int, one: str, many: str = "") -> str:
    """Liczba z rzeczownikiem w liczbie pojedynczej albo mnogiej (angielski: 1 step, 2 steps)."""
    return f"{k} {one if k == 1 else (many or one + 's')}"


_PL_RE = re.compile(r"[ąćęłńśźżĄĆĘŁŃŚŹŻ]|\b(oraz|się|dla|przez|jest|lub|albo|między|i|z|ze|w|we|na|od|po)\b(?![.-])"
                    r"|\w(acja|acji|ania|anie|enia|enie|owe|owy|alne|alny|ości|ość)\b")
_PL_BADGE = '<span class="lang" title="Written in Polish; the English translation is planned">PL</span>'


def _pl(text) -> str:
    """Znacznik „PL” przy treści, która jest jeszcze po polsku (heurystyka: polskie litery, częste słowa i końcówki)."""
    t = _txt(text, "en") if isinstance(text, Bi) else str(text or "")
    return " " + _PL_BADGE if _PL_RE.search(t) else ""


def _src_title(s: dict) -> str:
    """Tytuł dokumentu z rejestru; gdy rejestr go nie podaje, nazwa pliku (też pole rejestru)."""
    return _txt(s.get("title"), "en") or s.get("file") or ""


# Ikony kreskowe (siatka 24 px) w stylu innego repozytorium wewnętrznego.
ICONS = {
    "home": ["M4 11l8-7 8 7", "M6 10v10h12V10", "M10 20v-5h4v5"],
    "overview": ["M4 13h4l1.5 3h5L16 13h4", "M5 5h14l1 8v6H4v-6z"],
    "graph": ["M4 7h11l-3-3", "M20 17H9l3 3", "M15 7l-3 3", "M9 17l3-3"],
    "file": ["M7 3h7l5 5v13H7z", "M14 3v5h5"],
    "lock": ["M6 11h12v9H6z", "M8.5 11V8a3.5 3.5 0 0 1 7 0v3"],
    "search": ["M4 11a7 7 0 1 0 14 0a7 7 0 1 0 -14 0", "m20 20-3.5-3.5"],
    "flow": ["M4 4h6v6H4z", "M14 14h6v6h-6z", "M10 7h4a2 2 0 0 1 2 2v5"],
    "bolt": ["M13 3 5 14h6l-1 7 8-11h-6z"],
    "users": ["M9 11a3 3 0 1 0 0-6a3 3 0 0 0 0 6z", "M3 20c0-3.3 2.7-6 6-6s6 2.7 6 6", "M16 5.5a3 3 0 0 1 0 5.5", "M18 14.3c1.8.7 3 2.4 3 4.7"],
    "code": ["m8 8-4 4 4 4", "m16 8 4 4-4 4"],
    "menu": ["M4 7h16", "M4 12h16", "M4 17h16"],
    "server": ["M4 4h16v6H4z", "M4 14h16v6H4z", "M8 7h.01", "M8 17h.01"],
    "check": ["M5 12l4 4 10-10"],
    "sync": ["M20 11a8 8 0 0 0-14.9-4", "M4 4v4h4", "M4 13a8 8 0 0 0 14.9 4", "M20 20v-4h-4"],
    "book": ["M4 5h7v15H4z", "M13 5h7v15h-7z"],
    "compare": ["M7 4v16", "M17 4v16", "M4 8h6", "M14 16h6"],
    "alert": ["M12 3 2 20h20z", "M12 10v4", "M12 17h.01"],
    "close": ["M6 6l12 12", "M18 6 6 18"],
    "play": ["M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18z", "M10 8.5v7l5.5-3.5z"],
    "prev": ["m15 6-6 6 6 6"],
    "next": ["m9 6 6 6-6 6"],
    # action categories (UX v4, stage V3)
    "plug": ["M9 3v5", "M15 3v5", "M6 8h12v3a6 6 0 0 1-12 0z", "M12 17v4"],
    "key": ["M8 15a4 4 0 1 0 0-8a4 4 0 0 0 0 8z", "M11 10l9-6", "M17 6l2 3", "M14 8l2 3"],
    "arrow": ["M5 12h14", "m13 6 6 6-6 6"],
    "gear": ["M12 15a3 3 0 1 0 0-6a3 3 0 0 0 0 6z", "M12 2v3", "M12 19v3", "M2 12h3", "M19 12h3", "m4.9 4.9 2.1 2.1", "m17 17 2.1 2.1", "m4.9 19.1 2.1-2.1", "m17 7 2.1-2.1"],
    "power": ["M12 3v8", "M6.3 7.3a8 8 0 1 0 11.4 0"],
    "calendar": ["M4 6h16v14H4z", "M4 10h16", "M8 3v4", "M16 3v4"],
    "card": ["M3 6h18v12H3z", "M3 10h18", "M7 15h4"],
    "gauge": ["M4 18a8 8 0 1 1 16 0", "m12 14 4-4"],
    "trend": ["m3 17 6-6 4 4 8-8", "M15 7h6v6"],
    "chip": ["M7 7h10v10H7z", "M10 3v4", "M14 3v4", "M10 17v4", "M14 17v4", "M3 10h4", "M3 14h4", "M17 10h4", "M17 14h4"],
    "shield": ["M12 3 5 6v6c0 4 3 7.5 7 9c4-1.5 7-5 7-9V6z"],
    "pulse": ["M3 12h4l3-7 4 14 3-7h4"],
    "globe": ["M12 21a9 9 0 1 0 0-18a9 9 0 0 0 0 18z", "M3 12h18", "M12 3c2.5 2.6 3.8 5.6 3.8 9s-1.3 6.4-3.8 9c-2.5-2.6-3.8-5.6-3.8-9S9.5 5.6 12 3z"],
    "chev": ["m6 9 6 6 6-6"],
}
CAT_ICON = {"charging": "plug", "authorization": "key", "remote-control": "arrow", "device-management": "gear",
            "availability": "power", "reservation": "calendar", "payments-tariffs": "card", "metering": "gauge",
            "smart-charging": "trend", "firmware": "chip", "certificates-security": "shield", "connectivity": "pulse",
            "roaming": "globe", "error-handling": "alert"}


def _ico(name: str, size: int = 20) -> str:
    paths = "".join(f'<path d="{p}"/>' for p in ICONS[name])
    return (f'<svg width="{size}" height="{size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" '
            f'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">{paths}</svg>')


def _a(href: str, label: str, cls: str = "", title: str = "", icon: str = "") -> str:
    c = f' class="{cls}"' if cls else ""
    tt = f' title="{_e(title)}"' if title else ""
    if icon:
        return f'<a{c} href="#{_e(href)}"{tt}>{_ico(icon)}<span>{_e(label)}</span></a>'
    return f'<a{c} href="#{_e(href)}"{tt}>{_e(label)}</a>'


def _stem(f: str) -> str:
    return f[:-3] if f.endswith(".md") else f


def _a_skill(s: str) -> str:
    return _a(f"skill--{s}", s, "wl sk")


def _a_file(s: str, f: str, label: str | None = None) -> str:
    return _a(f"plik--{s}--{f}", label or (s if f == "SKILL.md" else _stem(f)), "wl")


def _a_src(i: str) -> str:
    return _a(f"zrodlo--{i}", i, "wl")


def _a_dom(dom: dict) -> str:
    return _a(f"dom--{dom['id']}", dom["name"], "wl", dom["id"])


def _a_sub(s: dict) -> str:
    return _a(f"sub--{s['id']}", s["name"], "wl", s["id"])


def _tags(*tags: str) -> str:
    return '<div class="tags">' + "".join(f"<span>#{_e(t)}</span>" for t in tags if t) + "</div>"


def _props(*parts: str) -> str:
    return '<div class="props">' + " · ".join(p for p in parts if p) + "</div>"


def _panel(title: str, body: str) -> str:
    return f'<div class="pane"><h4>{_e(title)}</h4>{body or "<p class=muted>—</p>"}</div>'


def _note(crumb: str | list[str], article: str, aside: str = "", aside_label: str = "Related") -> str:
    """Okruszki: lista elementów HTML (ostatni = bieżący) albo jeden element. JS kopiuje je do górnego paska."""
    parts = [crumb] if isinstance(crumb, str) else crumb
    sep = '<span class="crumb-sep" aria-hidden="true">/</span>'
    trail = sep.join(f'<span class="{"crumb-current" if i == len(parts) - 1 else "crumb-up"}">{p}</span>'
                     for i, p in enumerate(parts))
    if not aside:
        return f'<div class="crumb">{trail}</div><div class="cols"><article>{article}</article></div>'
    # The right column is a panel that slides in from the right (redesign stage 5); the button above the article opens
    # it and shows how many links it holds. Pinned, it is a column again. Without JavaScript and on phones it stays a
    # column under or beside the article.
    n = aside.count('class="li')
    btn = (f'<button type="button" class="aside-btn js-on" aria-expanded="false">{_ico("menu", 16)}<span>{_e(aside_label)}</span>'
           + (f'<span class="cnt">{n}</span>' if n else "") + "</button>")
    head = ('<div class="aside-head js-on"><b>' + _e(aside_label) + '</b><button type="button" class="aside-pin" aria-pressed="false" '
            'title="Keep the panel open beside the content">Pin</button><button type="button" class="aside-x" aria-label="Close the panel">✕</button></div>')
    return (f'<div class="crumb">{trail}</div><div class="cols has-aside"><article>{btn}{article}</article>'
            f'<aside>{head}{aside}</aside></div>')


def _gaps(dom: dict) -> int:
    return sum(1 for s in dom["subdomains"] if not s["skills"])


def _skill_domains(d: dict, n: str) -> list[dict]:
    return [dom for dom in d["domains"] if n in dom["skills"]]


def _doc_list(d: dict, ids, counts: dict | None = None) -> str:
    rows = []
    for i in ids:
        s = d["sources"].get(i)
        if not s:
            continue
        n = (counts or {}).get(i, len(s["cites"]))
        full = _src_title(s)
        title = f' · {_e(_cut(full, 70))}' if full else ""
        rows.append(f'<div class="li" title="{_e(full)}">{_a_src(i)} <span class="muted">· {n} {L("cit.", "cyt.")}{title}</span></div>')
    return "".join(rows)


# UX v3.2, stage U2 (todo/plan-ux-v32.md): the rail holds four spaces; every view belongs to one of them. A space is a
# grouping in the navigation, not a route: view ids and links stay as they were. Each entry: (id, icon, label, first
# view, one line on what the space is for).
SPACES = (("explore", "search", "Explore", "start", "Find an answer and continue where you left off"),
          ("reference", "book", "Reference", "procesy", "What the standards say: processes, actions, requirements"),
          ("knowledge", "overview", "Knowledge", "techniczny", "How the base is built and where it is thin"),
          ("workspace", "server", "Workspace", "aktualizacje", "The company's own systems and checks"))
SPACE_VIEWS = {"start": "explore", "szukaj": "explore",
               "procesy": "reference", "akcje": "reference", "aktorzy": "reference", "wymagania": "reference",
               "konfiguracje": "reference", "prezentacja": "reference", "porownaj": "reference",
               "techniczny": "knowledge", "mapa": "knowledge", "graf": "knowledge", "zrodla": "knowledge",
               "niedostepne": "knowledge",
               "aktualizacje": "workspace", "systems": "workspace", "audits": "workspace", "company-processes": "workspace"}
# Views with a key: (id prefix, space, the list view that is marked as current in the context panel, or "" for none).
SPACE_PREFIXES = (("proces--", "reference", "procesy"), ("akcja--", "reference", "akcje"), ("komunikat--", "reference", ""),
                  ("aktor--", "reference", "aktorzy"), ("protokol--", "reference", ""), ("wymagania--", "reference", "wymagania"),
                  ("konfiguracja--", "reference", "konfiguracje"), ("porownaj--", "reference", "porownaj"),
                  ("checklist", "reference", "wymagania"),
                  ("dom--", "knowledge", ""), ("sub--", "knowledge", ""), ("skill--", "knowledge", ""), ("plik--", "knowledge", ""),
                  ("zrodlo--", "knowledge", "zrodla"), ("audit-report--", "workspace", "audits"))


def space_of(view_id: str) -> str | None:
    """The space a view belongs to, or None for an id the navigation does not know."""
    if view_id in SPACE_VIEWS:
        return SPACE_VIEWS[view_id]
    return next((sp for p, sp, _ in SPACE_PREFIXES if view_id.startswith(p)), None)


def _ci(href: str, label: str, icon: str, count: int | None = None, cls: str = "") -> str:
    """One item of the context panel: icon, label and, when the data gives one, a count."""
    n = f'<span class="cnt">{count}</span>' if count is not None else ""
    return (f'<a class="top{" " + cls if cls else ""}" href="#{_e(href)}">{_ico(icon)}<span>{_e(label)}</span>{n}</a>')


def tree(d: dict) -> str:
    """The context panel: one group per space, each with the views of that space and their counts from the data. With
    JavaScript only the group of the current space is shown; without it the panel is a sidebar with every group."""
    kb = d["kb"]
    points = sum(len(r.get("requirements") or []) for r in kb["requirements"].values())
    groups = {
        "explore": [_a("start", L("Explore", "Przeglądaj"), "top", icon="search")],
        "reference": [_ci("procesy", "Processes", "flow", len(kb["processes"])),
                      _ci("akcje", "Actions", "bolt", len(kb["actions"])),
                      _ci("wymagania", "Requirements", "file", points),
                      _ci("aktorzy", "Actors", "users", len(actor_ids(d))),
                      _ci("konfiguracje", "Site configurations", "home", len(kb["sites"])),
                      _ci("porownaj", "Compare versions", "compare", sum(len(x["changed"]) + len(x["notes"]) + len(x["same"]) for x in compare_pairs(d))),
                      f'<div class="ctx-sub">{L("Protocols")}<span class="cnt">{len(protocol_ids(d))}</span></div>']
                     + [_a_proto(x).replace('class="pchip"', 'class="top ctx-proto"', 1) for x in protocol_ids(d)],
        "workspace": [_ci("aktualizacje", "Knowledge updates", "sync"), _ci("systems", "Company systems", "server"),
                      _ci("audits", "Audit runs", "check"), _ci("company-processes", "Company processes", "flow")],
    }
    ns, nu = len(d["sources"]), len(d["unavailable"])
    n_sub = sum(len(x["subdomains"]) for x in d["domains"])
    k = [_ci("techniczny", "Skills and taxonomy", "code", len(d["skills"])),
         _ci("mapa", "Coverage map", "overview"), _ci("graf", "Dependency graph", "graph", cls="js-on"),
         _ci("zrodla", "Sources", "book", ns), _ci("niedostepne", "Unavailable standards", "lock", nu),
         f'<details open><summary>{L("Categories (taxonomy)", "Kategorie (taksonomia)")}'
         f'<span class="cnt">{len(d["domains"])} / {n_sub}</span></summary>']
    for dom in d["domains"]:
        g = _gaps(dom)
        tip = _n(g, "subdomain") + " without a skill"
        badge = f' <span class="gap" title="{tip}" aria-label="{tip}">{g}</span>' if g else ""
        k.append(f'<details><summary><span class="tid">{_e(dom["id"])}</span>{_a(f"dom--{dom["id"]}", dom["name"], title=_txt(dom["name"], "en") + " · " + dom["id"])}{badge}</summary>')
        for s in dom["subdomains"]:
            gap = f' <span class="gap" title="no skill covers this subdomain">{L("gap", "luka")}</span>' if not s["skills"] else ""
            k.append(f'<div class="leaf">{_a(f"sub--{s["id"]}", s["name"], title=_txt(s["name"], "en") + " · " + s["id"])}{gap}</div>')
        k.append("</details>")
    k.append(f'</details><details><summary>{L("Skills", "Skille")}<span class="cnt">{len(d["skills"])}</span></summary>')
    for n, s in d["skills"].items():
        k.append(f'<details><summary>{_a(f"skill--{n}", n)}</summary>')
        for f in s["files"]:
            k.append(f'<div class="leaf">{_a(f"plik--{n}--{f}", _stem(f))}</div>')
        k.append("</details>")
    k.append("</details>")
    groups["knowledge"] = k
    # UX v4, stage V1: the four spaces at the top of the sidebar, as on the canvas; the rail keeps them on narrow screens
    spaces = ('<nav class="spaces js-on" aria-label="Spaces"><div class="sp-h">Spaces</div>'
              + "".join(f'<a class="sp" href="#{first}" data-sp="{sp}" title="{_e(about)}">{_ico(icon, 18)}<span>{_e(label)}</span></a>'
                        for sp, icon, label, first, about in SPACES) + '</nav>')
    return spaces + "".join(f'<div class="ctx" data-space="{sp}"><div class="ctx-h"><b>{_e(label)}</b><span>{_e(about)}</span></div>'
                   f'<nav class="tree" aria-label="{_e(label)}">{"".join(groups[sp])}</nav></div>'
                   for sp, _, label, _, about in SPACES)


def view_start(d: dict) -> str:
    n_sub = sum(len(x["subdomains"]) for x in d["domains"])
    gaps = sum(_gaps(x) for x in d["domains"])
    n_tags = sum(s["tags"] for s in d["skills"].values())
    gap_label = L("gap", "luka")
    rows = "".join(f'<tr><td>{_a_dom(dom)}</td><td>{", ".join(_a_skill(x) for x in dom["skills"])}</td>'
                   f'<td>{len(dom["subdomains"])}</td><td>{f"<span class=gap>{_gaps(dom)}</span>" if _gaps(dom) else "0"}</td></tr>'
                   for dom in d["domains"])
    cards = "".join(f'<div class="card">{_a_skill(n)}<p>{_e(s["description"])}</p><p class="muted">'
                    f'{L(f"{len(s["files"])} files · {s["tags"]} tags", f"{len(s["files"])} plików · {s["tags"]} znaczników")}</p></div>'
                    for n, s in d["skills"].items())
    art = (_khead(L("Knowledge about electric vehicle charging", "Wiedza o ładowaniu pojazdów elektrycznych"), "table")
           + _props(L(f"{len(d['skills'])} skills", f"{len(d['skills'])} skilli"),
                    L(f"{len(d['files'])} files", f"{len(d['files'])} plików"),
                    L(f"{n_tags} source tags", f"{n_tags} znaczników źródeł"),
                    L(f"{len(d['sources'])} documents", f"{len(d['sources'])} dokumentów"),
                    L(f"{len(d['unavailable'])} unavailable standards", f"{len(d['unavailable'])} norm niedostępnych"))
           + '<p>' + LH('The left panel shows the taxonomy categories: domain → subdomain → content files. Every fact has a '
                        'source tag, e.g. <span class="wl">OCPI230 §10.3.1</span>; clicking it opens the document from the '
                        'registry. <b>Wniosek</b> (Polish for &ldquo;conclusion&rdquo;) marks a recommendation derived from facts, '
                        'not a quotation. The page only displays content; changes go through the repository. The knowledge '
                        'content itself (skills and references) is written in Polish.',
                        'Lewy panel to kategorie z taksonomii: domena → poddomena → pliki z treścią. Każdy fakt ma znacznik '
                        'źródła, np. <span class="wl">OCPI230 §10.3.1</span>; kliknięcie otwiera dokument z rejestru. '
                        '<b>Wniosek</b> oznacza rekomendację wyprowadzoną z faktów, nie cytat. Strona tylko pokazuje treść: '
                        'zmiany idą przez repozytorium.') + '</p>'
           + f'<h2>{L("Categories", "Kategorie")}</h2><div class="tbl"><table><tr><th>{L("Domain", "Domena")}</th>'
             f'<th>{L("Skills", "Skille")}</th><th>{L("Subdomains", "Poddomeny")}</th><th>{L("Gaps", "Luki")}</th></tr>'
           + rows + f'</table></div><p class="muted">{L(f"{n_sub} subdomains, {gaps} without a skill.", f"{n_sub} poddomen, {gaps} bez skilla.")}</p>'
           + f'<h2>{L("Skills", "Skille")}</h2><div class="grid">' + cards + "</div>")
    top = sorted(d["sources"].items(), key=lambda kv: -len(kv[1]["cites"]))[:10]
    aside = (_panel(L("Most cited documents", "Najczęściej cytowane dokumenty"), _doc_list(d, [i for i, _ in top]))
             + _panel(L("Gaps (subdomains without a skill)", "Luki (poddomeny bez skilla)"),
                      "".join(f'<div class="li">{_a_sub(s)}</div>' for dom in d["domains"]
                              for s in dom["subdomains"] if not s["skills"])))
    return _note(L("Technical", "Techniczny"), art, aside)


ID_TITLE = "taxonomy identifier / identyfikator w taksonomii"


def _kseg(cur: str, dom: str = "") -> str:
    """Table / Map / Graph: three views of the taxonomy (UX v3.2, stage U10, board Knowledge). On a domain page Table
    is that domain's table."""
    items = (("table", f"dom--{dom}" if dom else "techniczny", L("Table"), ""), ("map", "mapa", L("Map"), ""),
             ("graph", "graf", L("Graph"), ""))
    return ('<nav class="seg kseg" aria-label="' + L("View") + '">'
            + "".join(f'<a href="#{h}"{j}{" aria-current=\"page\"" if k == cur else ""}{" class=\"js-on\"" if k == "graph" else ""}>{t}</a>'
                      for k, h, t, j in items) + "</nav>")


def _khead(title: str, cur: str, dom: str = "", ident: str = "") -> str:
    return f'<div class="khead">{_kseg(cur, dom)}</div><h1>{title}{ident}</h1>'


def _icards(items) -> str:
    """Info cards under a Knowledge page title (UX v4, stage V6): (label, markup)."""
    return '<div class="k6cards">' + "".join(f'<div class="k6c"><span class="kl">{_e(t)}</span><div class="k6v">{v}</div></div>'
                                             for t, v in items) + "</div>"


def _sk_chip(n: str) -> str:
    return _a(f"skill--{n}", n, "k6sk")


def _prio(p: str) -> str:
    return f'<span class="k6prio">{_e(str(p).upper() if len(str(p)) <= 4 else str(p).capitalize())}</span>' if p else "—"


def _fcard(d: dict, f: dict, mx: int = 0, with_skill: bool = False) -> str:
    """A skill file as a card: the icon, its title, the file name and, with `mx`, a bar of its tags."""
    n = int(f["tags"] or 0)
    bar = (f'<div class="k6bar"><span class="a4track"><i style="width:{100 * n / mx:.0f}%"></i></span>'
           f'<span>{_n(n, "tag")}</span></div>' if mx else "")
    sub = (f'{_e(f["skill"])} / ' if with_skill else "") + _e(f["file"])
    return (f'<a class="k6file" href="#plik--{_e(f["skill"])}--{_e(f["file"])}"><span class="k6fi">{_ico("file", 16)}</span>'
            f'<span class="k6ft"><b>{_e(f["title"])}</b><span>{sub}</span>{bar}</span></a>')


def _docgrid(d: dict, counts: dict) -> str:
    """Source documents with their citation counts, the most cited first, each with a bar."""
    ids = [i for i in sorted(counts, key=lambda i: (-counts[i], _natkey(i))) if i in d["sources"] and counts[i]]
    mx = max((counts[i] for i in ids), default=1)
    return '<div class="k6docs">' + "".join(
        f'<div class="k6doc"><div class="k6dh">{_a_src(i)}<b>{counts[i]}</b></div>'
        f'<span class="k6dt" title="{_e(_src_title(d["sources"][i]))}">{_e(_cut(_src_title(d["sources"][i]), 60))}</span>'
        f'<span class="a4track"><i style="width:{100 * counts[i] / mx:.0f}%"></i></span></div>' for i in ids) + "</div>"


def _doclist6(d: dict, counts: dict) -> str:
    """The same as a narrow list for a side card."""
    ids = [i for i in sorted(counts, key=lambda i: (-counts[i], _natkey(i))) if i in d["sources"] and counts[i]]
    mx = max((counts[i] for i in ids), default=1)
    return '<div class="k6dl">' + "".join(
        f'<div class="k6dli" title="{_e(_src_title(d["sources"][i]))}"><div class="k6dh">{_a_src(i)}<b>{counts[i]}</b></div>'
        f'<span class="a4track"><i style="width:{100 * counts[i] / mx:.0f}%"></i></span></div>' for i in ids) + "</div>"


def view_dom(d: dict, dom: dict) -> str:
    """A domain (UX v4, stage V6, as on the canvas board): info cards, then tabs for its subdomains as accordions,
    its content files and its source documents."""
    files = [f for f in d["files"] if f["skill"] in dom["skills"]]
    subs = dom["subdomains"]
    n_gap = sum(1 for s in subs if not s["skills"])
    n = len(subs)
    gap_html = f'<span class="gap kgap">{_ico("alert", 12)}{L("Gap: no skill")}</span>'
    chips = _fchips(f"dt-{dom['id']}", [("", L("All"), n), ("gap", L("Gaps only"), n_gap), ("covered", L("Covered"), n - n_gap)])
    accs = []
    for k, s in enumerate(subs):
        accs.append(f'<details class="c4acc k5acc" data-f="{"gap" if not s["skills"] else "covered"}"{" open" if k == 0 else ""}><summary>'
                    f'<span class="k5id">{_e(s["id"])}</span><span class="a4t">{_e(s["name"])}</span>'
                    f'<span class="k6sks">{"".join(_sk_chip(x) for x in s["skills"]) or gap_html}</span>'
                    f'<span class="a4chev">{_ico("chev", 18)}</span></summary><div class="c4wide">'
                    f'<div class="k6topics">{"".join(f"<span>{_e(t)}</span>" for t in s["topics"])}</div>'
                    f'<div class="k6foot"><span>Skill: {", ".join(_a_skill(x) for x in s["skills"]) or L("none (gap)")}</span>'
                    f'<a href="#sub--{_e(s["id"])}">Open subdomain {_e(s["id"])}</a></div></div></details>')
    counts: dict[str, int] = defaultdict(int)
    for i, src in d["sources"].items():
        c = sum(1 for x in src["cites"] if x["skill"] in dom["skills"])
        if c:
            counts[i] = c
    mx = max((int(f["tags"] or 0) for f in files), default=0)
    tabs = [("sub", f'{L("Subdomains", "Poddomeny")} <span class="cnt">{n}</span>',
             f'<div class="a4head"><h2>{L("Subdomains", "Poddomeny")} <span class="cnt">{n}</span></h2>{chips}{_ACC_BTNS}</div>'
             f'<div class="a4list" id="dt-{_e(dom["id"])}">{"".join(accs)}</div>'),
            ("files", f'{L("Content files", "Pliki z treścią")} <span class="cnt">{len(files)}</span>',
             f'<div class="k6files">{"".join(_fcard(d, f, mx, True) for f in files)}</div>' if files else '<p class="muted">—</p>'),
            ("src", f'{L("Sources", "Źródła")} <span class="cnt">{len(counts)}</span>',
             f'<p class="muted">{_n(sum(counts.values()), "citation")} in the skills of this domain, most cited first.</p>'
             + _docgrid(d, counts) if counts else '<p class="muted">—</p>')]
    cover = (f'<b>{n - n_gap} of {n}</b> {"subdomain has" if n == 1 else "subdomains have"} a skill'
             f'<span class="a4track"><i style="width:{100 * (n - n_gap) / (n or 1):.0f}%"></i></span>')
    art = (_khead(_e(dom["name"]), "table", dom["id"], f' <span class="id" title="{ID_TITLE}">{_e(dom["id"])}</span>')
           + f'<p class="k6lead">{_e(dom["description"])}</p>'
           + _icards([("Priority", _prio(dom["priority"])), ("Coverage", cover),
                      ("Skills", "".join(_sk_chip(x) for x in dom["skills"]) or "—")])
           + _ptabs(f"dom-{dom['id']}", tabs))
    gaps = [s for s in subs if not s["skills"]]
    aside = (_panel(L("Documents the domain is based on", "Dokumenty, na których opiera się domena"),
                    _doc_list(d, sorted(counts, key=lambda i: -counts[i]), counts))
             + (_panel(L("Gaps", "Luki"), "".join(f'<div class="li">{_a_sub(s)}</div>' for s in gaps)) if gaps else ""))
    return _note([L("Categories", "Kategorie"), _e(dom["name"])], art, aside)


def view_sub(d: dict, dom: dict, s: dict) -> str:
    """A subdomain (UX v4, stage V6): info cards, its topics and skill files as cards, the other subdomains aside."""
    files = [f for f in d["files"] if f["skill"] in s["skills"]]
    owner = ("".join(_sk_chip(k) for k in s["skills"]) if s["skills"]
             else f'<span class="gap">{L("gap: no skill covers this subdomain", "luka: żaden skill nie obejmuje tej poddomeny")}</span>')
    main = (_icards([("Priority", _prio(s["priority"])), ("Responsible skill", owner),
                     ("In this subdomain", f'<b>{_n(len(s["topics"]), "topic")}</b> · {_n(len(files), "skill file")}')])
            + f'<h2 class="k6h">{L("Topics", "Tematy")} <span class="cnt">{len(s["topics"])}</span></h2>'
            + '<div class="k6tcards">' + "".join(f"<div>{_e(t)}</div>" for t in s["topics"]) + "</div>"
            + (f'<h2 class="k6h">{L("Skill files", "Pliki skilli")} <span class="cnt">{len(files)}</span></h2>'
               f'<div class="k6files">{"".join(_fcard(d, f) for f in files)}</div>' if files else "")
            + '<p class="muted k6note">' + LH("A skill is responsible for the subdomain according to the taxonomy; not every topic has "
                                               "to be described yet.",
                                               "Skill odpowiada za poddomenę według taksonomii; nie każdy temat musi być już opisany.") + '</p>')
    sib = '<div class="k6sib">' + "".join(
        f'<a class="{"cur" if x is s else ""}" href="#sub--{_e(x["id"])}"><span class="k5id">{_e(x["id"])}</span>'
        f'<span>{_e(x["name"])}</span>{"" if x["skills"] else "<span class=u5paid>Gap</span>"}</a>' for x in dom["subdomains"]) + "</div>"
    art = (f'<a class="k6back" href="#dom--{_e(dom["id"])}">{_ico("chev", 14)}{_e(dom["name"])} <span class="muted">{_e(dom["id"])}</span></a>'
           f'<h1>{_e(s["name"])} <span class="id" title="{ID_TITLE}">{_e(s["id"])}</span></h1>'
           + f'<div class="r4wrap k6wrap"><div class="r4main">{main}</div><aside class="r4aside">'
           + _side(f"Other subdomains in {dom['id']}", sib) + "</aside></div>")
    return _note([L("Categories", "Kategorie"), _a(f"dom--{dom["id"]}", dom["name"]), _e(s["name"])], art)


_NOT_FOR = re.compile(r"\s*(?:or\s+)?(?:for\s+)?(.+?) \(([^()]*)\)(?:,|\s+or\b|\.?\s*$)")


def _not_for(katalog: str) -> tuple[str, list[tuple[str, list[str], str]] | str]:
    """Split a skill's catalogue text into what it is for and the "Not for … (skill)" items. When the items do not
    cover the whole sentence, the sentence comes back as it is."""
    i = katalog.find("Not for ")
    if i < 0:
        return katalog, ""
    use, rest = katalog[:i].strip(), katalog[i + 8:].strip()
    items, pos = [], 0
    for m in _NOT_FOR.finditer(rest):
        if m.start() != pos:
            return use, katalog[i:]
        pos = m.end()
        inside = m.group(2)
        sks = re.findall(r"ev-[a-z0-9-]+", inside)
        items.append((m.group(1).strip(), sks, "" if sks else inside))
    if pos != len(rest) or not items:
        return use, katalog[i:]
    return use, items


def view_skill(d: dict, n: str) -> str:
    """A skill (UX v4, stage V6): stat tiles, what to use it for and what to ask instead, its taxonomy, its files with
    their tags and its source documents."""
    s = d["skills"][n]
    files = {(f["skill"], f["file"]): f for f in d["files"]}
    fl = [files[(n, f)] for f in s["files"] if (n, f) in files]
    use, nf = _not_for(s["katalog"])
    if isinstance(nf, list):
        nf_html = "".join(f'<div class="k6nf"><span>{t}</span><div>{"".join(_sk_chip(x) for x in sks)}'
                          f'{f"<code>{other}</code>" if other else ""}</div></div>' for t, sks, other in nf)
    else:
        nf_html = f"<p>{nf}</p>" if nf else ""
    subs = [x for dom in d["domains"] for x in dom["subdomains"] if n in x["skills"]]
    tax = "".join(f'<div class="k6tax"><span class="k5id">{_e(dom["id"])}</span>{_a_dom(dom)}</div>'
                  + "".join(f'<div class="k6tax sub"><span class="k5id">{_e(x["id"])}</span>{_a_sub(x)}</div>'
                            for x in dom["subdomains"] if n in x["skills"]) for dom in _skill_domains(d, n))
    counts = {i: sum(1 for c in d["sources"][i]["cites"] if c["skill"] == n) for i in s["docs"] if i in d["sources"]}
    mx = max((int(f["tags"] or 0) for f in fl), default=0)
    art = (f'<div class="k6title"><span class="k6big">{_ico("code", 22)}</span><div><h1>{_e(n)}</h1>'
           f'<p class="k6lead">{_e(s["description"])}</p></div></div>'
           + _kstats([("Tags", s["tags"], ""), ("Files", len(fl), ""), ("Source documents", len(counts), ""),
                      ("Next review", _e(s["przeglad"]) or "—", "")])
           + '<div class="k6three">'
           + f'<div class="r4side"><h4>Use it for</h4><p>{use}</p></div>'
           + (f'<div class="r4side"><h4>Not for, ask instead</h4>{nf_html}</div>' if nf_html else "")
           + f'<div class="r4side"><h4>Taxonomy</h4>{tax or "—"}</div></div>'
           + f'<h2 class="k6h">{L("Files", "Pliki")} <span class="cnt">{len(fl)}</span></h2>'
           + f'<div class="k6files">{"".join(_fcard(d, f, mx) for f in fl)}</div>'
           + f'<h2 class="k6h">{L("Source documents", "Dokumenty źródłowe")} <span class="cnt">{len(counts)}</span>'
             f'<span class="muted k6hn">{_n(sum(counts.values()), "citation")}, most cited first</span></h2>'
           + _docgrid(d, counts))
    return _note([L("Skills", "Skille"), _e(n)], art)


def view_file(d: dict, f: dict) -> str:
    """A skill file (UX v4, stage V6): info cards, the text in a card, and aside the headings of the page, the source
    documents it cites and the files that link to it."""
    doms = _skill_domains(d, f["skill"])
    counts = {}
    for i, s in d["sources"].items():
        c = sum(1 for x in s["cites"] if x["skill"] == f["skill"] and x["file"] == f["file"])
        if c:
            counts[i] = c
    base = f'h-{f["skill"]}-{_stem(f["file"])}'
    toc, k = [], 0

    def anchor(m: re.Match) -> str:
        nonlocal k
        k += 1
        toc.append((m.group(1), f"{base}-{k}", re.sub(r"<[^>]+>", "", m.group(2))))
        return f'<{m.group(1)} id="{_e(base)}-{k}">{m.group(2)}</{m.group(1)}>'
    body = re.sub(r"<(h[23])>(.*?)</\1>", anchor, f["html"])
    toc = toc[1:] if toc and toc[0][0] == "h2" and len(toc) > 1 else toc     # the first heading repeats the title
    here = f'plik--{f["skill"]}--{f["file"]}'
    toc_html = '<div class="k6toc">' + "".join(f'<a href="#{_e(here)}" data-jump="{_e(i)}">{t}</a>' for _, i, t in toc) + "</div>"
    nb = len(f["backlinks"])
    back = "".join(f'<div class="li">{_a_file(b["skill"], b["file"], b["skill"] + " / " + _stem(b["file"]))}'
                   f'<div class="snip">…{_e(b["snippet"])}…</div></div>' for b in f["backlinks"])
    cat = "".join(f'<div class="k6tax"><span class="k5id">{_e(x["id"])}</span>{_a_dom(x)}</div>' for x in doms) or "—"
    side = ((_side("On this page", toc_html) if toc else "")
            + (_side("Source documents", f'<p class="muted k6sn">{_n(sum(counts.values()), "citation")} in this file</p>'
                     + _doclist6(d, counts)) if counts else "")
            + (_side(f"Linked from ({nb})", back) if nb else ""))
    art = (f'<a class="k6back" href="#skill--{_e(f["skill"])}">{_ico("chev", 14)}{_e(f["skill"])}</a>'
           f'<div class="k6title"><span class="k6big">{_ico("file", 22)}</span><div><h1>{_e(f["title"])}</h1>'
           f'<p class="k6lead muted">File <b>{_e(f["file"])}</b> of the skill {_e(f["skill"])}</p></div></div>'
           + _icards([("Skill", _sk_chip(f["skill"])), ("Category", cat), ("Tags", f'<b class="k6num">{_e(f["tags"])}</b>'),
                      ("Linked from", f'<b class="k6num">{nb}</b> {"file" if nb == 1 else "files"}')])
           + f'<div class="r4wrap k6wrap"><div class="r4main"><div class="k6body">{body}</div></div>'
           + (f'<aside class="r4aside">{side}</aside>' if side else "") + "</div>")
    return _note([L("Skills", "Skille"), _a(f"skill--{f["skill"]}", f["skill"]), _e(_stem(f["file"]))], art)


def _badge(label: str, tone: str = "") -> str:
    """A status badge of the database views: tone ok, warn, bad, run or muted."""
    return f'<span class="bd st{" st-" + tone if tone else ""}">{_e(label)}</span>'


def _fchips(target: str, chips) -> str:
    """Filter chips over the rows of table `target` (rows carry data-f with their keys): (key, label, count).
    Chips with no rows are left out; without JavaScript the chips are hidden and every row shows."""
    shown = [(k, t, n) for k, t, n in chips if n or not k]
    if len(shown) < 3:
        return ""
    return (f'<div class="fchips js-on" role="group" aria-label="{_e(L("Filter"))}" data-target="{_e(target)}">'
            + "".join(f'<button type="button" data-f="{_e(k)}"{" class=on aria-pressed=true" if not k else " aria-pressed=false"}>'
                      f'{_e(t)}<span>{n}</span></button>' for k, t, n in shown) + "</div>")


KINDS = ("must", "should", "may", "undefined")


def _kindbar(counts: dict) -> str:
    """Bar of requirement strengths: one segment per kind, wide as its share; the numbers are in the title."""
    tot = sum(counts.values()) or 1
    tip = " · ".join(f"{counts[k]} {k}" for k in KINDS if counts.get(k))
    return (f'<div class="kbar" title="{tip}" aria-label="{tip}">' + "".join(
        f'<i class="k-{k}" style="width:{100 * counts[k] / tot:.1f}%"></i>' for k in KINDS if counts.get(k)) + "</div>")


_ACC_BTNS = ('<span class="a4btns js-on"><button type="button" class="btn" data-acc="open">Expand all</button>'
             '<button type="button" class="btn" data-acc="close">Collapse all</button></span>')


def view_zrodla(d: dict) -> str:
    by = defaultdict(list)
    for i, s in d["sources"].items():
        by[s["registry"]].append((i, s))
    h = [f'<h1>{L("Source documents", "Dokumenty źródłowe")}</h1><p class="muted">'
         + LH("The <code>sources/*.yaml</code> registry: address, retrieval date, SHA-256, licence. The texts of the "
              "documents are not part of the browser.",
              "Rejestr <code>sources/*.yaml</code>: adres, data pobrania, SHA-256, licencja. Teksty dokumentów nie są częścią "
              "przeglądarki.") + '</p>']
    n_cit = sum(len(s["cites"]) for s in d["sources"].values())
    n_zero = sum(1 for s in d["sources"].values() if not s["cites"])
    h.append(_wstats([(len(d["sources"]), "documents in the registry", ""), (len(by), "registry files", ""),
                     (n_cit, "citations in the skills", ""), (len(d["unavailable"]), "unavailable standards", "niedostepne")]))
    if n_zero:
        h.append(f'<p class="muted">{_n(n_zero, "document")} not cited yet (marked 0).</p>')
    h.append('<div class="jump">' + "".join(f'<a href="#zrodla" data-jump="reg-{_e(r)}">{_e(r)} <span>{len(items)}</span></a>' for r, items in by.items()) + "</div>")
    h.append(f'<div class="a4head"><h2>Registry files</h2>{_ACC_BTNS}</div><div class="a4list">')
    for k, (r, items) in enumerate(by.items()):          # UX v4, stage V5: one accordion per registry file
        h.append(f'<details class="c4acc k5acc" id="reg-{_e(r)}"{" open" if k == 0 else ""}><summary><span class="a4t">{_e(r)}</span>'
                 f'<span class="c4n">{_n(len(items), "document")}</span><span class="a4chev">{_ico("chev", 18)}</span></summary>'
                 f'<div class="c4wide"><div class="tbl"><table><tr><th>ID</th><th>{L("Document", "Dokument")}</th>'
                 f'<th>{L("Citations", "Cytowań")}</th></tr>')
        h += [f'<tr><td>{_a_src(i)}</td><td>{_e(s["title"])}</td><td>{len(s["cites"]) or "<span class=warn>0</span>"}</td></tr>'
              for i, s in items]
        h.append("</table></div></div></details>")
    h.append("</div>")
    return _note(L("Sources", "Źródła"), "".join(h))


def view_zrodlo(d: dict, i: str, s: dict) -> str:
    """A source document (UX v4, stage V6): its registry entry in a box, then one accordion per citing file."""
    url = f'<a href="{_e(s["url"])}" target="_blank" rel="noopener noreferrer">{_e(s["url"])}</a>' if s["url"] else "—"
    by = defaultdict(list)
    for c in s["cites"]:
        by[(c["skill"], c["file"])].append(c)
    rows = [(L("Title", "Tytuł"), _e(s["title"]) if s["title"] else ""),
            (L("Document date", "Data dokumentu"), _e(s.get("published") or "")),
            (L("Retrieved", "Pobrano"), _e(s.get("retrieved") or "—")),
            (L("Registry", "Rejestr"), f'<code>sources/{_e(s["registry"])}</code>'),
            (L("Package", "Pakiet"), _e(s["package"]) if s["package"] else ""),
            ("URL", url), (L("Licence", "Licencja"), _e(s["licence"]) or "—"),
            ("SHA-256", f'<code>{_e(s["sha256"]) or "—"}</code>')]
    meta = '<dl class="k6meta">' + "".join(f"<dt>{t}</dt><dd>{v}</dd>" for t, v in rows if v) + "</dl>"
    accs = "".join(
        f'<details class="c4acc k5acc"{" open" if k == 0 else ""}><summary><span class="a4t">{_e(sk)} / {_e(_stem(fl))}</span>'
        f'<span class="c4n">{_n(len(cs), "citation")}</span><span class="a4chev">{_ico("chev", 18)}</span></summary>'
        f'<div class="c4wide"><ul class="k6cites">' + "".join(
            f'<li><code>[{_e(c["tag"])}]</code> <span class="muted">{L("line", "linia")} {c["line"]}</span></li>' for c in cs)
        + f'</ul><div class="k6foot"><span></span>{_a(f"plik--{sk}--{fl}", "Open " + sk + " / " + _stem(fl))}</div></div></details>'
        for k, ((sk, fl), cs) in enumerate(by.items()))
    art = (f'<h1>{_e(i)}</h1>' + meta
           + (f'<p class="muted">{_e(s["note"])}</p>' if s["note"] else "")
           + (f'<p class="warn-box">{L("A newer snapshot of this data set is registered")}: {_a_src(s["superseded_by"])}. '
              f'{L("Figures cited from this entry keep its date.")}</p>' if s.get("superseded_by") else "")
           + f'<div class="a4head"><h2>{L(f"Cited in ({len(s["cites"])})", f"Cytowany w ({len(s["cites"])})")}</h2>'
           + (_ACC_BTNS if accs else "") + f'</div><div class="a4list">{accs}</div>')
    per_skill = defaultdict(int)
    for c in s["cites"]:
        per_skill[c["skill"]] += 1
    aside = _panel(L("Skills that cite it", "Skille, które go cytują"),
                   "".join(f'<div class="li">{_a_skill(k)} <span class="muted">· {n}</span></div>'
                           for k, n in sorted(per_skill.items(), key=lambda kv: -kv[1])))
    return _note([L("Sources", "Źródła"), _e(i)], art, aside)


def _ext_link(x: dict) -> str:
    """Link do wydawcy albo strony normy; adres, którego nie sprawdzono, ma znacznik."""
    mark = "" if x["verified"] else f' <span class=muted>({L("link unverified", "link niesprawdzony")})</span>'
    return f'<a href="{_e(x["url"])}" rel="noopener noreferrer" target="_blank">{_e(x.get("title") or x["name"])}</a>{mark}'


def _where(u: dict) -> str:
    items = [_ext_link(x) for x in u["links"]] + [_ext_link(x) for x in u["publishers"]]
    return "<br>".join(items)


def view_niedostepne(d: dict) -> str:
    badge = lambda u: (f'<span class=gap>{L("paid standard", "norma płatna")}</span> ' if u["paid"] else "")   # noqa: E731
    nobuy = lambda u: (f'<br><span class=muted>{L("No purchase planned (owner decision)", "Zakup nie jest planowany (decyzja właściciela)")}</span>' if u["no_purchase"] else "")   # noqa: E731
    def entry(k: int, u: dict) -> str:               # UX v4, stage V5: one accordion per entry, the topic in the summary
        rows = [(L("Document", "Dokument"), _e(u["name"]) + (f'<br><span class=muted>{_e(u["note"])}</span>' if u["note"] else "")),
                (L("Access", "Dostęp"), _e(u["access"]) + nobuy(u)),
                (L("Referenced by", "Przywołany przez"), "<br>".join(_e(x) for x in u["cited_by"])),
                (L("In skills", "W skillach"), "<br>".join(_a_skill(x) if x in d["skills"] else _e(x) for x in u["skills"])),
                (L("Where to look", "Gdzie szukać"), _where(u))]
        tag = f'<span class="u5paid">{L("Paid standard", "Norma płatna")}</span>' if u["paid"] else ""
        return (f'<details class="c4acc k5acc"{" open" if k == 0 else ""}><summary><span class="a4t">{_e(u["topic"] or u["name"])}</span>{tag}'
                f'<span class="a4chev">{_ico("chev", 18)}</span></summary><dl class="c4wide u5dl">'
                + "".join(f"<dt>{t}</dt><dd>{v or '—'}</dd>" for t, v in rows) + "</dl></details>")
    rows = "".join(entry(k, u) for k, u in enumerate(d["unavailable"]))
    return _note(L("Unavailable", "Niedostępne"),
                 f'<h1>{L("Unavailable standards and documents", "Normy i dokumenty niedostępne")}</h1><p class="muted">'
                 + LH("Entries from <code>sources/niedostepne.yaml</code>. These are not sources: the knowledge base does not "
                      "describe their content and says so in the first sentence of an answer.",
                      "Wpisy z <code>sources/niedostepne.yaml</code>. To nie są źródła: baza nie opisuje ich treści i mówi o tym "
                      "w pierwszym zdaniu odpowiedzi.")
                 + f'</p><div class="a4head"><h2>{_n(len(d["unavailable"]), "entry", "entries")}</h2>{_ACC_BTNS}</div>'
                 + f'<div class="a4list">{rows}</div>')


def view_mapa(d: dict) -> str:
    gap_html = f'<span class=gap>{L("gap", "luka")}</span>'
    h = [_khead(L("Coverage map", "Mapa pokrycia"), "map") + '<p class="muted">'
         + LH("All subdomains with their owner from the taxonomy; gap = a subdomain without a skill.",
              "Wszystkie poddomeny z właścicielem z taksonomii; luka = poddomena bez skilla.") + '</p>']
    n_sub = sum(len(x["subdomains"]) for x in d["domains"])
    n_gap = sum(_gaps(x) for x in d["domains"])
    h.append(_wstats([(len(d["domains"]), "domains", ""), (n_sub, "subdomains", ""), (n_sub - n_gap, "covered by a skill", ""),
                      (n_gap, "gaps without a skill", "", "warn" if n_gap else "")]))
    tiles = []
    for dom in d["domains"]:
        n, g = len(dom["subdomains"]), _gaps(dom)
        tiles.append(f'<a class="dtile" href="#mapa" data-jump="map-{_e(dom["id"])}"><b>{_e(dom["name"])}</b>'
                     f'<span class="cov"><i style="width:{100 * (n - g) / (n or 1):.0f}%"></i></span>'
                     f'<span class="muted">{n - g}/{n} {"subdomain" if n == 1 else "subdomains"} covered'
                     + (f' · <span class="gap">{g} {"gap" if g == 1 else "gaps"}</span>' if g else "") + "</span></a>")
    h.append(f'<div class="dtiles">{"".join(tiles)}</div>')
    h.append(f'<div class="a4head"><h2>{L("Domains", "Domeny")}</h2>{_ACC_BTNS}</div><div class="a4list">')
    for k, dom in enumerate(d["domains"]):           # UX v4, stage V5: one accordion per domain
        n, g = len(dom["subdomains"]), _gaps(dom)
        h.append(f'<details class="c4acc k5acc" id="map-{_e(dom["id"])}"{" open" if k == 0 else ""}><summary>'
                 f'<span class="k5id">{_e(dom["id"])}</span><span class="a4t">{_a_dom(dom)}</span>'
                 f'<span class="c4n">{n - g} of {n} {"subdomain" if n == 1 else "subdomains"} covered'
                 + (f' · <span class="gap">{L(f"{g} gaps", f"{g} luk")}</span>' if g else "")
                 + f'</span><span class="a4chev">{_ico("chev", 18)}</span></summary>'
                 f'<div class="c4wide"><div class="tbl"><table><tr><th>{L("Subdomain", "Poddomena")}</th><th>Skill</th><th>{L("Topics", "Tematy")}</th></tr>')
        h += [f'<tr><td>{_a_sub(s)}</td><td>{", ".join(_a_skill(k) for k in s["skills"]) or gap_html}</td>'
              f'<td class="muted">{"; ".join(_e(t) for t in s["topics"])}</td></tr>' for s in dom["subdomains"]]
        h.append("</table></div></div></details>")
    h.append("</div>")
    return _note(L("Coverage map", "Mapa pokrycia"), "".join(h))


# ───────────────────────────── widoki z modelu wiedzy: procesy, akcje, komunikaty, uczestnicy ─────────────────────────────
# Dane z knowledge/ (docs/KNOWLEDGE-MODEL.md). Treść modelu jest po polsku (jak skille); etykiety interfejsu mają obie wersje.
# Nie wstawiamy tekstów dokumentów źródłowych: tylko parafrazy z knowledge/ i linki do widoku źródła.

BOUNDARIES = {
    "user-backend": ("Driver ↔ app / backend", "Kierowca ↔ aplikacja / backend"),
    "ev-evse": ("Vehicle ↔ station", "Pojazd ↔ stacja"), "evse-local": ("Inside the station", "Wewnątrz stacji"),
    "evse-csms": ("Station ↔ CSMS", "Stacja ↔ CSMS"), "csms-hub": ("CSMS ↔ hub", "CSMS ↔ hub"),
    "cpo-emsp": ("CPO ↔ eMSP", "CPO ↔ eMSP"), "payment": ("Payment", "Płatność"), "regulatory": ("Regulatory", "Regulacje")}
CATEGORIES = {
    "charging": ("Charging", "Ładowanie"), "authorization": ("Authorization", "Autoryzacja"),
    "remote-control": ("Remote control", "Zdalne sterowanie"), "device-management": ("Device management", "Zarządzanie urządzeniem"),
    "availability": ("Availability", "Dostępność"), "reservation": ("Reservation", "Rezerwacja"),
    "payments-tariffs": ("Payments and tariffs", "Płatności i taryfy"), "metering": ("Metering", "Pomiary"),
    "smart-charging": ("Smart charging", "Ładowanie inteligentne"), "firmware": ("Firmware", "Oprogramowanie sprzętowe"),
    "certificates-security": ("Certificates and security", "Certyfikaty i bezpieczeństwo"),
    "connectivity": ("Connectivity", "Łączność"), "roaming": ("Roaming", "Roaming"), "error-handling": ("Error handling", "Obsługa błędów")}
ACTORS = {
    "driver": ("Driver", "Kierowca"), "ev": ("Vehicle", "Pojazd"), "evse": ("Charging station", "Stacja ładowania"),
    "csms": ("CSMS", "CSMS"), "cpo": ("CPO", "CPO"), "emsp": ("eMSP", "eMSP"), "hub": ("Hub", "Hub"),
    "payment-provider": ("Payment provider", "Dostawca płatności")}


def _actor_name(a: str) -> Bi | str:
    en, pl = ACTORS.get(a, (a, a))
    return L(en, pl)


def _tag_refs(d: dict, tags) -> str:
    """Znaczniki źródeł jako linki do widoku źródła; znacznik spoza rejestru jest oznaczony (nie ma treści dokumentu)."""
    out = []
    for t in tags or []:
        inner = str(t).strip()
        inner = inner[1:-1] if inner.startswith("[") and inner.endswith("]") else inner
        head = ev_kb.split_tag(inner)[0]
        s = d["sources"].get(head)
        if s:
            out.append(f'<a class="tag" href="#zrodlo--{_e(head)}" title="{_e(_txt(s["title"], "pl"))}">[{_e(inner)}]</a>')
        else:
            out.append(f'<button type="button" class="tag tag-bad">[{_e(inner)}]</button>')
    return " ".join(out) or '<span class="muted">—</span>'


def _unavail(d: dict, names) -> str:
    """Normy niedostępne kroku: status, znacznik normy płatnej, brak zakupu i linki do wydawcy oraz strony normy."""
    if not names:
        return ""
    cards = []
    for n in names:
        u = d["kb"]["unav"].get(n) or {}
        paid = u.get("dostep") == "platna"
        head = (f'<span class="nd">{L("UNAVAILABLE", "NIEDOSTĘPNE")}</span> '
                + (f'<span class="gap">{L("paid standard", "norma płatna")}</span> ' if paid else "") + f'<button type="button" class="ndpeek" data-unav="{_e(n)}"><b>{_e(n)}</b></button>')
        extra = (f'<div class="muted">{L("No purchase planned (owner decision)", "Zakup nie jest planowany (decyzja właściciela)")}</div>'
                 if u.get("zakup") == "nie-planowany" else "")
        links = [{"title": x["tytul"], "url": x["url"], "verified": bool(x.get("sprawdzony"))} for x in u.get("linki") or []]
        links += [{"name": x["nazwa"], "url": x["url"], "verified": bool(x.get("sprawdzony"))} for x in u.get("wydawcy") or []]
        where = "<br>".join(_ext_link(x) for x in links)
        cards.append(f'<div class="card nd-card">{head}{extra}' + (f'<div>{where}</div>' if where else "") + "</div>")
    return "".join(cards)


def _bd(b: str | None) -> str:
    if not b:
        return ""
    en, pl = BOUNDARIES.get(b, (b, b))
    return f'<span class="bd bd-{_e(b)}">{L(en, pl)}</span>'


def _a_msg(mid: str) -> str:
    proto, _, name = mid.partition("/")
    return _a(f"komunikat--{proto}--{name}", name, "wl", mid)


def _list(items) -> str:
    return "<ul>" + "".join(f"<li>{_e(x)}</li>" for x in items) + "</ul>" if items else ""


def _not_specified(items) -> str:
    return (f'<div class="warn-box"><b>{L("Not specified by the source", "Czego źródło nie określa")}</b>{_list(items)}</div>'
            if items else "")


def _tabs(key: str, panels: list[tuple[Bi, str]]) -> str:
    """Zakładki bez JavaScript: przyciski radio, etykiety i panele; aktywny panel wybiera `:checked`."""
    inputs = "".join(f'<input type="radio" name="t-{key}" id="t-{key}-{i}" class="k{i}"{" checked" if i == 0 else ""}>'
                     f'<label for="t-{key}-{i}">{title}</label>' for i, (title, _) in enumerate(panels))
    body = "".join(f'<div class="tp k{i}">{html_}</div>' for i, (_, html_) in enumerate(panels))
    return f'<div class="tabs">{inputs}{body}</div>'


def _step_panel(d: dict, pid: str, p: dict, s: dict) -> str:
    sid = s["id"]
    used = [v["title"] for v in p.get("variants") or [] if sid in (v.get("sequence") or [])]
    ends = (f'{_e(_actor_name(s["from"]))} → {_e(_actor_name(s["to"]))}' if s.get("from") and s.get("to")
            else _e(_actor_name(s.get("from") or s.get("to") or "")))
    biz = f'<p>{_e(s.get("description", ""))}</p>' + _not_specified(s.get("not_specified"))
    flow = (f'<p>{_bd(s.get("boundary"))} {ends}</p>'
            + (f'<p class="muted">{L("Protocols", "Protokoły")}: ' + ", ".join(f"<code>{_e(x)}</code>" for x in s["protocols"]) + "</p>"
               if s.get("protocols") else "")
            + (f'<p class="muted">{L("Used in scenarios", "Występuje w scenariuszach")}:</p>' + _list(used) if used else ""))
    msgs = ("<ul>" + "".join(f"<li>{_a_msg(m)}</li>" for m in s["messages"]) + "</ul>") if s.get("messages") else \
        f'<p class="muted">{L("No protocol message in this step.", "Ten krok nie ma komunikatu protokołu.")}</p>'
    tech = (("<ul>" + "".join(f"<li><code>{_e(v)}</code></li>" for v in s["variables"]) + "</ul>") if s.get("variables")
            else f'<p class="muted">{L("No configuration variables.", "Brak zmiennych konfiguracji.")}</p>')
    srcs = f'<p>{_tag_refs(d, s.get("sources"))}</p>' + _unavail(d, s.get("unavailable"))
    badge = (f' <span class="nd">{L("UNAVAILABLE", "NIEDOSTĘPNE")}</span>' if s.get("unavailable") else "")
    panels = [(L("Business", "Biznes"), biz), (L("Flow", "Przepływ"), flow), (L("Messages", "Komunikaty"), msgs),
              (L("Technical details", "Szczegóły techniczne"), tech), (L("Sources", "Źródła"), srcs)]
    return (f'<details class="step"><summary data-step="{_e(sid)}">{_bd(s.get("boundary"))} <b>{_e(s["name"])}</b>{badge}</summary>'
            + _tabs(f"{pid}-{sid}", panels) + "</details>")


def _variant_diagram(d: dict, p: dict, v: dict, linker: Linker) -> str:
    steps = {s["id"]: s for s in p.get("steps") or []}
    seq = [steps[i] for i in v.get("sequence") or [] if i in steps]
    people, rows = [], []
    for s in seq:
        for a in (s.get("from"), s.get("to")):
            if a and a not in people:
                people.append(a)
    for s in seq:
        text = s["name"] + (" (" + ", ".join(m.partition("/")[2] for m in s["messages"][:2]) + ")" if s.get("messages") else "")
        one = {"krok": s["id"], "ile": len(s.get("sources") or [])}   # the tags themselves are in the step inspector
        if s.get("from") and s.get("to") and s["from"] != s["to"]:
            kl = (f"sqb-{s['boundary']}" if s.get("boundary") else "") + (" sq-nd" if s.get("unavailable") else "")
            rows.append({"od": s["from"], "do": s["to"], "tekst": text, "klasa": kl.strip(), **one})
        else:
            rows.append({"notka": text, **one})
    if len(people) < 2:
        return ""
    spec = {"tytul": v.get("title", v["id"]), "uczestnicy": [{"id": a, "nazwa": _txt(_actor_name(a), "en")} for a in people],
            "kroki": rows}
    svg = render_sequence(yaml.safe_dump(spec, allow_unicode=True, sort_keys=False), linker, col=230)
    # many roles: keep the text readable and let the diagram scroll sideways (at least 70% of its drawn size)
    return re.sub(r'<svg viewBox="0 0 (\d+) ', lambda m: f'<svg style="min-width:{max(720, int(int(m[1]) * .7))}px" viewBox="0 0 {m[1]} ', svg, count=1)


def _split_title(t: str) -> tuple[str, str]:
    """Tytuł procesu „Nazwa (OCPP 1.6: A, B, C)” → („Nazwa”, „OCPP 1.6: A, B, C”); bez nawiasu na końcu bez zmian."""
    m = re.match(r"^(.+?)\s*\((.+)\)\s*$", t)
    return (m[1], m[2]) if m else (t, "")


def _proto_name(x: str) -> str:
    name, _, ver = x.partition("-")
    return f"{name.upper()} {ver}".strip()


# Each protocol version has its own colour (CSS variables --p16 … --pocpi22), the same in every view.
PROTO_VAR = {"ocpp-1.6": "--p16", "ocpp-2.0.1": "--p201", "ocpp-2.1": "--p21", "ocpi-2.3.0": "--pocpi", "ocpi-2.2.1": "--pocpi22"}


def _a_proto(x: str) -> str:
    v = PROTO_VAR.get(x)
    st = f' style="--c:var({v})"' if v else ""
    return f'<a class="pchip" href="#protokol--{_e(x)}"{st}>{_e(_proto_name(x))}</a>'


def _proc_protocols(p: dict) -> list[str]:
    return sorted({x for s in p.get("steps") or [] for x in s.get("protocols") or []})


def protocol_ids(d: dict) -> list[str]:
    kb = d["kb"]
    out = {x for p in kb["processes"].values() for x in _proc_protocols(p)}
    out |= {v.get("protocol") for a in kb["actions"].values() for v in a.get("variants") or [] if v.get("protocol")}
    out |= {m.get("protocol") for m in kb["messages"].values() if m.get("protocol")}
    return sorted(out)


def _proto_order(x: str) -> tuple:
    """OCPP before OCPI, then by version: the order of the protocol filters."""
    fam, _, ver = x.partition("-")
    return (fam != "ocpp", [int(n) if n.isdigit() else n for n in ver.split(".")])


def _unav_steps(p: dict) -> int:
    return sum(1 for s in p.get("steps") or [] if s.get("unavailable"))


def _kstats(items) -> str:
    """Stat tiles of the reference lists (UX v4, stage V3): (label, number, note, optional href, note is markup)."""
    out = []
    for it in items:
        t, n, note = it[:3]
        h = it[3] if len(it) > 3 else ""
        raw = len(it) > 4 and it[4]                      # a note that is already markup (links)
        inner = f'<span class="kl">{_e(t)}</span><b>{n}</b><span class="kn">{note if raw else _e(note)}</span>'
        out.append(f'<a class="kst" href="#{_e(h)}">{inner}</a>' if h else f'<div class="kst">{inner}</div>')
    return '<div class="kstats">' + "".join(out) + "</div>"


def _wstats(items) -> str:
    """Stat tiles of the Workspace views (UX v4, stage V7), drawn like the reference lists: (number, label, href, tone)."""
    out = []
    for it in items:
        n, t, h = it[:3]
        tone = f" {it[3]}" if len(it) > 3 and it[3] else ""
        t = str(t)
        inner = f'<span class="kl">{_e(t[:1].upper() + t[1:])}</span><b>{n}</b>'
        out.append(f'<a class="kst{tone}" href="#{_e(h)}">{inner}</a>' if h else f'<div class="kst{tone}">{inner}</div>')
    return '<div class="kstats wstats">' + "".join(out) + "</div>"


def _proc_card(i: str, p: dict) -> str:
    """Process card (UX v4, stage V3, as on the canvas board): protocol chips, the title, the id, the counts of steps,
    variants and roles, and a footer with the steps that need an unavailable standard and the date of the last check.
    The summary shows in the list layout. The whole card opens the process."""
    title = str(p.get("title", i))
    main, _ = _split_title(title)
    steps, variants, actors = p.get("steps") or [], p.get("variants") or [], p.get("actors") or []
    un = _unav_steps(p)
    num = lambda n, one, many: f'<span><b>{n}</b>{one if n == 1 else many}</span>'   # noqa: E731
    hay = " ".join([i, title, str(p.get("summary", ""))]).lower()
    return (f'<div class="card pcard p4card" data-protos="{" ".join(_proc_protocols(p))}" data-t="{_e(hay)}" '
            f'data-s="{_e(str(main).lower())}" data-v="{_e(p.get("last_verified", ""))}" data-u="{un}">'
            f'<div class="pchips">{"".join(_a_proto(x) for x in sorted(_proc_protocols(p), key=_proto_order))}</div>'
            f'<h3><a href="#proces--{_e(i)}">{_e(main)}</a>{_pl(title + " " + str(p.get("summary", "")))}</h3>'
            f'<div class="psub muted">{_e(i)}</div><p class="clamp p4sum">{_e(p.get("summary", ""))}</p>'
            f'<div class="p4num">{num(len(steps), "step", "steps")}{num(len(variants), "variant", "variants")}{num(len(actors), "role", "roles")}</div>'
            f'<div class="pfoot">' + (f'<span class="ubadge">{_n(un, "unavailable step")}</span>' if un else "<span></span>")
            + f'<span class="pdate">{_e(p.get("last_verified", ""))}</span></div></div>')


def view_procesy(d: dict) -> str:
    procs = d["kb"]["processes"]
    order = sorted(procs.items(), key=lambda x: str(_split_title(str(x[1].get("title", x[0])))[0]).lower())
    cards = "".join(_proc_card(i, p) for i, p in order)
    protos = sorted({x for p in procs.values() for x in _proc_protocols(p)}, key=_proto_order)
    n_var = sum(len(p.get("variants") or []) for p in procs.values())
    n_steps = sum(len(p.get("steps") or []) for p in procs.values())
    n_un = sum(_unav_steps(p) for p in procs.values())
    seg = lambda label, attr, opts: (f'<div class="seg" role="group" aria-label="{label}">' + "".join(   # noqa: E731
        f'<button type="button" {attr}="{_e(v)}" aria-pressed="{"true" if k == 0 else "false"}">{_e(t)}</button>' for k, (v, t) in enumerate(opts)) + "</div>")
    bar = (f'<div class="p4bar js-on" data-pf><label class="p4q">{_ico("search", 16)}<input type="search" '
           f'placeholder="Filter {len(procs)} processes" aria-label="Filter processes"></label>'
           + seg("Protocol", "data-pf-p", [("", "All")] + [(x, _proto_name(x)) for x in protos])
           + '<button type="button" class="p4tog" data-pf-u aria-pressed="false">With unavailable steps</button>'
           + seg("Sort", "data-pf-s", [("az", "A–Z"), ("v", "Verified")])
           + seg("Layout", "data-pf-l", [("grid", "Grid"), ("list", "List")]) + "</div>")
    art = (f'<h1>{L("Processes", "Procesy")}</h1><p class="muted">From plugging in to settlement: who sends which message '
           "to whom, step by step, each step with its source or the mark that the source does not specify it.</p>"
           + _kstats([("Processes", len(procs), f"across {_n(len(protos), 'protocol version')}"),
                      ("Variants", n_var, "scenarios across all processes"),
                      ("Steps", n_steps, "each with who sends it to whom"),
                      ("Unavailable standards", n_un, "steps that need a standard this base cannot check", "niedostepne")])
           + bar + '<p class="p4none muted" hidden>No process matches the filter.</p>'
           + '<div class="grid p4grid" data-lens="processes">' + (cards or "—") + "</div>")
    return _note(L("Processes", "Procesy"), art)


def _act_groups(acts: list[tuple[str, dict]], this: str = "", open_first: bool = True) -> str:
    """Actions in one accordion per category (UX v4, stages V3 and V4): the icon, the category, its protocols and count;
    inside, the title, the id and the protocols of each action. With `this` (a protocol page) the chips say where else
    the action is described."""
    by: dict[str, list] = defaultdict(list)
    for i, a in acts:
        by[a.get("category", "")].append((i, a))
    out = []
    for k, c in enumerate(c for c in CATEGORIES if by.get(c)):
        en, pl = CATEGORIES[c]
        items = by[c]
        cp = sorted({x for _, a in items for x in _action_protocols(a)}, key=_proto_order)
        chips = "" if this else "".join(f'<span class="pchip" style="--c:var({PROTO_VAR.get(x, "--muted")})">{_e(_proto_name(x))}</span>' for x in cp)
        rows = []
        for i, a in items:
            ps = sorted(_action_protocols(a), key=_proto_order)
            if this:
                other = [x for x in ps if x != this]
                meta = (f'<span>Action · <code>{_e(i)}</code></span>'
                        + (f'<span>Also in</span>{"".join(_a_proto(x) for x in other)}' if other else ""))
            else:
                meta = f'<span>Action · <code>{_e(i)}</code></span>{"".join(_a_proto(x) for x in ps)}'
            rows.append(f'<div class="a4row" data-protos="{_e(" ".join(ps))}"><h3><a href="#akcja--{_e(i)}">{_e(a.get("title", i))}</a>'
                        f'{_pl(str(a.get("title", i)) + " " + str(a.get("summary", "")))}</h3>'
                        f'<div class="a4meta">{meta}</div><p>{_e(a.get("summary", ""))}</p></div>')
        out.append(f'<details class="lgroup a4acc"{" open" if k == 0 and open_first else ""}><summary><span class="a4ic">{_ico(CAT_ICON.get(c, "bolt"), 18)}</span>'
                   f'<span class="a4t">{L(en, pl)}</span><span class="a4chips">{chips}</span>'
                   f'<span class="a4n">{_n(len(items), "action")}</span><span class="a4chev">{_ico("chev", 18)}</span></summary>'
                   f'<div class="a4body">{"".join(rows)}</div></details>')
    return "".join(out)


def _proto_msg_cards(d: dict, x: str) -> tuple[int, str]:
    """The messages of one protocol version as cards, a request with its expected response on one card, in
    accordions by first letter (UX v4, stage V4). Returns the number of cards and the markup."""
    kbm = d["kb"]["messages"]
    ms = {i: m for i, m in kbm.items() if m.get("protocol") == x}
    answered = {m.get("expected_response") for m in ms.values() if m.get("expected_response")}
    cards = []
    for i, m in sorted(ms.items(), key=lambda t: str(t[1].get("name", t[0])).lower()):
        if i in answered:
            continue
        links = [(i, str(m.get("role") or "message").capitalize())]
        r = m.get("expected_response")
        if r in ms:
            links.append((r, str(ms[r].get("role") or "response").capitalize()))
        name = str(m.get("name", i.partition("/")[2]))
        cards.append((name, f'<div class="mcard"><span class="dn">{_e(name)}</span><span class="mlinks">'
                      + "".join(f'<a href="#komunikat--{_e(t.replace("/", "--"))}" title="{_e(t.partition("/")[2])}">{_e(lab)}</a>' for t, lab in links)
                      + "</span></div>"))
    groups, cur = [], []
    for k, (name, html) in enumerate(cards):          # about ten cards a group, never splitting one first letter
        cur.append((name, html))
        nxt = cards[k + 1][0][:1].upper() if k + 1 < len(cards) else ""
        if len(cur) >= 8 and nxt != name[:1].upper() or k + 1 == len(cards):
            groups.append(cur)
            cur = []
    out = []
    for g in groups:
        a, z = g[0][0][:1].upper(), g[-1][0][:1].upper()
        names = [n for n, _ in g]
        title = ", ".join(names[:2]) + (f" and {len(names) - 2} more" if len(names) > 2 else "")
        out.append(f'<details class="c4acc"><summary><span class="mrng">{_e(a if a == z else a + "–" + z)}</span><span class="a4t">{_e(title)}</span>'
                   f'<span class="c4n">{_n(len(g), "card")}</span><span class="a4chev">{_ico("chev", 18)}</span></summary>'
                   f'<div class="mgrid">{"".join(h for _, h in g)}</div></details>')
    return len(cards), "".join(out)


def view_protokol(d: dict, x: str) -> str:
    """A protocol version (UX v4, stage V4, as on the canvas board): tabs for its processes, its actions by category
    and its messages as request and response cards."""
    kb = d["kb"]
    procs = [(i, p) for i, p in kb["processes"].items() if x in _proc_protocols(p)]
    acts = [(i, a) for i, a in kb["actions"].items() if any(v.get("protocol") == x for v in a.get("variants") or [])]
    msgs = [i for i, m in kb["messages"].items() if m.get("protocol") == x]
    n_cards, pairs = _proto_msg_cards(d, x)
    btns = ('<span class="a4btns js-on"><button type="button" class="btn" data-acc="open">Expand all</button>'
            '<button type="button" class="btn" data-acc="close">Collapse all</button></span>')
    tabs = [("proc", f'{L("Processes", "Procesy")} <span class="cnt">{len(procs)}</span>',
             (f'<div class="grid p4grid">{"".join(_proc_card(i, p) for i, p in procs)}</div>' if procs
              else f'<p class="muted">{L("No process uses this protocol yet.", "Żaden proces nie używa jeszcze tego protokołu.")}</p>')),
            ("act", f'{L("Actions", "Akcje")} <span class="cnt">{len(acts)}</span>',
             (f'<div class="a4head"><span class="muted">Actions whose card describes the behaviour in {_e(_proto_name(x))}, by category.</span>{btns}</div>'
              f'<div class="a4list">{_act_groups(acts, x)}</div>' if acts else '<p class="muted">No action card describes this protocol yet.</p>')),
            ("msg", f'{L("Messages", "Komunikaty")} <span class="cnt">{len(msgs)}</span>',
             (f'<div class="a4head"><span class="muted">{_n(len(msgs), "message")} on {_n(n_cards, "card")}: a request with its '
              f'expected response together, grouped alphabetically.</span>{btns}</div><div class="a4list">{pairs}</div>' if msgs
              else '<p class="muted">No message card for this protocol yet.</p>'))]
    art = (f'<h1>{_e(_proto_name(x))} <span class="id">{_e(x)}</span></h1>'
           + _props(_n(len(procs), "process", "processes"), _n(len(acts), "action"), _n(len(msgs), "message"))
           + _ptabs("protokol-" + x, tabs))
    return _note([L("Protocols", "Protokoły"), _e(_proto_name(x))], art)


def _structurizr_link(pid: str, p: dict) -> str:
    """Pobranie procesu jako Structurizr DSL (widok dynamiczny na wariant); plik jest w stronie, nic nie jest wysyłane."""
    dsl = export_structurizr.process_to_dsl(pid, p, {k: v[0] for k, v in ACTORS.items()})
    href = "data:text/plain;charset=utf-8," + urllib.parse.quote(dsl)
    return (f'<p><a class="btn" download="{_e(pid)}.dsl" href="{href}">{L("Download Structurizr DSL", "Pobierz Structurizr DSL")}</a> '
            f'<span class="muted">{L("dynamic views, one per variant; open in Structurizr (Lite or on-premises)", "widoki dynamiczne, po jednym na wariant; otwórz w Structurizr (Lite albo on-premises)")}</span></p>')


def _ptabs(key: str, tabs: list[tuple[str, str, str]]) -> str:
    """Tabs of a page (redesign stage 4): buttons switch the panels with JavaScript; without it every panel is shown
    one under the other, each with its own heading."""
    bar = "".join(f'<button type="button" role="tab" id="pt-{key}-{t}" aria-controls="pp-{key}-{t}" aria-selected="{"true" if k == 0 else "false"}"'
                  f'{"" if k == 0 else " tabindex=-1"} data-tab="{t}">{title}</button>' for k, (t, title, _) in enumerate(tabs))
    panels = "".join(f'<div class="pt{" on" if k == 0 else ""}" role="tabpanel" id="pp-{key}-{t}" aria-labelledby="pt-{key}-{t}" data-tab="{t}">{body}</div>'
                     for k, (t, _, body) in enumerate(tabs))
    return f'<div class="ptabs js-on" role="tablist">{bar}</div><div class="ppanels">{panels}</div>'


def _natkey(s: str) -> list:
    return [int(x) if x.isdigit() else x for x in re.split(r"(\d+)", s)]


def _mind_map(d: dict, pid: str, p: dict) -> str:
    """Mind map tab: the process as a tree (variants, steps by boundary, messages by protocol, configuration variables,
    cited sections, unavailable standards). Every node comes from the process data, nothing is generated. The page
    carries the tree as a nested list (shown as is without JavaScript); the script draws it as an SVG map. Descriptions
    of the nodes are stored once in `.mmdata` and the nodes point at them with `data-i`."""
    steps = p.get("steps") or []
    variants_ = p.get("variants") or []
    info: dict[str, str] = {}

    def node(label: str, kind: str, children: list | None = None, ref: str = "", color: str = "", count: int | None = None) -> str:
        # `count` replaces the number of children shown on the node where that number would mislead (groups of steps)
        attrs = (f' data-k="{kind}"' + (f' data-i="{_e(ref)}"' if ref else "") + (f' data-c="{color}"' if color else "")
                 + (f' data-n="{count}"' if count is not None else ""))
        sub = "<ul>" + "".join(children) + "</ul>" if children else ""
        return f'<li{attrs}><span class="mml">{_e(label)}</span>{sub}</li>'

    def step_link(s: dict) -> str:
        return f'<a href="#proces--{_e(pid)}" data-step="{_e(s["id"])}">{_e(s["name"])}</a>'

    def steps_list(head: str, sts: list) -> str:
        return f'<p>{head}</p><ul>' + "".join(f"<li>{step_link(s)}</li>" for s in sts) + "</ul>" if sts else ""

    for s in steps:
        info[f's:{s["id"]}'] = (f'<p>{_bd(s.get("boundary"))}</p>'
                                + (f'<p class="muted">{L("Messages")}: ' + ", ".join(_a_msg(m) for m in s["messages"]) + "</p>"
                                   if s.get("messages") else "")
                                + f'<p><a href="#proces--{_e(pid)}" data-step="{_e(s["id"])}">{L("Open the step")} →</a></p>')

    def step_node(s: dict) -> str:
        return node(s["name"], "un-step" if s.get("unavailable") else "step", ref=f's:{s["id"]}')

    by_id = {s["id"]: s for s in steps}
    branches = []
    if variants_:
        vs = []
        for k, v in enumerate(variants_):
            seq = [by_id[i] for i in v.get("sequence") or [] if i in by_id]
            info[f'w:{v["id"]}'] = (f'<p><span class="muted">{L("When")}:</span> {_e(v.get("condition", ""))}</p>'
                                    f'<p><a href="#proces--{_e(pid)}" data-mmv="{k}">{L("Show in Sequence")} →</a></p>')
            vs.append(node(str(v.get("title", v["id"])), "var", [step_node(s) for s in seq], f'w:{v["id"]}'))
        branches.append(node(L("Variants"), "br", vs))
    groups: dict[str, list] = {}
    for s in steps:
        groups.setdefault(s.get("boundary") or "", []).append(s)
    order = [b for b in BOUNDARIES if b in groups] + [b for b in groups if b not in BOUNDARIES]
    if steps:
        branches.append(node(L("Steps by boundary"), "br",
                             [node(BOUNDARIES.get(b, (b or "Other",))[0], "grp", [step_node(s) for s in groups[b]]) for b in order], count=len(steps)))
    # Messages by protocol version; a response is folded into its request when the request is in the process too.
    used: dict[str, list] = {}
    for s in steps:
        for m in s.get("messages") or []:
            used.setdefault(m, []).append(s)
    protos: dict[str, list] = {}
    for m in used:
        proto, _, name = m.partition("/")
        if name.endswith("Response") and f"{proto}/{name[:-8]}" in used:
            continue
        protos.setdefault(proto, []).append(m)
    if protos:
        pn = []
        for proto, ms in protos.items():
            leaves = []
            for m in ms:
                resp = m + "Response"
                sts = list({s['id']: s for s in used[m] + used.get(resp, [])}.values())
                info[f"m:{m}"] = (steps_list(f'{L("Used in")} {_n(len(sts), "step")} {L("of this process")}:', sts)
                                  + (f'<p class="muted">{L("With its response")} <code>{_e(resp.partition("/")[2])}</code>.</p>' if resp in used else "")
                                  + f'<p><a href="#komunikat--{_e(proto)}--{_e(m.partition("/")[2])}">{L("Open the message card")} →</a></p>')
                leaves.append(node(m.partition("/")[2], "msg", ref=f"m:{m}", color=PROTO_VAR.get(proto, "")))
            pn.append(node(_proto_name(proto), "proto", leaves, color=PROTO_VAR.get(proto, "")))
        branches.append(node(L("Messages"), "br", pn, count=sum(len(ms) for ms in protos.values())))
    vars_: dict[str, list] = {}
    for s in steps:
        for v in s.get("variables") or []:
            vars_.setdefault(v, []).append(s)
    if vars_:
        ctrl: dict[str, list] = {}
        for v in sorted(vars_):
            c, dot, _ = v.partition(".")
            ctrl.setdefault(c if dot else "Other", []).append(v)
        for v, sts in vars_.items():
            info[f"v:{v}"] = f'<p><code>{_e(v)}</code></p>' + steps_list(f'{L("Named in")} {_n(len(sts), "step")}:', sts)
        branches.append(node(L("Configuration variables"), "br",
                             [node(c, "grp", [node(v.partition(".")[2] or v, "dmv", ref=f"v:{v}") for v in vs]) for c, vs in ctrl.items()], count=len(vars_)))
    cites: dict[str, dict[str, list]] = {}
    for s in steps:
        for t in s.get("sources") or []:
            inner = str(t).strip().strip("[]")
            head, _, rest = inner.partition(" ")
            cites.setdefault(head, {}).setdefault(rest, []).append(s)
    if cites:
        docs = []
        for head, secs in cites.items():
            src = d["sources"].get(head)
            info[f"d:{head}"] = ((f'<p>{_e(_txt(src["title"], "en"))}</p><p><a href="#zrodlo--{_e(head)}">{L("Open the source")} →</a></p>')
                                 if src else f'<p><span class="tag tag-bad">[{_e(head)}]</span> {L("not in the source register")}</p>')
            leaves = []
            for rest in sorted(secs, key=_natkey):
                sts = list({s['id']: s for s in secs[rest]}.values())
                key = f"t:{head} {rest}".strip()
                info[key] = f'<p>{_tag_refs(d, [f"[{head} {rest}]".replace(" ]", "]")])}</p>' + steps_list(f'{L("Cited in")} {_n(len(sts), "step")}:', sts)
                leaves.append(node(rest or L("whole document"), "sec", ref=key))
            docs.append(node(head, "doc", leaves, f"d:{head}"))
        branches.append(node(L("Sources"), "br", docs))
    unav: dict[str, list] = {}
    for s in steps:
        for n in s.get("unavailable") or []:
            unav.setdefault(n, []).append(s)
    if unav:
        for n, sts in unav.items():
            info[f"u:{n}"] = _unavail(d, [n]) + steps_list(f'{L("Steps that depend on it")}:', sts)
        branches.append(node(L("Unavailable standards"), "br-un", [node(n, "un", ref=f"u:{n}") for n in unav]))
    tree = '<ul class="mmtree">' + node(pid, "root", branches) + "</ul>"
    data = "".join(f'<div data-i="{_e(k)}">{v}</div>' for k, v in info.items())
    bar = (f'<div class="mmbar js-on"><button type="button" data-mm="expand">{L("Expand all")}</button>'
           f'<button type="button" data-mm="collapse">{L("Collapse")}</button><button type="button" data-mm="fit">{L("Fit")}</button>'
           f'<input type="search" class="mmq" placeholder="{L("Find a node…")}" aria-label="{L("Find a node in the map")}"></div>')
    view = (f'<div class="mmview js-on"><svg class="mmsvg" role="img" aria-label="{L("Mind map of the process")} {_e(pid)}"></svg>'
            f'<aside class="mminfo" hidden></aside><div class="mmleg"><i class="lg-br"></i>{L("branch")} <i class="lg-un"></i>{L("unavailable standard")}'
            f' <span>· {L("click a node to open it · drag to move · wheel to zoom")}</span></div></div>')
    note = (f'<p class="muted">{L("The map is built from the process data above: every node links to a step, a message, a variable or a cited section.")}</p>')
    return f'<div class="mm">{note}{bar}{view}{tree}<div class="mmdata" hidden>{data}</div></div>'


def _variant_group(v: dict) -> tuple[str, str]:
    """Group key and use case of the first section a scenario cites. The cards have no group field, so the scenario
    list groups by what each scenario cites: the document and the letter of the use case ("201-P2", "E") or the
    top-level section ("OCPI230", "§9"). The use case ("E01", "§9.1.1") names the range in the group label."""
    for t in v.get("sources") or []:
        doc, sec = ev_kb.split_tag(str(t).strip().strip("[]"))
        if sec:
            uc = re.sub(r"[.]FR[.].*$", "", sec)
            m = re.match(r"§\d+|[A-Z]+(?=\d)", uc)
            return f"{doc} {m[0] if m else uc}", uc
    return "", ""


def _msg_pairs(d: dict, msgs: list) -> str:
    """Messages of one step, a request and its response in one row (request → response)."""
    rows, used = [], set()
    for m in msgs:
        if m in used:
            continue
        r = (d["kb"]["messages"].get(m) or {}).get("expected_response")
        used.add(m)
        if r in msgs and r not in used:
            used.add(r)
            rows.append(f'<li>{_a_msg(m)} <span class="muted">→</span> {_a_msg(r)}</li>')
        else:
            rows.append(f"<li>{_a_msg(m)}</li>")
    return f'<ul class="ins-msgs">{"".join(rows)}</ul>'


def _step_inspector(d: dict, pid: str, p: dict, s: dict) -> str:
    """Content of the step inspector for one step (a template; the script copies it into the inspector)."""
    sid = s["id"]
    ends = (f'{_e(_actor_name(s["from"]))} <span class="muted">→</span> {_e(_actor_name(s["to"]))}' if s.get("from") and s.get("to")
            and s["from"] != s["to"] else _e(_actor_name(s.get("from") or s.get("to") or "")))
    docs: dict[str, list] = {}
    for t in s.get("sources") or []:
        docs.setdefault(ev_kb.split_tag(str(t).strip().strip("[]"))[0], []).append(t)
    src = "".join(f'<div class="ins-doc"><span class="muted" title="{_e(_src_title(d["sources"][k]) if k in d["sources"] else "")}">{_e(k)}</span>'
                  f'<span>{_tag_refs(d, ts)}</span></div>' for k, ts in docs.items()) or f'<p class="muted">{L("No source tag on this step.")}</p>'
    others = [(k, v) for k, v in enumerate(p.get("variants") or []) if sid in (v.get("sequence") or [])]
    other = "".join(f'<li><button type="button" class="ins-v" data-v="{k}">{_e(v.get("title", v["id"]))}</button></li>' for k, v in others)
    return (f'<template data-insp="{_e(sid)}"><h3 class="ins-name">{_e(s["name"])}</h3>'
            f'<p class="ins-ft">{_bd(s.get("boundary"))} {ends}</p>'
            + (f'<h4>{L("Messages")}</h4>' + _msg_pairs(d, s["messages"]) if s.get("messages") else
               f'<p class="muted">{L("No protocol message in this step.")}</p>')
            + (f'<p class="ins-desc">{_e(s["description"])}</p>' if s.get("description") else "")
            + f'<h4>{L("Sources")}</h4>{src}' + _unavail(d, s.get("unavailable"))
            + (f'<h4>{L("In scenarios")} <span class="cnt">{len(others)}</span></h4><ul class="ins-in">{other}</ul>' if len(others) > 1 else "")
            + f'<p class="ins-link"><a href="#proces--{_e(pid)}" data-step="{_e(sid)}">{L("Open the step in the Steps tab")}</a></p></template>')


def _scenarios(d: dict, pid: str, p: dict, linker: Linker) -> str:
    """Scenarios tab (UX v3.2, stage U8): the scenario list with a filter and groups | the diagram of the chosen scenario,
    or its steps as a list | the step inspector. Without JavaScript every scenario shows with its diagram and list."""
    steps = p.get("steps") or []
    by_id = {s["id"]: s for s in steps}
    variants_ = p.get("variants") or []
    if not variants_:
        return ""

    def step_row(i: str, n: int) -> str:
        s = by_id.get(i)
        if not s:
            return f"<li><code>{_e(i)}</code></li>"
        ends = (f'{_e(_actor_name(s["from"]))} → {_e(_actor_name(s["to"]))}' if s.get("from") and s.get("to") and s["from"] != s["to"]
                else _e(_actor_name(s.get("from") or s.get("to") or "")))
        k = len(s.get("sources") or [])
        return (f'<li><span class="vs-n">{n or "·"}</span><button type="button" class="vs-b" data-step="{_e(i)}">{_e(s["name"])}</button>'
                f'<span class="muted">{ends}{" · " + _n(k, "tag") if k else ""}'
                + (f' · <span class="nd">{L("UNAVAILABLE")}</span>' if s.get("unavailable") else "") + "</span></li>")

    def variant_panel(k: int, v: dict) -> str:
        seq = [i for i in v.get("sequence") or []]
        vs = [by_id[i] for i in seq if i in by_id]
        bds = list(dict.fromkeys(s.get("boundary") for s in vs if s.get("boundary")))
        legend = " ".join(_bd(b) for b in bds) + (f' <span class="nd">{L("dashed red = standard not available", "czerwona przerywana = norma niedostępna")}</span>'
                                                  if any(s.get("unavailable") for s in vs) else "")
        n, rows = 0, []
        for i in seq:                                 # the numbers follow the diagram: a note has none
            s = by_id.get(i) or {}
            arrow = bool(s.get("from") and s.get("to") and s["from"] != s["to"])
            n += arrow
            rows.append(step_row(i, n if arrow else 0))
        return (f'<div class="card vcard vpanel{" on" if k == 0 else ""}" data-v="{k}" data-vid="{_e(v["id"])}" data-seq="{_e(" ".join(seq))}">'
                f'<div class="vhead"><h3>{_e(v.get("title", v["id"]))}</h3><div class="seg js-on" role="group" aria-label="{L("Show as")}">'
                f'<button type="button" data-vm="d" aria-pressed="true">{L("Diagram")}</button>'
                f'<button type="button" data-vm="l" aria-pressed="false">{L("Steps list")}</button></div></div>'
                f'<p class="vcond"><span class="muted">{L("When", "Kiedy")}:</span> {_e(v.get("condition", ""))}</p><p class="vleg">{legend}</p>'
                + _variant_diagram(d, p, v, linker) + f'<ul class="vsteps">{"".join(rows)}</ul>' + _not_specified(v.get("not_specified"))
                + f'<p class="vsrc"><span class="muted">{L("Sources of this variant", "Źródła wariantu")}:</span> {_tag_refs(d, v.get("sources"))}</p>'
                + _unavail(d, v.get("unavailable")) + "</div>")

    def vbtn(k: int, v: dict) -> str:
        t = _e(v.get("title", v["id"]))
        return f'<button type="button" data-v="{k}" aria-pressed="{"true" if k == 0 else "false"}" title="{t}">{t}</button>'

    lst = ""
    if len(variants_) > 1:
        groups: dict[str, list] = {}
        cases: dict[str, list] = {}
        for k, v in enumerate(variants_):
            g, uc = _variant_group(v)
            groups.setdefault(g, []).append((k, v))
            if uc and uc not in cases.setdefault(g, []):
                cases[g].append(uc)
        grouped = len(variants_) >= 6 and 1 < len(groups) < len(variants_)
        if grouped:
            def gname(g: str) -> str:
                doc = g.partition(" ")[0]
                t = _src_title(d["sources"][doc]) if doc in d["sources"] else ""
                uc = sorted(cases.get(g) or [], key=lambda x: [(0, int(n), "") if n.isdigit() else (1, 0, n) for n in re.findall(r"\d+|\D+", x)])
                rng = uc[0] if len(uc) == 1 else f"{uc[0]}–{uc[-1]}" if uc else ""
                return f'<span title="{_e(t)}">{_e(f"{doc} {rng}".strip()) if g else L("No source")}</span>'
            body = "".join(f'<details class="vgrp" open><summary>{gname(g)} <span class="cnt">{len(vs)}</span></summary>'
                           + "".join(vbtn(k, v) for k, v in vs) + "</details>" for g, vs in groups.items())
        else:
            body = "".join(vbtn(k, v) for k, v in enumerate(variants_))
        filt = (f'<input type="search" class="vfilter" placeholder="{L("Filter")} {len(variants_)} {L("scenarios")}" '
                f'aria-label="{L("Filter the scenarios")}">' if len(variants_) >= 6 else "")
        note = (f'<p class="vgnote muted">{L("Grouped by the use case or section each scenario cites first.")}</p>' if grouped else "")
        lst = f'<div class="vtabs js-on" role="group" aria-label="Scenario">{filt}{note}{body}</div>'
    panels = "".join(variant_panel(k, v) for k, v in enumerate(variants_))
    tpl = "".join(_step_inspector(d, pid, p, s) for s in steps)
    insp = (f'<aside class="vinsp js-on" aria-label="{L("Step inspector")}" aria-live="polite"><div class="vi-body"></div>'
            f'<p class="vi-key muted"><span class="tag">[ID §]</span> {L("source in this base")} · '
            f'<span class="nd">{L("UNAVAILABLE")}</span> {L("standard not available")}</p></aside>')
    return (f'<div class="pwc"><div class="vwrap pw{"" if lst else " solo"}">{lst}<div class="vpanels">{panels}</div>{insp}'
            f'<div class="vtpl" hidden>{tpl}</div></div></div>')


def view_proces(d: dict, pid: str, p: dict, linker: Linker) -> str:
    steps = p.get("steps") or []
    by_id = {s["id"]: s for s in steps}
    variants_ = p.get("variants") or []
    n_unav = sum(1 for s in steps if s.get("unavailable"))
    legend = " ".join(_bd(b) for b in dict.fromkeys(s.get("boundary") for s in steps if s.get("boundary")))
    variants = _scenarios(d, pid, p, linker)
    unav_steps = [s for s in steps if s.get("unavailable")]
    unav_box = ""
    if unav_steps:
        verb = "depends" if n_unav == 1 else "depend"
        items = "".join(f'<li><a href="#proces--{_e(pid)}" data-step="{_e(s["id"])}">{_e(s["name"])}</a>'
                        f' <span class="muted">— {", ".join(_e(x) for x in s["unavailable"])}</span></li>' for s in unav_steps)
        stds = ", ".join(_e(x) for x in dict.fromkeys(x for st in unav_steps for x in st["unavailable"]))
        unav_box = (f'<details class="ubar"><summary><b>{_n(n_unav, "step")} {verb} on a standard that is not available here</b>'
                    f' (marked UNAVAILABLE): {stds}</summary><ul>{items}</ul></details>')
    xall = f' <button type="button" class="xall js-on" aria-expanded="false">{L("Expand all", "Rozwiń wszystkie")}</button>'
    actors = ", ".join(_a(f"aktor--{a}", _txt(_actor_name(a), "en"), "wl") for a in p.get("actors") or [])
    # the first scenario, for the note of the scenarios tile
    seq0 = [by_id[i] for i in (variants_[0].get("sequence") or []) if i in by_id] if variants_ else steps
    msgs = list(dict.fromkeys(m for s in steps for m in s.get("messages") or []))
    vars_: dict[str, list] = {}
    for st in steps:
        for v in st.get("variables") or []:
            vars_.setdefault(v, []).append(st)
    var_tab = ("".join(f'<div class="vrow"><code>{_e(v)}</code><span class="muted">'
                       + ", ".join(f'<a href="#proces--{_e(pid)}" data-step="{_e(st["id"])}">{_e(st["name"])}</a>' for st in sts) + "</span></div>"
                       for v, sts in vars_.items()))
    tags = list(dict.fromkeys(t for st in steps for t in st.get("sources") or []))
    main, sub = _split_title(str(p.get("title", pid)))
    sub = sub.partition(":")[2].strip()
    summ = str(p.get("summary", ""))
    tabs = [("seq", L("Scenarios", "Scenariusze"), f'<h2>{L("Scenarios", "Scenariusze")}</h2>' + (variants or "—")),
            ("steps", L("Steps", "Kroki") + f' <span class="cnt">{len(steps)}</span>',
             f'<h2>{L("Steps", "Kroki")}{xall}</h2><div class="xgroup">' + "".join(_step_panel(d, pid, p, st) for st in steps) + "</div>")]
    if vars_:
        tabs.append(("vars", L("Variables", "Zmienne") + f' <span class="cnt">{len(vars_)}</span>',
                     f'<h2>{L("Configuration variables", "Zmienne konfiguracji")}</h2><p class="muted">'
                     + L("Variables named in the steps, with the steps that use them.", "Zmienne wymienione w krokach, z krokami, które ich używają.")
                     + f'</p>{var_tab}'))
    tabs.append(("src", L("Sources", "Źródła") + f' <span class="cnt">{len(tags)}</span>',
                 f'<h2>{L("Sources cited by the steps", "Źródła cytowane w krokach")}</h2><p class="tagcloud">{_tag_refs(d, tags)}</p>'
                 + f'<h2>{L("Communication boundaries", "Granice komunikacji")}</h2><p>{legend}</p>'))
    if steps:
        tabs.append(("mm", L("Mind map"), f'<h2>{L("Mind map")}</h2>' + _mind_map(d, pid, p)))
    present = (f'<a class="btn pbtn" href="#prezentacja" data-pres="{_e(pid)}" title="{L("Walk through the steps of the chosen scenario")}">'
               f'{_ico("play", 16)}{L("Present")}</a>' if any(s.get("from") or s.get("to") for s in steps) else "")
    # UX v4, stage V4: the title with its id and protocols on one row, then stat tiles counted from the process
    stds = list(dict.fromkeys(x for st in unav_steps for x in st["unavailable"]))
    stats = _kstats([("Steps", len(steps), _n(len(msgs), "message") + " in the steps"),
                     ("Scenarios", len(variants_), f"the first starts with {seq0[0]['name']}" if seq0 else ""),
                     ("Roles", len(p.get("actors") or []), actors, "", True),
                     ("Steps on unavailable standards", n_unav, ", ".join(stds) if stds else "none: every step has a source here")])
    art = (f'<div class="ptrow p4head"><h1 class="ptitle">{_e(main)}{_pl(str(p.get("title", pid)) + " " + str(p.get("summary", "")))}</h1>'
           f'<span class="p4tags"><span class="htag id">{_e(pid)}</span>{"".join(_a_proto(x) for x in sorted(_proc_protocols(p), key=_proto_order))}</span>{present}</div>'
           + f'<p class="pmeta4 muted">{L("verified", "sprawdzono")} {_e(p.get("last_verified", ""))} · {L("confidence", "pewność")}: {_e(p.get("confidence", ""))}'
           + (f' · {_e(sub)}' if sub else "") + "</p>"
           + (f'<p class="lead">{_e(summ)}</p>' if len(summ) < 420 else
              f'<div class="leadwrap"><p class="lead long">{_e(summ)}</p><button type="button" class="more js-on" aria-expanded="false">Read more</button></div>')
           + stats + unav_box
           + _structurizr_link(pid, p)
           + _ptabs(pid, tabs))
    rows, used = [], set()
    for proto in dict.fromkeys(m.partition("/")[0] for m in msgs):   # grouped by protocol version: the names repeat
        rows.append(f'<div class="mgroup">{_a_proto(proto)}</div>')
        for m in (x for x in msgs if x.partition("/")[0] == proto):  # para żądanie → odpowiedź w jednym wierszu
            if m in used:
                continue
            r = (d["kb"]["messages"].get(m) or {}).get("expected_response")
            if r in msgs and r not in used:
                used.add(r)
                rows.append(f'<div class="li">{_a_msg(m)} <span class="muted">→</span> {_a_msg(r)}</div>')
            else:
                rows.append(f'<div class="li">{_a_msg(m)}</div>')
            used.add(m)
    docs = [i for i in dict.fromkeys(ev_kb.split_tag(str(t).strip("[]"))[0] for s in steps for t in s.get("sources") or [])
            if i in d["sources"]]
    doc_rows = "".join(f'<div class="li" title="{_e(_src_title(d["sources"][i]))}">{_a_src(i)}'
                       f' <span class="muted">· {_e(_cut(_src_title(d["sources"][i]), 60))}</span></div>' for i in docs)
    sites = [(i, c) for i, c in d["kb"].get("sites", {}).items() if pid in (c.get("processes") or [])]
    site_rows = "".join(f'<div class="li">{_a(f"konfiguracja--{i}", _e(c.get("title", i)))}</div>' for i, c in sites)
    aside = (_panel(L("Messages in this process", "Komunikaty w tym procesie"), "".join(rows))
             + _panel(L("Source documents", "Dokumenty źródłowe"), doc_rows)
             + (_panel(L("Site configurations"), site_rows) if site_rows else ""))
    return _note([_a("procesy", L("Processes", "Procesy")), _e(main)], art, aside, "Messages & sources")


def _action_protocols(a: dict) -> list[str]:
    return sorted({v["protocol"] for v in a.get("variants") or [] if v.get("protocol")})


def _side(title: str, body: str) -> str:
    """A side card inside the article of a reference list (UX v4, stage V3)."""
    return f'<div class="r4side"><h4>{_e(title)}</h4>{body}</div>'


def view_akcje(d: dict) -> str:
    """Actions (UX v4, stage V3, as on the canvas board): protocol tabs with counts, one accordion per category with its
    icon, protocols and count, and an aside with the actions per protocol and how many titles are still in Polish."""
    acts = d["kb"]["actions"]
    by: dict[str, list] = defaultdict(list)
    for i, a in acts.items():
        by[a.get("category", "")].append((i, a))
    per = defaultdict(int)
    for a in acts.values():
        for x in _action_protocols(a):
            per[x] += 1
    protos = sorted(per, key=_proto_order)
    cats = [c for c in CATEGORIES if by.get(c)]
    tabs = ('<div class="a4tabs js-on" role="group" aria-label="Protocol" data-af>'
            + f'<button type="button" data-af-p="" aria-pressed="true">All protocols <span class="tn">{len(acts)}</span></button>'
            + "".join(f'<button type="button" data-af-p="{_e(x)}" aria-pressed="false">{_e(_proto_name(x))} <span class="tn">{per[x]}</span></button>' for x in protos)
            + "</div>")
    groups = [_act_groups(list(acts.items()))]
    art = (f'<h1>{L("Actions", "Akcje")}</h1><p class="muted">'
           + LH("Operations the CSMS or the station performs, by category. A card shows the behaviour per protocol and version.",
                "Operacje, które wykonuje CSMS albo stacja, według kategorii. Karta pokazuje zachowanie dla protokołu i wersji.") + "</p>"
           + f'<p class="a4sum"><b>{_n(len(acts), "action")}</b> in {_n(len(cats), "category", "categories")}</p>' + tabs
           + '<div class="r4wrap"><div class="r4main"><div class="a4head"><h2>Categories</h2><span class="a4btns js-on"><button type="button" class="btn" data-acc="open">Expand all</button>'
           '<button type="button" class="btn" data-acc="close">Collapse all</button></span></div>'
           + f'<div class="a4list" data-lens="actions">{"".join(groups)}</div></div>ASIDE</div>')
    top = max(per.values() or [1])
    bars = "".join(f'<div class="a4bar">{_a_proto(x)}<b>{per[x]}</b><span class="a4track"><i style="width:{round(100 * per[x] / top)}%;background:var({PROTO_VAR.get(x, "--accent")})"></i></span></div>'
                   for x in protos)
    n_pl = sum(1 for a in acts.values() if _pl(str(a.get("title", ""))))
    aside = ('<aside class="r4aside">' + _side("Actions per protocol", bars + '<p class="a4note muted">An action counts for every protocol whose behaviour its card describes.</p>')
             + _side("Translation", f'<p class="a4tr"><b>{n_pl} of {len(acts)}</b> action titles are still in Polish, marked {_PL_BADGE.strip()}.</p>'
                     f'<span class="a4track"><i style="width:{round(100 * (len(acts) - n_pl) / max(len(acts), 1))}%"></i></span>'
                     f'<p class="a4note muted">{len(acts) - n_pl} in English</p>') + "</aside>")
    return _note(L("Actions", "Akcje"), art.replace("ASIDE", aside))


def _family(x: str) -> str:
    return x.split("-")[0]


def _no_card_versions(d: dict, have: list[str]) -> list[str]:
    """Versions of the same protocol families as the cards that have no card here: a gap in this base, not a claim
    about the standard."""
    fams = {_family(x) for x in have}
    return [x for x in protocol_ids(d) if _family(x) in fams and x not in have]


def _vtabs(tabs: list[tuple[str, str, bool]], label: str) -> str:
    """Version tabs (UX v3.2 U6): (protocol, target, has card). A target starting with # is a link to another page."""
    out = []
    for i, (x, target, ok) in enumerate(tabs):
        chip = f'<span class="pchip" style="--c:var({PROTO_VAR.get(x, "--muted")})">{_e(_proto_name(x))}</span>'
        if not ok:
            out.append(f'<span class="vtab none" data-proto="{_e(x)}">{chip}<small>no card yet</small></span>')
        elif target.startswith("#"):
            out.append(f'<a class="vtab" href="{_e(target)}" data-proto="{_e(x)}">{chip}<small class="vstack"></small></a>')
        elif target == "":
            out.append(f'<span class="vtab on" aria-current="page" data-proto="{_e(x)}">{chip}<small class="vstack"></small></span>')
        else:
            out.append(f'<button type="button" class="vtab" role="tab" id="vt-{_e(target)}" aria-controls="{_e(target)}" '
                       f'aria-selected="{"true" if i == 0 else "false"}" data-proto="{_e(x)}">{chip}<small class="vstack"></small></button>')
    role = ' role="tablist"' if any(t[1] and not t[1].startswith("#") for t in tabs) else ""
    return f'<div class="otabs"{role} aria-label="{_e(label)}">' + "".join(out) + "</div>"


def _rel(icon: str, body: str, extra: str = "") -> str:
    return f'<div class="li rel">{_ico(icon, 16)}<span class="rel-t">{body}</span>{extra}</div>'


def _req_counts(r: dict) -> str:
    k: dict[str, int] = defaultdict(int)
    for x in r.get("requirements") or []:
        k[x.get("kind", "undefined")] += 1
    return ", ".join(f"{k[x]} {x}" for x in KINDS if k.get(x))


def _procs_with(d: dict, mids: set[str]) -> list[tuple[str, dict]]:
    return [(i, p) for i, p in d["kb"]["processes"].items()
            if any(mids & set(s.get("messages") or []) for s in p.get("steps") or [])]


def view_akcja(d: dict, aid: str, a: dict) -> str:
    cards = []
    for v in a.get("variants") or []:
        def sec(label, body: str) -> str:
            return f'<div class="sec"><h4>{label}</h4><div>{body}</div></div>' if body else ""
        msgs = ", ".join(_a_msg(m) for m in v.get("messages") or [])
        var = ", ".join(f"<code>{_e(x)}</code>" for x in v.get("variables") or [])
        pid = f'av-{_e(aid)}-{_e(v.get("protocol", ""))}'.replace(".", "_")
        cards.append(
            f'<div class="card acard" id="{pid}" role="tabpanel" aria-labelledby="vt-{pid}" data-protos="{_e(v.get("protocol", ""))}">'
            f'<h3>{_e(_proto_name(v.get("protocol", "")))} <span class="muted">{_e(v.get("version", ""))}</span></h3>'
            + sec(L("Trigger", "Wyzwalacz"), f'<p>{_e(v.get("trigger", ""))}</p>' if v.get("trigger") else "")
            + sec(L("Preconditions", "Warunki wstępne"), _list(v.get("preconditions")))
            + sec(L("Expected behaviour", "Oczekiwane zachowanie"), f'<p>{_e(v.get("expected_behaviour", ""))}</p>' if v.get("expected_behaviour") else "")
            + sec(L("Impact on the session", "Wpływ na sesję"), f'<p>{_e(v["impact_on_session"])}</p>' if v.get("impact_on_session") else "")
            + sec(L("Failure scenarios", "Scenariusze błędów"), _list(v.get("failure_scenarios")))
            + sec(L("Dependencies", "Zależności"), _list(v.get("dependencies")))
            + sec(L("Messages", "Komunikaty"), f"<p>{msgs}</p>" if msgs else "")
            + sec(L("Variables", "Zmienne"), f'<p class="iso-chips">{var}</p>' if var else "")
            + sec(L("Sources", "Źródła"), f'<p>{_tag_refs(d, v.get("sources"))}</p>')
            + ((f'<div class="tail">{_not_specified(v.get("not_specified"))}{_unavail(d, v.get("unavailable"))}</div>')
               if v.get("not_specified") or v.get("unavailable") else "") + "</div>")
    en, pl = CATEGORIES.get(a.get("category", ""), (a.get("category", ""), a.get("category", "")))
    art = (f'<h1>{_e(a.get("title", aid))} <span class="id">{_e(aid)}</span>{_pl(str(a.get("title", aid)) + " " + str(a.get("summary", "")))}</h1>'
           + _props(L("category", "kategoria") + ": " + str(L(en, pl)), L("confidence", "pewność") + f": {_e(a.get('confidence', ''))}",
                    L("verified", "sprawdzono") + f" {_e(a.get('last_verified', ''))}")
           + f'<p>{_e(a.get("summary", ""))}</p>')
    variants = a.get("variants") or []
    have = [v.get("protocol", "") for v in variants]
    tabs = [(x, f'av-{aid}-{x}'.replace(".", "_"), True) for x in have] + [(x, "", False) for x in _no_card_versions(d, have)]
    art += _vtabs(tabs, "Versions") + '<div class="opanels">' + "".join(cards) + "</div>"
    # Connected (board ObjectPage): the messages of the cards, the requirement topic with the same ID, the processes
    # that use the messages, and the versions with no card in this base
    mids = [m for v in variants for m in v.get("messages") or []]
    kbm = d["kb"]["messages"]
    groups = [(L("Messages", "Komunikaty"), "".join(
        _rel("code", _a_msg(m), _a_proto(m.split("/")[0]) if m.split("/")[0] in PROTO_VAR else "")
        for m in dict.fromkeys(mids) if m in kbm))]
    r = d["kb"]["requirements"].get(aid)
    if r:
        groups.append((L("Checked by", "Sprawdzane przez"), _rel("check", f'<a href="#wymagania--{_e(aid)}">{_e(aid)}</a>',
                                                                 f'<span class="muted">{_e(_req_counts(r))}</span>')))
    groups.append((L("Used in processes", "Używana w procesach"), "".join(
        _rel("flow", f'<a href="#proces--{_e(i)}">{_e(_split_title(str(p.get("title", i)))[0])}</a>') for i, p in _procs_with(d, set(mids)))))
    gaps = _no_card_versions(d, have)
    if gaps:
        groups.append((L("Gaps", "Luki"), "".join(f'<div class="rel gaprel">{_ico("alert", 16)}<span>No {_e(_proto_name(x))} card in this base yet</span></div>' for x in gaps)))
    aside = "".join(_panel(t, b) for t, b in groups if b)
    return _note([_a("akcje", L("Actions", "Akcje")), _e(a.get("title", aid))], art, aside, "Connected")



# ───────────── Compare versions (UX v3.2, stage U7): one message in two versions of its protocol family ─────────────
def _version_key(x: str) -> list:
    return [int(n) if n.isdigit() else n for n in re.split(r"[.-]", x)]


def _family_pairs(d: dict) -> list[tuple[str, str]]:
    """Adjacent versions of each protocol family in this base, older first."""
    fams: dict[str, list[str]] = defaultdict(list)
    for x in protocol_ids(d):
        fams[_family(x)].append(x)
    return [(v[i], v[i + 1]) for f in sorted(fams, key=lambda f: (f != "ocpp", f))
            for v in [sorted(fams[f], key=_version_key)] for i in range(len(v) - 1)]


def compare_id(a: str, b: str, name: str) -> str:
    return f"porownaj--{a}--{b}--{name}"


def _norm(x) -> str:
    return re.sub(r"\s+", " ", str(x or "")).strip()


def field_diff(ma: dict, mb: dict) -> list[dict]:
    """The fields of two message cards side by side. kind: "type" (required or type changed), "added", "removed",
    "note" (the notes differ, which can be only a translation) or "same". Changed rows first, card order within."""
    fa = {f.get("name"): f for f in ma.get("fields") or []}
    fb = {f.get("name"): f for f in mb.get("fields") or []}
    rows = []
    for n in list(fa) + [n for n in fb if n not in fa]:
        a, b = fa.get(n), fb.get(n)
        if a is None:
            kind = "added"
        elif b is None:
            kind = "removed"
        elif bool(a.get("required")) != bool(b.get("required")) or _norm(a.get("type")) != _norm(b.get("type")):
            kind = "type"
        elif _norm(a.get("note")) != _norm(b.get("note")):
            kind = "note"
        else:
            kind = "same"
        rows.append({"name": n, "a": a, "b": b, "kind": kind})
    order = {"type": 0, "added": 1, "removed": 2, "note": 3, "same": 4}
    return sorted(rows, key=lambda r: order[r["kind"]])


def _diff_counts(rows: list[dict]) -> dict[str, int]:
    c = {k: 0 for k in ("type", "added", "removed", "note", "same")}
    for r in rows:
        c[r["kind"]] += 1
    return c


def compare_pairs(d: dict) -> list[dict]:
    """For each pair of adjacent versions: the messages with cards in both (fields changed, only the notes differ, no
    difference), those with no
    fields on either card, and the names with a card in only one version (a gap in this base, not in the standard)."""
    if "_compare" in d:
        return d["_compare"]
    kbm = d["kb"]["messages"]
    by = {(m.get("protocol"), m.get("name")): i for i, m in kbm.items() if m.get("protocol") and m.get("name")}
    out = []
    for a, b in _family_pairs(d):
        na = {n for p, n in by if p == a}
        nb = {n for p, n in by if p == b}
        changed, notes, same, empty = [], [], [], []
        for n in sorted(na & nb):
            ma, mb = kbm[by[(a, n)]], kbm[by[(b, n)]]
            if not (ma.get("fields") or mb.get("fields")):
                empty.append(n)
                continue
            rows = field_diff(ma, mb)
            c = _diff_counts(rows)
            (changed if c["added"] or c["removed"] or c["type"] else notes if c["note"] else same).append((n, c))
        out.append({"a": a, "b": b, "changed": changed, "notes": notes, "same": same, "empty": empty,
                    "only_a": sorted(na - nb), "only_b": sorted(nb - na)})
    d["_compare"] = out
    return out


def _cmp_summary(c: dict[str, int]) -> str:
    parts = ([f"+{c['added']}"] if c["added"] else []) + ([f"−{c['removed']}"] if c["removed"] else []) \
        + ([f"{c['type']} type"] if c["type"] else []) + ([f"{c['note']} note"] if c["note"] else [])
    return ", ".join(parts) or "no changes"


def _vname(x: str) -> str:
    return _proto_name(x).split(" ", 1)[-1]


def _dchips(c: dict[str, int]) -> str:
    """The counts of one compared message as chips: + added, − removed, required or type changed, notes differ."""
    out = []
    if c["added"]:
        out.append(f'<span class="dch dadd">+{c["added"]}</span>')
    if c["removed"]:
        out.append(f'<span class="dch drem">−{c["removed"]}</span>')
    if c["type"]:
        out.append(f'<span class="dch dtyp">{c["type"]} type</span>')
    if c["note"]:
        out.append(f'<span class="dch dnote">{_n(c["note"], "note")}</span>')
    return '<span class="dchs">' + "".join(out) + "</span>"


def view_porownaj(d: dict) -> str:
    """The overview (UX v4, stage V3, as on the canvas board): one tab per pair of adjacent versions. A panel shows the
    composition of the compared messages, the messages whose fields changed as cards with their counts, those that do
    not differ or have no fields, and the cards that exist in one version only."""
    tabs, panels = [], []
    for k, x in enumerate(compare_pairs(d)):
        a, b = x["a"], x["b"]
        pid = f"cmp-{a}-{b}"
        badge = lambda v: f'<span class="pchip" style="--c:var({PROTO_VAR.get(v, "--muted")})">{_e(_proto_name(v))}</span>'   # noqa: E731
        tabs.append(f'<button type="button" role="tab" id="t-{_e(pid)}" aria-controls="{_e(pid)}" aria-selected="{"true" if k == 0 else "false"}" '
                    f'data-ct="{_e(pid)}">{_e(_proto_name(a))} → {_e(_proto_name(b))}</button>')
        both = len(x["changed"]) + len(x["notes"]) + len(x["same"]) + len(x["empty"])
        segs = [("Fields changed", len(x["changed"]), "var(--c4chg)"), ("Only the notes differ", len(x["notes"]), "var(--c4note)"),
                ("No differences", len(x["same"]), "var(--c4same)"), ("No fields on either card", len(x["empty"]), "var(--c4empty)"),
                (f"Card only for {_proto_name(a)}", len(x["only_a"]), f"var({PROTO_VAR.get(a, '--muted')})"),
                (f"Card only for {_proto_name(b)}", len(x["only_b"]), f"var({PROTO_VAR.get(b, '--muted')})")]
        total = sum(n for _, n, _ in segs) or 1
        bar = "".join(f'<span class="cseg" style="flex:{n};background:{c}" title="{_e(t)}: {n}"></span>' for t, n, c in segs if n)
        legend = "".join(f'<span><i style="background:{c}"></i>{_e(t)} <b>{n}</b></span>' for t, n, c in segs if n)
        card = lambda n, c: (f'<a class="dcard" href="#{_e(compare_id(a, b, n))}"><span class="dn">{_e(n)}</span>{_dchips(c)}</a>')   # noqa: E731
        nchips = lambda names, link: "".join(link(n) for n in names)   # noqa: E731
        cmp_chip = lambda n: f'<a class="nch" href="#{_e(compare_id(a, b, n))}">{_e(n)}</a>'   # noqa: E731
        body = (f'<div class="card c4head"><div class="pvs">{badge(a)}<span class="c4arr">{_ico("arrow", 18)}</span>{badge(b)}'
                f'<span class="muted">{_n(both, "message")} with a card in both versions, {len(x["only_a"]) + len(x["only_b"])} with a card in one</span></div>'
                f'<div class="comp" role="img" aria-label="Composition of {total} compared message names">{bar}</div><div class="legend">{legend}</div></div>')
        if x["changed"]:
            body += (f'<div class="c4blk"><h3>Fields added, removed or changed <span class="gc">{len(x["changed"])}</span></h3>'
                     '<p class="muted">+ added, − removed, type: required or type changed, note: the notes differ. A card opens the field-by-field comparison.</p>'
                     f'<div class="dgrid">{"".join(card(n, c) for n, c in x["changed"])}</div></div>')
        if x["notes"]:
            body += (f'<div class="c4blk"><h3>Only the notes differ <span class="gc">{len(x["notes"])}</span></h3>'
                     '<p class="muted">The same fields; the notes are worded differently, which can be only a translation between a Polish and an English card.</p>'
                     f'<div class="dgrid">{"".join(card(n, c) for n, c in x["notes"])}</div></div>')
        smalls = ""
        if x["same"]:
            smalls += f'<div class="card c4small"><h4>No differences <span class="gc">{len(x["same"])}</span></h4><div class="nchs">{nchips([n for n, _ in x["same"]], cmp_chip)}</div></div>'
        if x["empty"]:
            smalls += (f'<div class="card c4small"><h4>No fields on either card <span class="gc">{len(x["empty"])}</span></h4>'
                       f'<div class="nchs">{"".join(f"<span class=nch>{_e(n)}</span>" for n in x["empty"])}</div></div>')
        if smalls:
            body += f'<div class="c4smalls">{smalls}</div>'
        accs = "".join(
            f'<details class="c4acc"><summary>{badge(v)}<span class="a4t">Card only in this version</span><span class="c4n">{_n(len(names), "message")}</span>'
            f'<span class="a4chev">{_ico("chev", 18)}</span></summary><div class="nchs c4wide">'
            + "".join(f'<a class="nch" href="#komunikat--{_e(v)}--{_e(n)}">{_e(n)}</a>' for n in names) + "</div></details>"
            for v, names in ((a, x["only_a"]), (b, x["only_b"])) if names)
        if accs:
            body += ('<div class="c4blk"><div class="c4head2"><h3>Other messages</h3><span class="c4btns js-on"><button type="button" class="btn" data-acc="open">Expand all</button>'
                     f'<button type="button" class="btn" data-acc="close">Collapse all</button></span></div>{accs}</div>')
        panels.append(f'<div class="c4panel{" on" if k == 0 else ""}" id="{_e(pid)}" role="tabpanel" aria-labelledby="t-{_e(pid)}">{body}</div>')
    art = ('<h1>Compare versions</h1><p class="muted">One message in two adjacent versions of its protocol, field by field, '
           "computed from the message cards of this base. A card missing in one version is a gap in this base, not a change "
           "in the standard.</p>" + f'<div class="c4tabs js-on" role="tablist" aria-label="Version pairs">{"".join(tabs)}</div>' + "".join(panels))
    return _note("Compare versions", art)


def view_porownanie(d: dict, a: str, b: str, name: str) -> str:
    kbm = d["kb"]["messages"]
    ia, ib = f"{a}/{name}", f"{b}/{name}"
    ma, mb = kbm[ia], kbm[ib]
    rows = field_diff(ma, mb)
    c = _diff_counts(rows)
    va, vb = _vname(a), _vname(b)
    mark = {"type": ("!", "chg"), "added": ("+", "add"), "removed": ("−", "rem"), "note": ("≈", "chg"), "same": ("", "same")}
    note = lambda f: _e(f.get("note")) if f and f.get("note") else '<span class="muted">—</span>'   # noqa: E731

    def req(r):
        xa, xb = r["a"], r["b"]
        ra = L("yes", "tak") if xa and xa.get("required") else L("no", "nie")
        rb = L("yes", "tak") if xb and xb.get("required") else L("no", "nie")
        return ra if not xa or not xb or str(ra) == str(rb) else f"{ra} → {rb}"

    def typ(r):
        xa, xb = r["a"], r["b"]
        ta, tb = _norm((xa or {}).get("type")), _norm((xb or {}).get("type"))
        return f"<code>{_e(ta or tb)}</code>" if not xa or not xb or ta == tb else f"<code>{_e(ta)}</code> → <code>{_e(tb)}</code>"
    body = "".join(
        f'<tr class="d-{mark[r["kind"]][1]}"><td class="dmark">{mark[r["kind"]][0]}</td><td><code>{"<b>" if r["kind"] == "added" else ""}{_e(r["name"])}{"</b>" if r["kind"] == "added" else ""}</code></td>'
        f'<td>{req(r)}</td><td>{typ(r)}</td>'
        f'<td>{note(r["a"]) if r["a"] else f"<span class=muted>not in {_e(va)}</span>"}</td>'
        f'<td>{note(r["b"]) if r["b"] else f"<span class=muted>not in {_e(vb)}</span>"}</td></tr>' for r in rows)
    pl_a = any(_pl(str(f.get("note", ""))) for f in ma.get("fields") or [])
    pl_b = any(_pl(str(f.get("note", ""))) for f in mb.get("fields") or [])
    lang = ""
    if c["note"] and pl_a != pl_b:
        lang = (f" Some differences may be only translation: the {_e(va if pl_a else vb)} card is in Polish, "
                f"the {_e(vb if pl_a else va)} card in English.")
    band = "".join(f'<div class="cband"><span>{_e(t)}</span><b class="{cls}">{n}</b></div>' for t, n, cls in (
        (f"Fields in {va}", len(ma.get("fields") or []), ""), (f"Fields in {vb}", len(mb.get("fields") or []), ""),
        ("Added", c["added"], "ok" if c["added"] else ""), ("Removed", c["removed"], "gapn" if c["removed"] else ""),
        ("Required or type changed", c["type"], "gapn" if c["type"] else ""), ("Notes differ", c["note"], "")))
    changes = len(rows) - c["same"]
    art = (f'<h1>{_e(name)} <span class="id">{_e(va)} → {_e(vb)}</span></h1>'
           f'<p class="cmp-pair-h">{_a_msg(ia)} {_a_proto(a)} → {_a_msg(ib)} {_a_proto(b)}</p>'
           f'<div class="cband-row">{band}</div>'
           f'<div class="cmp-bar"><div class="seg js-on" role="group" aria-label="Rows"><button type="button" data-cmp="changes" aria-pressed="false">Changes only ({changes})</button>'
           f'<button type="button" data-cmp="all" aria-pressed="true">All fields ({len(rows)})</button></div>'
           f'<span class="muted">+ added, − removed, ! required or type changed, ≈ the note differs.{lang}</span></div>'
           + (f'<div class="tbl cmp"><table><tr><th></th><th>{L("Field", "Pole")}</th><th>{L("Required", "Wymagane")}</th><th>{L("Type", "Typ")}</th>'
              f'<th>Note in {_e(va)}</th><th>Note in {_e(vb)}</th></tr>{body}</table></div>' if rows else '<p class="muted">Neither card lists fields.</p>')
           + f'<h2>{L("Sources", "Źródła")}</h2><p>{_tag_refs(d, list(dict.fromkeys((ma.get("sources") or []) + (mb.get("sources") or []))))}</p>')
    x = next(x for x in compare_pairs(d) if (x["a"], x["b"]) == (a, b))
    aside = _panel(f"{va} → {vb} in this base",
                   f'<div class="li">Fields changed in {len(x["changed"])} messages, only the notes differ in {len(x["notes"])}, '
                   f'no differences in {len(x["same"])}</div>'
                   f'<div class="li">Card only for {_e(va)}: {len(x["only_a"])}; only for {_e(vb)}: {len(x["only_b"])}</div>'
                   f'<div class="li"><a href="#porownaj">All comparisons</a></div>')
    return _note([_a("porownaj", "Compare versions"), _e(name)], art, aside, "This pair")


def _compare_links(d: dict, mid: str) -> str:
    """"Compare with …" on a message page: the adjacent versions that have a card of the same message."""
    m = d["kb"]["messages"][mid]
    p, n = m.get("protocol", ""), m.get("name", "")
    out = []
    for x in compare_pairs(d):
        if n in {k for k, _ in x["changed"] + x["notes"] + x["same"]} and p in (x["a"], x["b"]):
            other = x["b"] if p == x["a"] else x["a"]
            out.append(f'<a class="vcmp" href="#{_e(compare_id(x["a"], x["b"], n))}">{_ico("compare", 16)}Compare with {_e(_proto_name(other))}</a>')
    return "".join(out)


def view_komunikat(d: dict, mid: str, m: dict) -> str:
    rows = "".join(f'<tr><td><code>{_e(f.get("name", ""))}</code></td><td>{L("yes", "tak") if f.get("required") else L("no", "nie")}</td>'
                   f'<td><code>{_e(f.get("type", ""))}</code></td><td>{_e(f.get("note", ""))}</td></tr>' for f in m.get("fields") or [])
    snd = " → ".join(_a(f"aktor--{x}", _txt(_actor_name(x), "en"), "wl") for x in (m.get("sender"), m.get("receiver")) if x)
    art = (f'<h1>{_e(m.get("name", mid))} <span class="id">{_e(m.get("protocol", ""))}</span></h1>'
           + _props(L("role", "rola") + f": {_e(m.get('role', ''))}", snd, L("verified", "sprawdzono") + f" {_e(m.get('last_verified', ''))}")
           + f'<p>{_e(m.get("title", ""))}</p>'
           + (f'<p>{L("Response", "Odpowiedź")}: {_a_msg(m["expected_response"])}</p>' if m.get("expected_response") else "")
           + (f'<h2>{L("Fields", "Pola")}</h2><div class="tbl"><table><tr><th>{L("Field", "Pole")}</th><th>{L("Required", "Wymagane")}</th>'
              f'<th>{L("Type", "Typ")}</th><th>{L("Note", "Uwaga")}</th></tr>{rows}</table></div>' if rows else "")
           + (f'<h2>{L("Statuses", "Statusy")}</h2><p>' + ", ".join(f"<code>{_e(s)}</code>" for s in m["statuses"]) + "</p>" if m.get("statuses") else "")
           + _not_specified(m.get("not_specified")) + f'<h2>{L("Sources", "Źródła")}</h2><p>{_tag_refs(d, m.get("sources"))}</p>'
           + _unavail(d, m.get("unavailable")))
    kbm = d["kb"]["messages"]
    # the same message in the other versions of its protocol family (an OCPI command is not the OCPP message of that name)
    fam = _family(m.get("protocol", ""))
    same = sorted((x.get("protocol", ""), i) for i, x in kbm.items()
                  if x.get("name") == m.get("name") and x.get("protocol") and _family(x["protocol"]) == fam)
    if len(same) > 1:
        tabs = [(x, "" if i == mid else f'#komunikat--{i.replace("/", "--")}', True) for x, i in same]
        have = [x for x, _ in same]
        tabs += [(x, "", False) for x in _no_card_versions(d, have)]
        art = art.replace("</h1>", "</h1>" + _vtabs(tabs, "Versions").replace("</div>", _compare_links(d, mid) + "</div>", 1), 1)
    pair = [x for x in [m.get("expected_response")] if x] + [i for i, x in kbm.items() if x.get("expected_response") == mid]
    acts = [(i, a) for i, a in d["kb"]["actions"].items() if any(mid in (v.get("messages") or []) for v in a.get("variants") or [])]
    used = _procs_with(d, {mid})
    groups = [(L("Request and response", "Żądanie i odpowiedź"), "".join(_rel("code", _a_msg(x)) for x in pair if x in kbm)),
              (L("Actions", "Akcje"), "".join(_rel("bolt", f'<a href="#akcja--{_e(i)}">{_e(a.get("title", i))}</a>') for i, a in acts)),
              (L("Used in processes", "Używany w procesach"),
               "".join(_rel("flow", f'<a href="#proces--{_e(i)}">{_e(_split_title(str(p.get("title", i)))[0])}</a>') for i, p in used))]
    aside = "".join(_panel(t, b) for t, b in groups if b)
    return _note([L("Messages", "Komunikaty"), _e(m.get("name", mid))], art, aside, "Connected")


def _actor_steps(d: dict, a: str) -> list[tuple[str, dict, dict]]:
    return [(i, p, s) for i, p in d["kb"]["processes"].items() for s in p.get("steps") or [] if a in (s.get("from"), s.get("to"))]


def actor_ids(d: dict) -> list[str]:
    return sorted({x for p in d["kb"]["processes"].values() for x in p.get("actors") or []})


def view_aktorzy(d: dict) -> str:
    items = "".join(f'<div class="card"><a href="#aktor--{_e(a)}"><b>{_e(_actor_name(a))}</b></a> <span class="id">{_e(a)}</span>'
                    f'<p class="muted">{_n(len(_actor_steps(d, a)), "step")}</p></div>' for a in actor_ids(d))
    known = [x for x in d["facets"].get("actor", []) if x not in actor_ids(d)]
    art = (f'<h1>{L("Actors", "Uczestnicy")}</h1><p class="muted">'
           + LH("Choose a participant to see only the steps and messages that concern it (the perspective of a role).",
                "Wybierz uczestnika, żeby zobaczyć tylko kroki i komunikaty, które go dotyczą (perspektywa roli).")
           + f'</p><div class="grid">{items}</div>'
           + (f'<h2>{L("Roles without a described process", "Role bez opisanego procesu")}</h2><p class="muted">' + ", ".join(_e(x) for x in known) + "</p>" if known else ""))
    return _note(L("Actors", "Uczestnicy"), art)


def view_aktor(d: dict, a: str) -> str:
    rows = "".join(
        f'<tr><td><a href="#proces--{_e(i)}">{_e(p.get("title", i))}</a></td><td>{_e(s["name"])}</td>'
        f'<td>{L("sends", "wysyła") if s.get("from") == a else L("receives", "odbiera")}</td>'
        f'<td>{_e(_actor_name((s.get("to") if s.get("from") == a else s.get("from")) or ""))}</td><td>{_bd(s.get("boundary"))}</td>'
        f'<td>{", ".join(_a_msg(m) for m in s.get("messages") or [])}</td></tr>' for i, p, s in _actor_steps(d, a))
    msgs = [(i, m) for i, m in d["kb"]["messages"].items() if a in (m.get("sender"), m.get("receiver"))]
    art = (f'<h1>{_e(_actor_name(a))} <span class="id">{_e(a)}</span></h1>'
           + f'<h2>{L("Steps", "Kroki")}</h2><div class="tbl"><table><tr><th>{L("Process", "Proces")}</th><th>{L("Step", "Krok")}</th><th></th>'
             f'<th>{L("Counterpart", "Druga strona")}</th><th>{L("Boundary", "Granica")}</th><th>{L("Messages", "Komunikaty")}</th></tr>{rows}</table></div>'
           + f'<h2>{L("Messages sent or received", "Komunikaty wysyłane lub odbierane")} <span class="muted">· {len(msgs)}</span></h2><ul>'
           + "".join(f'<li>{_a_msg(i)} <span class="muted">{_e(m.get("sender", ""))} → {_e(m.get("receiver", ""))}</span></li>' for i, m in msgs) + "</ul>")
    return _note([_a("aktorzy", L("Actors", "Uczestnicy")), _e(_actor_name(a))], art)


def view_wymagania(d: dict) -> str:
    reqs = d["kb"]["requirements"]
    allk = defaultdict(int)
    for r in reqs.values():
        for x in r.get("requirements") or []:
            allk[x.get("kind", "undefined")] += 1
    protos = protocol_ids(d)
    cards = []
    for i, r in reqs.items():
        k = defaultdict(int)
        for x in r.get("requirements") or []:
            k[x.get("kind", "undefined")] += 1
        title = str(r.get("title", i))
        main, sub = _split_title(title)
        chips = "".join(_a_proto(x) for x in protos if _proto_name(x).lower() in sub.lower().replace(" and ", ", "))
        n = len(r.get("requirements") or [])
        cards.append(f'<div class="card pcard rcard"><div class="pchips">{chips}</div>'
                     f'<h3><a href="#wymagania--{_e(i)}">{_e(main)}</a>{_pl(title)}</h3><div class="psub muted">{_e(i)}</div>'
                     f'{_kindbar(k)}<div class="pfoot"><span class="pact">' + " · ".join(f"{k[x]} {x}" for x in KINDS if k.get(x))
                     + f'</span><span class="pnum"><b>{n}</b> {"requirement" if n == 1 else "requirements"}</span></div></div>')
    art = (f'<div class="ptrow"><h1 class="ptitle">{L("Requirements", "Wymagania")}</h1>'
           f'<a class="btn pbtn js-on" href="#checklist">{_ico("check", 16)}{L("Checklist")}</a></div><p class="muted">'
           + LH("Checkable requirements as paraphrases of official documents, by topic. The strength (must, should, may, undefined) comes from the source.",
                "Sprawdzalne wymagania jako parafrazy dokumentów oficjalnych, według tematów. Siła (must, should, may, undefined) pochodzi ze źródła.")
           + "</p>" + _kstats([("Requirements", sum(allk.values()), f"in {_n(len(reqs), 'topic')}")]
                     + [(k.capitalize(), allk[k], f"the source says {k}") for k in KINDS[:3]])
           + f'<div class="kleg">' + "".join(f'<span><i class="k-{k}"></i>{k}</span>' for k in KINDS) + "</div>"
           + f'<div class="grid">{"".join(cards)}</div>')
    return _note(L("Requirements", "Wymagania"), art)


CK_STATES = (("todo", "To check"), ("done", "Done"), ("na", "Not applicable"))


def view_checklist(d: dict) -> str:
    """Requirements checklist (UX v3.2, stage U9, board Checklist). Every topic is rendered with its requirements,
    musts first; the script shows the chosen topics and keeps the marks in this browser (localStorage) until the
    server can store a checklist in Workspace. Export to CSV and Markdown."""
    reqs = d["kb"]["requirements"]
    opts = "".join(f'<option value="{_e(i)}">{_e(i)} · {_e(_split_title(str(r.get("title", i)))[0])} ({len(r.get("requirements") or [])})</option>'
                   for i, r in sorted(reqs.items()))
    st_opts = "".join(f'<option value="{k}">{v}</option>' for k, v in CK_STATES)
    topics = []
    for i, r in reqs.items():
        items = sorted(r.get("requirements") or [], key=lambda x: KINDS.index(x.get("kind")) if x.get("kind") in KINDS else len(KINDS))
        rows = "".join(
            f'<tr data-id="{_e(x.get("id", ""))}" data-kind="{_e(x.get("kind", ""))}">'
            f'<td><input type="checkbox" class="ck-cb" aria-label="{L("Done")}: {_e(x.get("id", ""))}"></td>'
            f'<td class="rid"><code>{_e(x.get("id", ""))}</code></td>'
            f'<td><span class="bd kind k-{_e(x.get("kind", ""))}">{_e(x.get("kind", ""))}</span></td>'
            f'<td><span class="ck-txt">{_e(x.get("text", ""))}</span>'
            + (f'<div class="muted">{_e(x["check_hint"])}</div>' if x.get("check_hint") else "") + "</td>"
            f'<td class="ck-for">{", ".join(_e(a) for a in x.get("artifacts") or [])}</td>'
            f'<td class="ck-src">{_tag_refs(d, x.get("sources"))}{_unavail(d, x.get("unavailable"))}</td>'
            f'<td><select class="ck-st" aria-label="{L("State")}: {_e(x.get("id", ""))}">{st_opts}</select></td></tr>'
            for x in items)
        title = str(r.get("title", i))
        topics.append(f'<div class="card ck-topic" data-topic="{_e(i)}" data-title="{_e(title)}" hidden>'
                      f'<div class="ck-th"><a class="ck-tid" href="#wymagania--{_e(i)}"><code>{_e(i)}</code></a>'
                      f'<span class="muted">{_e(title)}{_pl(title)}</span><span class="ck-tn muted"></span></div>'
                      f'<div class="tbl"><table><thead><tr><th><span class="sr">{L("Done")}</span></th><th>ID</th><th>{L("Strength")}</th>'
                      f'<th>{L("Requirement")}</th><th>{L("For")}</th><th>{L("Source")}</th><th>{L("State")}</th></tr></thead>'
                      f'<tbody>{rows}</tbody></table></div></div>')
    art = (f'<div class="ck"><div class="ck-head"><div><div class="muted small">{L("Checklist")}</div><h1>{L("Requirements checklist")}</h1></div>'
           f'<div class="ck-acts js-on"><button type="button" class="btn ck-csv">{L("Export CSV")}</button>'
           f'<button type="button" class="btn ck-md">{L("Copy as Markdown")}</button>'
           f'<button type="button" class="btn ck-clear">{L("Clear marks")}</button></div></div>'
           f'<p class="js-off gap">{L("The checklist needs JavaScript: it keeps the marks in this browser.")}</p>'
           f'<div class="ck-note muted">{_ico("alert", 16)}<span>{L("The checklist is kept in this browser only, until you export it or clear the browser data. Saving it to Workspace needs the server.")}</span></div>'
           f'<div class="card ck-pick js-on"><b>{L("Topics")}</b><div class="ck-chips"></div>'
           f'<label class="ck-addl"><span class="sr">{L("Add a topic")}</span><select class="ck-add"><option value="">+ {L("Add a topic")}</option>{opts}</select></label>'
           f'<span class="ck-of muted small"></span></div>'
           f'<div class="ck-empty js-on" hidden><p>{L("Choose the topics to check above, or open a topic in Requirements and press Add to checklist.")}</p></div>'
           f'<div class="card ck-prog js-on" hidden><div><div class="muted small">{L("Done")}</div><b class="ck-done"></b></div>'
           f'<div class="ck-barw"><div class="ck-bar"><i></i></div><div class="ck-sum muted small"></div></div>'
           f'<div class="seg" role="group" aria-label="{L("Show")}"><button type="button" data-ckf="all" aria-pressed="true">{L("All")}</button>'
           f'<button type="button" data-ckf="todo" aria-pressed="false">{L("To check")}</button>'
           f'<button type="button" data-ckf="done" aria-pressed="false">{L("Done")}</button></div></div>'
           f'<div class="ck-topics js-on">{"".join(topics)}</div><p class="ck-msg muted small" aria-live="polite"></p></div>')
    return _note([_a("wymagania", L("Requirements", "Wymagania")), L("Checklist")], art)


def view_wymagania_temat(d: dict, tid: str, r: dict) -> str:
    rows = "".join(
        f'<tr><td class="rid"><code>{_e(x.get("id", ""))}</code></td><td><span class="bd kind k-{_e(x.get("kind", ""))}">{_e(x.get("kind", ""))}</span></td>'
        f'<td>{_e(x.get("text", ""))}'
        + (f'<div class="muted">{_e(x["check_hint"])}</div>' if x.get("check_hint") else "") + "</td>"
        f'<td>{", ".join(_e(a) for a in x.get("artifacts") or [])}</td><td>{_tag_refs(d, x.get("sources"))}{_unavail(d, x.get("unavailable"))}</td></tr>'
        for x in r.get("requirements") or [])
    kinds: dict[str, int] = defaultdict(int)
    for x in r.get("requirements") or []:
        kinds[x.get("kind", "undefined")] += 1
    art = (f'<h1>{_e(r.get("title", tid))} <span class="id">{_e(tid)}</span>{_pl(r.get("title", tid))}</h1>'
           + f'<p class="js-on"><a class="btn ck-go" href="#checklist" data-ck-add="{_e(tid)}">{_ico("check", 16)}{L("Add to checklist")}</a></p>'
           + _props(L("confidence", "pewność") + f": {_e(r.get('confidence', ''))}", L("verified", "sprawdzono") + f" {_e(r.get('last_verified', ''))}")
           + f'<div class="rkinds">{_kindbar(kinds)}<span class="muted">' + " · ".join(f"{kinds[x]} {x}" for x in KINDS if kinds.get(x)) + "</span></div>"
           + f'<div class="tbl"><table><tr><th>ID</th><th>{L("Strength", "Siła")}</th><th>{L("Requirement", "Wymaganie")}</th>'
             f'<th>{L("For", "Dla")}</th><th>{L("Sources", "Źródła")}</th></tr>{rows}</table></div>')
    return _note([_a("wymagania", L("Requirements", "Wymagania")), _e(r.get("title", tid))], art)


# ───────────── site configurations with interactive isometric pictures (G-059 S7, library tools/ev_iso.py) ─────────────
def _ev_iso():
    import ev_iso
    return ev_iso


def _site_items(d: dict) -> list[tuple[str, dict, bool]]:
    iso = _ev_iso()
    return [(i, c, bool(iso.variant_for_site(i))) for i, c in d["kb"].get("sites", {}).items()]


def _scf_controls(n: int, ill: int) -> str:
    """Filter box and the All / Illustrated chips for the list of site configurations (UX v3.2, stage U11)."""
    return (f'<div class="scf-bar"><label class="scf-box">{_ico("search", 15)}<span class="sr">{L("Filter configurations")}</span>'
            f'<input type="search" class="scf-q" autocomplete="off" placeholder="{L("Filter")} {n} {L("configurations")}"></label>'
            f'<div class="scf-chips" role="group" aria-label="{L("Show")}">'
            f'<button type="button" data-scf-f="all" aria-pressed="true">{L("All")} <span>{n}</span></button>'
            f'<button type="button" data-scf-f="ill" aria-pressed="false">{L("Illustrated")} <span>{ill}</span></button></div></div>')


def _scf_foot(n: int) -> str:
    return (f'<p class="scf-n muted small" aria-live="polite" data-total="{n}">{n} {L("of")} {n} {L("shown")}</p>'
            f'<p class="scf-none muted" hidden>{L("No configuration matches the filter.")} '
            f'<button type="button" class="linkbtn scf-clear">{L("Clear the filter")}</button></p>')


def _site_list(d: dict, cur: str) -> str:
    """The configurations beside a configuration page: filter, chips and one link per configuration."""
    items = _site_items(d)
    rows = "".join(
        f'<li data-scf-item data-ill="{int(ill)}" data-text="{_e((c.get("title", i) + " " + i).lower())}">'
        f'<a href="#konfiguracja--{_e(i)}" class="scf-a{" on" if i == cur else ""}"{" aria-current=page" if i == cur else ""}>'
        f'<span class="scf-ico{" ill" if ill else ""}">{_ico("home", 15)}</span><span><span class="scf-t">{_e(c.get("title", i))}</span>'
        f'<span class="scf-id">{_e(i)}{"" if ill else " · " + L("text only")}</span></span></a></li>' for i, c, ill in items)
    return (f'<nav class="scf sc-list" data-scf aria-label="{L("Site configurations")}">'
            + _scf_controls(len(items), sum(1 for *_, ill in items if ill))
            + f'<ul class="scf-list">{rows}</ul>' + _scf_foot(len(items)) + "</nav>")


def view_konfiguracje(d: dict) -> str:
    items, cards = _site_items(d), []
    for i, c, ill in items:
        meta = ", ".join(_e(_actor_name(a)) for a in c.get("actors") or [])
        # UX v4, stage V3: the card of the process list (chips, title, id, summary) with the roles and the drawing mark
        cards.append(f'<div class="card pcard p4card s4cfg" data-scf-item data-ill="{int(ill)}" '
                     f'data-text="{_e((c.get("title", i) + " " + i).lower())}">'
                     f'<div class="pchips">{"".join(_a_proto(x) for x in sorted(c.get("protocols") or [], key=_proto_order))}</div>'
                     f'<h3><a href="#konfiguracja--{_e(i)}">{_e(c.get("title", i))}</a></h3><div class="psub muted">{_e(i)}</div>'
                     f'<p class="clamp">{_e(c.get("summary", ""))}</p>'
                     f'<div class="pfoot"><span class="pact">{meta}</span>'
                     + (f'<span class="ibadge">{_ico("overview", 14)}{L("Illustrated")}</span>' if ill else "") + "</div></div>")
    art = (f'<h1>{L("Site configurations")}</h1><p class="muted">'
           + LH("How a charging site is put together: equipment, supply, controllers and back office, each configuration "
                "with its sources. Illustrated configurations have a drawing with numbered objects: select one on the "
                "drawing or in the list to open its equipment entry.") + '</p>'
           + '<div class="scf" data-scf>' + _scf_controls(len(items), sum(1 for *_, ill in items if ill))
           + '<div class="grid">' + ("".join(cards) or "—") + "</div>" + _scf_foot(len(items)) + "</div>")
    return _note(L("Site configurations"), art)


def _iso_entry(d: dict, key: str, name: str, body: str) -> str:
    back = f'<button type="button" class="iso-back">{_ico("close", 14)}<span>{L("Clear selection")}</span></button>'
    return f'<div class="iso-entry" data-key="{_e(key)}" data-name="{_e(name)}" hidden>{back}<h3>{_e(name)}</h3>{body}</div>'


def _equipment_entry(d: dict, eid: str) -> str:
    e = d["kb"]["equipment"].get(eid) or {}
    chips = " ".join(f"<code>{_e(x)}</code>" for x in e.get("device_model_variables") or [])
    body = (_props(L("OCPP component") + f': <code>{_e(e.get("ocpp_component", ""))}</code>', _e(e.get("category", "")),
                   L("verified", "sprawdzono") + f' {_e(e.get("last_verified", ""))}')
            + f'<p>{_e(e.get("description", ""))}</p>'
            + (f'<h4>{L("Device model variables")}</h4><p class="iso-chips">{chips}</p>' if chips else "")
            + _not_specified(e.get("not_specified")) + _unavail(d, e.get("unavailable"))
            + f'<h4>{L("Sources", "Źródła")}</h4><p>{_tag_refs(d, e.get("sources"))}</p>'
            + f'<p class="muted">knowledge/equipment/{_e(eid)}.yaml</p>')
    return _iso_entry(d, eid, str(e.get("title", eid)), body)


def _iso_markers(vid: str, nums: dict[str, int], names: dict[str, str]) -> str:
    """Numbered markers over the drawing, one per drawn object, at the top of its first drawing (SVG units)."""
    iso, out = _ev_iso(), []
    for kind, (x, y) in iso.anchors(vid).items():
        key = iso.KIT[kind] or f"kit:{kind}"
        if key not in nums:
            continue
        n, lift = nums[key], 26 if iso.KIT[kind] else 50       # above the "illustrative" label, where there is one
        out.append(f"<g class='iso-mk' data-key='{_e(key)}' data-n='{n}' transform='translate({x:.1f},{y - lift:.1f})' "
                   f"tabindex='0' role='button' aria-label='{n}. {_e(names[key])}'><circle r='14'/>"
                   f"<text y='5' text-anchor='middle'>{n}</text></g>")
    return "<g class='iso-mks'>" + "".join(out) + "</g>"


def view_konfiguracja(d: dict, sid: str, c: dict) -> str:
    iso = _ev_iso()
    vid = iso.variant_for_site(sid)
    kinds = iso.kinds_in(vid) if vid else []
    keys: dict[str, str] = {}                         # panel key -> name, in display order: drawn objects first
    for k in kinds:
        eid = iso.KIT[k]
        keys[eid or f"kit:{k}"] = (d["kb"]["equipment"].get(eid) or {}).get("title", eid) if eid else iso.ILLUSTRATIVE_NAMES[k][0]
    drawn = set(keys)
    for eid in c.get("equipment") or []:
        keys.setdefault(eid, (d["kb"]["equipment"].get(eid) or {}).get("title", eid))
    nums = {k: n for n, k in enumerate(keys, 1)}
    if vid:
        svg = iso.render(vid, framed=False)
        svg = svg[:svg.rindex("</svg>")] + _iso_markers(vid, nums, keys) + "</svg>"
        main = (f'<div class="iso" data-variant="{_e(vid)}"><div class="iso-stage">{svg}<div class="iso-tip" hidden></div></div>'
                f'<p class="muted small iso-help">{L("Schematic, not to scale; the set of objects is an example. Numbers "
                                                    "match the list; select one on the drawing or in the list, or move "
                                                    "with the arrow keys.")}</p></div>')
    else:
        main = (f'<div class="sc-text"><p class="sc-nodraw muted small">{_ico("file", 15)} '
                f'{L("No drawing for this configuration: the objects are listed on the right.")}</p>'
                f'<p>{_e(c.get("summary", ""))}</p></div>')
    items = "".join(
        f'<li data-key="{_e(k)}" data-n="{nums[k]}" tabindex="0" role="button"><span class="iso-n">{nums[k]}</span>'
        f'<span class="iso-nm">{_e(n)}{"" if k in drawn or not vid else " <span class=muted>· " + L("not drawn") + "</span>"}</span>'
        f'<span class="pill{" iso-link" if not k.startswith("kit:") else ""}">'
        f'{L("entry") if not k.startswith("kit:") else L("illustrative")}</span></li>' for k, n in keys.items())
    entries = []
    for k in keys:
        if k.startswith("kit:"):
            kind = k[4:]
            entries.append(_iso_entry(d, k, iso.ILLUSTRATIVE_NAMES[kind][0],
                                      f'<p><span class="pill">{L("illustrative")}</span></p>'
                                      f'<div class="warn-box">{_e(iso.ILLUSTRATIVE_NAMES[kind][1])}</div>'))
        else:
            entries.append(_equipment_entry(d, k))
    side = (f'<div class="iso-default"><div class="pane"><h4>{L("Objects")} <span class="muted">{len(keys)}</span></h4>'
            f'<ol class="iso-list" aria-label="{L("Objects")}">{items}</ol></div></div>'
            f'<div class="iso-panel pane" aria-live="polite">{"".join(entries)}</div>')
    procs = ", ".join(_a(f"proces--{p}", _e((d["kb"]["processes"].get(p) or {}).get("title", p)), "wl")
                      for p in c.get("processes") or [])
    actors = ", ".join(_a(f"aktor--{a}", _txt(_actor_name(a), "en"), "wl") for a in c.get("actors") or [])
    head = (f'<div class="sc-head"><div class="muted small">{L("Site configuration")}</div>'
            f'<h1>{_e(c.get("title", sid))}</h1><div class="sc-meta"><span class="id">{_e(sid)}</span>'
            f'{"".join(_a_proto(x) for x in c.get("protocols") or [])}'
            f'<span class="muted small">{_n(len(keys), "object")}</span></div></div>')
    art = (head + f'<div class="scw"><div class="sc-grid{" sc-plain" if not vid else ""}">{_site_list(d, sid)}<div class="sc-main">{main}</div>'
           f'<div class="side sc-side">{side}</div></div></div>'
           + _props(L("participants", "uczestnicy") + ": " + actors,
                    L("confidence", "pewność") + f": {_e(c.get('confidence', ''))}",
                    L("verified", "sprawdzono") + f" {_e(c.get('last_verified', ''))}")
           + (f'<p>{_e(c.get("summary", ""))}</p>' if vid else "")
           + (f'<h2>{L("Other elements")}</h2>{_list(c.get("other_elements"))}' if c.get("other_elements") else "")
           + (f'<h2>{L("Processes", "Procesy")}</h2><p>{procs}</p>' if procs else "")
           + _not_specified(c.get("not_specified"))
           + _unavail(d, c.get("unavailable"))
           + f'<h2>{L("Sources", "Źródła")}</h2><p>{_tag_refs(d, c.get("sources"))}</p>')
    # The object list and the entries belong to the drawing: beside it, not in the slide-in panel of related links.
    return _note([_a("konfiguracje", L("Site configurations")), _e(c.get("title", sid))], art)


# ───────────── step-by-step process presentation (scene: tools/ev_iso.py process_scene) ─────────────
def _pres_name(a: str) -> str:
    return _txt(_actor_name(a), "en") if a in ACTORS else _ev_iso().ACTOR_LABELS.get(a, a)


def _pres_actor(a: str) -> str:
    return _a(f"aktor--{a}", _pres_name(a), "wl") if a in ACTORS else _e(_pres_name(a))


def _pres_step(d: dict, pid: str, s: dict) -> str:
    a, b = s.get("from") or s.get("to") or "", s.get("to") or s.get("from") or ""
    chips = "".join(_a_proto(x) for x in s.get("protocols") or [])
    msgs = " ".join(_a_msg(m) for m in s.get("messages") or [])
    var = " ".join(f"<code>{_e(v)}</code>" for v in s.get("variables") or [])
    return (f'<div class="pr-st" data-sid="{_e(s["id"])}" data-from="{_e(a)}" data-to="{_e(b)}" hidden>'
            f'<div class="pr-eye"><span class="pr-count"></span> · {_e(pid)}</div><h2>{_e(s["name"])}</h2>'
            + _unavail(d, s.get("unavailable"))
            + f'<p class="pr-dir">{_e(_pres_name(a))} <span aria-hidden="true">→</span> {_e(_pres_name(b))}</p>'
            + f'<p>{_e(s.get("description", ""))}</p>'
            + (f'<div class="pchips">{chips}</div>' if chips else "")
            + (f'<h4>{L("Messages", "Komunikaty")}</h4><p>{msgs}</p>' if msgs else "")
            + (f'<h4>{L("Variables")}</h4><p class="iso-chips">{var}</p>' if var else "")
            + _not_specified(s.get("not_specified"))
            + f'<h4>{L("Sources", "Źródła")}</h4><p>{_tag_refs(d, s.get("sources"))}</p></div>')


def _pres_process(d: dict, pid: str, p: dict) -> str:
    steps = [s for s in p.get("steps") or [] if s.get("from") or s.get("to")]
    known = {s["id"] for s in steps}
    vs = [("all", L("All steps"), [s["id"] for s in steps], "")]
    for v in p.get("variants") or []:
        seq = [i for i in v.get("sequence") or [] if i in known]
        if seq:
            note = (f'<p class="muted">{_e(v.get("condition", ""))}</p>' if v.get("condition") else "") + _not_specified(v.get("not_specified"))
            vs.append((v["id"], _e(v.get("title", v["id"])), seq, note))
    variants = "".join(f'<div class="pr-v" data-vid="{_e(i)}" data-title="{t}" data-seq="{_e(" ".join(q))}" hidden>'
                       f'<h4>{L("Scenario")}: {t}</h4>{n}</div>' for i, t, q, n in vs if i != "all" or len(vs) == 1)
    actors = ", ".join(_pres_actor(a) for a in p.get("actors") or [])
    overview = (f'<div class="pr-ov"><div class="pr-eye">{L("Process")} · <span class="pr-n"></span></div>'
                f'<h2>{_e(p.get("title", pid))}</h2><p>{_e(p.get("summary", ""))}</p>' + variants
                + _props(L("participants", "uczestnicy") + ": " + actors,
                         L("confidence", "pewność") + f": {_e(p.get('confidence', ''))}",
                         L("verified", "sprawdzono") + f" {_e(p.get('last_verified', ''))}")
                + f'<p>{_a(f"proces--{pid}", L("Open the process entry"), "wl")}</p>'
                + f'<p class="muted">{L("Press Start or the right arrow key to walk through the steps; click a role in the picture to see its processes.")}</p></div>')
    seq_all = " ".join(s["id"] for s in steps)
    return (f'<div class="pr-p" data-pid="{_e(pid)}" data-actors="{_e(" ".join(p.get("actors") or []))}" '
            f'data-all="{_e(seq_all)}" data-all-title="{L("All steps")}" hidden>'
            + overview + "".join(_pres_step(d, pid, s) for s in steps) + "</div>")


def view_prezentacja(d: dict) -> str:
    iso, procs = _ev_iso(), d["kb"]["processes"]
    opts = "".join(f'<option value="{_e(i)}">{_e(p.get("title", i))}</option>' for i, p in procs.items())
    actor_rows = "".join(f'<div class="pr-a" data-actor="{_e(a)}" hidden><div class="pr-eye">{L("Role")}</div>'
                         f'<h2>{_pres_actor(a)}</h2><p class="muted">{L("Processes with this role")}:</p><ul class="pr-plist">'
                         + "".join(f'<li><button type="button" class="pr-go" data-pid="{_e(i)}">{_e(p.get("title", i))}</button></li>'
                                   for i, p in procs.items() if a in (p.get("actors") or []))
                         + f'</ul><button type="button" class="iso-back pr-back">&larr; {L("Back to the process")}</button></div>'
                         for a in iso.PROCESS_ACTORS)
    _, anchors = iso.process_scene()
    anch = " ".join(f"{a}:{x:.1f},{y:.1f}" for a, (x, y) in anchors.items())
    art = (f'<div class="pr-top"><a class="btn pr-exit" href="#procesy">{_ico("close", 16)}<span>{L("Exit to the process")}</span></a>'
           f'<span class="muted small">Esc</span></div>'
           f'<h1>{L("Processes step by step")}</h1><p class="muted">'
           + LH("Each step of a process as a move between roles: who sends, who receives, with the messages and sources "
                "of that step. The picture is schematic; the steps, messages and source tags come from the process entries.")
           + '</p><div class="pr-bar"><label>' + L("Process", "Proces") + f' <select class="pr-proc">{opts}</select></label>'
           + '<label>' + L("Scenario") + ' <select class="pr-var"></select></label></div>'
           + f'<div class="split"><div><div class="pr-stage iso-stage" data-anchors="{_e(anch)}">{iso.render_process_scene()}</div>'
           + f'<div class="pr-ctl"><button type="button" class="pr-prev">&larr; {L("Back")}</button><div class="pr-dots"></div>'
             f'<button type="button" class="pr-next primary">{L("Start")} &rarr;</button>'
             f'<button type="button" class="pr-play" aria-pressed="false">{L("Play")}</button>'
             f'<span class="pr-hint muted"><b></b> · <span class="kbd">←</span> <span class="kbd">→</span> {L("move")} · <span class="kbd">Space</span> {L("play")}</span></div></div>'
           + '<div class="side pane pr-panel" aria-live="polite">' + "".join(_pres_process(d, i, p) for i, p in procs.items())
           + actor_rows + "</div></div>")
    # The step panel is the content itself, so it sits beside the picture, not in the slide-in panel of related links.
    return _note(L("Processes step by step"), art)


# Example questions under the query box on the Explore page; each one runs the page search.
EXAMPLE_QUERIES = ("QR code payment", "BootNotification Pending", "CDR correction", "offline authorization", "reservation expired")


_HERO_SVG: str | None = None


def hero_drawing() -> str:
    """The Explore hero drawing: a whole charging pool as line art from tools/ev_iso.py (an illustration, no links)."""
    global _HERO_SVG
    if _HERO_SVG is None:
        _HERO_SVG = _ev_iso().render_explore_hero()
    return _HERO_SVG


def _recent_cards(d: dict, n: int = 6) -> list[tuple[str, str, str, str, str]]:
    """The cards with the latest verification dates: (date, view id, title, kind, protocol)."""
    kb, rows = d["kb"], []
    for k, kind, pre in (("messages", "Message", "komunikat--"), ("actions", "Action", "akcja--"),
                         ("processes", "Process", "proces--"), ("requirements", "Requirements", "wymagania--")):
        for i, x in kb[k].items():
            if x.get("last_verified"):
                title = str(x.get("name") or x.get("title") or i) if k == "messages" else str(x.get("title") or i)
                rows.append((str(x["last_verified"]), pre + i.replace("/", "--"), title, kind, str(x.get("protocol") or "")))
    return sorted(rows, key=lambda r: (r[0], r[1]), reverse=True)[:n]


def view_explore(d: dict) -> str:
    kb = d["kb"]
    by_cat: dict[str, int] = defaultdict(int)
    for a in kb["actions"].values():
        by_cat[a.get("category", "")] += 1
    tiles = "".join(f'<a class="tile" href="#akcje"><b>{L(en, pl)}</b><span class="muted">{L(_n(by_cat[c], "action"), f"{by_cat[c]} akcji")}</span></a>'
                    for c, (en, pl) in CATEGORIES.items() if by_cat[c])
    protos = []
    for x in sorted(protocol_ids(d), key=lambda x: (not x.startswith("ocpp"), [int(n) if n.isdigit() else n for n in re.split(r"[.-]", x)])):
        n_p = sum(1 for p in kb["processes"].values() if x in _proc_protocols(p))
        n_m = sum(1 for m in kb["messages"].values() if m.get("protocol") == x)
        name, _, ver = _proto_name(x).partition(" ")
        v = PROTO_VAR.get(x)
        protos.append(f'<a class="proto" href="#protokol--{_e(x)}"{f' style="--c:var({v})"' if v else ""}><span class="pv"><span class="pn">{_e(name)}</span> {_e(ver)}</span>'
                      f'<span class="muted">{" · ".join(t for t in (_n(n_p, "process", "processes") if n_p else "", _n(n_m, "message") if n_m else "") if t)}</span></a>')
    roles = "".join(f'<a class="tile" href="#aktor--{_e(a)}"><b>{_e(_actor_name(a))}</b><span class="muted">{_n(n, "step")}</span></a>'
                    for a in actor_ids(d) for n in [len(_actor_steps(d, a))] if n)
    n_proc, n_msg = len(kb["processes"]), len(kb["messages"])
    n_var = sum(len(p.get("variants") or []) for p in kb["processes"].values())
    n_ver = len({m.get("protocol") for m in kb["messages"].values() if m.get("protocol")})
    n_req = sum(len(r.get("requirements") or []) for r in kb["requirements"].values())
    n_un = sum(1 for p in kb["processes"].values() for s in p.get("steps") or [] if s.get("unavailable"))
    most = max(protocol_ids(d), key=lambda x: (sum(1 for m in kb["messages"].values() if m.get("protocol") == x), x), default="")

    # the hero (UX v4, stage V2): a card split in two, heading, search and example queries on the left, the pool
    # drawing on a dotted panel on the right, as on the canvas board Explore
    chips = "".join(f'<button type="button" class="qchip" data-q="{_e(q)}">{_e(q)}</button>' for q in EXAMPLE_QUERIES)
    hero = (f'<section class="hero xhero x4hero"><div class="hero-text">'
            f'<div class="xeyebrow">Explore · every fact with its source</div>'
            f'<h1>What do you need to check?</h1>'
            f'<p class="sub">Messages, processes and requirements, each traced to the clause of the source document.</p>'
            f'<form class="ask js-on" role="search" id="askf">{_ico("search", 18)}'
            f'<input type="search" id="ask" autocomplete="off" placeholder="A message, requirement ID or question" aria-label="Ask the knowledge base">'
            f'<kbd class="kbd">Enter</kbd></form><div class="qchips js-on">{chips}</div></div>'
            f'<div class="hero-art" aria-hidden="true">{hero_drawing()}</div></section>')

    def stat(href: str, label: str, n: int, sub: str) -> str:
        return f'<a class="stat" href="#{href}"><span class="sl">{label}</span><b>{n}</b><span>{sub}</span></a>'
    stats = (stat("procesy", "Processes", n_proc, _n(n_var, "variant"))
             + stat(f"protokol--{most}" if most else "start", "Messages", n_msg, f"in {n_ver} protocol versions")
             + stat("wymagania", "Requirements", n_req, f"in {_n(len(kb['requirements']), 'topic')}")
             + stat("niedostepne", "Steps on unavailable standards", n_un, "marked on every diagram"))

    def task(href: str, icon: str, title: str, sub: str) -> str:
        return f'<a class="task" href="#{href}" title="{_e(sub)}">{_ico(icon, 17)}<b>{title}</b></a>'
    tasks = ((task(f"protokol--{most}", "code", "Look up a message", f"Fields, direction and the clause, e.g. {_proto_name(most)}") if most else "")
             + task("procesy", "flow", "Follow a process", "Steps, variants and gaps on paid standards")
             + task("wymagania", "check", "Check requirements", _n(len(kb["requirements"]), "topic") + ", each point with its clause")
             + (task("konfiguracje", "home", "See a station layout", _n(len(kb["sites"]), "site configuration") + " with the equipment")
                if kb["sites"] else ""))
    recent = _recent_cards(d, 5)
    rows = "".join(f'<li><span class="rv-t"><a href="#{_e(i)}" title="{_e(t)}">{_e(_split_title(t)[0])}</a>{_pl(t)}</span>'
                   f'<time datetime="{_e(day)}">{_e(day)}</time><span class="rv-k">{_a_proto(x) if x else kind}</span></li>'
                   for day, i, t, kind, x in recent)
    verified = (f'<div class="xcard rv"><div class="xcard-h"><h2>Recently verified</h2>'
                f'<span class="muted">from the verification dates of the cards</span></div><ul>{rows}</ul></div>') if rows else ""
    cont = ('<div class="xcard cont js-on" id="continue"><div class="xcard-h"><h2>Continue</h2>'
            '<button type="button" class="linkbtn" id="cont-clear" hidden>Clear</button></div>'
            '<p class="muted cont-note">Recently viewed, kept in this browser only.</p><ul id="cont-list"></ul>'
            '<p class="muted cont-empty" id="cont-empty">Pages you open appear here.</p></div>')
    art = (hero + f'<div class="stats xstats">{stats}</div>'
           + f'<div class="x4h"><h2>{L("By protocol", "Według protokołu")}</h2><span class="muted">{_n(len(protos), "protocol version")} in this base</span></div>'
           + f'<div class="protos">{"".join(protos)}</div>'
           + f'<div class="xgrid"><div class="xmain"><div class="xcard qt"><div class="xcard-h"><h2>Quick tasks</h2></div><div class="tasks">{tasks}</div></div>{cont}</div>{verified}</div>'
           + f'<h2>{L("By role", "Według roli")}</h2><div class="tiles">{roles}</div>'
           + f'<h2>{L("Action categories", "Kategorie akcji")}</h2><div class="tiles">{tiles}</div>')
    return _note(L("Explore", "Przeglądaj"), art)


VIEW_GRAF = (_khead(L("Dependency graph", "Graf zależności"), "graph") + '<p class="muted">'
             + LH("Skills (large circles on a ring) and source documents (colour = registry, size = number of citations). "
                  "Hover a node to see its connections; click to open it; drag nodes and the background; zoom with the mouse wheel.",
                  "Skille (duże koła na okręgu) i dokumenty źródłowe (kolor = rejestr, wielkość = liczba cytowań). Najedź na węzeł, "
                  "żeby zobaczyć jego połączenia; kliknij, aby otworzyć; przeciągaj węzły i tło, kółkiem myszy przybliżaj.")+ '</p>'
             f'<div class="gbar"><label><input type="checkbox" id="gss"> {L("skill–skill edges", "krawędzie skill–skill")}</label>'
             f'<label>{L("min. citations", "min. cytowań")} <input type="number" id="gmin" value="3" min="1" style="width:5em"></label>'
             f'<span id="ginfo" class="muted"></span></div><details id="glegwrap"><summary>{L("Colours: source registries", "Kolory: rejestry źródeł")}</summary><div id="glegend" class="muted"></div></details>'
             f'<canvas id="gc" role="img" aria-label="{L("Dependency graph of skills and source documents; the same links are listed on each skill and source page.", "Graf zależności skilli i dokumentów źródłowych.")}"></canvas>')

VIEW_SZUKAJ = (f'<h1>{L("Search", "Wyszukiwanie")}</h1>'
               f'<form class="sbig" id="sbigf" role="search">{_ico("search", 18)}'
               '<input type="search" id="sq" autocomplete="off" aria-label="Search" placeholder="A message, requirement ID or question"></form>'
               '<div id="wyniki"></div>')


FONT_DIR = Path(__file__).resolve().parent / "fonts"
# Inter 4.1 (SIL OFL 1.1, tools/fonts/OFL.txt), text optical size, variable weight 400 to 700, embedded so the static page
# needs no network (UX v4, stage V1 of todo/plan-ux-v4.md).
FONT_FACES = (("inter-latin-ext-wght-normal.woff2",
               "U+0100-02BA,U+02BD-02C5,U+02C7-02CC,U+02CE-02D7,U+02DD-02FF,U+0304,U+0308,U+0329,U+1D00-1DBF,U+1E00-1E9F,"
               "U+1EF2-1EFF,U+2020,U+20A0-20AB,U+20AD-20C0,U+2113,U+2C60-2C7F,U+A720-A7FF"),
              ("inter-latin-wght-normal.woff2",
               "U+0000-00FF,U+0131,U+0152-0153,U+02BB-02BC,U+02C6,U+02DA,U+02DC,U+0304,U+0308,U+0329,U+2000-206F,U+20AC,"
               "U+2122,U+2191,U+2193,U+2212,U+2215,U+FEFF,U+FFFD"))
_FONT_CSS: str | None = None


def font_css() -> str:
    """The @font-face rules of the page font with the files inlined; empty when the files are missing."""
    global _FONT_CSS
    if _FONT_CSS is None:
        rules = []
        for name, rng in FONT_FACES:
            f = FONT_DIR / name
            if f.exists():
                b64 = base64.b64encode(f.read_bytes()).decode("ascii")
                rules.append(f'@font-face{{font-family:"Inter";font-style:normal;font-weight:400 700;font-display:swap;'
                             f'src:url(data:font/woff2;base64,{b64}) format("woff2");unicode-range:{rng}}}')
        _FONT_CSS = "\n".join(rules) + "\n"
    return _FONT_CSS


CSS = """
/* Light theme (UX v3.2, stage U1 of todo/plan-ux-v32.md): grey canvas, the rail, the tree panel and the content are
   white cards with a large radius and a soft shadow; one deep blue accent for actions and the current item, filled
   (--on-bg/--on-fg) on navigation, chips and segments. Protocol versions keep their own colours (--p16 … --pocpi22).
   The variable names (--bg, --card, --fg, --muted, --accent) are also read by the graph script. */
:root{
  --bg:#f2f3f5; --side:#ffffff; --card:#ffffff; --raise:#f7f8fa; --frame:#f7f8fa;
  --fg:#151a21; --fg2:#4b5563; --muted:#5f6876; --faint:#98a2b3;
  --line:#e4e7eb; --line2:#d3d8df;
  --accent:#0a4f9e; --accent-ink:#0a4f9e; --accent-dim:#edf3fc; --act:#edf3fc; --soft:#f2f4f7; --chip:#eff1f4;
  --on-bg:#0a4f9e; --on-fg:#ffffff;
  --p16:#b45309; --p201:#1d4ed8; --p21:#6d28d9; --pocpi:#be185d; --pocpi22:#475467;
  --shadow:0 1px 2px rgba(17,24,39,.04),0 10px 30px -14px rgba(17,24,39,.12); --shadow-l:0 24px 60px -20px rgba(17,24,39,.3);
  --gap:#b42318; --gap-bg:#fdeeee; --gap-bd:#f5cccc; --warn:#8a5a00; --warn-bg:#fef7e0; --warn-bd:#f3dea0;
  --ok:#15803d; --ok-bg:#ecfdf3;
  --hover:#f3f5f8; --brand-bg:#0a4f9e; --brand-fg:#ffffff; --num-bd:#a9c5e8; --thumb:#d0d5dd; --topbar-bg:rgba(242,243,245,.86);
  --r-s:8px; --r-m:10px; --r-l:18px; --r-xl:20px;
  --font:Inter,system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;
  --mono:ui-monospace,"SF Mono",Menlo,Consolas,monospace;
  color-scheme:light;
}
/* Dark theme: the same cards on a near-black canvas; lines instead of shadows; the accent is a lighter blue for text,
   the filled current item keeps the deep blue with white text. Default follows the system, the top bar button keeps the choice */
html[data-theme="dark"]{
  --bg:#0e1116; --side:#161a21; --card:#161a21; --raise:#1c212a; --frame:#1c212a;
  --fg:#e7ebf0; --fg2:#b3bcc7; --muted:#8e98a5; --faint:#4f5864;
  --line:rgba(255,255,255,.08); --line2:rgba(255,255,255,.15);
  --accent:#86b5f2; --accent-ink:#86b5f2; --accent-dim:rgba(110,168,240,.14); --act:rgba(110,168,240,.14);
  --on-bg:#1f5fb4; --on-fg:#ffffff;
  --soft:rgba(255,255,255,.05); --chip:rgba(255,255,255,.07);
  --gap:#ff8f87; --gap-bg:rgba(255,120,110,.12); --gap-bd:rgba(255,120,110,.3);
  --warn:#f2c46b; --warn-bg:rgba(242,196,107,.07); --warn-bd:rgba(242,196,107,.28);
  --ok:#62c08a; --ok-bg:rgba(98,192,138,.12);
  --hover:rgba(255,255,255,.05); --brand-bg:#1f5fb4; --brand-fg:#ffffff; --num-bd:rgba(134,181,242,.5); --thumb:rgba(255,255,255,.12);
  --topbar-bg:rgba(14,17,22,.86);
  --p16:#f2a65a; --p201:#7aa7ff; --p21:#b69cff; --pocpi:#f47fb7; --pocpi22:#a6aeb9;
  --shadow:0 0 0 1px rgba(255,255,255,.06); --shadow-l:0 24px 60px -20px rgba(0,0,0,.7);
  color-scheme:dark;
}
*{box-sizing:border-box}
html,body{margin:0;background:var(--bg);color:var(--fg);font:14px/1.5 var(--font);-webkit-font-smoothing:antialiased}
a{color:var(--fg);text-decoration:none}
a:hover{text-decoration:underline}
:focus-visible{outline:3px solid var(--accent);outline-offset:2px;border-radius:6px}
::selection{background:var(--accent-dim)}
.muted{color:var(--muted)}
.warn{color:var(--warn)}
html.js .js-off{display:none}html:not(.js) .js-on{display:none}

/* układ: biały panel boczny + szary obszar roboczy */
.shell{display:flex;min-height:100vh;align-items:flex-start}
.sidebar{flex:0 0 264px;position:sticky;top:0;height:100vh;overflow-y:auto;background:var(--side);border-right:1px solid var(--line);padding:14px 10px 40px}
.sidebar>summary{display:none}
.brand{display:flex;align-items:center;gap:12px;padding:8px 8px 14px}
.brand-mark{flex:none;display:inline-flex;align-items:center;justify-content:center;width:38px;height:38px;color:var(--brand-fg);background:var(--brand-bg);border-radius:12px}
.brand-text{display:flex;flex-direction:column;min-width:0}
.brand-text strong{font-size:16px;font-weight:600;line-height:1.2}
.brand-text span{font-size:12px;color:var(--muted);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
main{flex:1;min-width:0;min-height:100vh;background:var(--bg)}
main>section[hidden]{display:none}
.nojs{margin:24px 32px;max-width:60ch}

/* górny pasek: okruszki i wyszukiwarka */
.topbar{position:sticky;top:0;z-index:3;display:flex;align-items:center;gap:10px;padding:12px 24px;background:var(--topbar-bg);-webkit-backdrop-filter:blur(8px);backdrop-filter:blur(8px);border-bottom:1px solid var(--line)}
.crumbs,.crumb{display:flex;align-items:center;flex-wrap:wrap;gap:0;min-width:0;font-size:14px}
.crumbs{flex-wrap:nowrap;flex:0 1 auto}.crumbs>span{white-space:nowrap;flex:none}
.crumbs>.crumb-current{flex:0 1 auto;min-width:0;max-width:52ch;overflow:hidden;text-overflow:ellipsis}
.crumb-up,.crumb-up a{color:var(--muted)}
.crumb-sep{color:var(--faint);margin:0 6px}
.crumb-current{background:var(--chip);border-radius:var(--r-s);padding:3px 10px;font-weight:600}
html.js .crumb{display:none}
html:not(.js) .crumb{padding:12px 24px;border-bottom:1px solid var(--line)}
.top-search{margin-left:auto;width:min(380px,40vw);height:38px;display:flex;align-items:center;gap:8px;padding:0 12px;border-radius:var(--r-m);background:var(--card);border:1px solid var(--line);color:var(--muted);flex:none}
.top-search input{flex:1;min-width:0;border:0;background:transparent;height:auto;padding:0;font:inherit;font-size:14px;color:var(--fg)}
.top-search input[type=search],.top-search input[type=search]:hover,.top-search input[type=search]:focus,.top-search input[type=search]:focus-visible{border:0;border-radius:0;outline:none;box-shadow:none;background:transparent;padding:0;-webkit-appearance:none;appearance:none}
.theme-btn{display:inline-flex;align-items:center;gap:8px;height:38px;flex:none;color:var(--fg2)}
.sync{display:inline-flex;align-items:center;gap:7px;height:38px;padding:0 10px;border-radius:var(--r-m);font-size:13px;color:var(--fg2);text-decoration:none;flex:none;white-space:nowrap}
.sync[hidden]{display:none}.sync:hover{background:var(--raise)}
.sync .dot{width:8px;height:8px;border-radius:50%;background:var(--ok)}.sync.warn{color:var(--warn)}.sync.warn .dot{background:var(--warn)}
main[aria-busy=true]{cursor:progress}
.theme-btn .ico-sun{display:none}html[data-theme="dark"] .theme-btn .ico-sun{display:inline}html[data-theme="dark"] .theme-btn .ico-moon{display:none}
.top-search:focus-within{border-color:var(--accent);box-shadow:0 0 0 3px var(--accent-dim)}
button{background:var(--card);color:var(--fg);border:1px solid var(--line2);border-radius:var(--r-m);padding:6px 12px;font:inherit;font-weight:600;cursor:pointer}
button:hover{background:var(--raise);border-color:var(--faint)}
input[type=number],input[type=search]{font:inherit;color:var(--fg);background:var(--card);border:1px solid var(--line2);border-radius:var(--r-m);padding:5px 10px}

/* drzewo kategorii (lewy panel) */
.tree{font-size:13.5px}
.tree a{display:flex;align-items:center;gap:8px;padding:5px 10px;border-radius:var(--r-m);color:var(--fg);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.tree a:hover{background:var(--hover);text-decoration:none}
.tree a.top{gap:12px;padding:9px 12px;border-radius:12px;font-size:15px;margin:1px 0}
.tree a.top svg{flex:none;color:var(--fg2)}
.tree a.cur{background:var(--act);font-weight:600}
.tree a.top.cur svg{color:var(--accent)}
.tree a.top span{overflow:hidden;text-overflow:ellipsis}
.sb-sep{height:1px;background:var(--line);margin:10px 12px}
.tree details>summary{list-style:none;cursor:pointer;display:flex;align-items:center;gap:4px;padding:2px 0 2px 6px;color:var(--fg2)}
.tree details>summary::before{content:"▸";font-size:10px;width:10px;color:var(--muted)}
.tree details[open]>summary::before{content:"▾"}
.tree details>summary a{display:inline-flex;padding:3px 6px}
.tree details details{margin-left:12px}
.tree>details>summary{font-size:14px;font-weight:600;padding:8px 12px 6px}
.tree>details>summary::before{display:none}
.tree .leaf{margin-left:22px;border-left:1px solid var(--line);padding-left:4px}
.tree .gap{font-size:11px;font-weight:600;background:var(--warn-bg);color:var(--warn);border-radius:999px;padding:0 7px;margin-left:4px}

/* treść i prawy panel */
.cols{display:grid;grid-template-columns:minmax(0,1fr) 320px;align-items:start}
.iso{margin:14px 0}.iso-stage{position:relative;border-radius:12px;overflow:hidden;background-color:#FBFCFE;background-image:radial-gradient(#D6DEE9 1px,transparent 1px);background-size:16px 16px;border:1px solid #E3E8EF}.iso-stage svg{display:block;width:100%;height:auto}
.iso [data-kit]{cursor:pointer;transition:opacity .15s,filter .15s}.iso svg.focus [data-kit]:not(.hot){opacity:.35}
.iso [data-kit].hot{filter:drop-shadow(0 0 5px rgba(37,99,235,.7))}.iso [data-kit].sel{filter:drop-shadow(0 0 3px #2563EB) drop-shadow(0 0 9px rgba(37,99,235,.6))}
.iso-tip{position:absolute;pointer-events:none;background:#0F172A;color:#fff;padding:4px 9px;border-radius:7px;font-size:12px;white-space:nowrap;transform:translate(-50%,-135%)}
.iso-tabs{display:flex;flex-wrap:wrap;gap:6px;margin-bottom:12px}.iso-tab{border:1px solid var(--line);border-radius:999px;padding:3px 12px;font-size:13px;text-decoration:none;color:var(--fg)}
.iso-tab.on{background:var(--fg);color:var(--bg);border-color:var(--fg)}
.iso-list{list-style:none;margin:0;padding:0}.iso-list li{display:flex;justify-content:space-between;gap:8px;padding:5px 8px;border-radius:8px;cursor:pointer}
.iso-list li:hover,.iso-list li.hot,.iso-list li:focus-visible{background:var(--hover,rgba(127,127,127,.12))}.iso-list li.sel{background:rgba(37,99,235,.12)}
.iso-link{background:rgba(37,99,235,.12)}.iso-back{border:0;background:none;color:var(--accent);cursor:pointer;padding:0;font:inherit}
.iso-panel:not(:has(>.iso-entry:not([hidden]))){display:none}.split{display:grid;grid-template-columns:minmax(0,1fr) 360px;gap:22px;align-items:start;margin:12px 0}.split>.iso{margin:0}
.split>.side{position:sticky;top:76px;max-height:calc(100vh - 92px);overflow:auto;font-size:13px}.split>.side:only-child{position:static;max-height:none;grid-column:1/-1}
@media (max-width:1100px){.split{grid-template-columns:minmax(0,1fr)}.split>.side{position:static;max-height:none}}
.pr-bar{display:flex;flex-wrap:wrap;gap:10px 18px;margin:10px 0}.pr-bar label{display:flex;flex-direction:column;gap:3px;min-width:0;flex:1 1 260px;font-size:13px;color:var(--muted)}.pr-bar select{width:100%;min-width:0;font:inherit;padding:4px 8px;border-radius:8px;border:1px solid var(--line);background:var(--bg);color:var(--fg)}
.pr-stage{position:relative;border-radius:12px;overflow:hidden;background-color:#FBFCFE;background-image:radial-gradient(#D6DEE9 1px,transparent 1px);background-size:16px 16px;border:1px solid #E3E8EF}.pr-stage svg{display:block;width:100%;height:auto}
.pr-stage [data-actor]{cursor:pointer;transition:opacity .3s,filter .3s}.pr-stage svg.focus [data-actor]:not(.on){opacity:.32}
.pr-stage [data-actor].on{filter:drop-shadow(0 0 6px rgba(37,99,235,.6))}.pr-stage .pill rect{fill:#fff;stroke:#c9d6e6}.pr-stage .pill text{font-size:12px;font-weight:600;fill:#2a4a6b}
.pr-stage .pill.on rect{fill:#2563EB;stroke:#2563EB}.pr-stage .pill.on text{fill:#fff}.pr-stage svg.focus .pill.on{filter:none}
.pr-flow path{fill:none;stroke:#0a4f9e;stroke-width:3;stroke-dasharray:8 7;animation:prdash 1s linear infinite}.pr-flow .dot{fill:#2563EB;stroke:#fff;stroke-width:2}
.pr-flow .ring{fill:none;stroke:#2563EB;stroke-width:3;animation:prpulse 1.4s ease-out infinite;transform-box:fill-box;transform-origin:center}
@keyframes prdash{to{stroke-dashoffset:-30}}@keyframes prpulse{from{opacity:1;transform:scale(.6)}to{opacity:0;transform:scale(1.6)}}
@media (prefers-reduced-motion:reduce){.pr-flow path,.pr-flow .ring{animation:none}}
.pr-ctl{display:flex;align-items:center;justify-content:center;flex-wrap:wrap;gap:10px;margin:10px 0}
.pr-ctl button{font:inherit;border:1px solid var(--line);background:var(--bg);color:var(--fg);border-radius:10px;padding:5px 14px;cursor:pointer}
.pr-ctl button.primary{background:#2563EB;border-color:#2563EB;color:#fff;font-weight:600}.pr-ctl button:disabled{opacity:.4;cursor:default}
.pr-dots{display:flex;flex-wrap:wrap;gap:5px;max-width:420px;justify-content:center}.pr-dots button{width:11px;height:11px;padding:0;border-radius:50%;border:0;background:#D6DEE9;cursor:pointer}
.pr-dots button.on{background:#2563EB}.pr-dots button.done{background:#93C5FD}
.pr-eye{font-size:11px;font-weight:700;letter-spacing:.08em;text-transform:uppercase;color:var(--muted)}.pr-panel h2{margin:4px 0 10px;font-size:18px}
.pr-dir{display:inline-block;background:rgba(37,99,235,.12);border-radius:999px;padding:3px 12px;font-weight:600}
.pr-panel h4{margin:12px 0 4px;font-size:12px;text-transform:uppercase;letter-spacing:.05em;color:var(--muted)}
.pr-plist{list-style:none;margin:0;padding:0}.pr-plist button{border:0;background:none;color:var(--accent);cursor:pointer;padding:4px 0;font:inherit;text-align:left}
.iso-chips code{display:inline-block;margin:0 4px 4px 0}.iso-entry h4{margin:12px 0 4px;font-size:12px;text-transform:uppercase;letter-spacing:.05em;color:var(--muted)}
.cols:not(:has(>aside)){grid-template-columns:minmax(0,1fr)}
.cols>article{position:relative;padding:28px 32px 64px;min-width:0}
.cols>article p,.cols>article>ul,.cols>article>ol{max-width:82ch}
.cols>article .card p,.card .warn-box{max-width:none}   /* inside a card the text uses the card width, like its lists */
.card>h3:first-child{margin-top:0}
/* Content layout (2026-12-12): headed cards with labelled sections, section rules, square tabs with a thick underline */
article h2{font-size:21px;font-weight:700;letter-spacing:-.015em;margin:2.2em 0 .8em;padding-top:1em;border-top:1px solid var(--line)}
.pt>h2:first-child,article>h2:first-child{border-top:0;padding-top:0;margin-top:.6em}
.cols>article .acard{padding:0;border-radius:6px;overflow:hidden;margin:18px 0}
.cols>article .vcard{padding:0 20px 18px;border-radius:6px;overflow:hidden;margin:18px 0}
.acard>h3:first-child,.vcard>h3:first-child{margin:0;padding:12px 20px;font-size:15px;background:var(--raise);border-bottom:1px solid var(--line)}
.vcard>h3:first-child{margin:0 -20px 12px}
.acard>h3 .muted{font-weight:500;font-size:13px;margin-left:6px}
.acard .sec{display:grid;grid-template-columns:190px minmax(0,1fr);gap:4px 24px;padding:14px 20px;border-top:1px solid var(--line)}
.acard>h3+.sec{border-top:0}
.acard .sec>h4{margin:2px 0 0;font:700 11px/1.4 var(--font);letter-spacing:.07em;text-transform:uppercase;color:var(--muted)}
.acard .sec>div>:first-child{margin-top:0}.acard .sec>div>:last-child{margin-bottom:0}
.acard .sec ul{margin:0;padding-left:18px}.acard .sec li{margin:3px 0}.acard .sec li::marker{color:var(--accent)}
.acard .tail{padding:4px 20px 14px;border-top:1px solid var(--line);background:var(--raise)}
.ptabs{gap:0;border-bottom:1px solid var(--line2)}
.ptabs button{border-bottom:3px solid transparent;padding:10px 16px 9px;border-radius:0}
.ptabs button[aria-selected=true]{border-bottom-color:var(--accent)}
.vwrap{display:grid;grid-template-columns:280px minmax(0,1fr);align-items:start;border:1px solid var(--line);border-radius:6px;background:var(--card);margin-top:14px}
.vwrap .vtabs{flex-direction:column;flex-wrap:nowrap;gap:0;margin:0;border-right:1px solid var(--line);max-height:75vh;overflow:auto;position:sticky;top:64px}
.vwrap .vtabs button{flex:none;height:auto;line-height:1.35;white-space:normal;text-overflow:clip;overflow:visible;text-align:left;border:0;border-left:3px solid transparent;border-radius:0;background:none;padding:8px 14px;color:var(--fg2)}
.vwrap .vtabs button:hover{background:var(--hover);border-color:transparent}
.vwrap .vtabs button[aria-pressed=true]{background:var(--act);border-left-color:var(--accent);color:var(--fg);font-weight:600}
.vpanels{min-width:0}.cols>article .vpanels>.vpanel{border:0;box-shadow:none;margin:0;border-radius:0}
html.js .vtabs~.vpanels>.vpanel:not(.on){display:none}
@media (max-width:860px){.acard .sec{grid-template-columns:minmax(0,1fr)}
  .vwrap{grid-template-columns:minmax(0,1fr)}.vwrap .vtabs{flex-direction:row;overflow-x:auto;position:static;border-right:0;border-bottom:1px solid var(--line)}
  .vwrap .vtabs button{white-space:nowrap;border-left:0;border-bottom:3px solid transparent}.vwrap .vtabs button[aria-pressed=true]{border-bottom-color:var(--accent)}}
.cols>aside{padding:28px 32px 28px 0;font-size:13px;min-width:0}
article h1{font-size:30px;line-height:1.15;font-weight:700;letter-spacing:-.025em;margin:0 0 .5em}
article h2{font-size:20px;line-height:1.3;font-weight:600;letter-spacing:-.01em;margin:1.8em 0 .5em}
article h3{font-size:16px;font-weight:600;margin:1.5em 0 .4em}
article p{max-width:75ch;margin:4px 0 10px}
article li{margin:2px 0}
article strong{font-weight:600}
article a:not(.tag):not(.jump a):not(.dtile):not(.stat):not(.proto):not(.pchip){text-decoration:underline;text-decoration-color:var(--line2);text-underline-offset:2px}
article a:not(.tag):hover{text-decoration-color:var(--accent)}
h1 .btn,.dl .btn{display:inline-block;border:1px solid var(--line2);border-radius:var(--r-m);padding:5px 12px;font-weight:600;background:var(--card)}
.id{white-space:nowrap;font:500 12px var(--mono);color:var(--muted);background:var(--chip);border-radius:var(--r-s);padding:2px 8px;vertical-align:5px;margin-left:6px;user-select:all}
.props{color:var(--muted);font-size:13px;margin:0 0 8px}
.tags{margin:8px 0 20px}
.tags span{display:inline-block;background:var(--accent-dim);color:var(--accent-ink);border-radius:var(--r-s);padding:2px 9px;margin:0 6px 4px 0;font-size:12.5px;font-weight:600}
code{font:12.5px/1.4 var(--mono);background:var(--chip);border-radius:6px;padding:1px 5px;color:var(--fg2)}
a code{color:inherit}
pre{background:var(--raise);border:1px solid var(--line);border-radius:var(--r-m);padding:14px 16px;overflow:auto}
pre code{background:none;padding:0}
a.tag{display:inline-flex;align-items:center;font:500 11.5px/1.5 var(--mono);color:var(--fg2);background:var(--chip);border-radius:var(--r-s);padding:0 7px;margin:0 1px;white-space:nowrap;vertical-align:1px;text-decoration:none}
a.tag:hover{background:var(--accent-dim);color:var(--accent-ink);text-decoration:none}
.gap{color:var(--gap);font-weight:600;font-size:.92em}
mark{background:var(--accent-dim);color:var(--fg);border-radius:3px;padding:0 1px}

/* tabele: biała karta, cichy nagłówek, poziome linie */
.tbl{border:1px solid var(--line);border-radius:var(--r-l);overflow:auto;margin:14px 0;background:var(--card)}
table{border-collapse:collapse;width:100%;margin:0;font-size:14px;line-height:1.5}
th,td{padding:12px 16px;text-align:left;vertical-align:top;border:0;border-bottom:1px solid var(--line)}
th{font-size:13px;font-weight:600;color:var(--fg);background:var(--card);position:sticky;top:0}
tr:last-child td{border-bottom:0}
tbody tr:hover td,tr:hover td{background:var(--raise)}

/* karty i panele */
.card{background:var(--card);border:1px solid var(--line);border-radius:var(--r-l);padding:16px 18px;margin:8px 0;box-shadow:var(--shadow);transition:border-color .15s}
.card:hover{border-color:var(--line2)}
.card p{margin:4px 0}
.card>summary{cursor:pointer}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(280px,1fr));gap:12px}
.grid .card{margin:0}
.pane{background:var(--card);border:1px solid var(--line);border-radius:var(--r-l);padding:6px 16px 10px;margin-bottom:14px}
.pane h4{margin:12px 0 4px;font-size:12px;font-weight:600;letter-spacing:.02em;color:var(--muted)}
.pane .li{padding:8px 0;border-bottom:1px solid var(--line);font-size:13px}
.pane .li:last-child{border-bottom:0}
.pane .li.sub{padding-left:12px}.pane .li.cur a{font-weight:700}
.snip{color:var(--muted);font-size:12px;line-height:1.5;margin-top:4px}
li.d1{margin-left:1.2em}li.d2{margin-left:2.4em}
.hit{margin:6px 0;padding:10px 0;border-bottom:1px solid var(--line)}

/* diagram sekwencji i kontekstu */
.seq{margin:18px 0 26px}
.seq figcaption{font-size:12px;font-weight:600;letter-spacing:.02em;color:var(--muted);margin-bottom:8px}
.seqwrap{overflow-x:auto;border:1px solid var(--line);border-radius:var(--r-l);background:var(--card);padding:14px 10px}
.seqwrap svg{display:block;min-width:720px;max-width:100%;height:auto}
.seq-full{margin-left:10px;padding:1px 10px;font-size:12px}
dialog.seqdlg{width:96vw;max-width:none;height:92vh;padding:0;border:1px solid var(--line2);border-radius:var(--r-l);background:var(--card);color:var(--fg)}
dialog.seqdlg::backdrop{background:rgba(0,0,0,.55)}
.seqdlg-bar{display:flex;justify-content:space-between;align-items:center;gap:12px;padding:10px 16px;border-bottom:1px solid var(--line);position:sticky;top:0;background:var(--card);z-index:1}
.seqdlg-body{padding:14px;overflow:auto;height:calc(92vh - 56px)}
.seqdlg .seqwrap{border:0;padding:0}.seqdlg .seqwrap svg{min-width:0;max-width:none;width:auto;height:auto}
.sq-box{fill:var(--raise);stroke:var(--line2);stroke-width:1}
.sq-boxt{fill:var(--fg);font:600 13.5px var(--font);text-anchor:middle}
.sq-life{stroke:var(--line2);stroke-width:1;stroke-dasharray:4 5}
.sq-arrow{stroke:var(--fg2);stroke-width:1.6}.sq-head{fill:var(--fg2)}
.sq-txt{fill:var(--fg2);font:500 13px var(--font)}
/* strzałki diagramu według granicy komunikacji; norma niedostępna: czerwona, przerywana */
.sq-arrow.sqb-ev-evse{stroke:#1b4f8a}.sq-head.sqb-ev-evse{fill:#1b4f8a}
.sq-arrow.sqb-evse-local{stroke:#47623a}.sq-head.sqb-evse-local{fill:#47623a}
.sq-arrow.sqb-evse-csms{stroke:#9a4a00}.sq-head.sqb-evse-csms{fill:#9a4a00}
.sq-arrow.sqb-csms-hub{stroke:#5b2a86}.sq-head.sqb-csms-hub{fill:#5b2a86}
.sq-arrow.sqb-cpo-emsp{stroke:#8a1f4d}.sq-head.sqb-cpo-emsp{fill:#8a1f4d}
.sq-arrow.sqb-payment{stroke:#0f6b5e}.sq-head.sqb-payment{fill:#0f6b5e}
.sq-arrow.sqb-regulatory{stroke:#4a463f}.sq-head.sqb-regulatory{fill:#4a463f}
html[data-theme="dark"] .sq-arrow.sqb-ev-evse{stroke:#7db4ec}html[data-theme="dark"] .sq-head.sqb-ev-evse{fill:#7db4ec}
html[data-theme="dark"] .sq-arrow.sqb-evse-local{stroke:#a3c48f}html[data-theme="dark"] .sq-head.sqb-evse-local{fill:#a3c48f}
html[data-theme="dark"] .sq-arrow.sqb-evse-csms{stroke:#f0a94c}html[data-theme="dark"] .sq-head.sqb-evse-csms{fill:#f0a94c}
html[data-theme="dark"] .sq-arrow.sqb-csms-hub{stroke:#c39cea}html[data-theme="dark"] .sq-head.sqb-csms-hub{fill:#c39cea}
html[data-theme="dark"] .sq-arrow.sqb-cpo-emsp{stroke:#ee9bbb}html[data-theme="dark"] .sq-head.sqb-cpo-emsp{fill:#ee9bbb}
html[data-theme="dark"] .sq-arrow.sqb-payment{stroke:#5fcdbb}html[data-theme="dark"] .sq-head.sqb-payment{fill:#5fcdbb}
html[data-theme="dark"] .sq-arrow.sqb-regulatory{stroke:#b3aea5}html[data-theme="dark"] .sq-head.sqb-regulatory{fill:#b3aea5}
.sq-arrow.sqb-user-backend{stroke:#6b5513}.sq-head.sqb-user-backend{fill:#6b5513}
html[data-theme="dark"] .sq-arrow.sqb-user-backend{stroke:#d6bd6a}html[data-theme="dark"] .sq-head.sqb-user-backend{fill:#d6bd6a}
.sq-arrow.sq-nd{stroke:var(--gap);stroke-dasharray:6 4}.sq-head.sq-nd{fill:var(--gap)}
.tabs>label{max-width:100%}
.sq-num{fill:var(--accent-dim);stroke:var(--num-bd)}.sq-numt{fill:var(--accent-ink);font:700 11px var(--font);text-anchor:middle}
.sq-chip{fill:var(--chip);stroke:var(--line)}.sq-chipt{fill:var(--fg2);font:500 11px var(--mono)}
a:hover .sq-chip{fill:var(--accent-dim)}
.sq-note{fill:var(--warn-bg);stroke:var(--warn-bd)}.sq-notet{fill:var(--warn);font:500 12.5px var(--font)}
.sq-bad{fill:var(--gap);font:500 11px var(--mono)}
.cx-node{fill:var(--raise);stroke:var(--line2)}.cx-node.muted-node{stroke:var(--faint);stroke-dasharray:4 4}
.cx-nodet{fill:var(--fg);font:600 13.5px var(--font);text-anchor:middle}
.cx-edge{stroke:var(--fg2);stroke-width:1.6}.cx-edge.dashed{stroke:var(--faint);stroke-dasharray:5 5}.cx-head{fill:var(--fg2)}
.cx-lbl{fill:var(--card);stroke:var(--line)}.cx-lblt{fill:var(--fg2);font:500 12px var(--font);text-anchor:middle}
article code,article a,.pane a,.props a{overflow-wrap:anywhere}.cols>article,.cols>aside{overflow-wrap:break-word}

/* widoki modelu: granice, kroki z zakładkami, kafle, normy niedostępne */
.bd{display:inline-block;font-size:11.5px;font-weight:600;border-radius:999px;padding:1px 9px;border:1px solid var(--line2);background:var(--chip);color:var(--fg2);white-space:nowrap}
.bd-ev-evse{background:#e6f1fb;color:#1b4f8a;border-color:#b9d4f0}.bd-evse-local{background:#eef1ea;color:#47623a;border-color:#cbd9c1}
.bd-evse-csms{background:#fff1d9;color:#9a4a00;border-color:#f3c98b}.bd-csms-hub{background:#f1e8fb;color:#5b2a86;border-color:#d9c3ef}
.bd-cpo-emsp{background:#fde8f0;color:#8a1f4d;border-color:#f3bfd5}.bd-payment{background:#e3f5f2;color:#0f6b5e;border-color:#b6e0d9}
.bd-user-backend{background:#f4efe3;color:#6b5513;border-color:#e2d6b0}.bd-regulatory{background:#eceae6;color:#4a463f;border-color:#d6d2c9}
html[data-theme="dark"] .bd{background:rgba(255,255,255,.07);color:var(--fg2);border-color:var(--line2)}
.nd{display:inline-block;font-size:11px;font-weight:700;letter-spacing:.03em;color:var(--gap);background:var(--gap-bg);border:1px solid var(--gap-bd);border-radius:6px;padding:0 7px}
.nd-card{border-color:var(--gap-bd);background:var(--gap-bg)}
.warn-box{background:var(--warn-bg);border:1px solid var(--warn-bd);color:var(--warn);border-radius:var(--r-m);padding:8px 12px;margin:10px 0;max-width:75ch}
.warn-box ul{margin:4px 0 0}
.tag-bad{background:var(--gap-bg);color:var(--gap)}
.step{border:1px solid var(--line);border-left:3px solid var(--line2);border-radius:4px;background:var(--card);margin:8px 0;padding:0}.step[open]{border-left-color:var(--accent)}
.step>summary{cursor:pointer;padding:10px 14px;display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.tabs{padding:0 14px 12px}
.step p,.step .warn-box,.card p{max-width:none}
.tabs>input{position:absolute;opacity:0;pointer-events:none}
.tabs>label{display:inline-block;padding:8px 14px 7px;margin:0;border-bottom:3px solid transparent;cursor:pointer;color:var(--muted);font-weight:600;font-size:13px}
.tabs>input:checked+label{border-bottom-color:var(--accent);color:var(--fg)}
.tabs>input:focus-visible+label{outline:3px solid var(--accent)}
.tabs>.tp{display:none;border-top:1px solid var(--line2);margin-top:-1px;padding-top:12px}
.tabs>input.k0:checked~.tp.k0,.tabs>input.k1:checked~.tp.k1,.tabs>input.k2:checked~.tp.k2,.tabs>input.k3:checked~.tp.k3,.tabs>input.k4:checked~.tp.k4,.tabs>input.k5:checked~.tp.k5,.tabs>input.k6:checked~.tp.k6,.tabs>input.k7:checked~.tp.k7,.tabs>input.k8:checked~.tp.k8,.tabs>input.k9:checked~.tp.k9,.tabs>input.k10:checked~.tp.k10,.tabs>input.k11:checked~.tp.k11,.tabs>input.k12:checked~.tp.k12,.tabs>input.k13:checked~.tp.k13,.tabs>input.k14:checked~.tp.k14,.tabs>input.k15:checked~.tp.k15,.tabs>input.k16:checked~.tp.k16,.tabs>input.k17:checked~.tp.k17,.tabs>input.k18:checked~.tp.k18,.tabs>input.k19:checked~.tp.k19{display:block}
a.sk{white-space:nowrap}
.cols>article td a{overflow-wrap:normal}
.clamp{display:-webkit-box;-webkit-line-clamp:4;-webkit-box-orient:vertical;overflow:hidden}
.pcard{position:relative;display:flex;flex-direction:column;gap:4px;padding:18px 20px}
.pcard:hover{border-color:var(--accent)}
.pcard .pchips{margin:0 0 4px;position:relative;z-index:1}
.pcard h3{font-size:16px;line-height:1.35;font-weight:600;margin:0;letter-spacing:-.005em}
.pcard h3 a{text-decoration:none}.pcard h3 a::after{content:"";position:absolute;inset:0;border-radius:inherit}
.pcard h3 a:focus-visible{outline:none}.pcard:has(h3 a:focus-visible){outline:3px solid var(--accent);outline-offset:2px}
.pcard .lang{margin-left:8px;vertical-align:2px}
.pcard .psub{font:12px/1.5 var(--mono);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.pcard .clamp{-webkit-line-clamp:3;color:var(--fg2);font-size:13.5px;margin:4px 0 0}
.pfoot{display:flex;gap:12px;justify-content:space-between;align-items:baseline;margin-top:auto;padding-top:12px;border-top:1px dashed var(--line);font-size:12.5px;color:var(--muted)}
.pfoot .pact{min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.pfoot .pnum{flex:none}.pfoot b{color:var(--fg);font-weight:600}
/* Explore page (redesign stage 3) */
.hero{position:relative;overflow:hidden;border:1px solid var(--line);border-radius:24px;padding:40px 44px 32px;margin:4px 0 8px;box-shadow:var(--shadow);
  background:radial-gradient(700px 280px at 90% -20%,color-mix(in srgb,var(--accent) 8%,transparent),transparent 60%),var(--card)}
.hero::after{content:"";position:absolute;inset:0;pointer-events:none;opacity:.45;background-size:36px 36px;
  background-image:linear-gradient(var(--line) 1px,transparent 1px),linear-gradient(90deg,var(--line) 1px,transparent 1px);
  -webkit-mask-image:linear-gradient(180deg,#000,transparent 70%);mask-image:linear-gradient(180deg,#000,transparent 70%)}
.hero>*{position:relative;z-index:1}
.eyebrow{font:600 12px/1 var(--mono);letter-spacing:.12em;text-transform:uppercase;color:var(--accent)}
.hero h1{font-size:clamp(30px,4vw,44px);line-height:1.08;letter-spacing:-.025em;margin:14px 0 10px;max-width:820px}
.hero h1 em{font-style:normal;color:var(--accent)}
.hero .sub{color:var(--muted);font-size:16px;max-width:660px;margin:0 0 24px}
.ask{display:flex;align-items:center;gap:12px;max-width:780px;background:var(--card);border:1px solid var(--line2);border-radius:14px;padding:12px 16px;box-shadow:0 4px 16px rgba(16,24,40,.06)}
.ask:focus-within{border-color:var(--accent);box-shadow:0 0 0 4px var(--accent-dim)}
.ask svg{flex:none;color:var(--accent)}
.ask input,.ask input:focus,.ask input:focus-visible{flex:1;min-width:0;border:0;outline:none;box-shadow:none;background:transparent;font:inherit;font-size:16px;color:var(--fg);padding:4px 0;-webkit-appearance:none;appearance:none}
.qchips{display:flex;flex-wrap:wrap;gap:8px;margin-top:14px}
.qchip{font:inherit;font-size:13px;color:var(--fg2);background:var(--card);border:1px solid var(--line);border-radius:999px;padding:6px 12px;cursor:pointer}
.qchip::before{content:"↳ ";color:var(--accent)}.qchip:hover{border-color:var(--accent);color:var(--fg)}
.stats{display:grid;grid-template-columns:repeat(4,1fr);gap:14px;margin-top:30px}
.stat{display:block;background:var(--raise);border:1px solid var(--line);border-radius:14px;padding:14px 16px;text-decoration:none!important;color:var(--fg)}
.stat:hover{border-color:var(--accent)}
.stat b{display:block;font-size:28px;line-height:1.2;letter-spacing:-.02em;font-weight:700}.stat span{color:var(--muted);font-size:12.5px}
.protos{display:grid;grid-template-columns:repeat(auto-fill,minmax(160px,1fr));gap:12px}
.proto{--c:var(--accent);position:relative;overflow:hidden;display:flex;flex-direction:column;gap:2px;background:var(--card);border:1px solid var(--line);border-radius:16px;padding:18px 18px 16px;box-shadow:var(--shadow);text-decoration:none!important;color:var(--fg)}
.proto::before{content:"";position:absolute;left:0;top:0;right:0;height:3px;background:var(--c)}
.proto:hover{border-color:var(--c)}
.proto .pn{font:600 11px var(--mono);letter-spacing:.08em;color:var(--c)}.proto .pv{font-size:24px;font-weight:700;letter-spacing:-.02em;line-height:1.15}
.proto .muted{font-size:12.5px}
.pchips{display:flex;flex-wrap:wrap;gap:6px;margin:6px 0}
a.pchip,span.pchip{--c:var(--accent-ink);font:600 11px/1.6 var(--mono);background:color-mix(in srgb,var(--c) 10%,var(--card));color:var(--c);border-radius:999px;padding:1px 9px;text-decoration:none!important}
a.pchip:hover{background:var(--act)}
.kbd{display:inline-block;font:500 11px/1.4 var(--mono);border:1px solid var(--line2);border-bottom-width:2px;border-radius:5px;padding:0 5px;color:var(--muted);background:var(--card)}
.top-search .kbd{flex:none}
h2 .xall{font-size:12px;font-weight:600;padding:3px 10px;margin-left:10px;vertical-align:3px}
.sfilter{display:flex;flex-wrap:wrap;gap:6px;margin:6px 0 16px}.sfilter button{font-size:13px;padding:4px 11px}
.sfilter button[aria-pressed=true]{background:var(--act);border-color:var(--accent)}
.mlist .wl{display:inline-block;margin:0 10px 4px 0}
.lang{display:inline-block;font:600 10.5px/1.5 var(--font);letter-spacing:.02em;color:var(--muted);border:1px solid var(--line2);border-radius:5px;padding:0 4px;margin-left:6px;vertical-align:2px;cursor:help}
h1 .lang{vertical-align:6px}
.skip{position:absolute;left:-9999px;top:8px;z-index:20;background:var(--card);color:var(--fg);border:1px solid var(--accent);border-radius:var(--r-m);padding:8px 14px;font-weight:600}
.skip:focus{left:12px}
.bnav{display:none}
/* Other views (redesign stage 5) */

.cols h2[id]{scroll-margin-top:84px}
.jump{display:flex;flex-wrap:wrap;gap:6px;margin:0 0 8px}
.jump a{font:12px/1.6 var(--mono);color:var(--fg2);background:var(--card);border:1px solid var(--line);border-radius:999px;padding:2px 10px;text-decoration:none}
.jump a:hover{border-color:var(--accent);color:var(--accent)}.jump a span{color:var(--muted);margin-left:4px}
.dtiles{display:grid;grid-template-columns:repeat(auto-fill,minmax(230px,1fr));gap:10px;margin:0 0 10px}
.dtile{display:flex;flex-direction:column;gap:6px;background:var(--card);border:1px solid var(--line);border-radius:14px;padding:12px 14px;box-shadow:var(--shadow);color:var(--fg);text-decoration:none!important}
.dtile:hover{border-color:var(--accent)}.dtile b{font-size:13.5px;line-height:1.3}.dtile .muted{font-size:12px}
.cov{display:block;height:6px;border-radius:99px;background:var(--chip);overflow:hidden}.cov i{display:block;height:100%;background:var(--accent);border-radius:99px}
.kbar{display:flex;height:8px;border-radius:99px;overflow:hidden;background:var(--chip);margin:10px 0 2px;gap:2px}.kbar i{display:block;height:100%}
.k-must{background:var(--accent)}.k-should{background:var(--p201)}.k-may{background:var(--p16)}.k-undefined{background:var(--faint)}
.kleg{display:flex;gap:14px;font-size:12.5px;color:var(--muted);margin:-6px 0 14px}.kleg i{display:inline-block;width:10px;height:10px;border-radius:3px;margin-right:5px;vertical-align:-1px}
.bd.kind{color:#fff;border:0}.bd.kind.k-undefined{color:var(--fg)}
html[data-theme="dark"] .bd.kind{color:#0c0e11}
html[data-theme="dark"] .bd.kind.k-must{background:var(--accent)}html[data-theme="dark"] .bd.kind.k-should{background:var(--p201)}
html[data-theme="dark"] .bd.kind.k-may{background:var(--p16)}html[data-theme="dark"] .bd.kind.k-undefined{background:var(--faint)}
.rcard .pfoot .pact{font-size:12px}
td.rid{white-space:nowrap}
/* Database views (Knowledge updates, Company systems, Audit runs, Company processes): badges, filter chips, sync bar */
.stat.warn b{color:var(--gap)}.stat.ok b{color:var(--ok)}
.bd.st.st-ok{background:var(--ok-bg);color:var(--ok);border-color:color-mix(in srgb,var(--ok) 30%,transparent)}
.bd.st.st-bad{background:var(--gap-bg);color:var(--gap);border-color:var(--gap-bd)}
.bd.st.st-warn{background:var(--warn-bg);color:var(--warn);border-color:var(--warn-bd)}
.bd.st.st-run{background:var(--accent-dim);color:var(--accent);border-color:color-mix(in srgb,var(--accent) 30%,transparent)}
.bd.st.st-muted{background:transparent;color:var(--muted)}
.fchips{display:flex;flex-wrap:wrap;gap:6px;margin:2px 0 12px}
.fchips button{font:inherit;font-size:12.5px;color:var(--fg2);background:var(--card);border:1px solid var(--line);border-radius:999px;padding:4px 11px;cursor:pointer}
.fchips button span{color:var(--muted);margin-left:6px;font-variant-numeric:tabular-nums}
.fchips button:hover{border-color:var(--accent)}
.fchips button.on{background:var(--accent-dim);border-color:var(--accent);color:var(--accent)}.fchips button.on span{color:inherit}
.syncbar{display:flex;align-items:center;gap:12px;max-width:620px;font-size:12.5px;color:var(--muted);margin:-6px 0 18px}.syncbar .cov{flex:1;height:8px}
td.nw,th.nw{white-space:nowrap}
details.more-doms{margin:4px 0 14px}details.more-doms>summary{cursor:pointer;color:var(--muted);font-size:13px;margin-bottom:8px}
.rhead{display:flex;align-items:baseline;gap:10px;flex-wrap:wrap}.rhead .htag{font-weight:500}
.dbmeta{display:flex;flex-wrap:wrap;gap:6px;margin:0 0 14px}
details.finding{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:10px 14px;margin:0 0 8px}
details.finding>summary{cursor:pointer;display:flex;flex-wrap:wrap;align-items:center;gap:8px}
details.finding[open]>summary{margin-bottom:6px}
.rkinds{display:flex;align-items:center;gap:14px;max-width:560px;margin:0 0 14px;font-size:12.5px}.rkinds .kbar{flex:1;margin:0}
.gbar{display:flex;flex-wrap:wrap;align-items:center;gap:8px 18px;background:var(--card);border:1px solid var(--line);border-radius:12px;padding:8px 14px;margin:6px 0 10px;font-size:13.5px}
.gbar input[type=number]{height:30px}
/* Right column as a panel (redesign stage 5) */
.ubar{background:var(--warn-bg);border:1px solid var(--warn-bd);color:var(--warn);border-radius:12px;padding:9px 14px;margin:0 0 16px;font-size:13.5px}
.ubar summary{cursor:pointer}.ubar ul{margin:6px 0 2px;padding-left:20px}.ubar a{color:inherit}
.aside-btn,.aside-head{display:none}
@media (min-width:861px){
  html.js .cols.has-aside{grid-template-columns:minmax(0,1fr)}
  html.js .aside-btn{position:absolute;right:32px;top:24px;z-index:2;display:inline-flex;align-items:center;gap:7px;font:inherit;font-size:13px;font-weight:600;color:var(--fg2);background:var(--card);border:1px solid var(--line);border-radius:999px;padding:6px 12px;cursor:pointer;box-shadow:var(--shadow)}
  html.js .aside-btn:hover,html.js .aside-btn[aria-expanded=true]{border-color:var(--accent);color:var(--accent)}
  html.js .aside-btn .cnt{font:600 11px var(--mono);background:var(--chip);color:var(--muted);border-radius:999px;padding:0 6px}
  html.js .has-aside>article>.pchips.phead,html.js .has-aside>article>h1:first-of-type{padding-right:230px}
  html.js .has-aside>aside{position:fixed;top:0;right:0;z-index:28;width:min(400px,92vw);height:100vh;overflow-y:auto;background:var(--bg);border-left:1px solid var(--line);
    box-shadow:var(--shadow-l);padding:0 18px 28px;transform:translateX(105%);transition:transform .2s ease;visibility:hidden}
  html.js .has-aside.aopen>aside{transform:none;visibility:visible}
  html.js .aside-head{display:flex;align-items:center;gap:8px;position:sticky;top:0;z-index:1;background:var(--bg);padding:16px 0 12px;margin-bottom:4px;border-bottom:1px solid var(--line)}
  html.js .aside-head b{flex:1;font-size:14px}
  .aside-pin,.aside-x{font:inherit;font-size:12.5px;font-weight:600;color:var(--fg2);background:var(--card);border:1px solid var(--line);border-radius:8px;padding:4px 10px;cursor:pointer}
  .aside-pin[aria-pressed=true]{background:var(--act);color:var(--accent);border-color:var(--accent)}
  /* pinned: the panel is a column beside the content again */
  html.js.pin-aside .cols.has-aside{grid-template-columns:minmax(0,1fr) 340px}
  html.js.pin-aside .has-aside>aside{position:sticky;top:64px;height:calc(100vh - 64px);z-index:1;transform:none;visibility:visible;box-shadow:none;border-left:1px solid var(--line);background:transparent}
  html.js.pin-aside .aside-btn{display:none}html.js.pin-aside .has-aside>article>.pchips.phead,html.js.pin-aside .has-aside>article>h1:first-of-type{padding-right:0}
  html.js.pin-aside .aside-x{display:none}
}
/* Process page (redesign stage 4) */
.phead{gap:6px;margin:0 0 10px}
.htag{font:600 11px/1.6 var(--mono);border-radius:999px;padding:1px 9px;background:var(--chip);color:var(--muted)}
.htag.ok{background:color-mix(in srgb,var(--accent) 10%,var(--card));color:var(--accent)}
h1.ptitle{font-size:clamp(26px,3vw,34px);line-height:1.15;letter-spacing:-.02em;margin:0 0 6px}
.psub2{font:13px/1.5 var(--mono);color:var(--muted);margin-bottom:10px}
p.lead{font-size:15px;color:var(--fg2);max-width:78ch;margin:8px 0 18px}
.glance{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:10px;margin:0 0 18px}
.gl{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:12px 14px;box-shadow:var(--shadow);min-width:0}
.gk{display:block;font:600 10.5px/1.4 var(--mono);letter-spacing:.08em;text-transform:uppercase;color:var(--accent);margin-bottom:4px}
.gv{font-size:13.5px;line-height:1.4}.gv b{display:block;font-weight:600}.gv .muted{font-size:12.5px}
.ptabs{display:flex;gap:4px;border-bottom:1px solid var(--line);margin:22px 0 4px;overflow-x:auto}
.ptabs button{font:inherit;font-size:14px;font-weight:600;color:var(--muted);background:none;border:0;border-bottom:2px solid transparent;padding:9px 12px 10px;margin-bottom:-1px;cursor:pointer;white-space:nowrap}
.ptabs button:hover{color:var(--fg)}
.ptabs button[aria-selected=true]{color:var(--fg);border-bottom-color:var(--accent)}
.ptabs .cnt{font:600 11px var(--mono);color:var(--muted);background:var(--chip);border-radius:999px;padding:0 6px;margin-left:4px}
html.js .pt:not(.on){display:none}
html.js p.lead.long:not(.open){display:-webkit-box;-webkit-line-clamp:4;-webkit-box-orient:vertical;overflow:hidden}
.leadwrap{margin:8px 0 18px}.leadwrap p.lead{margin:0 0 4px}
.more{font:inherit;font-size:13px;font-weight:600;color:var(--accent);background:none;border:0;padding:0;cursor:pointer}
.mgroup{margin:12px 0 2px}.mgroup:first-of-type{margin-top:2px}
html.js .pt>h2:first-child{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0)}
html.js .pt>h2:first-child:has(.xall){position:static;width:auto;height:auto;overflow:visible;clip:auto;font-size:0;display:flex;justify-content:flex-end;margin:10px 0}
html.js .pt>h2:first-child .xall{font-size:13px}
.mm{position:relative}.mmdata{display:none}html.js .mmtree{display:none}
.mmbar{display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin:10px 0 8px}
.mmbar button{font-size:13px;border-radius:999px;padding:5px 12px}.mmbar button:hover{border-color:var(--accent)}
.mmq{margin-left:auto;width:min(240px,100%)}
.mmview{position:relative;height:min(72vh,680px);min-height:420px;border:1px solid var(--line);border-radius:var(--r-l);background:var(--card);overflow:hidden}
.mmsvg{display:block;width:100%;height:100%;cursor:grab;touch-action:none;user-select:none}.mmsvg.drag{cursor:grabbing}
.mmlink{fill:none;stroke:var(--line2);stroke-width:1.4}
.mmn{cursor:pointer;outline:none}.mmn>rect.b{fill:var(--card);stroke:var(--line2);stroke-width:1}
.mmn text{font:13px var(--font);fill:var(--fg)}.mmn text.cnt{font:600 11px var(--mono);fill:var(--muted)}
.mmn.k-root>rect.b{fill:var(--accent);stroke:var(--accent)}.mmn.k-root text{fill:var(--card);font-weight:600}.mmn.k-root text.cnt{fill:var(--card);opacity:.8}
.mmn.k-br>rect.b{fill:var(--accent-dim);stroke:var(--num-bd)}.mmn.k-br text{font-weight:600}
.mmn.k-br-un>rect.b,.mmn.k-un>rect.b{fill:var(--gap-bg);stroke:var(--gap-bd)}.mmn.k-br-un text,.mmn.k-un text{fill:var(--gap);font-weight:600}
.mmn.k-un-step>rect.b{stroke:var(--gap);stroke-dasharray:4 3}
.mmn .tg circle{fill:var(--chip);stroke:var(--line2)}.mmn .tg text{font:600 12px var(--font);fill:var(--fg2)}
.mmn.sel>rect.b,.mmn:focus-visible>rect.b{stroke:var(--accent);stroke-width:2.2}.mmn.hit>rect.b{stroke:var(--warn);stroke-width:2.2}
.mminfo{position:absolute;top:12px;right:12px;width:min(330px,calc(100% - 24px));max-height:calc(100% - 24px);overflow:auto;background:var(--card);border:1px solid var(--line);border-radius:var(--r-m);box-shadow:var(--shadow-l);padding:12px 14px;font-size:13.5px}
.mminfo h4{margin:0 26px 2px 0;font-size:15px}.mminfo p{margin:8px 0}.mminfo ul{margin:4px 0;padding-left:18px}
.mminfo .mmx{position:absolute;top:8px;right:8px;border:0;background:none;padding:2px 8px;font-size:16px;color:var(--muted)}
.mmleg{position:absolute;left:10px;bottom:8px;font-size:12px;color:var(--muted);background:var(--card);border-radius:var(--r-s);padding:3px 8px;opacity:.95}
.mmleg i{display:inline-block;width:10px;height:10px;border-radius:3px;margin:0 4px -1px 8px}.mmleg i:first-child{margin-left:0}
.mmleg .lg-br{background:var(--accent-dim);border:1px solid var(--num-bd)}.mmleg .lg-un{background:var(--gap-bg);border:1px solid var(--gap-bd)}
@media (max-width:860px){.mmview{height:68vh}.mmleg span{display:none}.mminfo{top:auto;bottom:0;left:0;right:0;width:auto;max-height:55%;border-radius:var(--r-m) var(--r-m) 0 0}.mminfo:not([hidden])~.mmleg{display:none}}
.vtabs{display:flex;flex-wrap:wrap;gap:6px;margin:14px 0 6px}
.vtabs button{font:inherit;font-size:13px;color:var(--fg2);background:var(--card);border:1px solid var(--line);border-radius:999px;padding:5px 12px;cursor:pointer;max-width:100%;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.vtabs button:hover{border-color:var(--accent)}
.vtabs button[aria-pressed=true]{background:var(--accent);border-color:var(--accent);color:#fff}
html[data-theme="dark"] .vtabs button[aria-pressed=true]{color:#0c0e11}
html.js .vtabs~.vpanel:not(.on){display:none}
.vpanel h3{margin:0 0 6px;font-size:16px}
.vcond{margin:0 0 6px}.vsrc{font-size:13px}
.vrow{display:flex;gap:12px;align-items:baseline;padding:8px 0;border-bottom:1px solid var(--line);flex-wrap:wrap}.vrow code{font-weight:600}.vrow .muted{font-size:13px}
.pane.alert{background:var(--warn-bg);border-color:var(--warn-bd)}.pane.alert h4{color:var(--warn)}.pane.alert p,.pane.alert ul{font-size:13px;margin:4px 0}.pane.alert ul{padding-left:18px}
@media (max-width:1100px){.glance{grid-template-columns:repeat(2,minmax(0,1fr))}}
@media (max-width:860px){.vtabs{flex-wrap:nowrap;overflow-x:auto;padding-bottom:4px;scrollbar-width:thin}.vtabs button{flex:none;max-width:80vw}}
@media (max-width:860px){.hero{padding:26px 20px 22px;border-radius:18px}.stats{grid-template-columns:repeat(2,1fr);gap:10px}.stat b{font-size:22px}.hero .sub{font-size:14.5px}.eyebrow{font-size:10.5px;letter-spacing:.08em;line-height:1.4}.ask .kbd{display:none}.qchip{font-size:12.5px;padding:5px 10px}.protos{grid-template-columns:repeat(2,1fr)}}
/* Icon rail and the tree as a panel (wide screens, with JavaScript). Without JavaScript the tree stays a sidebar. */
.rail{display:none}
@media (min-width:861px){
  html.js .shell{padding-left:72px}
  html.js .rail{display:flex;flex-direction:column;align-items:center;gap:4px;position:fixed;left:0;top:0;bottom:0;width:72px;z-index:30;padding:14px 0;background:var(--side);border-right:1px solid var(--line)}
  .rail-logo{display:grid;place-items:center;width:42px;height:42px;border-radius:12px;background:var(--brand-bg);color:var(--brand-fg);margin-bottom:12px}
  .rail-logo:hover{text-decoration:none;filter:brightness(1.08)}
  .ri{position:relative;display:grid;place-items:center;width:48px;height:44px;border-radius:12px;color:var(--muted);background:none;border:0;padding:0;cursor:pointer}
  .ri:hover{background:var(--hover);color:var(--fg);text-decoration:none}
  .ri.cur,.ri[aria-expanded=true]{background:var(--act);color:var(--accent)}
  .ri .rl{position:absolute;left:calc(100% + 10px);top:50%;transform:translateY(-50%);white-space:nowrap;font-size:12.5px;font-weight:600;color:#fff;background:#101828;border-radius:8px;padding:5px 9px;pointer-events:none;opacity:0;transition:opacity .12s;z-index:40}
  .ri:hover .rl,.ri:focus-visible .rl{opacity:1}
  .rail-sep{width:28px;height:1px;background:var(--line);margin:6px 0}
  .ri-more{margin-top:auto}
  html.js .sidebar{position:fixed;left:72px;top:0;z-index:25;width:340px;height:100vh;box-shadow:var(--shadow-l)}
  html.js .sidebar:not([open]){display:none}
  html.js .sidebar .brand{display:none}
  html.js .sidebar .tree a{white-space:normal}
  .ri[aria-expanded=true] .rl{opacity:0}
}
.tiles{display:grid;grid-template-columns:repeat(auto-fill,minmax(190px,1fr));gap:10px}
.tile{display:flex;flex-direction:column;gap:2px;background:var(--card);border:1px solid var(--line);border-radius:var(--r-m);padding:12px 14px;text-decoration:none!important}
.tile:hover{border-color:var(--accent)}
.id{white-space:nowrap;font:500 12px var(--mono);color:var(--muted);background:var(--chip);border-radius:var(--r-s);padding:2px 8px}

/* graf zależności */
#gc{width:100%;height:72vh;border:1px solid var(--line);border-radius:var(--r-l);background:var(--card);touch-action:none}
#glegwrap{margin:0 0 8px;font-size:13px}#glegwrap>summary{cursor:pointer;color:var(--fg2);font-weight:600;margin-bottom:4px}
.pill{display:inline-flex;align-items:center;gap:6px;height:24px;padding:0 9px;margin:0 4px 4px 0;border-radius:var(--r-s);background:var(--chip);font-size:12.5px;font-weight:600}

::-webkit-scrollbar{width:10px;height:10px}
::-webkit-scrollbar-thumb{background:var(--thumb);border-radius:10px;border:2px solid var(--bg)}
.sidebar::-webkit-scrollbar-thumb{border-color:var(--side)}

@media (max-width:1150px){.cols{grid-template-columns:minmax(0,1fr)}.cols>aside{padding:0 32px 40px}}
@media (max-width:860px){
  .shell{flex-direction:column;align-items:stretch}
  .sidebar{position:static;height:auto;flex:none;border-right:0;border-bottom:1px solid var(--line);padding:8px 10px}
  .sidebar>summary{display:block;font-weight:600;padding:6px 8px;cursor:pointer}
  .sidebar:not([open]){padding-bottom:6px}
  html.js .sidebar:not([open]){display:none}   /* with scripts the Menu button of the bottom bar opens it */
  main{min-height:0}
  .topbar{flex-wrap:wrap;padding:10px 14px}
  .top-search{width:100%;margin-left:0;order:3}
  .theme-btn{margin-left:auto;order:2}.top-search .kbd{display:none}
  .crumbs{flex:1 1 0}#theme-label{display:none}.theme-btn{width:38px;justify-content:center;padding:0}
  .sync{order:2;width:38px;justify-content:center;padding:0}#sync-text{display:none}
  body{padding-bottom:calc(64px + env(safe-area-inset-bottom))}
  .bnav{display:flex;position:fixed;left:0;right:0;bottom:0;z-index:6;background:var(--side);border-top:1px solid var(--line);padding:4px 4px calc(4px + env(safe-area-inset-bottom))}
  .bnav a,.bnav button{flex:1 1 0;min-width:0;min-height:52px;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:2px;font-size:11px;font-weight:500;color:var(--fg2);background:none;border:0;border-radius:12px;padding:4px 0;text-decoration:none}
  .bnav a.cur,.bnav button[aria-expanded=true]{color:var(--accent);background:var(--act)}
  .cols>article{padding:20px 16px 40px}.cols>aside{padding:0 16px 40px}
  article h1{font-size:24px}
  a.tag{white-space:normal}
}
/* UX v3.2, stage U1: cards on the canvas, pill-shaped controls, the filled current item (todo/plan-ux-v32.md) */
html,body{font-size:14.5px}
h1,h2,h3,article h1,h1.ptitle,.hero h1{font-weight:600;letter-spacing:-.022em}
.topbar{border-bottom:0}
.top-search{border-color:transparent;box-shadow:var(--shadow);border-radius:12px}
.theme-btn,.sync{border-radius:12px}
.theme-btn{border-color:transparent;box-shadow:var(--shadow)}
button{border-radius:999px}
.card,.proto,.tile{border-color:var(--line);box-shadow:var(--shadow)}
.tile{border-radius:14px}
.stat{background:var(--card);box-shadow:var(--shadow);border-color:var(--line);border-radius:16px}
.hero{border-color:transparent;box-shadow:var(--shadow)}
.cols>article .acard,.cols>article .vcard,.vwrap{border-radius:var(--r-l);box-shadow:var(--shadow);border-color:var(--line)}
.qchip{border-color:transparent;box-shadow:var(--shadow)}
.iso-tab.on,.fchips button.on,.sfilter button[aria-pressed=true],.vtabs button[aria-pressed=true]{background:var(--on-bg);border-color:var(--on-bg);color:var(--on-fg)}
html[data-theme="dark"] .vtabs button[aria-pressed=true]{color:var(--on-fg)}
.fchips button.on span{color:inherit}
.tree a.cur{color:var(--accent-ink)}
@media (min-width:861px){
  html.js .shell{padding-left:96px}
  html.js .rail{left:12px;top:12px;bottom:12px;border:0;border-radius:20px;box-shadow:var(--shadow)}
  .ri.cur,.ri[aria-expanded=true]{background:var(--on-bg);color:var(--on-fg)}
  html.js .sidebar{left:96px;top:12px;height:calc(100vh - 24px);border:0;border-radius:20px;box-shadow:var(--shadow-l)}
}
@media (max-width:860px){
  .bnav{border-top:0;box-shadow:0 -8px 24px -16px rgba(17,24,39,.25)}
}
/* UX v3.2, stage U2: four spaces in the rail with their names; the context panel shows the group of the current space */
.ctx-h{display:flex;flex-direction:column;gap:2px;padding:6px 12px 12px}
.ctx-h b{font-size:17px;font-weight:600;letter-spacing:-.015em}
.ctx-h span{font-size:12.5px;color:var(--muted);line-height:1.4}
.ctx+.ctx{margin-top:14px;padding-top:12px;border-top:1px solid var(--line)}
html.js .ctx{display:none}
html.js .ctx+.ctx{margin-top:0;padding-top:0;border-top:0}
html.js .shell[data-space=explore] .ctx[data-space=explore],html.js .shell[data-space=reference] .ctx[data-space=reference],
html.js .shell[data-space=knowledge] .ctx[data-space=knowledge],html.js .shell[data-space=workspace] .ctx[data-space=workspace]{display:block}
.tree .cnt{margin-left:auto;padding-left:8px;font-size:12.5px;font-weight:500;color:var(--muted);font-variant-numeric:tabular-nums}
.tree a.top.cur .cnt{color:inherit}
.tree>details>summary .cnt{font-weight:500}
.ctx-sub{display:flex;align-items:center;font-size:12.5px;font-weight:600;color:var(--muted);padding:14px 12px 4px}
.tree a.ctx-proto{font-size:14px;padding:6px 12px}
.tree a.ctx-proto::before{content:"";flex:none;width:9px;height:9px;margin:0 6px 0 6px;border-radius:50%;background:var(--c,var(--muted))}
@media (min-width:861px){
  html.js .rail{width:76px;gap:6px}
  .ri{width:64px;height:58px;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:3px}
  .ri .rl{position:static;transform:none;opacity:1;background:none;color:inherit;padding:0;font-size:11px;font-weight:600;letter-spacing:.005em}
  .ri[aria-expanded=true] .rl{opacity:1}
  .ri-more .rl{font-weight:500}
  html.js .shell{padding-left:100px}
  html.js .sidebar{left:100px;width:272px;padding:16px 10px 32px}
  html.js .shell.dock{padding-left:384px}
  html.js .shell.dock .sidebar{box-shadow:var(--shadow);z-index:5}
  html.js .shell.dock .ri-more{background:none;color:var(--muted)}
  html.js .shell.dock .ri-more:hover{background:var(--hover);color:var(--fg)}
}
@media (max-width:860px){
  .bnav a.cur{color:var(--on-fg);background:var(--on-bg)}
  html.js .sidebar .ctx-h{padding-top:10px}
}
/* UX v3.2, stage U3: Explore with the photo, hotspots from the data, stat tiles, tasks, recently verified, continue */
.xhero{padding:24px;background:var(--card);min-height:470px;display:flex;align-items:flex-start}
.xhero::after{display:none}
.xhero .hero-art{position:absolute;z-index:0;top:-150px;right:-90px;width:1200px;height:756px;pointer-events:none}
.hero-art svg{display:block}
html[data-theme="dark"] .hero-art svg{filter:invert(.9) hue-rotate(180deg) brightness(.92)}
.xhero .hero-text{position:relative;z-index:2;box-sizing:border-box;width:600px;max-width:100%;padding:32px 30px 30px;border-radius:22px;background:rgba(255,255,255,.52);-webkit-backdrop-filter:blur(6px) saturate(1.4);backdrop-filter:blur(6px) saturate(1.4);border:1px solid rgba(255,255,255,.75);box-shadow:0 1px 0 rgba(255,255,255,.9) inset,0 18px 40px -18px rgba(20,40,70,.28)}
html[data-theme="dark"] .xhero .hero-text{background:rgba(22,26,33,.6);border-color:rgba(255,255,255,.1);box-shadow:0 18px 40px -18px rgba(0,0,0,.6)}
.xeyebrow{font-size:14px;color:var(--fg2)}
.xhero h1{font-size:clamp(34px,4.2vw,54px);line-height:1.04;letter-spacing:-.035em;margin:16px 0 16px;color:var(--accent-ink)}
.xhero .sub{font-size:16.5px;max-width:470px;margin:0 0 26px;color:var(--fg2)}
.xhero .ask{border-color:transparent;box-shadow:var(--shadow);border-radius:16px}
.xhero .ask:hover,.xhero .ask:focus-within{border-color:var(--accent);box-shadow:0 0 0 1px var(--accent),0 0 0 5px var(--accent-dim);background:#f7faff}
html[data-theme="dark"] .xhero .ask:hover,html[data-theme="dark"] .xhero .ask:focus-within{background:#1a212c}
.xhero .qchip{background:var(--card);border:1px solid #c9d3df;box-shadow:0 1px 2px rgba(20,40,70,.08)}
html[data-theme="dark"] .xhero .qchip{border-color:var(--line)}
.xstats{grid-template-columns:repeat(4,minmax(0,1fr));gap:16px;margin:16px 0}
.xstats .stat{padding:18px 20px 16px;border-radius:18px}
.xstats .stat .sl{display:flex;align-items:center;justify-content:space-between;gap:8px;font-size:13.5px;color:var(--muted)}
.xstats .stat .sl svg{flex:none;box-sizing:content-box;padding:6px;border-radius:9px;background:var(--act);color:var(--accent)}
.xstats .stat b{font-size:36px;font-weight:600;letter-spacing:-.03em;margin:10px 0 2px}
.xstats .stat>span:last-child{font-size:13.5px;color:var(--fg2)}
.xgrid{display:grid;grid-template-columns:minmax(0,2fr) minmax(0,1fr);gap:16px;align-items:start;margin-bottom:12px}
.xmain{display:flex;flex-direction:column;gap:16px;min-width:0}
.tasks{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px}
.task{display:flex;align-items:flex-start;gap:14px;background:var(--card);border-radius:18px;box-shadow:var(--shadow);padding:18px 20px;color:var(--fg);text-decoration:none!important}
.task:hover{box-shadow:0 0 0 2px var(--accent-dim),var(--shadow)}
.task-i{flex:none;display:grid;place-items:center;width:36px;height:36px;border-radius:10px;background:var(--act);color:var(--accent)}
.task b{display:block;font-size:16px;font-weight:600}.task b+span{display:block;font-size:13.5px;color:var(--muted);margin-top:2px}
.xcard{background:var(--card);border-radius:18px;box-shadow:var(--shadow);padding:16px 20px 8px}
.xcard-h{display:flex;align-items:baseline;justify-content:space-between;gap:12px;padding-bottom:10px}
.xcard h2{font-size:16.5px;margin:0;padding:0;border:0;font-weight:600}
.xcard ul{list-style:none;margin:0;padding:0}
.rv li{display:grid;grid-template-columns:minmax(0,1fr) auto 92px;align-items:center;gap:12px;padding:11px 0;border-top:1px solid var(--line)}
.rv-t{min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.rv-t a{font-weight:600}.rv-t .lang{margin-left:6px}
.rv-k{font-size:12.5px;color:var(--muted)}.rv-k .pchip{margin:0}
.rv time{text-align:right;font-size:13px;color:var(--muted);font-variant-numeric:tabular-nums}
.cont-note{margin:-6px 0 6px;font-size:13px}
.cont li{display:grid;grid-template-columns:88px minmax(0,1fr);gap:10px;padding:11px 0;border-top:1px solid var(--line)}
.cont .ck{font-size:13px;color:var(--muted)}.cont li a{font-weight:600}
.cont-empty{font-size:13.5px;padding:10px 0 12px;border-top:1px solid var(--line);margin:0}
.linkbtn{font:inherit;font-size:13px;color:var(--accent-ink);background:none;border:0;padding:2px 6px;cursor:pointer}
.linkbtn:hover{text-decoration:underline}
@media (max-width:1180px){
  .xgrid{grid-template-columns:minmax(0,1fr)}
}
@media (max-width:860px){
  .xhero{padding:12px;min-height:0}
  .xhero .hero-art{top:-40px;right:-260px;width:860px;height:542px}
  .xhero .hero-text{padding:22px 18px 20px;background:rgba(255,255,255,.72)}
  .xstats{grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}
  .xstats .stat b{font-size:28px}
  .tasks{grid-template-columns:minmax(0,1fr)}
  .rv li{grid-template-columns:minmax(0,1fr) 84px}.rv-k{display:none}
}
/* UX v3.2, stage U4: the protocol lens "Your stack" in the top bar and the bar over a filtered list */
.lens{position:relative;flex:none}
.lens-btn{display:flex;align-items:center;gap:8px;height:38px;padding:0 12px 0 14px;border:0;border-radius:12px;background:var(--card);box-shadow:var(--shadow);font:inherit;font-size:13.5px;color:var(--muted);cursor:pointer}
.lens-btn:hover,.lens-btn[aria-expanded=true]{box-shadow:0 0 0 2px var(--accent-dim),var(--shadow);color:var(--fg)}
.lens-chips{display:flex;gap:4px}.lens-chips .pchip{margin:0}
.lens-all{color:var(--fg);font-weight:500}
.lenspop{position:absolute;right:0;top:calc(100% + 8px);width:420px;max-width:calc(100vw - 24px);background:var(--card);border-radius:18px;box-shadow:var(--shadow-l);padding:18px 0 0;z-index:40;text-align:left}
.lens-h{display:block;font-size:16px;font-weight:600;padding:0 18px}
.lenspop>p{padding:0 18px;font-size:13px;line-height:1.45;margin:4px 0 6px}
.lenspop fieldset{border:0;margin:0;padding:2px 0}
.lenspop legend{padding:10px 18px 4px;font-size:13px;font-weight:600;color:var(--muted)}
.lrow{display:flex;align-items:center;gap:12px;padding:8px 18px;cursor:pointer;font-size:14px}
.lrow:hover{background:var(--hover)}.lrow:has(input:checked){background:var(--act)}
.lrow input{width:17px;height:17px;margin:0;accent-color:var(--on-bg)}
.lrow .pchip{margin:0}.lrow .muted{margin-left:auto;font-size:13px;text-align:right}
.lens-foot{display:flex;align-items:center;gap:10px;padding:12px 18px;border-top:1px solid var(--line);margin-top:8px}
.lens-foot .muted{flex:1;font-size:12.5px;line-height:1.35}
.lens-apply{font:inherit;font-size:14px;font-weight:600;background:var(--on-bg);color:var(--on-fg);border:0;padding:8px 18px;cursor:pointer}
/* Version tabs, "Connected" and the source peek (UX v3.2, stage U6) */
.otabs{display:flex;gap:4px;flex-wrap:wrap;border-bottom:1px solid var(--line);margin:18px 0 18px}
.otabs .vtab{display:inline-flex;align-items:center;gap:8px;padding:8px 12px 10px;border:0;background:none;font:inherit;font-size:13px;color:var(--fg2);cursor:pointer;
  border-bottom:2px solid transparent;margin-bottom:-1px;text-decoration:none;border-radius:var(--r-s) var(--r-s) 0 0}
.vtab .pchip{margin:0}.vtab small{color:var(--muted);font-size:12px}.vtab small:empty{display:none}
.vtab:hover{background:var(--hover)}
.vtab[aria-selected=true],.vtab.on{border-bottom-color:var(--accent);color:var(--fg)}
.vtab.none{cursor:default;opacity:.75}.vtab.none:hover{background:none}
.opanels>.acard{margin:0}
.rel{display:flex;align-items:center;gap:10px;padding:6px 0}.rel>svg{flex:none;color:var(--muted)}
.rel-t{flex:1;min-width:0;overflow-wrap:anywhere}.rel .pchip{margin:0}.rel>.muted{font-size:12.5px;white-space:nowrap}
.gaprel{color:var(--fg2)}.gaprel>svg{color:var(--warn)}
button.tag-bad{font:500 11.5px/1.5 var(--mono);border:0;border-radius:var(--r-s);padding:0 7px;cursor:pointer}
.ndpeek{font:inherit;color:inherit;background:none;border:0;padding:0;cursor:pointer;text-decoration:underline dotted;text-underline-offset:3px}
dialog.peek{position:fixed;inset:0 0 0 auto;margin:0;height:100dvh;max-height:100dvh;width:440px;max-width:100vw;padding:0;border:0;border-left:1px solid var(--line);
  background:var(--card);color:var(--fg);box-shadow:var(--shadow-l);display:none;flex-direction:column}
dialog.peek[open]{display:flex}
dialog.peek::backdrop{background:rgba(15,20,28,.18)}
.peek-bar{display:flex;align-items:center;gap:10px;padding:16px 20px;border-bottom:1px solid var(--line)}
.peek-bar>svg{color:var(--accent-ink)}.peek.amber .peek-bar>svg{color:var(--warn)}
.peek-esc{margin-left:auto;font-size:12.5px;color:var(--muted)}
.peek-x{border:0;background:none;color:var(--fg2);cursor:pointer;padding:4px;border-radius:var(--r-s);display:flex}.peek-x:hover{background:var(--hover)}
.peek-body{overflow-y:auto;padding:20px 22px 28px;flex:1 1 auto}
.peek.amber .peek-body{background:var(--warn-bg)}
.pk-head{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.pk-tag{display:inline-flex;gap:6px;font:500 12.5px/1.6 var(--mono);background:var(--chip);border-radius:var(--r-s);padding:1px 8px}
.pk-tag span{color:var(--muted)}
.pk-st{display:inline-flex;align-items:center;gap:5px;font-size:12.5px;font-weight:600;border-radius:999px;padding:2px 9px}
.pk-st svg{width:13px;height:13px}.pk-st.ok{background:var(--ok-bg);color:var(--ok)}.pk-st.warn{background:var(--warn-bg);color:var(--warn);border:1px solid var(--warn-bd)}
.pk-t{font-size:20px;line-height:1.3;margin:14px 0 0;overflow-wrap:anywhere;border:0;padding:0}
.pk-sub{margin:4px 0 0;font-size:13.5px;color:var(--muted)}
.peek-body h3{font-size:13px;font-weight:600;color:var(--muted);margin:22px 0 6px}
.pk-ctx{margin:0;font-size:15px;line-height:1.55}.pk-note{margin:6px 0 0;font-size:12.5px;color:var(--muted)}
.pk-why{margin:12px 0 0;font-size:14.5px;line-height:1.5;color:var(--warn)}
.pk-dl{display:grid;grid-template-columns:auto 1fr;gap:6px 16px;margin:0;font-size:14px}
.pk-dl dt{color:var(--muted)}.pk-dl dd{margin:0;overflow-wrap:anywhere}.pk-dl code{font-size:12.5px}
.pk-list{margin:0;padding-left:18px;font-size:14px;line-height:1.55}
.pk-btns{display:flex;gap:8px;flex-wrap:wrap;margin-top:22px}
.pk-btn{display:inline-flex;align-items:center;gap:6px;font:inherit;font-size:14px;font-weight:500;padding:8px 14px;border-radius:var(--r-m);border:1px solid var(--line2);background:var(--card);color:var(--fg);cursor:pointer;text-decoration:none}
.pk-btn.pri{background:var(--on-bg);border-color:var(--on-bg);color:var(--on-fg)}
.pk-all{display:inline-block;margin-top:16px;font-size:14.5px}
@media (max-width:640px){dialog.peek{inset:auto 0 0 0;width:100vw;height:auto;max-height:82dvh;border-left:0;border-top:1px solid var(--line);border-radius:var(--r-xl) var(--r-xl) 0 0}.peek-esc{display:none}}
/* Compare versions (UX v3.2, stage U7) */
.otabs .vcmp{margin-left:auto;display:inline-flex;align-items:center;gap:6px;font-size:13px;padding:8px 6px 10px;text-decoration:none}
.otabs .vcmp+.vcmp{margin-left:12px}
.cmp-pair-h{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.cband-row{display:grid;grid-template-columns:repeat(auto-fit,minmax(130px,1fr));background:var(--card);border-radius:var(--r-l);box-shadow:var(--shadow);margin:16px 0}
.cband{padding:14px 18px;display:flex;flex-direction:column;gap:2px}.cband+.cband{border-left:1px solid var(--line)}
.cband span{font-size:12.5px;color:var(--muted)}.cband b{font-size:24px;font-weight:600;font-variant-numeric:tabular-nums}
.cband b.ok{color:var(--ok)}.cband b.gapn{color:var(--gap)}
.cmp-bar{display:flex;align-items:center;gap:14px;flex-wrap:wrap;margin:6px 0 12px;font-size:13px}
.seg{display:inline-flex;background:var(--chip);border-radius:999px;padding:3px}
.seg button{font:inherit;font-size:13px;border:0;background:none;color:var(--fg2);padding:4px 12px;border-radius:999px;cursor:pointer}
.seg button[aria-pressed=true]{background:var(--card);color:var(--fg);box-shadow:var(--shadow)}
.tbl.cmp table{table-layout:fixed;min-width:820px}
.tbl.cmp th:nth-child(1){width:34px}.tbl.cmp th:nth-child(2){width:22%}.tbl.cmp th:nth-child(3){width:9%}.tbl.cmp th:nth-child(4){width:20%}
.tbl.cmp code{overflow-wrap:anywhere;word-break:normal}
.tbl.cmp td.dmark{font:700 13px var(--mono);text-align:center}
.tbl.cmp tr.d-add td.dmark{color:var(--ok)}.tbl.cmp tr.d-rem td.dmark,.tbl.cmp tr.d-chg td.dmark{color:var(--accent-ink)}
.tbl.cmp tr.d-rem td:nth-child(2){text-decoration:line-through;color:var(--muted)}
.tbl.cmp.only-chg tr.d-same{display:none}
.cmp-list{columns:2 280px;padding-left:18px}.cmp-list li{break-inside:avoid;margin:2px 0}
.cmp-pair h2{display:flex;align-items:center;gap:8px;margin-top:0;border:0;padding:0}
/* Process page (UX v3.2, stage U8): scenario list | diagram or steps list | step inspector */
.ptrow{display:flex;align-items:flex-start;gap:16px}.ptrow .ptitle{flex:1;min-width:0}
.pbtn{display:inline-flex;align-items:center;gap:7px;flex:none;margin-top:4px;border:1px solid var(--line2);border-radius:var(--r-m);padding:7px 16px;font-weight:600;background:var(--card);color:var(--fg);text-decoration:none}
.pbtn:hover{border-color:var(--accent);color:var(--fg)}.pbtn svg{color:var(--accent)}
.pwc{container-type:inline-size;margin-top:14px}.pwc .vwrap.pw{margin-top:0}
.vwrap.pw{grid-template-columns:minmax(0,1fr)}
.vwrap.pw .vtabs{flex-direction:column;flex-wrap:nowrap;position:static;max-height:260px;overflow:auto;border-right:0;border-bottom:1px solid var(--line);padding-bottom:6px}
.vwrap.pw .vtabs button{display:block;width:100%;white-space:normal;border-bottom:0;border-left:3px solid transparent;max-width:none;padding:7px 14px;font-size:13px}
.vwrap.pw .vtabs button[aria-pressed=true]{border-left-color:var(--accent)}.vwrap.pw .vtabs button[hidden]{display:none}
.vfilter{margin:12px 12px 6px;padding:6px 10px;border:1px solid var(--line2);border-radius:8px;background:var(--bg);color:var(--fg);font:inherit;font-size:13px;min-width:0}
.vgnote{margin:0 14px 6px;font-size:11.5px;line-height:1.4}
.vgrp>summary{padding:10px 14px 4px;font-size:12px;font-weight:600;color:var(--muted);cursor:pointer}
.vgrp>summary .cnt{margin-left:4px}
.vwrap.pw .vinsp{border-top:1px solid var(--line);padding:16px 18px 18px;font-size:13px;min-width:0}
@container (min-width:720px){.vwrap.pw{grid-template-columns:minmax(0,1fr) 270px}.vwrap.pw .vtabs{grid-column:1/-1;max-height:220px}
  .vwrap.pw .vinsp{border-top:0;border-left:1px solid var(--line);position:sticky;top:64px;max-height:calc(100vh - 90px);overflow:auto}}
@container (min-width:1180px){.vwrap.pw:not(.solo){grid-template-columns:220px minmax(0,1fr) 290px}
  .vwrap.pw .vtabs{grid-column:auto;position:sticky;top:64px;max-height:calc(100vh - 90px);border-right:1px solid var(--line);border-bottom:0}}
.vhead{display:flex;align-items:center;gap:12px;flex-wrap:wrap}.vhead h3{flex:1;min-width:0;margin:0}
html.js .vwrap.pw:not(.lmode) .vsteps{display:none}html.js .vwrap.pw.lmode .vpanel figure.seq{display:none}
.vsteps{list-style:none;margin:10px 0;padding:0;border-top:1px solid var(--line)}
.vsteps li{display:grid;grid-template-columns:26px minmax(0,1fr);gap:1px 8px;padding:8px 0;border-bottom:1px solid var(--line)}
.vsteps li>.muted{grid-column:2;font-size:12.5px}.vs-n{grid-row:span 2;text-align:right;color:var(--muted);font-variant-numeric:tabular-nums}
.vs-b{font:inherit;font-weight:600;color:var(--fg);background:none;border:0;border-radius:4px;padding:0;text-align:left;cursor:pointer;justify-self:start}
.vs-b:hover,.vs-b.sel{color:var(--accent-ink)}.vs-b.sel::before{content:"";display:inline-block;width:7px;height:7px;border-radius:50%;background:var(--accent);margin-right:7px;vertical-align:1px}
.sq-hit{fill:transparent;stroke:none}.sq-step{cursor:pointer;outline:none}
.sq-step:hover .sq-hit{fill:var(--hover)}
.sq-step.sel .sq-hit{fill:var(--accent-dim);stroke:var(--accent);stroke-width:1.5}
.sq-step:focus-visible .sq-hit{stroke:var(--accent);stroke-width:2;stroke-dasharray:5 3}
.sq-cnt{fill:var(--muted);font:500 11.5px var(--font)}
.vi-head{display:flex;align-items:center;gap:8px}
.vi-head .stepn{display:inline-grid;place-items:center;min-width:26px;height:26px;padding:0 6px;border-radius:999px;background:var(--brand-bg);color:var(--brand-fg);font-weight:700;font-size:13px}
.vi-pos{flex:1;color:var(--muted);font-size:12.5px}
.vi-nav{display:grid;place-items:center;width:30px;height:30px;padding:0;border:1px solid var(--line2);background:var(--card);color:var(--fg);cursor:pointer}
.vi-nav svg{width:16px;height:16px}.vi-nav:disabled{opacity:.35;cursor:default}.vi-nav:not(:disabled):hover{border-color:var(--accent)}
.vinsp .ins-name{margin:12px 0 4px;font-size:16px;line-height:1.3}
.vinsp .ins-ft{margin:0 0 8px;color:var(--fg2)}
.vinsp h4{margin:16px 0 6px;font-size:12.5px;font-weight:600;color:var(--muted)}
.vinsp .ins-desc{margin:10px 0 0;line-height:1.5}
.ins-msgs,.ins-in{list-style:none;margin:0;padding:0}.ins-msgs li{margin:4px 0}
.ins-doc{display:flex;flex-wrap:wrap;gap:4px 8px;align-items:baseline;margin:5px 0}.ins-doc>.muted{font:500 11.5px var(--mono);min-width:56px}
.ins-v{font:inherit;color:var(--accent-ink);background:none;border:0;border-radius:4px;padding:3px 0;text-align:left;cursor:pointer}
.ins-v:hover{text-decoration:underline}.ins-v.on{color:var(--fg);font-weight:600;cursor:default;text-decoration:none}
.ins-link{margin:16px 0 0;font-size:12.5px}
.vi-key{margin:16px 0 0;padding-top:10px;border-top:1px solid var(--line);font-size:11.5px;line-height:1.7}.vi-key .tag{pointer-events:none}
/* Present mode (UX v3.2, stage U8): exit to the process, the steps as a segmented bar, keys */
.pr-top{display:flex;align-items:center;gap:12px;margin:0 0 14px}
.pr-exit{display:inline-flex;align-items:center;gap:7px;border:1px solid var(--line2);border-radius:var(--r-m);padding:6px 14px;font-weight:600;background:var(--card);color:var(--fg);text-decoration:none}
.pr-exit:hover{border-color:var(--accent);color:var(--fg)}article .pr-exit,article .pr-exit span,article .pbtn{text-decoration:none}
.pr-ctl{justify-content:flex-start}
.pr-dots{order:-1;flex:1 0 100%;max-width:none;flex-wrap:nowrap;gap:4px;margin-bottom:4px}
.pr-dots button{flex:1;width:auto;height:6px;border-radius:2px;background:var(--line)}
.pr-dots button.done{background:#2563EB}.pr-dots button.on{background:var(--fg)}
.pr-hint{margin-left:auto;font-size:12.5px}
/* Knowledge and Workspace (UX v3.2, stage U10) */
.khead{margin:0 0 14px;min-height:34px}.kseg{flex:none}.kseg a{font-size:13px;color:var(--fg2);padding:4px 14px;border-radius:999px;text-decoration:none}
.kseg a:hover{color:var(--fg)}.kseg a[aria-current=page]{background:var(--card);color:var(--fg);box-shadow:var(--shadow);font-weight:600}
.ctx .tree summary .tid{font:500 11px var(--mono);color:var(--muted);margin-right:6px;flex:none}
.kgap{display:inline-flex;align-items:center;gap:5px}
.ws-static{max-width:880px;margin:24px 0 0}.ws-top{display:flex;gap:12px;align-items:center;color:var(--accent)}
.ws-top .bd{display:inline-flex;align-items:center;gap:5px}
.ws-static h1{margin-top:14px}
.ws-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px;margin-top:24px}@media (max-width:640px){.ws-grid{grid-template-columns:minmax(0,1fr)}}
.ws-card{display:flex;flex-direction:column;gap:6px;padding:16px 18px;color:var(--fg);text-decoration:none!important}
.ws-card b{display:inline-flex;align-items:center;gap:8px}.ws-card b svg{color:var(--muted)}.ws-card .muted{font-size:13px;line-height:1.5}
.ws-card.on{border-color:var(--accent);box-shadow:0 0 0 1px var(--accent)}.ws-card:hover{border-color:var(--accent)}
.ws-admin{margin-top:22px}.ws-admin summary{font-weight:600;cursor:pointer}.ws-admin p{font-size:13.5px}
/* States, keyboard, phone (UX v3.2, stage U12, boards States and Mobile) */
a.tag:focus-visible,.pchip:focus-visible,.ck-chip a:focus-visible{outline:3px solid var(--accent);outline-offset:2px}
dialog.keys{width:520px;max-width:calc(100vw - 24px);margin:12vh auto auto;padding:0;border:0;border-radius:var(--r-xl);background:var(--card);color:var(--fg);box-shadow:var(--shadow-l)}
dialog.keys::backdrop{background:rgba(15,20,28,.38)}
.keys-t{width:100%;border-collapse:collapse;margin:6px 0 0}.keys-t td{padding:9px 20px;border-top:1px solid var(--line);font-size:14px}
.keys-t td:last-child{text-align:right;white-space:nowrap}.keys-t kbd{font:inherit;font-size:12px;border:1px solid var(--line2);border-bottom-width:2px;border-radius:5px;padding:1px 6px;margin-left:4px;color:var(--fg2);background:var(--bg)}
.keys-n{margin:0;padding:12px 20px 16px;font-size:12.5px;color:var(--muted);border-top:1px solid var(--line)}
@media (max-width:640px){.pr-hint,.peek-esc{display:none}}
@media (max-width:640px){dialog.keys{margin:auto 0 0;width:100vw;max-width:100vw;border-radius:var(--r-xl) var(--r-xl) 0 0}}
/* Site configurations (UX v3.2, stage U11) */
.scf [hidden]{display:none!important}
.scf-bar{display:flex;flex-direction:column;gap:10px}
.scf-box{display:flex;align-items:center;gap:8px;height:34px;padding:0 10px;border:1px solid var(--line2);border-radius:var(--r-m);background:var(--bg);color:var(--muted)}
.scf-box:focus-within{border-color:var(--accent);box-shadow:0 0 0 2px var(--accent-dim)}
.scf-box .scf-q{flex:1;min-width:0;height:auto;padding:0;border:0;border-radius:0;background:none;box-shadow:none;font:inherit;font-size:14px;color:var(--fg);outline:none}
.scf-chips{display:flex;gap:6px;flex-wrap:wrap}
.scf-chips button{font:inherit;font-size:13px;padding:3px 12px;border:1px solid var(--line2);border-radius:999px;background:var(--card);color:var(--fg);cursor:pointer}
.scf-chips button span{color:var(--muted);margin-left:3px}
.scf-chips button[aria-pressed=true]{background:var(--on-bg);border-color:var(--on-bg);color:var(--on-fg)}.scf-chips button[aria-pressed=true] span{color:inherit;opacity:.8}
.scf>.grid{margin-top:16px}.scf-n{margin:10px 0 0}.scf-none{margin:14px 0}
.scw{container-type:inline-size;margin:18px 0 22px}
.sc-head .sc-meta{display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin-top:8px}.sc-head h1{margin:4px 0 0}
.sc-grid{display:grid;gap:18px;align-items:start;grid-template-columns:minmax(0,1fr);grid-template-areas:"main" "side" "list"}
.sc-list{grid-area:list;border:1px solid var(--line);border-radius:var(--r-l);background:var(--card);padding:12px 0 0}
.sc-list .scf-bar{padding:0 12px 8px}.sc-list .scf-n{padding:10px 14px;margin:0;border-top:1px solid var(--line)}.sc-list .scf-none{padding:0 14px}
.scf-list{list-style:none;margin:0;padding:0 0 6px;max-height:560px;overflow:auto}
.scf-a{display:flex;gap:8px;align-items:flex-start;padding:7px 14px;color:var(--fg);text-decoration:none!important;font-size:14px;line-height:1.35}
.scf-a:hover{background:var(--hover)}.scf-a.on{background:var(--act);box-shadow:inset 3px 0 0 var(--accent)}.scf-a.on .scf-t{font-weight:600}
.scf-ico{flex:none;margin-top:1px;color:var(--muted)}.scf-ico.ill{color:var(--accent)}
.scf-t,.scf-id{display:block}.scf-id{font:11.5px var(--mono);color:var(--muted);margin-top:2px}
.sc-main{grid-area:main;min-width:0}.sc-side{grid-area:side;min-width:0}.sc-main .iso{margin:0}.iso-help{margin:10px 0 0}
.sc-text{border:1px dashed var(--line2);border-radius:var(--r-l);padding:16px 18px}.sc-nodraw{display:flex;gap:8px;align-items:center;margin:0 0 8px}
@container (min-width:720px){.sc-grid{grid-template-columns:minmax(0,1fr) 300px;grid-template-rows:auto 1fr;grid-template-areas:"main side" "list side"}}
@container (min-width:1080px){.sc-grid{grid-template-columns:260px minmax(0,1fr) 300px;grid-template-areas:"list main side"}}
.sc-side .pane h4{display:flex;justify-content:space-between}
.iso-list li{align-items:center;justify-content:flex-start}.iso-list .iso-nm{flex:1;min-width:0}
.iso-n{display:inline-grid;place-items:center;flex:none;width:22px;height:22px;border-radius:50%;border:2px solid var(--accent);font-weight:700;font-size:11px;line-height:1;color:var(--accent-ink)}
.iso-list li.sel .iso-n{background:var(--accent);color:var(--bg)}
.iso-list li:focus-visible,.iso-mk:focus-visible{outline:3px solid var(--accent);outline-offset:2px}
.iso-mk{cursor:pointer}.iso-mk circle{fill:#fff;stroke:#0a4f9e;stroke-width:2.5;transition:r .15s}
.iso-mk text{font:700 13px system-ui,sans-serif;fill:#0a4f9e;pointer-events:none}
.iso-mk.hot circle{stroke-width:3.5}.iso-mk.sel circle{fill:#0a4f9e;r:17px;filter:drop-shadow(0 0 4px rgba(10,79,158,.45))}.iso-mk.sel text{fill:#fff}
.iso svg.focus .iso-mk{opacity:1}
.iso-back{display:inline-flex;align-items:center;gap:5px}
/* Requirements checklist (UX v3.2, stage U9) */
.ck [hidden]{display:none!important}
.sr{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0);white-space:nowrap}
.ck-head{display:flex;justify-content:space-between;align-items:flex-start;gap:20px;flex-wrap:wrap}.ck-head h1{margin:2px 0 0}
.ck-acts{display:flex;gap:8px;flex-wrap:wrap;margin-top:18px}
.ck .btn,.ck-go{display:inline-flex;align-items:center;gap:7px;border:1px solid var(--line2);border-radius:var(--r-m);padding:6px 14px;font:inherit;font-weight:600;background:var(--card);color:var(--fg);cursor:pointer;text-decoration:none}
.ck .btn:hover:not(:disabled),.ck-go:hover{border-color:var(--accent);color:var(--fg)}.ck .btn:disabled{opacity:.45;cursor:default}
.ck-note{display:flex;gap:10px;align-items:flex-start;margin:14px 0 0;padding:10px 14px;border-radius:var(--r-m);background:var(--soft);font-size:13px}.ck-note svg{flex:none;margin-top:2px}
.ck-pick{display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin-top:16px;padding:12px 16px}
.ck-chips{display:contents}
.ck-chip{display:inline-flex;align-items:center;gap:6px;height:32px;padding:0 4px 0 12px;border:1px solid var(--line2);border-radius:999px;background:var(--card);font:500 13px var(--mono)}
.ck-chip a{color:var(--fg);text-decoration:none}.ck-chip a:hover{color:var(--accent-ink)}
.ck-chip button{display:grid;place-items:center;width:24px;height:24px;padding:0;border:0;background:none;color:var(--muted);cursor:pointer}.ck-chip button:hover{background:var(--hover);color:var(--fg)}
.ck-chip svg{width:14px;height:14px}
.ck-add{font:inherit;font-size:13px;padding:5px 10px;border:1px dashed var(--line2);border-radius:999px;background:var(--bg);color:var(--accent-ink);max-width:260px}
.ck-of{margin-left:auto}
.ck-empty{margin:18px 0;padding:22px;border:1px dashed var(--line2);border-radius:var(--r-l);color:var(--fg2)}.ck-empty p{margin:0}
.ck-prog{display:flex;gap:28px;align-items:center;flex-wrap:wrap;margin-top:14px;padding:16px 20px}
.ck-done{font-size:26px;font-weight:600;font-variant-numeric:tabular-nums}
.ck-barw{flex:1 1 260px;min-width:0}.ck-bar{height:10px;border-radius:5px;background:var(--soft);overflow:hidden}.ck-bar i{display:block;height:100%;background:var(--ok);transition:width .25s}
.ck-sum{margin-top:6px}
.ck-topic{margin-top:14px;padding:0;overflow:hidden}
.ck-th{display:flex;align-items:baseline;gap:10px;flex-wrap:wrap;padding:12px 16px;border-bottom:1px solid var(--line)}
.ck-tid{text-decoration:none}.ck-tid code{font-weight:600;color:var(--fg)}.ck-tn{margin-left:auto;font-size:12.5px}
.ck-topic .tbl{margin:0;border:0;border-radius:0}
.ck-topic td{vertical-align:top}.ck-topic td.rid{white-space:nowrap}.ck-topic td:nth-child(4){min-width:300px;width:50%}.ck-topic td:first-child{width:34px}
.ck-cb{width:17px;height:17px;accent-color:var(--ok);cursor:pointer;margin:2px 0 0}
.ck-st{font:inherit;font-size:12.5px;padding:3px 6px;border:1px solid var(--line2);border-radius:6px;background:var(--bg);color:var(--fg)}
.ck-topic tr[data-st=done] .ck-st{border-color:var(--ok);color:var(--ok)}
.ck-topic tr[data-st=na]>td:not(:last-child){opacity:.5}.ck-topic tr[data-st=na] .ck-txt{text-decoration:line-through}
.ck-msg{min-height:1.2em}
@media print{.ck-acts,.ck-pick,.ck-note,.ck-msg{display:none}}
/* Command palette (UX v3.2, stage U5): Ctrl K, / or the top search box; one list grouped by kind */
dialog.pal{width:640px;max-width:calc(100vw - 24px);max-height:min(640px,calc(100vh - 80px));margin:10vh auto auto;padding:0;border:0;border-radius:var(--r-xl);background:var(--card);color:var(--fg);box-shadow:var(--shadow-l);display:none;flex-direction:column;overflow:hidden}
dialog.pal[open]{display:flex}
dialog.pal::backdrop{background:rgba(15,20,28,.38)}
.pal-top{display:flex;align-items:center;gap:10px;padding:14px 18px;border-bottom:1px solid var(--line);color:var(--muted)}
.pal-top input{flex:1;min-width:0;border:0;background:none;font:inherit;font-size:17px;color:var(--fg);outline:none;padding:4px 0}
.pal-stack{display:flex;gap:4px;flex:none}.pal-stack .pchip{margin:0}
.pal-f{display:flex;gap:6px;flex-wrap:wrap;padding:10px 18px 2px}.pal-f:empty{display:none}
.pal-f button{font:inherit;font-size:13px;border:1px solid var(--line2);background:none;color:var(--fg2);border-radius:999px;padding:3px 11px;cursor:pointer}
.pal-f button span{color:var(--muted);font-variant-numeric:tabular-nums}
.pal-f button[aria-pressed=true]{background:var(--on-bg);border-color:var(--on-bg);color:var(--on-fg)}.pal-f button[aria-pressed=true] span{color:inherit;opacity:.8}
.pal-list{overflow-y:auto;padding:6px 8px 10px;flex:1 1 auto}
.pal-gh{display:flex;justify-content:space-between;padding:12px 10px 4px;font-size:12.5px;font-weight:600;color:var(--muted)}
.pal-i{display:flex;align-items:center;gap:12px;padding:8px 10px;border-radius:var(--r-m);color:var(--fg);text-decoration:none}
.pal-i>svg{flex:none;color:var(--muted)}
.pal-i:hover{background:var(--hover)}
.pal-i.on{background:var(--act)}.pal-i.on>svg{color:var(--accent-ink)}
.pal-t{flex:1;min-width:0;display:flex;flex-direction:column}
.pal-t b{font-weight:500;font-size:14.5px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.pal-t>span:last-child:not(.pal-tt){font-size:12.5px;color:var(--muted);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.pal-tt{display:flex;align-items:center;gap:6px;min-width:0}.pal-tt .lang{flex:none;margin:0}
.pal-p{display:flex;gap:4px;flex:none}.pal-p .pchip{margin:0}
.pal-all b{color:var(--accent-ink)}
.pal-more{padding:4px 10px 2px 40px;font-size:13px;color:var(--muted)}
.pal-empty{padding:18px 10px;color:var(--muted);margin:0}
.pal-foot{display:flex;gap:14px;flex-wrap:wrap;align-items:center;padding:10px 18px;border-top:1px solid var(--line);font-size:12.5px;color:var(--muted)}
.pal-foot kbd{font:inherit;font-size:11.5px;border:1px solid var(--line2);border-bottom-width:2px;border-radius:5px;padding:0 5px;margin-right:3px;color:var(--fg2)}
.pal-hint{margin-left:auto}.pal-hint code{font-family:var(--mono);font-size:12px}
.pal-x{display:none}
@media (max-width:640px){dialog.pal{margin:0;width:100vw;max-width:100vw;height:100dvh;max-height:100dvh;border-radius:0}.pal-foot,.pal-stack{display:none}.pal-x{display:block}
  .pal-i{flex-wrap:wrap;row-gap:4px}.pal-p{order:3;width:100%;padding-left:30px;flex-wrap:wrap}}
.lensbar{display:flex;align-items:center;gap:10px;flex-wrap:wrap;background:var(--act);color:var(--accent-ink);border-radius:14px;padding:10px 16px;margin:4px 0 16px;font-size:14px}
.lensbar>span{flex:1 1 280px;min-width:0}.lensbar>svg{flex:none}
.lensbar .linkbtn{font-size:14px;font-weight:600}
.lens-other{font:inherit;font-size:13.5px;font-weight:600;background:var(--card);color:var(--fg);border:1px solid var(--line2);padding:7px 14px;cursor:pointer}
.lens-other:hover{border-color:var(--accent)}
[data-protos][hidden],.lgroup[hidden],.lensbar[hidden]{display:none!important}
@media (max-width:860px){
  .lens{order:2}.lens-l{display:none}.lens-btn{height:38px;padding:0 8px 0 10px}
  .lenspop{position:fixed;left:12px;right:12px;top:64px;width:auto;max-height:calc(100vh - 150px);overflow:auto}
}
/* UX v4, stage V1 (todo/plan-ux-v4.md): the light style with the blue accent of the canvas "wszystkie strony (jasny
   styl)". Tokens, Inter, one white sidebar with the spaces and the sections, a white top bar, quieter cards. Protocol
   colours stay. The dark theme keeps its own tokens and takes the new accent and radii. */
:root{
  --bg:#F5F7FA; --side:#ffffff; --card:#ffffff; --raise:#F8FAFC; --frame:#F8FAFC;
  --fg:#0F172A; --fg2:#475569; --muted:#64748B; --faint:#94A3B8;
  --line:#E3E8EF; --line2:#D5DCE5;
  --accent:#2563EB; --accent-ink:#1D4ED8; --accent-dim:#EEF4FF; --act:#EEF4FF; --soft:#F1F4F8; --chip:#F1F4F8;
  --on-bg:#2563EB; --on-fg:#ffffff; --brand-bg:#2563EB; --num-bd:#BFD3FB; --hover:#F1F5F9; --topbar-bg:#ffffff;
  --r-s:8px; --r-m:8px; --r-l:12px; --r-xl:14px;
  --shadow:0 1px 2px rgba(15,23,42,.04);
}
html[data-theme="dark"]{--accent:#7AA7FF; --accent-ink:#9DBEFF; --on-bg:#2563EB; --brand-bg:#2563EB; --topbar-bg:var(--side); --shadow:0 0 0 1px rgba(255,255,255,.06)}
html,body{font-size:14px}
h1,h2,h3,article h1{letter-spacing:-.015em}
/* sidebar: brand, spaces, sections of the current space */
.spaces{padding:0 0 6px}
.sp-h,.ctx-h b{display:block;font-size:11px;font-weight:600;letter-spacing:.06em;text-transform:uppercase;color:var(--faint);padding:12px 10px 8px}
.spaces a.sp{display:flex;align-items:center;gap:10px;min-height:34px;padding:6px 10px;border-radius:8px;color:var(--fg2);font-weight:500;font-size:14px;text-decoration:none}
.spaces a.sp:hover{background:var(--hover);color:var(--fg)}
.spaces a.sp.cur{background:var(--act);color:var(--accent-ink)}
.ctx-h{padding:0}.ctx-h span{display:none}
html.js .ctx[data-space=explore]{display:none!important}
.ctx{border-top:1px solid var(--line);margin-top:8px;padding-top:4px}
.tree a.top{gap:9px;min-height:34px;padding:6px 10px;border-radius:8px;font-size:14px;font-weight:500;color:var(--fg2);margin:0}
.tree a.top svg{width:17px;height:17px}
.tree a.top.cur,.tree a.cur{background:var(--act);color:var(--accent-ink)}
.tree a.top.cur .cnt,.tree a.top .cnt{font-size:11.5px;font-weight:400;border:1px solid var(--line);border-radius:999px;padding:0 6px;line-height:18px;margin-left:auto}
.tree a.top.cur .cnt{color:var(--accent-ink)}
.ctx-sub{font-size:11px;letter-spacing:.06em;text-transform:uppercase;color:var(--faint);padding:14px 10px 8px}
.ctx-sub .cnt{text-transform:none;letter-spacing:0}
.tree a.ctx-proto{font-size:14px;font-weight:500;color:var(--fg2);min-height:34px;padding:6px 10px}
.tree a.ctx-proto::before{width:8px;height:8px;margin:0 6px 0 5px}
.brand{padding:4px 6px 10px}.brand-mark{width:28px;height:28px;border-radius:8px}.brand-mark svg{width:17px;height:17px}
.brand-text strong{font-size:16px;font-weight:700}
@media (min-width:861px){
  html.js .rail{display:none}
  html.js .shell,html.js .shell.dock{padding-left:244px}
  html.js .sidebar,html.js .shell.dock .sidebar{left:0;top:0;width:244px;height:100vh;border:0;border-right:1px solid var(--line);border-radius:0;box-shadow:none;padding:18px 14px 28px;z-index:5}
  html.js .sidebar .brand{display:flex}
}
/* top bar */
.topbar{background:var(--topbar-bg);border-bottom:1px solid var(--line);min-height:60px;-webkit-backdrop-filter:none;backdrop-filter:none}
@media (min-width:861px){.topbar{padding:12px 28px}}
.crumb-current{background:none;padding:0;font-weight:500;color:var(--fg)}
.top-search{height:36px;border:1px solid var(--line);box-shadow:none;border-radius:8px;background:var(--card)}
@media (min-width:861px){.top-search{width:min(330px,34vw)}}
.lens-btn{height:36px;border:1px solid var(--line);box-shadow:none;border-radius:8px}
.theme-btn{width:38px;height:36px;padding:0;justify-content:center;border:1px solid var(--line);box-shadow:none;border-radius:8px}
#theme-label{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0);white-space:nowrap}
.kbd{border-bottom-width:1px;border-radius:5px;font-family:var(--font);font-size:11px}
/* content */
.cols>article{padding:24px 28px 48px}
.cols>aside{padding:24px 28px 24px 0}
article h1,h1.ptitle{font-size:30px;font-weight:600;line-height:1.2;letter-spacing:-.02em;margin:0 0 8px}
article h2{font-size:18px;font-weight:600;letter-spacing:-.005em}
article h3{font-size:15px}
.card,.proto,.tile,.stat,.pane,.tbl,.vwrap,.cols>article .acard,.cols>article .vcard{border:1px solid var(--line);border-radius:12px;box-shadow:var(--shadow)}
.stat{border-radius:12px}
.card:hover,.tile:hover{border-color:#BFD3FB}
html[data-theme="dark"] .card:hover,html[data-theme="dark"] .tile:hover{border-color:var(--line2)}
th{font-size:12px;color:var(--fg2);background:var(--raise)}
th,td{padding:10px 14px}
td{border-bottom:1px solid var(--line)}
a.tag{font-family:var(--font);font-size:12px;font-weight:500;color:var(--fg2);background:var(--card);border:1px solid var(--line);border-radius:6px;padding:0 6px}
a.tag:hover{border-color:#BFD3FB;color:var(--accent-ink);text-decoration:none}
.pchip{font-family:var(--font)!important;font-weight:600;border-radius:6px}
.id,code{font-size:12px;border-radius:6px}
.lang{border-radius:5px;font-size:10.5px}
button{border-radius:8px;font-weight:500}
.vtabs button,.sfilter button{border-radius:999px;height:28px;padding:0 12px;font-size:13px}
.seg{border-radius:8px}.seg button{border-radius:6px;font-weight:500}
.otabs .vtab[aria-selected=true],.otabs .vtab.on{color:var(--accent-ink)}
input[type=number],input[type=search],input[type=text],select{border-radius:8px;border-color:var(--line)}
article a:not(.tag):not(.jump a):not(.dtile):not(.stat):not(.proto):not(.pchip){text-decoration-color:#BFD3FB}
article p a:not(.tag),article li a:not(.tag),article td a:not(.tag){color:var(--accent-ink)}
article h2 a:not(.tag),article h3 a:not(.tag),.card h3 a{text-decoration:none!important}
.tree a.top>span:not(.cnt){flex:1 1 auto;min-width:0;white-space:normal;line-height:1.25}.tree a.top .cnt{flex:none}
.tree>details>summary{font-size:11px;font-weight:600;letter-spacing:.06em;text-transform:uppercase;color:var(--faint);padding:14px 10px 8px}
.tree>details>summary .cnt{text-transform:none;letter-spacing:0;font-weight:400}
.tree details details>summary{font-size:13px;padding:1px 0 1px 4px}
.tree details details>summary a,.tree .leaf a{display:block;min-width:0;white-space:nowrap!important;overflow:hidden;text-overflow:ellipsis;padding:4px 6px;font-size:13px;color:var(--fg2)}
.tree details details{margin-left:4px}
.brand-text span{display:none}
@media (max-width:860px){.spaces{display:none}.ctx{border-top:0;margin-top:0}.cols>article{padding:20px 16px 40px}.cols>aside{padding:0 16px 40px}article h1,h1.ptitle{font-size:24px}}
/* UX v4, stage V2: Explore as on the canvas board. The hero is a card split in two (text and search, the drawing on a
   dotted panel); stats without icons; protocol cards outlined in the protocol colour; quick tasks as buttons. */
.x4hero{display:grid;grid-template-columns:minmax(0,1.25fr) minmax(0,1fr);padding:0;min-height:268px;background:var(--card);border:1px solid var(--line);border-radius:12px;box-shadow:var(--shadow);margin:0 0 18px;align-items:stretch}
.x4hero .hero-text{position:static;width:auto;padding:30px 30px 26px;border:0;border-radius:0;background:none;box-shadow:none;-webkit-backdrop-filter:none;backdrop-filter:none}
html[data-theme="dark"] .x4hero .hero-text{background:none;box-shadow:none}
.x4hero .hero-art{position:relative;inset:auto;top:auto;right:auto;width:auto;height:auto;min-height:240px;border-left:1px solid var(--line);
  background-color:var(--raise);background-image:radial-gradient(#D6DEE9 1px,transparent 1px);background-size:16px 16px;padding:8px}
html[data-theme="dark"] .x4hero .hero-art{background-image:radial-gradient(rgba(255,255,255,.1) 1px,transparent 1px)}
.x4hero .hero-art svg{position:absolute;inset:8px;width:calc(100% - 16px);height:calc(100% - 16px)}
.x4hero .xeyebrow{font:500 11.5px/1.4 var(--mono);letter-spacing:.06em;text-transform:uppercase;color:var(--accent-ink)}
.x4hero h1{font-size:32px;line-height:1.15;font-weight:600;letter-spacing:-.02em;margin:10px 0 0;color:var(--fg)}
.x4hero .sub{font-size:15px;margin:8px 0 0;color:var(--fg2);max-width:none}
.x4hero .ask{height:44px;margin-top:20px;padding:0 8px 0 14px;gap:10px;border:1px solid var(--line);border-radius:9px;box-shadow:none;max-width:none;background:var(--card)}
.x4hero .ask svg{color:var(--muted)}
.x4hero .ask input{font-size:15px}
.x4hero .ask:hover,.x4hero .ask:focus-within{border-color:var(--accent);box-shadow:0 0 0 3px var(--accent-dim);background:var(--card)}
.x4hero .qchips{gap:8px;margin-top:12px}
.x4hero .qchip{font-size:13px;color:var(--fg2);background:var(--card);border:1px solid var(--line);box-shadow:none;border-radius:999px;padding:4px 11px}
.x4hero .qchip::before{content:none}.x4hero .qchip:hover{border-color:#BFD3FB;color:var(--accent-ink)}
.xstats{gap:14px;margin:0 0 22px}
.xstats .stat{padding:16px 18px;border-radius:12px}
.xstats .stat .sl{font-size:13px;color:var(--fg2)}
.xstats .stat b{font-size:26px;margin:6px 0 2px;letter-spacing:-.01em}
.xstats .stat>span:last-child{font-size:13px;color:var(--fg2)}
.xstats .stat:hover{border-color:#BFD3FB}
.x4h{display:flex;flex-direction:column;gap:2px;margin:0 0 10px}
.x4h h2{font-size:16px;margin:0;padding:0;border:0}.x4h .muted{font-size:13px}
.protos{grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:12px;margin-bottom:22px}
.proto{border:2px solid var(--c);border-radius:12px;padding:14px 16px;box-shadow:none}
.proto::before{content:none}
.proto .pv{font-size:15px;font-weight:600;letter-spacing:0;line-height:1.3}
.proto .pn{font:inherit;letter-spacing:0;color:inherit}
.proto .muted{font-size:13px;margin-top:2px}
.proto:hover{box-shadow:0 0 0 3px var(--accent-dim)}
.xgrid{grid-template-columns:minmax(0,1fr) minmax(0,1.15fr);gap:14px;margin-bottom:12px}
.xmain{display:flex;flex-direction:column;gap:14px}
.xcard{border-radius:12px;border:1px solid var(--line);padding:18px 18px 8px}
.xcard h2{font-size:16px}
.qt{padding-bottom:18px}
.qt .tasks{grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}
.qt .task{align-items:center;gap:10px;height:46px;padding:0 14px;border:1px solid var(--line);border-radius:8px;box-shadow:none;font-weight:500}
.qt .task svg{flex:none;color:var(--fg2)}
.qt .task b{font-size:14px;font-weight:500}
.qt .task:hover{border-color:#BFD3FB;box-shadow:none;background:var(--raise)}
.rv li{grid-template-columns:minmax(0,1fr) auto auto;padding:10px 0}
.cols>article .rv-t a{font-weight:400;color:var(--fg);text-decoration:none!important}
.cols>article .rv-t a:hover{color:var(--accent-ink)}
.rv time{font-size:12.5px;color:var(--faint)}
.cols>article .x4hero~h2{font-size:16px;margin:26px 0 10px;padding:0;border:0}
@media (max-width:1100px){.xgrid{grid-template-columns:minmax(0,1fr)}}
@media (max-width:860px){.x4hero{grid-template-columns:minmax(0,1fr)}.x4hero .hero-art{display:none}.x4hero .hero-text{padding:22px 18px}
  .x4hero h1{font-size:26px}.xstats{grid-template-columns:repeat(2,minmax(0,1fr))}.qt .tasks{grid-template-columns:minmax(0,1fr)}}
/* UX v4, stage V2: the search page. A big query field, kind tabs with counts, the best match, grouped result cards
   with a kind icon and protocol chips, and an aside counted from the results. */
.sbig{display:flex;align-items:center;gap:10px;height:48px;padding:0 14px;margin:14px 0 12px;background:var(--card);border:1px solid var(--line2);border-radius:10px}
.sbig svg{color:var(--muted);flex:none}
.sbig input{flex:1;min-width:0;border:0;outline:0;background:none;font:inherit;font-size:16px;color:var(--fg)}
.sbig:focus-within{border:2px solid var(--accent);padding:0 13px;box-shadow:0 0 0 3px var(--accent-dim)}
.s4sum{color:var(--fg2);font-size:14px;margin:0 0 12px}.s4sum b{color:var(--fg);font-weight:600}
.s4tabs{display:inline-flex;flex-wrap:wrap;gap:2px;padding:3px;margin:0 0 18px;background:var(--chip);border-radius:10px}
.s4tabs button{border:0;background:none;border-radius:8px;height:30px;padding:0 12px;font-size:13.5px;color:var(--fg2)}
.s4tabs button .n{font-size:12px;color:var(--muted);margin-left:2px}
.s4tabs button[aria-pressed=true]{background:var(--card);color:var(--fg);border:0;box-shadow:0 1px 2px rgba(15,23,42,.08)}
.s4tabs button:hover{color:var(--fg)}
.s4wrap{display:grid;grid-template-columns:minmax(0,1fr) 280px;gap:22px;align-items:start}
.s4main{min-width:0;display:flex;flex-direction:column;gap:20px}
.cols>article a.s4best{display:flex;flex-direction:column;gap:6px;padding:18px 20px;background:var(--card);border:1px solid #BFD3FB;border-radius:12px;
  box-shadow:0 0 0 3px var(--accent-dim);color:var(--fg);text-decoration:none!important}
.s4bl{font-size:12px;font-weight:600;color:var(--accent-ink)}
.s4best>b{font-size:18px;font-weight:600}
.s4bd{color:var(--fg2);font-size:14px;line-height:1.5}
.s4m{display:flex;flex-wrap:wrap;align-items:center;gap:6px;font-size:12.5px;color:var(--muted)}.s4m .pchip{margin:0}
.s4g h2{font-size:15px;margin:0 0 8px;padding:0;border:0;display:flex;align-items:center;gap:8px}
.s4g h2 .n,.s4tabs .n{font-variant-numeric:tabular-nums}
.s4g h2 .n{font-size:12px;font-weight:500;color:var(--fg2);background:var(--chip);border-radius:999px;padding:1px 8px}
.s4card{background:var(--card);border:1px solid var(--line);border-radius:12px;overflow:hidden}
.cols>article a.s4hit{display:flex;gap:12px;padding:13px 16px;border-top:1px solid var(--line);color:var(--fg);text-decoration:none!important}
.s4hit:first-child{border-top:0}.s4hit:hover{background:var(--hover)}
.s4i{flex:none;display:grid;place-items:center;width:30px;height:30px;border-radius:8px;background:var(--accent-dim);color:var(--accent-ink)}
.s4i svg{width:16px;height:16px}
.s4b{display:flex;flex-direction:column;gap:4px;min-width:0}
.s4b>b{font-weight:600;font-size:14.5px}
.s4b>.muted{font-size:13.5px;line-height:1.5;color:var(--fg2);display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
.s4b mark,.s4best mark{background:#FEF3C7;color:inherit;border-radius:2px;padding:0 1px}
.s4more{align-self:flex-start;margin:10px 16px 12px;font-size:13px}
.s4aside{display:flex;flex-direction:column;gap:14px;position:sticky;top:76px}
.s4side{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px 16px}
.s4side h3{font-size:13px;font-weight:600;margin:0 0 10px}
.s4pr{display:flex;align-items:center;justify-content:space-between;padding:4px 0;font-size:13px;color:var(--fg2);font-variant-numeric:tabular-nums}
.s4pr .pchip{margin:0}
.cols>article a.s4sk{position:relative;display:flex;justify-content:space-between;gap:8px;padding:6px 0 9px;font-size:13px;color:var(--fg);text-decoration:none!important}
.s4sk>span:last-of-type{color:var(--muted);flex:none}
.s4skn{min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.s4sk i{position:absolute;left:0;bottom:3px;height:3px;border-radius:2px;background:var(--accent);opacity:.55}
.s4sk:hover .s4skn{color:var(--accent-ink)}
.s4tip p{font-size:13px;color:var(--fg2);margin:0;line-height:1.55}
html[data-theme="dark"] .s4b mark,html[data-theme="dark"] .s4best mark{background:rgba(250,204,21,.28)}
@media (max-width:1100px){.s4wrap{grid-template-columns:minmax(0,1fr)}.s4aside{position:static}}
/* UX v4, stage V3: the reference lists as on the canvas boards. Stat tiles with a label, the number and a note;
   the processes toolbar (filter, protocol, unavailable steps, sort, layout) and the process cards with counts. */
.kstats{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:14px;margin:18px 0 20px}
@media (max-width:860px){.kstats{gap:10px}.kst{padding:12px 14px}.kst b{font-size:24px}}
.kst{display:flex;flex-direction:column;gap:2px;padding:16px 18px;background:var(--card);border:1px solid var(--line);border-radius:12px;box-shadow:var(--shadow);color:var(--fg);text-decoration:none!important}
a.kst:hover{border-color:#BFD3FB}
.kst .kl{font-size:13px;font-weight:500;color:var(--fg2)}
.kst b{font-size:28px;line-height:1.2;font-weight:600;letter-spacing:-.02em;margin:6px 0 2px;font-variant-numeric:tabular-nums}
.kst .kn{font-size:12.5px;color:var(--muted)}
.p4bar{display:flex;flex-wrap:wrap;align-items:center;gap:10px;margin:0 0 18px}
.p4q{display:flex;align-items:center;gap:8px;height:36px;padding:0 12px;border:1px solid var(--line);border-radius:8px;background:var(--card);color:var(--muted);flex:0 1 220px;min-width:160px}
.p4q:focus-within{border-color:var(--accent);box-shadow:0 0 0 3px var(--accent-dim)}
.p4q input{border:0!important;outline:0;background:none;font:inherit;font-size:14px;color:var(--fg);min-width:0;flex:1;padding:0;box-shadow:none!important}
.p4bar .seg{background:var(--chip);border-radius:8px;padding:3px}
.p4bar .seg button{height:30px;padding:0 11px;font-size:13.5px}
.p4tog{font:inherit;font-size:13.5px;height:36px;padding:0 12px;border:1px solid var(--line);border-radius:999px;background:var(--card);color:var(--fg2);cursor:pointer}
.p4tog[aria-pressed=true]{border-color:#F5C26B;background:#FFF7E6;color:#92400E}
html[data-theme="dark"] .p4tog[aria-pressed=true]{background:rgba(245,158,11,.14);color:#FBBF24;border-color:rgba(245,158,11,.4)}
.pf-off{display:none!important}
.p4grid{grid-template-columns:repeat(auto-fill,minmax(250px,1fr))}
.p4card{gap:6px;padding:16px 18px}
.p4card .psub{font-size:12px}
.p4card .p4sum{display:none}
.p4num{display:flex;gap:26px;margin-top:8px;padding-top:12px;border-top:1px solid var(--line)}
.p4num span{display:flex;flex-direction:column;font-size:12.5px;color:var(--muted)}
.p4num b{font-size:18px;font-weight:600;color:var(--fg);line-height:1.3;font-variant-numeric:tabular-nums}
.p4card .pfoot{border-top:0;padding-top:14px;align-items:center}
.ubadge{display:inline-block;font-size:12px;font-weight:600;color:#92400E;background:#FEF3C7;border-radius:6px;padding:2px 8px}
html[data-theme="dark"] .ubadge{background:rgba(245,158,11,.16);color:#FBBF24}
.pdate{font:12px/1.4 var(--mono);color:var(--muted);margin-left:auto}
.p4list{grid-template-columns:minmax(0,1fr);gap:10px}
.p4list .p4card{display:grid;grid-template-columns:minmax(0,1fr) auto;column-gap:24px;row-gap:4px;align-items:start}
.p4list .p4card>*{grid-column:1}
.p4list .p4card .p4sum{display:-webkit-box;-webkit-line-clamp:2;margin:2px 0 0}
.p4list .p4card .p4num{grid-column:2;grid-row:1/span 3;border-top:0;margin:0;padding:0}
.p4list .p4card .pfoot{grid-column:2;grid-row:4/span 2;padding-top:0;gap:12px}
@media (max-width:860px){.p4list .p4card{grid-template-columns:minmax(0,1fr)}.p4list .p4card .p4num,.p4list .p4card .pfoot{grid-column:1;grid-row:auto}
  .p4q{flex:1 1 100%}}
/* UX v4, stage V3: Actions. Protocol tabs with counts, one accordion per category, the aside bars per protocol. */
.a4sum{margin:14px 0 10px;font-size:14px;color:var(--fg2)}.a4sum b{color:var(--fg)}
.a4tabs{display:flex;flex-wrap:wrap;gap:4px;padding:4px;background:var(--chip);border-radius:10px;width:max-content;max-width:100%}
.a4tabs button{font:inherit;font-size:14px;font-weight:500;height:36px;padding:0 12px;border:0;border-radius:7px;background:none;color:var(--fg2);display:inline-flex;align-items:center;gap:8px;cursor:pointer}
.a4tabs button[aria-pressed=true]{background:var(--card);color:var(--accent-ink);box-shadow:0 1px 2px rgba(15,23,42,.08)}
.tn{font-size:12px;font-weight:500;color:var(--muted);background:var(--raise);border-radius:999px;padding:1px 7px}
button[aria-pressed=true] .tn{background:var(--act);color:var(--accent-ink)}
.a4head{display:flex;align-items:center;justify-content:space-between;gap:12px;margin:24px 0 12px}.a4head h2{margin:0}
.a4btns{display:flex;gap:8px}
.a4btns .btn,.c4btns .btn{font:inherit;font-size:13.5px;font-weight:500;height:34px;padding:0 14px;border:1px solid var(--line);border-radius:8px;background:var(--card);color:var(--accent-ink);cursor:pointer}
.a4btns .btn:hover,.c4btns .btn:hover{border-color:#BFD3FB}
.a4list{display:flex;flex-direction:column;gap:10px}
.a4acc,.c4acc{background:var(--card);border:1px solid var(--line);border-radius:12px;box-shadow:var(--shadow)}
.a4acc[open],.c4acc[open]{border-color:#BFD3FB}
html[data-theme="dark"] .a4acc[open],html[data-theme="dark"] .c4acc[open]{border-color:var(--line2)}
.a4acc>summary,.c4acc>summary{display:flex;align-items:center;gap:14px;min-height:64px;padding:0 18px;cursor:pointer;list-style:none}
.a4acc>summary::-webkit-details-marker,.c4acc>summary::-webkit-details-marker{display:none}
.a4acc>summary:focus-visible,.c4acc>summary:focus-visible{border-radius:12px}
.a4ic{flex:none;width:34px;height:34px;border-radius:9px;display:inline-flex;align-items:center;justify-content:center;background:var(--act);color:var(--accent-ink)}
.a4t{flex:1;min-width:0;font-size:16px;font-weight:600;color:var(--fg)}
.a4chips{display:flex;flex-wrap:wrap;gap:4px;justify-content:flex-end}.a4chips .pchip{margin:0}
.a4n,.c4n{flex:none;font-size:13.5px;color:var(--fg2);min-width:64px;text-align:right}
.a4chev{flex:none;display:inline-flex;color:var(--muted);transition:transform .15s}
details[open]>summary .a4chev{transform:rotate(180deg)}
.a4body{margin:0 18px;border-top:1px solid var(--line)}
.a4row{padding:16px 2px;border-top:1px solid var(--line)}.a4row:first-child{border-top:0}
.a4row h3{margin:0;font-size:15px;font-weight:600}.a4row h3 a{color:var(--fg)}.a4row h3 a:hover{color:var(--accent-ink)}
.a4meta{display:flex;flex-wrap:wrap;align-items:center;gap:6px;margin:4px 0 6px;font-size:13px;color:var(--muted)}
.a4meta code{background:none;padding:0;font-size:12.5px;color:var(--muted)}.a4meta .pchip{margin:0}
.a4row p{margin:0;font-size:14px;line-height:1.55;color:var(--fg2)}
.a4bar{display:grid;grid-template-columns:auto 1fr;align-items:center;gap:6px 10px;padding:6px 0}
.a4bar .pchip{margin:0;justify-self:start}.a4bar b{justify-self:end;font-size:14px;font-weight:600}
.a4bar .a4track{grid-column:1/-1}
.a4track{display:block;height:6px;background:var(--raise);border-radius:999px;overflow:hidden}
.a4track i{display:block;height:100%;background:var(--accent);border-radius:999px}
.a4note{font-size:12.5px;line-height:1.5;margin:10px 0 0}
.a4tr{font-size:13.5px;line-height:1.55;margin:0 0 10px}
@media (max-width:860px){.a4acc>summary{flex-wrap:wrap;padding:12px 14px;gap:8px 12px}.a4chips{order:5;width:100%;justify-content:flex-start;padding-left:48px}
  .a4body{margin:0 14px}.a4tabs{width:auto}}
.r4wrap{display:grid;grid-template-columns:minmax(0,1fr) 280px;gap:24px;align-items:start}
.r4main{min-width:0}
.r4aside{display:flex;flex-direction:column;gap:16px;position:sticky;top:76px;margin-top:62px}
.r4side{background:var(--card);border:1px solid var(--line);border-radius:12px;box-shadow:var(--shadow);padding:16px 18px}
.r4side h4{margin:0 0 12px;font-size:14px;font-weight:600;color:var(--fg)}
.a4head h2,.c4head h2{border:0;padding:0;margin:0}
@media (max-width:1100px){.r4wrap{grid-template-columns:minmax(0,1fr)}.r4aside{position:static;margin-top:0}}
/* UX v4, stage V3: Compare versions. Tabs per pair of versions, the composition bar, cards per changed message. */
:root{--c4chg:#2563EB;--c4note:#93C5FD;--c4same:#94A3B8;--c4empty:#E2E8F0}
html[data-theme="dark"]{--c4empty:#334155;--c4same:#64748B}
.c4tabs{display:flex;flex-wrap:wrap;gap:4px;padding:4px;background:var(--chip);border-radius:10px;width:max-content;max-width:100%;margin:20px 0 16px}
.c4tabs button{font:inherit;font-size:14.5px;font-weight:500;height:40px;padding:0 16px;border:0;border-radius:7px;background:none;color:var(--fg2);cursor:pointer}
.c4tabs button[aria-selected=true]{background:var(--card);color:var(--accent-ink);box-shadow:0 1px 2px rgba(15,23,42,.08)}
html.js .c4panel:not(.on){display:none}
.c4panel{display:flex;flex-direction:column;gap:20px;margin-bottom:28px}
.c4head{padding:18px 20px}
.pvs{display:flex;flex-wrap:wrap;align-items:center;gap:10px;font-size:13.5px}.pvs .pchip{margin:0;font-size:13px}
.pvs .muted{margin-left:8px}.c4arr{display:inline-flex;color:var(--fg)}
.comp{display:flex;gap:2px;height:12px;border-radius:999px;overflow:hidden;margin:16px 0 12px}
.cseg{min-width:3px}
.legend{display:flex;flex-wrap:wrap;gap:8px 18px;font-size:13px;color:var(--fg2)}
.legend span{display:inline-flex;align-items:center;gap:7px}.legend i{width:10px;height:10px;border-radius:3px;display:inline-block}
.legend b{color:var(--fg);font-weight:600}
.c4blk h3,.c4small h4{display:flex;align-items:center;gap:8px;margin:0 0 6px;font-size:16px;font-weight:600}
.c4small h4{font-size:14px;margin-bottom:10px}
.c4blk>p.muted{margin:0 0 12px;font-size:13px}
.gc{font-size:12px;font-weight:600;color:var(--fg2);background:var(--raise);border-radius:999px;padding:2px 8px}
.dgrid{display:grid;grid-template-columns:repeat(auto-fill,minmax(230px,1fr));gap:10px}
.dcard{display:flex;flex-direction:column;gap:8px;padding:12px 14px;background:var(--card);border:1px solid var(--line);border-radius:10px;text-decoration:none!important;color:var(--fg)}
.dcard:hover{border-color:#BFD3FB;background:var(--act)}
.dn{font:600 13px/1.4 var(--mono);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.dchs{display:flex;flex-wrap:wrap;gap:5px}
.dch{font-size:12px;font-weight:600;border-radius:6px;padding:1px 7px}
.dadd{background:#DCFCE7;color:#15803D}.drem{background:#FEE2E2;color:#B91C1C}.dtyp{background:#FEF3C7;color:#92400E}.dnote{background:#E0F2FE;color:#0369A1}
html[data-theme="dark"] .dadd{background:rgba(34,197,94,.16);color:#4ADE80}html[data-theme="dark"] .drem{background:rgba(239,68,68,.16);color:#F87171}
html[data-theme="dark"] .dtyp{background:rgba(245,158,11,.16);color:#FBBF24}html[data-theme="dark"] .dnote{background:rgba(14,165,233,.16);color:#7DD3FC}
.c4smalls{display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:14px}
.c4small{padding:16px 18px}
.nchs{display:flex;flex-wrap:wrap;gap:6px}
.nch{font:12.5px/1.5 var(--mono);padding:2px 8px;border:1px solid var(--line);border-radius:6px;background:var(--raise);color:var(--fg2);text-decoration:none!important}
a.nch:hover{border-color:#BFD3FB;color:var(--accent-ink)}
.c4head2{display:flex;align-items:center;justify-content:space-between;gap:12px;margin:0 0 12px}.c4head2 h3{margin:0}
.c4btns{display:flex;gap:8px}
.c4acc{margin-bottom:10px}.c4acc>summary{min-height:56px}.c4acc .pchip{margin:0}
.c4wide{margin:0 18px;padding:14px 0 16px;border-top:1px solid var(--line)}
/* UX v4, stage V3: site configurations as process cards; the filter bar in one row as on the processes page. */
.scf:not(.sc-list) .scf-bar{flex-direction:row;flex-wrap:wrap;align-items:center}
.scf:not(.sc-list) .scf-box{flex:0 1 300px;height:36px;border-color:var(--line);border-radius:8px;background:var(--card)}
.scf:not(.sc-list) .scf-chips{background:var(--chip);border-radius:8px;padding:3px;gap:2px}
.scf:not(.sc-list) .scf-chips button{border:0;border-radius:6px;height:30px;padding:0 11px;background:none;color:var(--fg2);font-weight:500}
.scf:not(.sc-list) .scf-chips button[aria-pressed=true]{background:var(--card);color:var(--fg);box-shadow:var(--shadow)}
.s4cfg .clamp{-webkit-line-clamp:3;color:var(--fg2);font-size:13.5px;margin:4px 0 0}
.s4cfg .pfoot{border-top:1px solid var(--line);margin-top:auto;padding-top:12px}
.ibadge{flex:none;display:inline-flex;align-items:center;gap:5px;font-size:12px;font-weight:600;color:var(--accent-ink);background:var(--act);border-radius:6px;padding:2px 8px}
/* UX v4, stage V4: the protocol page. Message cards (a request with its response) in accordions by first letter. */
.mrng{flex:none;font-size:13px;font-weight:700;color:var(--accent-ink);background:var(--act);border-radius:7px;padding:4px 8px}
.mgrid{display:grid;grid-template-columns:repeat(auto-fill,minmax(220px,1fr));gap:10px;margin:0 18px;padding:14px 0 18px;border-top:1px solid var(--line)}
.mcard{display:flex;flex-direction:column;gap:8px;padding:12px 14px;border:1px solid var(--line);border-radius:10px;background:var(--card)}
.mlinks{display:flex;flex-wrap:wrap;gap:6px}
.mlinks a{font-size:12.5px;font-weight:500;color:var(--accent-ink);background:var(--act);border-radius:6px;padding:2px 8px;text-decoration:none!important}
.mlinks a:hover{background:var(--accent);color:#fff}
.a4head>.muted{font-size:13.5px}
/* UX v4, stage V4: the process header (title, id and protocols in one row, the Present button at the end). */
.p4head{display:flex;flex-wrap:wrap;align-items:center;gap:8px 10px}
.p4head h1{margin:0}.p4head .ptitle{flex:0 1 auto;min-width:min(100%,280px)}.p4head .pchip{margin:0}.p4head .htag.id{font:12px/1.5 var(--mono);border:1px solid var(--line);border-radius:6px;padding:2px 8px;background:var(--card);color:var(--fg2)}
.p4head .pbtn{margin-left:auto}.p4tags{display:inline-flex;flex-wrap:wrap;align-items:center;gap:6px}
@media (min-width:861px){html.js .has-aside>article>.p4head{padding-right:230px}html.js.pin-aside .has-aside>article>.p4head{padding-right:0}}
.pmeta4{font-size:13px;margin:8px 0 4px}
/* UX v4, stage V5: the Knowledge lists. Domains, registry files and unavailable entries as accordions. */
.k5acc{margin-bottom:0;scroll-margin-top:76px}.k5acc>summary{min-height:58px}
.k5acc .a4t a{color:var(--fg);text-decoration:none}.k5acc .a4t a:hover{color:var(--accent-ink)}
.k5acc .c4wide .tbl{margin:0}
.k5acc .c4n{min-width:0}
.k5id{flex:none;font:600 12px/1.5 var(--mono);color:var(--fg2);background:var(--raise);border-radius:6px;padding:2px 7px}
.u5paid{flex:none;font-size:12px;font-weight:600;color:#B45309;background:#FDEEDC;border-radius:6px;padding:2px 8px}
html[data-theme="dark"] .u5paid{color:#FBBF24;background:rgba(245,158,11,.16)}
.u5dl{display:grid;grid-template-columns:150px minmax(0,1fr);gap:10px 18px;margin:0 18px;font-size:14px;line-height:1.55}
.u5dl dt{color:var(--fg2);font-weight:500}.u5dl dd{margin:0;color:var(--fg)}
@media (max-width:860px){.k5acc>summary{flex-wrap:wrap;padding:12px 14px;gap:6px 10px}.k5acc .c4n{width:100%;text-align:left}
  .u5dl{grid-template-columns:minmax(0,1fr);gap:2px 0;margin:0 14px}.u5dl dd{margin-bottom:8px}.k5acc .c4wide{margin:0 14px}}
/* UX v4, stage V6: the Knowledge detail pages. Info cards, file cards, document bars, the skill and file headers. */
.k6lead{margin:6px 0 0;max-width:72ch;color:var(--fg2);font-size:14.5px;line-height:1.6}
.k6cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:14px;margin:18px 0 20px}
.k6c{display:flex;flex-direction:column;gap:8px;padding:14px 16px;background:var(--card);border:1px solid var(--line);border-radius:12px;box-shadow:var(--shadow);min-width:0}
.k6c .kl{font-size:13px;font-weight:500;color:var(--fg2)}
.k6v{display:flex;flex-wrap:wrap;align-items:center;gap:6px;font-size:14px;color:var(--fg)}.k6v .a4track{flex-basis:100%;margin-top:4px}
.k6num{font-size:24px;font-weight:600;letter-spacing:-.02em;font-variant-numeric:tabular-nums}
.k6prio{font-size:12px;font-weight:700;color:var(--accent-ink);background:var(--act);border-radius:6px;padding:2px 8px}
a.k6sk{font-size:12.5px;font-weight:500;color:var(--accent-ink);background:var(--act);border-radius:6px;padding:2px 8px;text-decoration:none!important;white-space:nowrap}
a.k6sk:hover{background:var(--accent);color:#fff}
.k6sks{display:flex;flex-wrap:wrap;gap:4px;justify-content:flex-end}
.k6topics{display:flex;flex-wrap:wrap;gap:6px}
.k6topics span{font-size:13px;line-height:1.45;color:var(--fg2);background:var(--raise);border:1px solid var(--line);border-radius:7px;padding:4px 10px}
.k6foot{display:flex;flex-wrap:wrap;justify-content:space-between;gap:8px;margin-top:12px;font-size:13px;color:var(--fg2)}
.k6foot a{text-decoration:none}
.k6h{display:flex;align-items:baseline;gap:8px;border:0;padding:0;margin:26px 0 12px;font-size:17px}
.k6h .cnt,.a4head h2 .cnt{font:600 12px var(--mono);color:var(--muted);background:var(--chip);border-radius:999px;padding:1px 7px}
.k6hn{font-size:13px;font-weight:400}
.a4head .fchips{margin:0 auto 0 0}
.k6tcards{display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:10px}
.k6tcards div{position:relative;padding:12px 14px 12px 28px;background:var(--card);border:1px solid var(--line);border-radius:10px;font-size:13.5px;line-height:1.5}
.k6tcards div::before{content:"";position:absolute;left:13px;top:19px;width:6px;height:6px;border-radius:50%;background:var(--accent)}
.k6files{display:grid;grid-template-columns:repeat(auto-fill,minmax(270px,1fr));gap:10px}
a.k6file{display:flex;gap:12px;padding:12px 14px;background:var(--card);border:1px solid var(--line);border-radius:10px;color:var(--fg);text-decoration:none!important;min-width:0}
a.k6file:hover{border-color:#BFD3FB;background:var(--act)}
.k6fi{flex:none;width:30px;height:30px;border-radius:8px;display:inline-flex;align-items:center;justify-content:center;background:var(--raise);color:var(--fg2)}
.k6ft{display:flex;flex-direction:column;gap:2px;min-width:0;flex:1}.k6ft b{font-size:14px;font-weight:600;line-height:1.4}
.k6ft>span{font:12px/1.5 var(--mono);color:var(--muted);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.k6bar{display:flex;align-items:center;gap:10px;margin-top:6px}.k6bar .a4track{flex:1}.k6bar>span:last-child{font-size:12px;color:var(--muted);white-space:nowrap}
.k6docs{display:grid;grid-template-columns:repeat(auto-fill,minmax(240px,1fr));gap:12px 22px;padding:16px 18px;background:var(--card);border:1px solid var(--line);border-radius:12px;box-shadow:var(--shadow)}
.k6doc{display:flex;flex-direction:column;gap:4px;min-width:0}
.k6dh{display:flex;justify-content:space-between;gap:8px;font-size:13.5px}.k6dh a{font-weight:600;text-decoration:none}.k6dh b{font-weight:600;font-variant-numeric:tabular-nums}
.k6dt{font-size:12.5px;color:var(--muted);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.k6dl{display:flex;flex-direction:column;gap:9px}.k6dli{display:flex;flex-direction:column;gap:4px}
.k6sn{margin:-6px 0 12px;font-size:12.5px}
.k6title{display:flex;align-items:flex-start;gap:14px}.k6title h1{margin:0}
.k6big{flex:none;width:44px;height:44px;border-radius:11px;display:inline-flex;align-items:center;justify-content:center;background:var(--accent);color:#fff;margin-top:2px}
.k6three{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:14px;align-items:start}
.k6three p{margin:0;font-size:13.5px;line-height:1.6;color:var(--fg2)}
.k6nf{display:flex;flex-direction:column;gap:5px;font-size:13.5px;color:var(--fg2);padding:6px 0}.k6nf+.k6nf{border-top:1px solid var(--line)}
.k6nf>div{display:flex;flex-wrap:wrap;gap:4px}
.k6tax{display:flex;align-items:center;gap:8px;font-size:13.5px;padding:4px 0}.k6tax.sub{padding-left:18px}.k6tax a{text-decoration:none;color:var(--fg)}
.k6back{display:inline-flex;align-items:center;gap:4px;font-size:13.5px;text-decoration:none;margin-bottom:6px}.k6back svg{transform:rotate(90deg)}
.k6wrap{margin-top:4px}.k6wrap .r4aside{margin-top:0}
.k6sib{display:flex;flex-direction:column;gap:2px}
.k6sib a{display:flex;align-items:center;gap:8px;padding:6px 8px;border-radius:8px;font-size:13.5px;color:var(--fg);text-decoration:none}
.k6sib a:hover{background:var(--hover)}.k6sib a.cur{background:var(--act);color:var(--accent-ink);font-weight:500}
.k6sib a>span:nth-child(2){flex:1;min-width:0}
.k6note{margin-top:22px;font-size:13px}
article .k6sib a,article .k6toc a,article .k6back,article .k6foot a,article .k6tax a,article .k6dh a,article .k6file,article a.k6sk,article .k5acc .a4t a{text-decoration:none!important}
.k6sib a{align-items:flex-start}.k6sib .k5id{margin-top:1px}
.k6body{padding:22px 26px;background:var(--card);border:1px solid var(--line);border-radius:12px;box-shadow:var(--shadow);min-width:0;overflow-x:auto}
.k6body>h2:first-child{margin-top:0;border:0;padding:0}
.k6body h2,.k6body h3{scroll-margin-top:76px}
.k6toc{display:flex;flex-direction:column;gap:2px}.k6toc a{font-size:13.5px;padding:5px 8px;border-radius:7px;color:var(--fg2);text-decoration:none}.k6toc a:hover{background:var(--hover);color:var(--fg)}
.k6meta{display:grid;grid-template-columns:130px minmax(0,1fr);gap:8px 18px;margin:16px 0 24px;padding:16px 20px;background:var(--act);border:1px solid #BFD3FB;border-radius:12px;font-size:14px;line-height:1.5}
html[data-theme="dark"] .k6meta{border-color:var(--line2)}
.k6meta dt{color:var(--fg2)}.k6meta dd{margin:0;min-width:0;overflow-wrap:anywhere}.k6meta code{background:var(--card)}
.k6cites{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;gap:6px;font-size:13.5px}
@media (max-width:860px){.k6body{padding:16px}.k6meta{grid-template-columns:minmax(0,1fr);gap:2px}.k6meta dd{margin-bottom:8px}
  .k6sks{flex:1;justify-content:flex-start}.k6title{gap:10px}.k6big{width:36px;height:36px}
  .k5acc .a4chev{margin-left:auto}.a4head{flex-wrap:wrap}.a4head .fchips{order:3;width:100%}
  .k6cards{grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}.k6c:has(.k6tax),.k6c:has(.k6sk+.k6sk){grid-column:1/-1}}
/* UX v4, stage V7: Workspace views like the reference lists */
.kst.warn b{color:var(--gap)}.kst.ok b{color:var(--ok)}
.wstats{grid-template-columns:repeat(auto-fit,minmax(160px,1fr))}.wstats .kl{flex:1}
.ws-static .btn,.ws-card{text-decoration:none!important}.ws-static .btn{color:var(--fg)}
.ws-card b{font-size:15px}.ws-card.on{box-shadow:0 0 0 1px var(--accent),var(--shadow)}
.wsel label{display:inline-flex;align-items:center;gap:10px;font-size:13px;font-weight:500;color:var(--fg2)}
.wsel select{height:36px;border:1px solid var(--line);border-radius:8px;background:var(--card);color:var(--fg);font:14px var(--font,Inter),sans-serif;padding:0 10px;min-width:220px}
details.more-doms>summary{display:inline-flex;align-items:center;gap:6px;height:30px;padding:0 12px;border:1px solid var(--line);border-radius:999px;background:var(--card);color:var(--fg2);list-style:none}
details.more-doms>summary::-webkit-details-marker{display:none}
details.finding{box-shadow:var(--shadow)}details.finding>summary{list-style:none;min-height:30px}details.finding>summary::-webkit-details-marker{display:none}
details.finding>summary>span:last-child{font-weight:600}
.syncbar{margin:-4px 0 18px}
.dl .btn{text-decoration:none!important;color:var(--fg)}
/* review after V7: button-like links, segmented views, version tabs and card titles carry no underline */
article a.btn,article .seg a,article a.vtab,article .grid>.card>a{text-decoration:none!important}
@media (max-width:860px){.k5acc>summary .a4chev{order:3}.k5acc>summary .k6sks{order:4;flex:1 1 100%;justify-content:flex-start}}
table.wkv th{width:220px;background:var(--raise,#F8FAFC)}
@media (prefers-reduced-motion:reduce){*,*::before,*::after{animation:none!important;transition:none!important}}
"""


_KB_SKIP = {"unavailable", "unavailable_details", "confidence", "last_verified", "boundary", "from", "to", "protocols",
            "messages", "variables", "sequence", "schema_file", "protocol", "version", "kind", "artifacts"}


def _kb_text(node, limit: int = 7000) -> str:
    """Tekst do wyszukiwarki: wartości tekstowe pliku modelu bez znaczników źródeł, odwołań i metadanych."""
    out: list[str] = []

    def walk(n):
        if isinstance(n, dict):
            for k, v in n.items():
                if k not in _KB_SKIP:
                    walk(v)
        elif isinstance(n, list):
            for v in n:
                walk(v)
        elif isinstance(n, str):
            out.append(n)
    walk(node)
    return re.sub(r"\s+", " ", " ".join(out))[:limit]


_KB_PROSE = {"summary", "description", "condition", "trigger", "expected_behaviour", "impact_on_session", "text",
             "check_hint", "note", "preconditions", "failure_scenarios", "dependencies", "not_specified"}


def _kb_prose(node, limit: int = 3000) -> str:
    """Tekst do fragmentu w wynikach wyszukiwania: tylko pola opisowe, bez list aktorów, identyfikatorów i znaczników."""
    out: list[str] = []

    def walk(n, key=""):
        if isinstance(n, dict):
            for k, v in n.items():
                walk(v, k)
        elif isinstance(n, list):
            for v in n:
                walk(v, key)
        elif isinstance(n, str) and key in _KB_PROSE:
            out.append(re.sub(r"\s*\[[A-Z0-9][\w.-]*(?: [^\]]+)?\]", "", n))
    walk(node)
    return re.sub(r"\s+", " ", " ".join(out))[:limit] or str(node.get("title") or "") if isinstance(node, dict) else ""

# ───────────────────────────── Knowledge updates (F5-14) ─────────────────────────────
# A dynamic view: the server (tools/ev_web.py) renders it per request from the platform database (source sync state and
# ingest runs, `evplatform.ingest.queries`). The static page carries only the explanation; nothing is shown instead of data.

DYNAMIC_VIEWS = ("aktualizacje", "systems", "audits", "company-processes")
# Views whose id carries a key (`audit-report--<run id>`): rendered by the server per request, never embedded.
DYNAMIC_PREFIXES = ("audit-report--",)
SYNC_STATUS = {"ok": "ok", "idle": "idle", "running": "running", "failed": "failed", "needs_human": "needs a person"}


def _when(iso: str | None) -> str:
    if not iso:
        return f'<span class="muted">{L("never")}</span>'
    return f'<time datetime="{_e(iso)}">{_e(iso[:16].replace("T", " "))} UTC</time>' if "T" in iso else _e(iso)


def view_updates(state: dict | None = None, known=frozenset()) -> str:
    """`state` None: the static page (no server). Otherwise the answer of `ev_web.updates_state()`:
    {"database": "not_configured" | "error" | "ok", "summary", "sources", "changes"}."""
    head = (f'<h1>{L("Knowledge updates")}</h1><p class="muted">'
            + LH("Sync state of the registered sources and the latest changes of their documents, from the platform "
                 "database. Changes are machine-generated from section locators and hashes; a person verifies a version "
                 "before it becomes current. No document text is shown.") + "</p>")
    crumb = L("Knowledge updates")
    db = (state or {}).get("database")
    if state is None:
        return _ws_static("aktualizacje", crumb)
    if db == "not_configured":
        msg = LH("The server runs without the platform database (<code>EV_DB_URL</code> is not set). Source sync and "
                 "document changes are stored there, so there is nothing to show; the rest of the page works from files.")
        return _note(crumb, head + f'<p class="warn-box">{msg}</p>')
    if db != "ok":
        msg = L("The platform database did not answer, so the update data cannot be shown now. Try again later; the "
                "server log has the details.")
        return _note(crumb, head + f'<p class="warn-box">{_e(msg)}</p>')
    sm, sources, changes = state["summary"], state["sources"], state["changes"]

    def src_link(key: str) -> str:
        return _a_src(key) if f"zrodlo--{key}" in known else f"<code>{_e(key)}</code>"
    tiles = [(sm["enabled"], L("fetched sources"), ""), (sm["synced"], L("synced"), "", "ok" if sm["synced"] else ""),
             (sm["never_synced"], L("never synced"), ""),
             (sm["failed"], L("failed or waiting for a person"), "", "warn" if sm["failed"] else "")]
    if sm.get("manual"):
        tiles.append((sm["manual"], L("manual sources"), ""))
    if sm["running"]:
        tiles.append((sm["running"], L("running"), ""))
    if sm["pending_versions"]:
        tiles.append((sm["pending_versions"], L("versions waiting for review"), "", "warn"))
    share = 100 * sm["synced"] / sm["enabled"] if sm["enabled"] else 0
    h = [head, _wstats(tiles),
         f'<div class="syncbar"><span class="cov" title="{sm["synced"]}/{sm["enabled"]}"><i style="width:{share:.1f}%"></i></span>'
         f'<span>{sm["synced"]} {L("of")} {sm["enabled"]} {L("fetched sources synced")}</span></div>',
         f'<p>{L("Last successful sync")}: {_when(sm["last_successful_sync_at"])}'
         + (f' · {L("oldest")}: {_when(sm["oldest_successful_sync_at"])}'
            if sm["oldest_successful_sync_at"] and sm["oldest_successful_sync_at"] != sm["last_successful_sync_at"] else "")
         + "</p>",
         f'<h2>{L("Recent document changes")}</h2>']
    if changes:
        h.append(f'<div class="tbl"><table><tr><th>{L("Document")}</th><th>{L("Version")}</th>'
                 f'<th>{L("Ingested")}</th><th>{L("Sections")}</th>'
                 f'<th>{L("Added · removed · changed · renumbered")}</th>'
                 f'<th>{L("Records to re-check")}</th></tr>')
        for c in changes:
            delta = (f'{c["added"]} · {c["removed"]} · {c["changed"]} · {c["renumbered"]}' if c["compared"]
                     else "" if c["note"] else L("first version: nothing to compare"))
            recs = c["records_to_recheck"]
            rec = (f'<details><summary>{len(recs)}</summary>{"<br>".join(f"<code>{_e(r)}</code>" for r in recs[:50])}'
                   + (f'<br><span class="muted">+{len(recs) - 50}</span>' if len(recs) > 50 else "") + "</details>"
                   if recs else '<span class="muted">0</span>')
            ver = " ".join(x for x in (_e(c["version_label"] or ""), f'<span class="muted">{_e(c["version_status"] or c["status"])}</span>') if x)
            note = f'{"<br>" if delta else ""}<span class="muted">{_e(c["note"])}</span>' if c["note"] else ""
            imp = c.get("impact")
            if imp:
                note += (f'<br><span class="muted">{L("Impact")}: {imp.get("processes", 0)} {L("processes")}, '
                         f'{imp.get("requirements", 0)} {L("requirements")}, {imp.get("tests", 0)} {L("OCA tests")}</span>')
            h.append(f'<tr><td>{src_link(c["document"] or "")}</td><td>{ver}</td><td class="nw">{_when(c["finished_at"] or c["created_at"])}</td>'
                     f'<td>{_e(c["sections"] if c["sections"] is not None else "—")}</td><td>{delta}{note}</td><td>{rec}</td></tr>')
        h.append("</table></div>")
    else:
        h.append(f'<p class="muted">{L("No document has been ingested yet.")}</p>')
    h.append(f'<h2>{L("Sources")}</h2>')
    if sources:
        keys = []
        for r in sources:
            k = {"attention" if r["sync_status"] in ("failed", "needs_human") else "",
                 "synced" if r["last_successful_sync_at"] else ("never" if r["enabled"] and r["delivery"] == "fetched" else ""),
                 "disabled" if not r["enabled"] else "", "manual" if r["delivery"] == "manual" else ""} - {""}
            keys.append(k)
        h.append(_fchips("sync-sources", [("", L("All"), len(sources))] + [
            (k, L(t), sum(1 for x in keys if k in x)) for k, t in (
                ("attention", "Needs attention"), ("synced", "Synced"), ("never", "Never synced"),
                ("manual", "Manual"), ("disabled", "Disabled"))]))
        h.append(f'<div class="tbl"><table id="sync-sources"><tr><th>{L("Source")}</th><th>{L("Delivery")}</th>'
                 f'<th>{L("Status")}</th><th class="nw">{L("Last checked")}</th>'
                 f'<th class="nw">{L("Last successful sync")}</th><th class="nw">{L("Current version")}</th></tr>')
        for r, k in zip(sources, keys):
            tone = {"ok": "ok", "failed": "bad", "needs_human": "bad", "running": "run"}.get(r["sync_status"], "muted")
            st = _badge(SYNC_STATUS.get(r["sync_status"], r["sync_status"]), tone)
            off = f' {_badge(L("disabled"), "muted")}' if not r["enabled"] else ""
            pend = f'<br><span class="muted">{_n(r["pending_versions"], "version")} waiting for review</span>' if r["pending_versions"] else ""
            why = "".join(f'<br><span class="muted">{_e(_cut(x, 140))}</span>' for x in r.get("attention") or [])
            h.append(f'<tr data-f="{" ".join(sorted(k))}"><td>{src_link(r["source"])}{off}<br><span class="muted">{_e(_cut(r["name"], 70))}</span></td>'
                     f'<td>{_e(r["delivery"])}<br><span class="muted">{_e(r["update_frequency"])}</span></td><td>{st}{why}</td>'
                     f'<td class="nw">{_when(r["last_checked_at"])}</td><td class="nw">{_when(r["last_successful_sync_at"])}</td>'
                     f'<td class="nw">{_e(r["current_version"] or "—")}{pend}</td></tr>')
        h.append("</table></div>")
    else:
        h.append(f'<p class="muted">{L("No sources in the database yet (import the registry first).")}</p>')
    return _note(crumb, "".join(h))


# ───────────────────────────── Company systems and audit runs (F5-14a) ─────────────────────────────
# Dynamic views like Knowledge updates: the server renders them per request from the platform database (catalog snapshots,
# evplatform.system.queries; audit runs, evplatform.audit.worker). Structure only: no configuration values, no record
# values, no trace content.

# The four Workspace views in the static file (UX v3.2, stage U10, board Workspace): one state, "needs the platform
# server", naming the four views with the same lines as their headers. The server renders the views as before.
WS_VIEWS = (("systems", "Company systems", "server",
             "Catalog snapshots of company repositories, each pinned to a commit: components, endpoints and tables, and the "
             "dependencies between them."),
            ("company-processes", "Company processes", "flow",
             "Processes of the company library with their versions; a version is a draft until a reviewer approves it."),
            ("audits", "Audit runs", "check",
             "Audit runs of the platform, newest first; every finding is a proposal until a reviewer decides it."),
            ("aktualizacje", "Knowledge updates", "sync",
             "Sync state of the registered sources and the latest changes of their documents."))


def _ws_static(cur: str, crumb) -> str:
    cur_attr = ' aria-current="page"'
    cards = "".join(f'<a class="card ws-card{" on" if i == cur else ""}" href="#{i}"{cur_attr if i == cur else ""}>'
                    f'<b>{_ico(ic, 18)}{L(t)}</b><span class="muted">{L(x)}</span></a>' for i, t, ic, x in WS_VIEWS)
    art = (f'<div class="ws-static"><div class="ws-top">{_ico("server", 28)}<span class="bd st st-muted">{_ico("lock", 12)}{L("Server only")}</span></div>'
           f'<h1>{L("Workspace needs the platform server")}</h1>'
           + '<p class="lead">' + L("This copy of the page is a static file. Workspace holds your company's own systems, "
                                    "processes and audits, so it only works when the page is served by the platform.") + "</p>"
           + f'<div class="ws-grid">{cards}</div>'
           f'<details class="ws-admin"><summary>{L("For administrators: how to start the server")}</summary>'
           f'<p>{LH("Run <code>python3 tools/run_app.py</code> with <code>EV_DB_URL</code> set and open the page it serves.")}</p></details>'
           f'<p><a class="btn pbtn" href="#procesy">{_ico("flow", 16)}{L("Go to Reference")}</a></p></div>')
    return _note(crumb, art)


def _db_message(state: dict | None, what: str) -> str | None:
    db = (state or {}).get("database")
    if state is None:
        return LH(f"This copy of the page is a static file, so it has no {what}. They come from the platform server: run "
                  "<code>python3 tools/run_app.py</code> with <code>EV_DB_URL</code> set and open the page it serves.")
    if db == "not_configured":
        return LH(f"The server runs without the platform database (<code>EV_DB_URL</code> is not set), where the {what} "
                  "are stored; the rest of the page works from files.")
    if db != "ok":
        return _e(L("The platform database did not answer. Try again later; the server log has the details."))
    return None


DEP_TYPES = {"calls_api": "calls the API of", "references_table": "references a table of",
             "shares_table": "defines the same table as", "declares_dependency": "declares a package of"}


def view_systems(state: dict | None = None) -> str:
    """`state`: {"database", "repositories": [component_map results]} (ev_web.db_state("systems"))."""
    head = (f'<h1>{L("Company systems")}</h1><p class="muted">'
            + LH("Catalog snapshots of company repositories, each pinned to a commit: components, endpoints and tables "
                 "(structure only) and the dependencies between components. Dependencies are inferred from configuration, "
                 "migrations and build manifests: proposals with evidence, not confirmed facts. Ask "
                 "<code>ev_system_component</code> or <code>ev_system_impact</code> for the details.") + "</p>")
    crumb = L("Company systems")
    if state is None:
        return _ws_static("systems", crumb)
    msg = _db_message(state, "catalog snapshots")
    if msg:
        return _note(crumb, head + f'<p class="warn-box">{msg}</p>')
    repos = state.get("repositories") or []
    if not repos:
        return _note(crumb, head + f'<p class="muted">{LH("No repository has been imported yet "
                                                          "(<code>python -m evplatform.system.catalog import</code>).")}</p>')
    comps = [c for r in repos for c in r["components"]]
    h = [head, _wstats([(len(repos), L("repositories"), ""), (len(comps), L("components"), ""),
                       (sum(c["endpoints"] for c in comps), L("endpoints"), ""), (sum(c["tables"] for c in comps), L("tables"), ""),
                       (sum(len(r["dependencies"]) for r in repos), L("inferred dependencies"), "")])]
    if len(repos) > 1:
        h.append('<div class="jump">' + "".join(f'<a href="#sys-{_e(r["repository"])}" data-jump="sys-{_e(r["repository"])}">'
                                                f'{_e(r["repository"])}<span>{len(r["components"])}</span></a>' for r in repos) + "</div>")
    for r in repos:
        h.append(f'<h2 class="rhead" id="sys-{_e(r["repository"])}">{_e(r["repository"])} '
                 f'<span class="htag" title="{_e(L("Commit of the latest ready snapshot"))}">{_e(r["commit"][:12])}</span></h2>')
        h.append(f'<div class="tbl"><table><tr><th>{L("Component")}</th><th>{L("Language")}</th>'
                 f'<th>{L("Endpoints")}</th><th>{L("Tables")}</th><th>{L("Depends on")}</th></tr>')
        out: dict[str, list[str]] = {}
        for e in r["dependencies"]:
            out.setdefault(e["source"], []).append(f'{_e(DEP_TYPES.get(e["type"], e["type"]))} <code>{_e(e["target"])}</code>')
        for c in r["components"]:
            h.append(f'<tr><td><code>{_e(c["component"])}</code></td><td>{_badge(c["language"], "") if c["language"] else "—"}</td>'
                     f'<td>{c["endpoints"]}</td><td>{c["tables"]}</td>'
                     f'<td>{"<br>".join(out.get(c["component"], [])) or "<span class=muted>—</span>"}</td></tr>')
        h.append("</table></div>")
    return _note(crumb, "".join(h))


RUN_STATUS = {"queued": "queued", "running": "running", "awaiting_review": "awaiting review", "completed": "completed",
              "failed": "failed", "cancelled": "cancelled"}
RUN_TONE = {"queued": "muted", "running": "run", "awaiting_review": "warn", "completed": "ok", "failed": "bad",
            "cancelled": "muted"}
FINDING_TONE = {"open": "warn", "confirmed": "bad", "rejected": "muted"}


def view_audits(state: dict | None = None) -> str:
    """`state`: {"database", "runs": [worker.recent rows]} (ev_web.db_state("audits"))."""
    head = (f'<h1>{L("Audit runs")}</h1><p class="muted">'
            + LH("Audit runs of the platform, newest first. The rules are deterministic; every finding is a proposal until "
                 "a reviewer decides it, and a run is completed only by a reviewer. Runs are queued and processed by the "
                 "audit worker (<code>python -m evplatform.audit.worker</code>); this page only reads.") + "</p>")
    crumb = L("Audit runs")
    if state is None:
        return _ws_static("audits", crumb)
    msg = _db_message(state, "audit runs")
    if msg:
        return _note(crumb, head + f'<p class="warn-box">{msg}</p>')
    runs = state.get("runs") or []
    if not runs:
        return _note(crumb, head + f'<p class="muted">{L("No audit run yet.")}</p>')
    by = Counter(r["run_status"] for r in runs)
    open_f = sum((r["findings_by_status"] or {}).get("open", 0) for r in runs)
    h = [head, _wstats([(len(runs), L("runs"), ""),
                       (by["awaiting_review"], L("awaiting review"), "", "warn" if by["awaiting_review"] else ""),
                       (open_f, L("open findings"), "", "warn" if open_f else ""),
                       (by["completed"], L("completed"), "", "ok" if by["completed"] else ""),
                       (by["failed"], L("failed"), "", "warn" if by["failed"] else "")]),
         _fchips("audit-runs", [("", L("All"), len(runs))] + [(k, L(v), by[k]) for k, v in RUN_STATUS.items()]),
         f'<div class="tbl"><table id="audit-runs"><tr><th class="nw">{L("Created")}</th><th>{L("Scope")}</th><th>{L("Status")}</th>'
         f'<th>{L("Findings by review status")}</th><th>{L("Not checkable here")}</th><th>{L("Run")}</th></tr>']
    for r in runs:
        st = _badge(RUN_STATUS.get(r["run_status"], r["run_status"]), RUN_TONE.get(r["run_status"], "muted"))
        err = f'<br><span class="muted">{_e(_cut(r["error"], 140))}</span>' if r.get("error") else ""
        scope = " · ".join(_e(x) for x in (r["protocol"], r["process"], r["input"]) if x) or "—"
        counts = ", ".join(f"{_e(k)} {v}" for k, v in sorted(r["findings_by_status"].items())) or '<span class="muted">0</span>'
        sp = r.get("since_previous")
        if sp and sp.get("previous"):
            counts += (f'<br><span class="muted">{L("Since the previous run of this scope")}: </span>'
                       + (f'<span class="gap">{sp["new"]} {L("new")}</span>' if sp["new"] else f'0 {L("new")}')
                       + f', {sp["gone"]} {L("gone")}, {sp["stays"]} {L("staying")}'
                       + (f', <span class="gap">{sp["back_after_rejection"]} {L("back after a rejection")}</span>'
                          if sp.get("back_after_rejection") else ""))
        elif sp is not None:
            counts += f'<br><span class="muted">{L("First run of this scope")}</span>'
        unav = ", ".join(_e(x) for x in r.get("unavailable") or [])
        unav = (f'<a href="#niedostepne"><span class="gap">{unav}</span></a>' if unav
                else f'<span class="muted">{L("none")}</span>')
        sk = " ".join(f'<a class="skill" href="#skill--{_e(s)}"><code>{_e(s)}</code></a>' for s in r.get("skills") or [])
        h.append(f'<tr data-f="{_e(r["run_status"])}"><td class="nw">{_when(r["created_at"])}</td><td>{_e(r["audit_type"])}<br><span class="muted">{scope}</span>'
                 + (f"<br>{sk}" if sk else "") + f'</td><td>{st}{err}</td><td>{counts}</td><td>{unav}</td>'
                 f'<td class="nw"><a href="#audit-report--{_e(r["audit_run_id"])}" title="{L("Report of this run")}">'
                 f'<code>{_e(r["audit_run_id"][:8])}</code></a></td></tr>')
    h.append("</table></div>")
    return _note(crumb, "".join(h))


FINDING_STATUS = {"open": "open", "confirmed": "confirmed", "rejected": "rejected"}


def _scope_rows(scope: dict) -> str:
    """The scope of a run as table rows: the protocol, process, input name and SHA-256, options and who asked."""
    inp = scope.get("input") or {}
    rows = [("Protocol", scope.get("protocol")), ("Reference process", scope.get("process")),
            ("Input", inp.get("name")), ("Input SHA-256", inp.get("sha256")),
            ("Options", ", ".join(f"{k} {v}" for k, v in sorted((scope.get("options") or {}).items())) or None)]
    return "".join(f'<tr><th>{L(k)}</th><td>{_e(v) if k != "Input SHA-256" else f"<code>{_e(v)}</code>"}</td></tr>'
                   for k, v in rows if v)


def view_audit_report(state: dict | None, run_id: str) -> str:
    """The report of one audit run (evplatform.audit.report.build) with links to its JSON, Markdown and PDF.
    `state`: {"database", "report"} or {"database", "error": "not_found"} (ev_web.db_state("report:<id>"))."""
    crumb = [_a("audits", L("Audit runs")), _e(f"{L('Report')} {run_id[:8]}")]
    head = f'<h1>{L("Audit report")} <code>{_e(run_id[:8])}</code></h1>'
    msg = _db_message(state, "audit reports")
    if msg:
        return _note(crumb, head + f'<p class="warn-box">{msg}</p>')
    r = state.get("report")
    if not r:
        return _note(crumb, head + f'<p class="warn-box">{L("There is no audit run with this id.")}</p>')
    run, s = r["audit_run"], r["summary"]
    dl = " ".join(f'<a class="btn" download data-site-href="reports/{_e(run["id"])}.{ext}" '
                  f'href="site/reports/{_e(run["id"])}.{ext}">{L(label)}</a>'
                  for ext, label in (("json", "Download JSON"), ("md", "Download Markdown"), ("pdf", "Download PDF")))
    sc = run.get("scope") or {}
    head += ('<div class="dbmeta">' + _badge(RUN_STATUS.get(run["status"], run["status"]), RUN_TONE.get(run["status"], "muted"))
             + "".join(f'<span class="htag">{_e(x)}</span>' for x in (run["type"], sc.get("protocol"), sc.get("process")) if x)
             + "</div>")
    h = [head, '<p class="muted">'
         + LH("The report as the platform stores it: evidence is given as a reference (locator and SHA-256), never as an "
              "excerpt of a log, code or standard. Every finding is a proposal until a reviewer decides it; this page "
              "only reads.") + "</p>", f'<p class="dl">{dl}</p>']
    st = _badge(RUN_STATUS.get(run["status"], run["status"]), RUN_TONE.get(run["status"], "muted"))
    bs = s["by_status"]
    h.append(_wstats([(s["findings"], L("findings"), ""),
                     (s["awaiting_review"], L("awaiting review"), "", "warn" if s["awaiting_review"] else ""),
                     (bs.get("confirmed", 0), L("confirmed by a reviewer"), "", "warn" if bs.get("confirmed") else ""),
                     (bs.get("rejected", 0), L("rejected by a reviewer"), ""),
                     (s["proposed_tests"], L("proposed tests"), "")]))
    h.append(f'<div class="tbl"><table class="wkv"><tr><th>{L("Audit type")}</th><td><code>{_e(run["type"])}</code></td></tr>'
             f'<tr><th>{L("Status")}</th><td>{st}</td></tr>' + _scope_rows(run.get("scope") or {})
             + f'<tr><th>{L("Requested by")}</th><td>{_e(run.get("requested_by") or "—")}</td></tr>'
             f'<tr><th>{L("Started")}</th><td>{_when(run.get("started_at"))}</td></tr>'
             f'<tr><th>{L("Completed")}</th><td>{_when(run["completed_at"]) if run.get("completed_at") else
                                                 f'<span class="muted">{L("not yet")}</span>'}</td></tr></table></div>')
    if r.get("unavailable_documents"):
        h.append(f'<p class="warn-box">{L("Depends on documents the base cannot check")}: '
                 + ", ".join(_e(x) for x in r["unavailable_documents"]) + ' (<a href="#niedostepne">'
                 + L("unavailable documents") + "</a>)</p>")
    if r.get("standards_cited"):
        h.append(f'<p>{L("Standards cited")}: ' + ", ".join(f"<code>{_e(x)}</code>" for x in r["standards_cited"]) + "</p>")
    snaps = r.get("snapshots") or []
    if snaps:
        h.append(f'<p>{L("Code snapshots")}: ' + ", ".join(f'<code>{_e(x["repository"])}@{_e(str(x["commit_sha"])[:12])}</code>'
                                                    for x in snaps) + "</p>")
    cov = r.get("coverage")
    if cov:
        h.append(f'<p>{L("Requirement coverage")}: '
                 + ", ".join(f"{_e(k)} {v}" for k, v in sorted(cov["by_status"].items())) + "</p>")
    h.append(f'<h2>{L("Findings")}</h2>')
    if not r["findings"]:
        h.append(f'<p class="muted">{L("No findings.")}</p>')
    for f in r["findings"]:
        fst = _badge(FINDING_STATUS.get(f["status"], f["status"]), FINDING_TONE.get(f["status"], "muted"))
        sev = _badge(f["severity"], {"high": "bad", "critical": "bad", "medium": "warn"}.get(f["severity"], "muted"))
        ev = "".join(
            f'<tr><td>{_e(e["type"])}</td><td>{_e(e["source_ref"].get("tag") or _cut(json.dumps(e["source_ref"], sort_keys=True, ensure_ascii=False), 160))}</td>'
            f'<td><code>{_e(_cut(json.dumps(e["locator"], sort_keys=True, ensure_ascii=False), 120))}</code></td>'
            f'<td><code>{_e((e.get("excerpt_hash") or "—")[:12])}</code></td><td>{_e(e["supports_or_refutes"])}</td></tr>'
            for e in f["evidence"])
        extra = "".join(f'<li>{L("Review")} {_when(v.get("decided_at"))}: {_e(v["decision"])} '
                        f'({_e(v["reviewer"])}): {_e(v["rationale"])}</li>' for v in f["reviews"])
        extra += "".join(f'<li>{L("Proposed test")} ({_e(t["status"])}): {_e(t.get("expect") or "—")}'
                         + (f' (OCA: {_e(", ".join(t["oca_test_cases"]))})' if t.get("oca_test_cases") else "")
                         + "</li>" for t in f["proposed_tests"])
        extra += "".join(f'<li>{L("Remediation")} ({_e(m["status"])}): {_e(m["recommendation"])}</li>'
                         for m in f["remediation"])
        h.append(f'<details class="finding"><summary>{fst} {sev} <span>{_e(f["title"])}</span></summary>'
                 f'<p class="muted"><code>{_e(f["key"])}</code> · {_e(f["classification"])} · '
                 f'{L("confidence")} {_e(f["confidence"])} · {L("evidence level")} {_e(f["evidence_level"])}</p>'
                 f'<p>{_e(f["description"])}</p>'
                 f'<div class="tbl"><table><tr><th>{L("Evidence")}</th><th>{L("Reference")}</th><th>{L("Locator")}</th>'
                 f'<th>SHA-256</th><th></th></tr>{ev}</table></div>' + (f"<ul>{extra}</ul>" if extra else "") + "</details>")
    h.append(f'<h2>{L("Limitations")}</h2><ul>' + "".join(f"<li>{_e(x)}</li>" for x in r["limitations"]) + "</ul>")
    return _note(crumb, "".join(h))


PROCESS_STATUS = {"draft": "draft", "review": "in review", "approved": "approved", "retired": "retired"}


def view_company_processes(state: dict | None = None) -> str:
    """`state`: {"database", "processes": [library.overview rows]} (ev_web.db_state("company-processes"))."""
    head = (f'<h1>{L("Company processes")}</h1><p class="muted">'
            + LH("Processes of the company library with their versions. A version is a draft until a reviewer approves "
                 "it; the checks of the newest version compare it with the knowledge model (pass, fail, unknown) and "
                 "approve nothing. Ask <code>ev_process_validate</code>, <code>ev_process_automaton</code> or "
                 "<code>ev_process_compare</code> for the details.") + "</p>")
    crumb = L("Company processes")
    if state is None:
        return _ws_static("company-processes", crumb)
    msg = _db_message(state, "company processes")
    if msg:
        return _note(crumb, head + f'<p class="warn-box">{msg}</p>')
    procs = state.get("processes") or []
    if not procs:
        return _note(crumb, head + f'<p class="muted">{LH("No company process has been imported yet "
                                                          "(<code>evplatform.process.library</code>).")}</p>')
    doms = state.get("domains") or []
    approved = sum(1 for p in procs if any(v["status"] == "approved" for v in p["versions"]))
    in_review = sum(1 for p in procs for v in p["versions"] if v["status"] == "review")
    tiles = [(len(procs), L("company processes"), ""), (approved, L("with an approved version"), "", "ok" if approved else ""),
             (in_review, L("versions in review"), "", "warn" if in_review else "")]
    if doms:
        tiles.append((f'{sum(1 for dm in doms if dm["processes"])}/{len(doms)}', L("domains with a company process"), ""))
    h = [head, _wstats(tiles)]
    if doms:
        def dom_rows(rows):
            out = []
            for dm in rows:
                sk = " ".join(f'<a class="skill" href="#skill--{_e(s)}"><code>{_e(s)}</code></a>' for s in dm["skills"])
                n = dm["processes"]
                out.append(f'<tr><td><a href="#dom--{_e(dm["domain"])}">{_e(dm["domain"])} {_e(dm["name"])}</a></td>'
                           f'<td>{n if n else "<span class=muted>0</span>"}</td><td>{dm["approved"]}</td><td>{sk or "—"}</td></tr>')
            return "".join(out)
        th = (f'<tr><th>{L("Domain")}</th><th>{L("Company processes")}</th><th>{L("With an approved version")}</th>'
              f'<th>{L("Skills")}</th></tr>')
        covered, empty = [dm for dm in doms if dm["processes"]], [dm for dm in doms if not dm["processes"]]
        h.append(f'<h2>{L("Coverage per domain")}</h2>')
        if covered:
            h.append(f'<div class="tbl"><table>{th}{dom_rows(covered)}</table></div>')
        if empty:
            h.append(f'<details class="more-doms"><summary>{_n(len(empty), "domain")} {L("without a company process")}</summary>'
                     f'<div class="tbl"><table>{th}{dom_rows(empty)}</table></div></details>')
        opts = "".join(f'<option value="{_e(dm["domain"])}">{_e(dm["domain"])} {_e(dm["name"])} ({dm["processes"]})</option>'
                       for dm in doms if dm["processes"])
        h.append(f'<p class="wsel"><label>{L("Domain")} <select onchange="for(const r of this.closest(\'section\')'
                 f'.querySelectorAll(\'tr[data-dom]\'))r.hidden=!!this.value&&r.dataset.dom!==this.value">'
                 f'<option value="">{L("all")}</option>{opts}</select></label></p>')
    h.append(f'<div class="tbl"><table><tr><th>{L("Process")}</th><th>{L("Domain")}</th><th>{L("Versions")}</th>'
             f'<th>{L("Checks of the newest version")}</th></tr>')
    for p in procs:
        vers = "<br>".join(
            f'v{v["version"]} ' + _badge(PROCESS_STATUS.get(v["status"], v["status"]),
                                         {"approved": "ok", "review": "warn"}.get(v["status"], "muted"))
            + f' · {v["steps"]} {L("steps")}'
            + (f' · {_e(v["imported_by"])}' if v.get("imported_by") else "") for v in p["versions"][:10])
        val = p.get("validation")
        if val:
            sm = val["summary"]
            chk = (f'v{val["version"]}: {sm["pass"]} pass · '
                   + (f'<span class="gap">{sm["fail"]} fail</span>' if sm["fail"] else f'{sm["fail"]} fail')
                   + f' · {sm["unknown"]} unknown'
                   + (f'<br><span class="muted">{_e(", ".join(val["failed"]))}</span>' if val["failed"] else ""))
        else:
            chk = '<span class="muted">—</span>'
        team = f'<br><span class="muted">{_e(p["owner_team"])}</span>' if p.get("owner_team") else ""
        anchor = ("sub--" if p.get("domain_level") == 2 else "dom--") + p["domain"]
        dname = f' {_e(p["domain_name"])}' if p.get("domain_name") else ""
        h.append(f'<tr data-dom="{_e(p.get("domain_top") or p["domain"])}"><td><code>{_e(p["process"])}</code><br>'
                 f'{_e(p["name"])}</td><td><a href="#{_e(anchor)}">{_e(p["domain"])}{dname}</a>{team}</td>'
                 f'<td>{vers}</td><td>{chk}</td></tr>')
    h.append("</table></div>")
    return _note(crumb, "".join(h))


def _views(d: dict) -> list[tuple[str, str]]:
    """Every view of the page as (id, HTML of its <section> content), in page order; "start" is last."""
    linker = Linker({i: type("S", (), {"title": _txt(s["title"], "pl")})() for i, s in d["sources"].items()}, {})
    kb = d["kb"]
    sections = [("techniczny", view_start(d)), ("procesy", view_procesy(d)), ("akcje", view_akcje(d)), ("aktorzy", view_aktorzy(d)), ("wymagania", view_wymagania(d))]
    sections += [(f"proces--{i}", view_proces(d, i, p, linker)) for i, p in kb["processes"].items()]
    sections += [(f"akcja--{i}", view_akcja(d, i, a)) for i, a in kb["actions"].items()]
    sections += [("komunikat--" + i.replace("/", "--"), view_komunikat(d, i, m)) for i, m in kb["messages"].items()]
    sections += [(f"aktor--{a}", view_aktor(d, a)) for a in actor_ids(d)]
    sections += [(f"protokol--{x}", view_protokol(d, x)) for x in protocol_ids(d)]
    sections += [(f"wymagania--{i}", view_wymagania_temat(d, i, r)) for i, r in kb["requirements"].items()]
    sections.append(("checklist", view_checklist(d)))
    sections += [("konfiguracje", view_konfiguracje(d)), ("prezentacja", view_prezentacja(d)), ("porownaj", view_porownaj(d))]
    sections += [(compare_id(x["a"], x["b"], n), view_porownanie(d, x["a"], x["b"], n)) for x in compare_pairs(d) for n, _ in x["changed"] + x["notes"] + x["same"]]
    sections += [(f"konfiguracja--{i}", view_konfiguracja(d, i, c)) for i, c in kb["sites"].items()]
    sections += [("graf", _note(L("Graph", "Graf"), VIEW_GRAF)), ("szukaj", _note(L("Search", "Wyszukiwanie"), VIEW_SZUKAJ)),
                ("mapa", view_mapa(d)), ("zrodla", view_zrodla(d)), ("niedostepne", view_niedostepne(d)),
                ("aktualizacje", view_updates(None)), ("systems", view_systems(None)), ("audits", view_audits(None)),
                ("company-processes", view_company_processes(None))]
    for dom in d["domains"]:
        sections.append((f"dom--{dom['id']}", view_dom(d, dom)))
        sections += [(f"sub--{s['id']}", view_sub(d, dom, s)) for s in dom["subdomains"]]
    sections += [(f"skill--{n}", view_skill(d, n)) for n in d["skills"]]
    sections += [(f'plik--{f["skill"]}--{f["file"]}', view_file(d, f)) for f in d["files"]]
    sections += [(f"zrodlo--{i}", view_zrodlo(d, i, s)) for i, s in d["sources"].items()]
    sections.append(("start", view_explore(d)))   # ostatnia: widoczna domyślnie, ukrywana przez „:target ~ #start”
    return sections


def section_html(view_id: str, inner: str) -> str:
    return f'<section id="{_e(view_id)}">{inner}</section>'


# Views always embedded in the page served by the server: the first screen and the search results (search runs at once).
SHELL_VIEWS = ("szukaj", "start")


def _lens_versions(d: dict) -> list[dict]:
    """The protocol versions of the base for the lens "Your stack", with their counts of processes and messages."""
    kb, out = d["kb"], []
    for x in sorted(protocol_ids(d), key=lambda x: (not x.startswith("ocpp"), [int(n) if n.isdigit() else n for n in re.split(r"[.-]", x)])):
        n_p = sum(1 for p in kb["processes"].values() if x in _proc_protocols(p))
        n_m = sum(1 for m in kb["messages"].values() if m.get("protocol") == x)
        out.append({"id": x, "name": _proto_name(x), "family": x.partition("-")[0].upper(), "c": PROTO_VAR.get(x, ""),
                    "count": ", ".join(t for t in (_n(n_p, "process", "processes") if n_p else "",
                                                   _n(n_m, "message") if n_m else "") if t)})
    return out


def lens_html(d: dict) -> str:
    """UX v3.2, stage U4: the lens "Your stack" in the top bar. The script fills the chips and applies the choice."""
    rows, fam = [], None
    for v in _lens_versions(d):
        if v["family"] != fam:
            rows.append(("</fieldset>" if fam else "") + f'<fieldset><legend>{_e(v["family"])}</legend>')
            fam = v["family"]
        st = f' style="--c:var({v["c"]})"' if v["c"] else ""
        rows.append(f'<label class="lrow"><input type="checkbox" value="{_e(v["id"])}"><span class="pchip"{st}>{_e(v["name"])}</span>'
                    f'<span class="muted">{_e(v["count"])}</span></label>')
    rows.append("</fieldset>" if fam else "")
    return ('<div class="lens js-on"><button type="button" class="lens-btn" id="lensbtn" aria-expanded="false" aria-controls="lenspop">'
            '<span class="lens-l">Your stack</span><span class="lens-chips" id="lenschips"></span>'
            '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" '
            'stroke-linejoin="round" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg></button>'
            '<div class="lenspop" id="lenspop" role="dialog" aria-label="Your stack" hidden><b class="lens-h">Your stack</b>'
            '<p class="muted">Lists show these versions and say how many others they hide. Pages show your version first; '
            'the others stay one click away.</p>' + "".join(rows)
            + '<div class="lens-foot"><span class="muted">Kept in this browser and in the link you share.</span>'
              '<button type="button" class="linkbtn" id="lensnone">All versions</button>'
              '<button type="button" class="lens-apply" id="lensapply">Apply</button></div></div></div>')


def render(data: dict) -> str:
    """The whole page in one file (static mode: tools/open_site.py, artifact): every view is an embedded template."""
    return _page(data, _views(data))


def render_parts(data: dict) -> dict:
    """The page split for the server (tools/ev_web.py): a small shell with the first screen, the other views as HTML
    fragments loaded on demand, and the plain text of skill files for search. Rendered once per knowledge version."""
    sections = _views(data)
    views = {i: section_html(i, h) for i, h in sections if i not in DYNAMIC_VIEWS}
    keep = [(i, h) for i, h in sections if i in SHELL_VIEWS]
    shell = _page(data, keep, server={"views": [i for i, _ in sections], "dynamic": list(DYNAMIC_VIEWS),
                                       "prefixes": list(DYNAMIC_PREFIXES)})
    texts = {}
    for i, h in sections:
        if i.startswith("plik--"):
            m = re.search(r"<article>(.*?)</article>", h, re.S)       # the same text the static page searches
            texts[i[len("plik--"):]] = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", m.group(1) if m else ""))).strip()
    return {"page": _page(data, sections), "shell": shell, "views": views, "texts": texts}


def _page(d: dict, sections: list[tuple[str, str]], server: dict | None = None) -> str:
    kb = d["kb"]
    body = "\n".join(f'<template data-view="{_e(i)}">{section_html(i, h)}</template>' for i, h in sections)
    kb_protos = {"proces": lambda x: _proc_protocols(x), "akcja": _action_protocols,
                 "komunikat": lambda x: [x["protocol"]] if x.get("protocol") else [], "wymagania": lambda x: []}
    js_data = {"version": d["version"], "skills": {n: {"tags": s["tags"]} for n, s in d["skills"].items()},
               "sources": {i: {"title": _txt(s["title"], "pl"), "title_en": _txt(s["title"], "en"), "registry": s["registry"],
                                "cites": len(s["cites"]),
                                # the registry entry for the source peek (UX v3.2 U6)
                                "url": s["url"], "file": s.get("file") or "", "published": s.get("published") or "",
                                "retrieved": s.get("retrieved") or "", "licence": _txt(s["licence"], "en") if s["licence"] else "",
                                "package": s["package"] or "", "sha256": s["sha256"] or ""}
                           for i, s in d["sources"].items()},
               # bez treści plików: wyszukiwarka czyta ją z sekcji strony (te same pliki są już w HTML), co skraca stronę o ok. 1 MB
               "files": [{"skill": f["skill"], "file": f["file"], "title": _txt(f["title"], "pl"), "title_en": _txt(f["title"], "en")}
                         for f in d["files"]],
               "graph": d["graph"],
               "kb": [{"k": k, "id": i, "title": str(x.get("title") or x.get("name") or i), "text": _kb_text(x),
                       "snip": _kb_prose(x), "p": kb_protos[k](x),
                       # the same PL mark as the cards (_pl), for the command palette
                       **({"pl": 1} if _pl(str(x.get("title") or x.get("name") or i) + " " + str(x.get("summary", ""))) else {})}
                      for k, items in (("proces", kb["processes"]), ("akcja", kb["actions"]), ("komunikat", kb["messages"]),
                                       ("wymagania", kb["requirements"]))
                      for i, x in items.items()]}
    # the same query words as ev_search: stop words, short terms and the query glossary (tools/search_glossary.yaml)
    js_data["q"] = {"stop": sorted(ev_kb.STOP | ev_kb.QUESTION_STOP), "short": sorted(ev_kb.SHORT_TERMS),
                    "expand": [[k, v] for k, v in ev_kb.glossary()]}
    js_data["nav"] = {"views": SPACE_VIEWS, "prefixes": [list(x) for x in SPACE_PREFIXES],
                      "labels": {sp: label for sp, _, label, _, _ in SPACES}}
    js_data["lens"] = [{"id": v["id"], "name": v["name"], "c": v["c"]} for v in _lens_versions(d)]
    by_key = {u["key"]: u for u in d["unavailable"]}
    js_data["unav"] = {}
    for n, h in d["kb"]["unav"].items():
        u = by_key.get(h.get("nazwa")) or {}
        js_data["unav"][n] = {"name": _txt(u.get("name", n), "en"), "access": _txt(u.get("access", ""), "en"),
                              "topic": _txt(u.get("topic", ""), "en"), "paid": bool(u.get("paid")),
                              "no_purchase": bool(u.get("no_purchase")), "cited_by": [_txt(x, "en") for x in u.get("cited_by") or []],
                              "links": [{"t": x.get("title") or x.get("name"), "u": x["url"]} for x in (u.get("links") or []) + (u.get("publishers") or [])]}
    js_data["ico"] = {k: _ico(k, 18) for k in ("flow", "bolt", "code", "check", "book", "file", "search", "sync", "alert", "prev", "next", "close")}
    if server:
        js_data["server"] = server
    blob = json.dumps(js_data, ensure_ascii=False).replace("</", "<\\/")
    return (PAGE.replace("__CSS__", font_css() + CSS).replace("__TREE__", tree(d)).replace("__BODY__", body).replace("__DATA__", blob)
            .replace("__VERT__", _e(f'knowledge {d["version"]} · taxonomy {d["taxonomy_version"]} · view only'))
            .replace("__VER__", L(f'knowledge {d["version"]} · taxonomy {d["taxonomy_version"]} · view only',
                                  f'wiedza {d["version"]} · taksonomia {d["taxonomy_version"]} · tylko podgląd'))
            .replace("__GRAPH__", GRAPH_JS + ISO_JS + PRES_JS).replace("__BNAV__", BNAV).replace("__RAIL__", RAIL).replace("__LENS__", lens_html(d)))


# The rail on wide screens: the four spaces with their names (UX v3.2, stage U2) and, at the bottom, the button that
# hides or shows the context panel. On phones the bottom bar (BNAV) has the same spaces and a button for the panel.
RAIL = ('<nav class="rail js-on" aria-label="Spaces">'
        '<a class="rail-logo" href="#start" title="EV Intelligence" aria-label="EV Intelligence: Explore">'
        '<svg aria-hidden="true" width="22" height="22" viewBox="0 0 24 24" fill="currentColor">'
        '<path d="M13 2.5 5 13.5h5.5L9.5 21.5 19 10h-5.8z"/></svg></a>'
        + "".join(f'<a class="ri" href="#{first}" data-space="{sp}" title="{_e(about)}">{_ico(icon, 21)}<span class="rl">{label}</span></a>'
                  for sp, icon, label, first, about in SPACES)
        + '<button type="button" class="ri ri-more" id="ctxbtn" aria-expanded="false" aria-controls="tree-panel" '
          f'aria-label="Sections of this space">{_ico("menu", 21)}<span class="rl">Sections</span></button></nav>')

BNAV = ('<nav class="bnav" aria-label="Spaces">'
        + "".join(f'<a href="#{first}" data-space="{sp}">{_ico(icon, 22)}<span>{label}</span></a>'
                  for sp, icon, label, first, _ in SPACES)
        + f'<button type="button" class="js-on" id="bmenu" aria-expanded="false" aria-controls="tree-panel">{_ico("menu", 22)}<span>Sections</span></button></nav>')


# Site configuration pictures: delegated handlers on <main>, so they work for views loaded later from the server.
ISO_JS = r"""
const ISO_SEL='.iso svg [data-kit],.iso-mk';
function isoKey(el){return el.dataset.key||el.dataset.equipment||('kit:'+el.dataset.kit)}
function isoHot(sec,k){const svg=sec&&sec.querySelector('.iso svg');if(svg){svg.classList.toggle('focus',!!k);
  svg.querySelectorAll('[data-kit],.iso-mk').forEach(g=>g.classList.toggle('hot',!!k&&isoKey(g)===k))}
  if(sec)sec.querySelectorAll('.iso-list li').forEach(li=>li.classList.toggle('hot',!!k&&li.dataset.key===k))}
function isoPick(sec,k){if(!sec)return;let shown=null;
  sec.querySelectorAll('.iso-entry').forEach(p=>{p.hidden=p.dataset.key!==k;if(!p.hidden)shown=p});
  sec.querySelectorAll(ISO_SEL).forEach(g=>g.classList.toggle('sel',!!shown&&isoKey(g)===k));
  sec.querySelectorAll('.iso-mk,.iso-list li').forEach(el=>el.setAttribute('aria-pressed',String(!!shown&&isoKey(el)===k)));
  sec.querySelectorAll('.iso-list li').forEach(li=>li.classList.toggle('sel',!!shown&&li.dataset.key===k));
  if(shown&&NARROW)shown.scrollIntoView({block:'nearest'})}
// Arrow keys move between the numbered objects; focus stays on the drawing or on the list, whichever had it.
function isoStep(t,dir){const sec=t.closest('section'),inMk=t.classList.contains('iso-mk');
  const all=[...sec.querySelectorAll(inMk?'.iso-mk':'.iso-list li')].sort((a,b)=>a.dataset.n-b.dataset.n);
  if(!all.length)return;let i=all.indexOf(t);i=dir==='home'?0:dir==='end'?all.length-1:(i+dir+all.length)%all.length;
  const n=all[i];n.focus();isoPick(sec,isoKey(n));isoHot(sec,null)}
function isoTip(sec,el,ev){const tip=sec.querySelector('.iso-tip');if(!tip)return;
  if(!el){tip.hidden=true;return}const p=sec.querySelector('.iso-entry[data-key="'+CSS.escape(isoKey(el))+'"]');
  if(!p){tip.hidden=true;return}tip.textContent=(el.dataset.n?el.dataset.n+'. ':'')+p.dataset.name;tip.hidden=false;
  const r=sec.querySelector('.iso-stage').getBoundingClientRect();tip.style.left=(ev.clientX-r.left)+'px';tip.style.top=(ev.clientY-r.top)+'px'}
MAIN.addEventListener('mouseover',e=>{const t=e.target.closest(ISO_SEL+',.iso-list li');if(!t)return;const sec=t.closest('section');
  isoHot(sec,isoKey(t));if(t.closest('svg'))isoTip(sec,t,e)});
MAIN.addEventListener('mousemove',e=>{const t=e.target.closest(ISO_SEL);if(t)isoTip(t.closest('section'),t,e)});
MAIN.addEventListener('mouseout',e=>{const t=e.target.closest(ISO_SEL+',.iso-list li');if(!t||(e.relatedTarget&&t.contains(e.relatedTarget)))return;
  const sec=t.closest('section');isoHot(sec,null);isoTip(sec,null)});
MAIN.addEventListener('click',e=>{const b=e.target.closest('.iso-back');if(b){isoPick(b.closest('section'),null);return}
  const t=e.target.closest(ISO_SEL+',.iso-list li');if(t){isoPick(t.closest('section'),isoKey(t));return}
  if(e.target.closest('.iso svg'))isoPick(e.target.closest('section'),null)});
MAIN.addEventListener('keydown',e=>{const t=e.target.closest('.iso-list li,.iso-mk');if(!t)return;
  if(e.key==='Enter'||e.key===' '){e.preventDefault();isoPick(t.closest('section'),isoKey(t));return}
  if(e.key==='Escape'){isoPick(t.closest('section'),null);return}
  const dir={ArrowDown:1,ArrowRight:1,ArrowUp:-1,ArrowLeft:-1,Home:'home',End:'end'}[e.key];
  if(dir!==undefined){e.preventDefault();isoStep(t,dir)}});
// Filter of the site configurations (UX v3.2, stage U11): one state for every list, so it follows the reader between pages.
const SCF={q:'',f:'all'};
function scfApply(root){if(!root)return;const q=SCF.q.trim().toLowerCase();let n=0;const items=root.querySelectorAll('[data-scf-item]');
  items.forEach(it=>{const ok=(SCF.f==='all'||it.dataset.ill==='1')&&(!q||it.dataset.text.includes(q));it.hidden=!ok;if(ok)n++});
  const inp=root.querySelector('.scf-q');if(inp&&inp.value!==SCF.q)inp.value=SCF.q;
  root.querySelectorAll('[data-scf-f]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.scfF===SCF.f)));
  const c=root.querySelector('.scf-n');if(c)c.textContent=n+' of '+items.length+' shown';
  const none=root.querySelector('.scf-none');if(none)none.hidden=n>0}
MAIN.addEventListener('input',e=>{const q=e.target.closest('.scf-q');if(!q)return;SCF.q=q.value;scfApply(q.closest('[data-scf]'))});
MAIN.addEventListener('click',e=>{const b=e.target.closest('[data-scf-f],.scf-clear');if(!b)return;const root=b.closest('[data-scf]');
  if(b.classList.contains('scf-clear')){SCF.q='';SCF.f='all';const q=root.querySelector('.scf-q');if(q)q.value=''}else SCF.f=b.dataset.scfF;
  scfApply(root)});
"""


# Step-by-step process presentation: delegated handlers on <main>, like ISO_JS; state in PR.
PRES_JS = r"""
const PR={sec:null,p:null,seq:[],i:-1,timer:null,raf:null,want:null,wantV:null,wantI:null};
function prQ(sel){return PR.sec?PR.sec.querySelector(sel):null}
function prAll(sel){return PR.sec?[...PR.sec.querySelectorAll(sel)]:[]}
function prHi(list){const svg=prQ('.pr-stage svg');if(!svg)return;svg.classList.toggle('focus',list.length>0);
  svg.querySelectorAll('[data-actor]').forEach(g=>g.classList.toggle('on',list.includes(g.dataset.actor)))}
function prClear(){const f=prQ('.pr-flow');if(f)f.innerHTML='';if(PR.raf)cancelAnimationFrame(PR.raf);PR.raf=null}
function prAnchors(){const o={};(prQ('.pr-stage').dataset.anchors||'').split(' ').forEach(t=>{const[a,xy]=t.split(':');if(xy)o[a]=xy.split(',').map(Number)});return o}
function prFlow(from,to){prClear();const A=prAnchors(),a=A[from],b=A[to],f=prQ('.pr-flow'),NS='http://www.w3.org/2000/svg';if(!a||!b||!f)return;
  if(from===to){const c=document.createElementNS(NS,'circle');c.setAttribute('cx',a[0]);c.setAttribute('cy',a[1]);c.setAttribute('r',30);c.setAttribute('class','ring');f.appendChild(c);return}
  const ax=a[0],ay=a[1]-14,bx=b[0],by=b[1]-14,mx=(ax+bx)/2,my=Math.min(ay,by)-40-Math.abs(ax-bx)*.12;
  const p=document.createElementNS(NS,'path');p.setAttribute('d','M'+ax+','+ay+' Q'+mx+','+my+' '+bx+','+by);
  const dot=document.createElementNS(NS,'circle');dot.setAttribute('r',7);dot.setAttribute('class','dot');f.append(p,dot);
  const len=p.getTotalLength();let t0=null;const still=matchMedia('(prefers-reduced-motion:reduce)').matches;
  const step=t=>{t0=t0??t;const k=still?1:((t-t0)%1600)/1600,pt=p.getPointAtLength(len*k);dot.setAttribute('cx',pt.x);dot.setAttribute('cy',pt.y);
    if(!still)PR.raf=requestAnimationFrame(step)};PR.raf=requestAnimationFrame(step)}
function prStop(){if(PR.timer)clearInterval(PR.timer);PR.timer=null;const b=prQ('.pr-play');if(b){b.textContent=T('Play','');b.setAttribute('aria-pressed','false')}}
function prSet(pid,vid){const P=prQ('.pr-p[data-pid="'+CSS.escape(pid)+'"]');if(!P)return;PR.p=P;prQ('.pr-proc').value=pid;
  prAll('.pr-p,.pr-a').forEach(x=>x.hidden=x!==P);
  const vs=[...P.querySelectorAll('.pr-v')],sel=prQ('.pr-var');
  sel.innerHTML='';vs.forEach(v=>sel.add(new Option(v.dataset.title,v.dataset.vid)));sel.add(new Option(P.dataset.allTitle,'all'));
  prVar(vid||(vs[0]?vs[0].dataset.vid:'all'))}
function prVar(vid){const P=PR.p,v=P.querySelector('.pr-v[data-vid="'+CSS.escape(vid)+'"]');
  P.querySelectorAll('.pr-v').forEach(x=>x.hidden=x!==v);PR.seq=((v?v.dataset.seq:P.dataset.all)||'').split(' ').filter(Boolean);
  prQ('.pr-var').value=v?vid:'all';P.querySelector('.pr-n').textContent=PR.seq.length+' '+T('steps','');PR.i=-1;prStop();prRender()}
function prRender(){const n=PR.seq.length,P=PR.p;
  prQ('.pr-dots').innerHTML=PR.seq.map((_,k)=>'<button type="button" data-k="'+k+'" class="'+(k===PR.i?'on':k<PR.i?'done':'')+'" aria-label="'+T('Step','')+' '+(k+1)+'"'+(k===PR.i?' aria-current="step"':'')+'></button>').join('');
  prQ('.pr-prev').disabled=PR.i<0;const nx=prQ('.pr-next');nx.disabled=PR.i>=n-1;nx.innerHTML=(PR.i<0?T('Start',''):T('Next step',''))+' &rarr;';
  const ex=prQ('.pr-exit');if(ex){ex.href='#proces--'+P.dataset.pid;ex.querySelector('span').textContent=PR.i<0?T('Exit to the process',''):T('Exit to the process at step','')+' '+(PR.i+1)}
  const hn=prQ('.pr-hint b');if(hn)hn.textContent=PR.i<0?T('Overview',''):T('Step','')+' '+(PR.i+1)+' '+T('of','')+' '+n;
  P.hidden=false;prAll('.pr-a').forEach(x=>x.hidden=true);
  P.querySelectorAll('.pr-st').forEach(x=>x.hidden=true);P.querySelector('.pr-ov').hidden=PR.i>=0;
  if(PR.i<0){prClear();prHi((P.dataset.actors||'').split(' ').filter(Boolean));return}
  const st=P.querySelector('.pr-st[data-sid="'+CSS.escape(PR.seq[PR.i])+'"]');if(!st)return;st.hidden=false;
  st.querySelector('.pr-count').textContent=T('Step','')+' '+(PR.i+1)+' '+T('of','')+' '+n;
  prHi([st.dataset.from,st.dataset.to]);prFlow(st.dataset.from,st.dataset.to)}
function prGo(k){PR.i=Math.max(-1,Math.min(PR.seq.length-1,k));prRender()}
function prPlay(){if(PR.timer)return prStop();const b=prQ('.pr-play');b.textContent=T('Pause','');b.setAttribute('aria-pressed','true');
  if(PR.i>=PR.seq.length-1)PR.i=-1;PR.timer=setInterval(()=>{if(PR.i>=PR.seq.length-1)prStop();else prGo(PR.i+1)},4500);prGo(PR.i+1)}
function prActor(a){prStop();prClear();prHi([a]);const box=prQ('.pr-a[data-actor="'+CSS.escape(a)+'"]');if(!box)return;
  prAll('.pr-p,.pr-a').forEach(x=>x.hidden=x!==box);if(NARROW)box.scrollIntoView({block:'nearest'})}
function prInit(sec){const want=PR.want,wv=PR.wantV,wi=PR.wantI;PR.want=PR.wantV=PR.wantI=null;const fresh=PR.sec!==sec;PR.sec=sec;
  if(want){prSet(want,wv||undefined);if(wi!=null)prGo(wi)}else if(fresh||!PR.p)prSet(PR.p&&fresh?PR.p.dataset.pid:prQ('.pr-proc').value)}
document.addEventListener('click',e=>{const a=e.target.closest('a[data-pres]');if(a){PR.want=a.dataset.pres;
  if(a.classList.contains('pbtn')){PR.wantV=a.dataset.presV||null;PR.wantI=0}}
  const x=e.target.closest('.pr-exit');if(x&&PR.p)PW.want={pid:PR.p.dataset.pid,vid:prQ('.pr-var').value,sid:PR.i>=0?PR.seq[PR.i]:null}});
MAIN.addEventListener('change',e=>{if(!PR.sec||!PR.sec.contains(e.target))return;
  if(e.target.matches('.pr-proc'))prSet(e.target.value);else if(e.target.matches('.pr-var'))prVar(e.target.value)});
MAIN.addEventListener('click',e=>{if(!PR.sec||!PR.sec.contains(e.target))return;const t=e.target;
  if(t.closest('.pr-prev')){prStop();prGo(PR.i-1)}else if(t.closest('.pr-next')){prStop();prGo(PR.i+1)}
  else if(t.closest('.pr-play'))prPlay();else if(t.closest('.pr-dots button')){prStop();prGo(+t.closest('button').dataset.k)}
  else if(t.closest('.pr-go'))prSet(t.closest('.pr-go').dataset.pid);else if(t.closest('.pr-back'))prRender();
  else{const g=t.closest('.pr-stage [data-actor]');if(g)prActor(g.dataset.actor)}});
document.addEventListener('keydown',e=>{if(!PR.sec||PR.sec.hidden||curId()!=='prezentacja')return;const t=e.target;
  if(t.isContentEditable||/^(INPUT|TEXTAREA|SELECT|BUTTON|A)$/.test(t.tagName)&&e.key===' ')return;if(/^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName))return;
  if(e.key==='ArrowRight'){prStop();prGo(PR.i+1)}else if(e.key==='ArrowLeft'){prStop();prGo(PR.i-1)}
  else if(e.key===' '){e.preventDefault();prPlay()}
  else if(e.key==='Escape'&&!document.querySelector('dialog[open]')){const x=prQ('.pr-exit');if(x){prStop();x.click()}}});
"""


GRAPH_JS = r"""function initGraf(){
  if(NARROW&&!G.leg){G.leg=1;document.getElementById('glegwrap').open=false}   // na telefonie legenda zwinięta
  const cv=document.getElementById('gc'),ctx=cv.getContext('2d'),css=getComputedStyle(document.documentElement),col=v=>css.getPropertyValue(v).trim();
  const PAL=['#1f77b4','#d62728','#2ca02c','#9467bd','#ff7f0e','#17becf','#8c564b','#e377c2','#bcbd22','#7f7f7f','#393b79','#637939'];
  const regs=[...new Set(Object.values(D.sources).map(s=>s.registry))].sort(),rc=r=>PAL[regs.indexOf(r)%PAL.length];
  $('#glegend').innerHTML=regs.map(r=>`<span class="pill"><span style="color:${rc(r)}">●</span> ${esc(r)}</span>`).join(' ')+' <span class="pill"><span style="color:'+col('--accent')+'">●</span> skill</span>';
  let nodes,links,byId;const R=320;
  function build(){
    const min=Math.max(1,+$('#gmin').value||1),ss=$('#gss').checked,keep=new Set();
    links=D.graph.skill_doc.filter(l=>l[2]>=min).map(([a,b,n])=>({a:'s:'+a,b:'d:'+b,n,t:'sd'}));
    if(ss)links=links.concat(D.graph.skill_skill.map(([a,b,n])=>({a:'s:'+a,b:'s:'+b,n,t:'ss'})));
    links.forEach(l=>{keep.add(l.a);keep.add(l.b)});Object.keys(D.skills).forEach(s=>keep.add('s:'+s));
    const old=byId||{};byId={};nodes=[];
    for(const id of keep){const sk=id.startsWith('s:'),key=id.slice(2),o=old[id];
      const w=sk?D.skills[key].tags:D.sources[key].cites.length;
      const n={id,key,sk,label:sk&&cv.clientWidth<600?key.replace(/^ev-/,'').replace(/-expert$/,''):key,r:sk?9+Math.sqrt(w)/2.2:3+Math.sqrt(w)/1.6,color:sk?col('--accent'):rc(D.sources[key].registry),
        x:o?o.x:(Math.random()-.5)*600,y:o?o.y:(Math.random()-.5)*600,vx:0,vy:0};nodes.push(n);byId[id]=n}
    links.forEach(l=>{l.s=byId[l.a];l.d=byId[l.b]});
    const sks=nodes.filter(n=>n.sk).sort((a,b)=>a.key.localeCompare(b.key));
    sks.forEach((n,i)=>{const a=2*Math.PI*i/sks.length-Math.PI/2;n.fx=R*Math.cos(a);n.fy=R*Math.sin(a);if(!old[n.id]){n.x=n.fx;n.y=n.fy}});
    {const a=nodes.filter(n=>n.sk).length,b=nodes.filter(n=>!n.sk).length;$('#ginfo').textContent=T(`${a} skills · ${b} documents · ${links.length} edges`,`${a} skilli · ${b} dokumentów · ${links.length} krawędzi`)}
    alpha=1}
  let alpha=1,view={x:0,y:0,k:1},hover=null,drag=null,moved=false,raf;
  function tick(){
    const N=nodes.length;
    for(let i=0;i<N;i++)for(let j=i+1;j<N;j++){const a=nodes[i],b=nodes[j];let dx=b.x-a.x,dy=b.y-a.y,d2=dx*dx+dy*dy+.01;
      const f=(a.sk&&b.sk?9000:a.sk||b.sk?1800:500)/d2,d=Math.sqrt(d2);dx/=d;dy/=d;a.vx-=f*dx;a.vy-=f*dy;b.vx+=f*dx;b.vy+=f*dy}
    for(const l of links){const a=l.s,b=l.d;let dx=b.x-a.x,dy=b.y-a.y,d=Math.sqrt(dx*dx+dy*dy)+.01;
      const want=l.t==='ss'?260:120,k=(l.t==='ss'?.004:.012)*Math.min(3,1+Math.log(l.n));const f=(d-want)*k;a.vx+=f*dx/d;a.vy+=f*dy/d;b.vx-=f*dx/d;b.vy-=f*dy/d}
    for(const n of nodes){if(n===drag)continue;if(n.sk){n.x+=(n.fx-n.x)*.2;n.y+=(n.fy-n.y)*.2;n.vx=n.vy=0;continue}
      n.vx-=n.x*.002;n.vy-=n.y*.002;n.x+=n.vx*alpha;n.y+=n.vy*alpha;n.vx*=.6;n.vy*=.6;
      const dd=Math.hypot(n.x,n.y),lim=R+40;if(dd>lim){n.x*=lim/dd;n.y*=lim/dd}}   // dokument nie ucieka poza okrąg skilli
    alpha=Math.max(.02,alpha*.985)}
  function draw(){
    const dpr=devicePixelRatio||1,w=cv.clientWidth,h=cv.clientHeight;if(cv.width!==w*dpr){cv.width=w*dpr;cv.height=h*dpr}
    ctx.setTransform(dpr,0,0,dpr,0,0);ctx.clearRect(0,0,w,h);ctx.translate(w/2+view.x,h/2+view.y);ctx.scale(view.k,view.k);
    const nb=new Set();if(hover){nb.add(hover);links.forEach(l=>{if(l.s===hover)nb.add(l.d);if(l.d===hover)nb.add(l.s)})}
    for(const l of links){const on=!hover||l.s===hover||l.d===hover;ctx.globalAlpha=on?(hover?.8:.22):.05;ctx.strokeStyle=l.t==='ss'?col('--muted'):l.d.color;
      ctx.lineWidth=(l.t==='ss'?1:Math.min(5,.6+Math.log(1+l.n)))/view.k;ctx.setLineDash(l.t==='ss'?[6/view.k,4/view.k]:[]);ctx.beginPath();ctx.moveTo(l.s.x,l.s.y);ctx.lineTo(l.d.x,l.d.y);ctx.stroke()}
    ctx.setLineDash([]);
    for(const n of nodes){ctx.globalAlpha=!hover||nb.has(n)?1:.15;ctx.fillStyle=n.color;ctx.beginPath();ctx.arc(n.x,n.y,n.r,0,7);ctx.fill();
      if(n.sk||nb.has(n)&&hover||view.k>1.6){ctx.font=`${n.sk?'600 ':''}${(n.sk?13:11)/view.k}px system-ui`;const tw=ctx.measureText(n.label).width,left=n.sk&&n.x<0,vert=n.sk&&Math.abs(n.fx)<R*.2;
        const tx=vert?n.x-tw/2:left?n.x-n.r-4/view.k-tw:n.x+n.r+4/view.k,
          ty=vert?(n.y<0?n.y-n.r-6/view.k:n.y+n.r+14/view.k):n.y+4/view.k;ctx.lineWidth=3/view.k;ctx.strokeStyle=col('--card');ctx.strokeText(n.label,tx,ty);ctx.fillStyle=col('--fg');ctx.fillText(n.label,tx,ty)}}
    ctx.globalAlpha=1;
    if(hover){const t=hover.sk?T(`${hover.key}: ${D.skills[hover.key].tags} tags`,`${hover.key}: ${D.skills[hover.key].tags} znaczników`):T(`${hover.key}: ${D.sources[hover.key].title_en} · ${D.sources[hover.key].cites.length} citations`,`${hover.key}: ${D.sources[hover.key].title} · ${D.sources[hover.key].cites.length} cytowań`);
      ctx.setTransform(dpr,0,0,dpr,0,0);ctx.font='12px system-ui';const tw=ctx.measureText(t).width;ctx.fillStyle=col('--bg');ctx.fillRect(8,8,Math.min(tw+12,w-16),22);ctx.fillStyle=col('--fg');ctx.fillText(t,14,23)}}
  function loop(){tick();draw();raf=requestAnimationFrame(loop)}
  const pt=e=>{const r=cv.getBoundingClientRect();return{x:(e.clientX-r.left-cv.clientWidth/2-view.x)/view.k,y:(e.clientY-r.top-cv.clientHeight/2-view.y)/view.k}};
  const at=p=>{let best=null,bd=1e9;for(const n of nodes){const d=Math.hypot(n.x-p.x,n.y-p.y);if(d<n.r+4/view.k&&d<bd){best=n;bd=d}}return best};
  let pan=null;
  cv.onpointerdown=e=>{cv.setPointerCapture(e.pointerId);moved=false;const n=at(pt(e));if(n){drag=n}else pan={x:e.clientX-view.x,y:e.clientY-view.y}};
  cv.onpointermove=e=>{const p=pt(e);if(drag){drag.x=p.x;drag.y=p.y;moved=true;alpha=Math.max(alpha,.3)}else if(pan){view.x=e.clientX-pan.x;view.y=e.clientY-pan.y;moved=true}else{hover=at(p);cv.style.cursor=hover?'pointer':'grab'}};
  cv.onpointerup=e=>{if(drag&&drag.sk&&moved){drag.fx=drag.x;drag.fy=drag.y}if(drag&&!moved)location.hash=drag.sk?'#skill--'+drag.key:'#zrodlo--'+drag.key;drag=null;pan=null};
  cv.onwheel=e=>{e.preventDefault();const k=Math.min(6,Math.max(.2,view.k*(e.deltaY<0?1.12:1/1.12)));view.k=k};
  {const W=cv.clientWidth,lw=W<600?115:230;view.k=Math.max(.15,Math.min(1,cv.clientHeight/(2*R+140),(W-2*lw)/(2*R)))}   // miejsce na etykiety po bokach
  $('#gss').onchange=build;$('#gmin').onchange=build;build();loop();G.stop=()=>{cancelAnimationFrame(raf);G.stop=null}}
"""

PAGE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>EV Intelligence</title><style>__CSS__</style>
<script>document.documentElement.classList.add('js');try{const t=localStorage.getItem('ev-theme');if(t==='dark'||(!t&&matchMedia('(prefers-color-scheme: dark)').matches))document.documentElement.dataset.theme='dark'}catch(e){}</script></head><body>
<a class="skip" href="#start">Skip to content</a>
<div class="shell">
__RAIL__
<details class="treewrap sidebar" id="tree-panel" open><summary>Sections</summary>
<a class="brand" href="#start" title="Start"><span class="brand-mark" aria-hidden="true"><svg aria-hidden="true" width="22" height="22" viewBox="0 0 24 24" fill="currentColor"><path d="M13 2.5 5 13.5h5.5L9.5 21.5 19 10h-5.8z"/></svg></span>
<span class="brand-text"><strong>EV Intelligence</strong><span title="__VERT__">__VER__</span></span></a>
__TREE__</details>
<main>
<header class="topbar"><span class="crumbs" id="crumbs"></span>
<form class="top-search js-on" role="search" onsubmit="return false"><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><path d="M4 11a7 7 0 1 0 14 0a7 7 0 1 0 -14 0"/><path d="m20 20-3.5-3.5"/></svg>
<input type="search" id="q" placeholder="Search the content…" autocomplete="off" aria-label="Search"><kbd class="kbd" id="qkbd" title="Press / or Ctrl+K to search">Ctrl K</kbd></form>
__LENS__
<button type="button" class="theme-btn js-on" id="theme" aria-pressed="false" title="Light / dark theme"><svg class="ico-moon" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M20 14.5A8 8 0 1 1 9.5 4a6.5 6.5 0 0 0 10.5 10.5z"/></svg><svg class="ico-sun" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/></svg><span id="theme-label">Dark</span></button>
<a class="sync" id="sync" href="#aktualizacje" hidden><span class="dot" aria-hidden="true"></span><span id="sync-text"></span></a></header>
<noscript><p class="nojs warn-box">This knowledge browser needs JavaScript. Open it in a regular browser with scripts enabled.</p></noscript>
__BODY__
</main></div>
__BNAV__
<dialog class="pal" id="pal" aria-label="Search and jump"><div class="pal-top">
<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><path d="M4 11a7 7 0 1 0 14 0a7 7 0 1 0 -14 0"/><path d="m20 20-3.5-3.5"/></svg>
<input type="text" id="palq" role="combobox" aria-expanded="true" aria-controls="pallist" aria-autocomplete="list" autocomplete="off" spellcheck="false" placeholder="Search or type an ID" aria-label="Search and jump"><span class="pal-stack" id="palstack"></span><button type="button" class="linkbtn pal-x" id="palx">Close</button></div>
<div class="pal-f" id="palf" role="group" aria-label="Filter by type"></div>
<div class="pal-list" id="pallist" role="listbox" aria-label="Results"></div>
<div class="pal-foot"><span><kbd>↑</kbd><kbd>↓</kbd> move</span><span><kbd>Enter</kbd> open</span><span><kbd>Tab</kbd> filter by type</span><span><kbd>Shift</kbd><kbd>Enter</kbd> peek a source</span><span><kbd>Esc</kbd> close</span><span><kbd>?</kbd> all shortcuts</span>
<span class="pal-hint">Type an ID such as <code>unlock-connector</code> or <code>201-P2</code> to jump to it</span></div></dialog>
<dialog class="peek" id="peek" aria-labelledby="peekh"><div class="peek-bar"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 5h7v15H4z"/><path d="M13 5h7v15h-7z"/></svg>
<b id="peekh">Source</b><span class="peek-esc">Esc to close</span><button type="button" class="peek-x" id="peekx" aria-label="Close"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><path d="M6 6l12 12"/><path d="M18 6 6 18"/></svg></button></div>
<div class="peek-body" id="peekb"></div></dialog>
<dialog class="keys" id="keys" aria-labelledby="keysh"><div class="peek-bar"><b id="keysh">Keyboard shortcuts</b><span class="peek-esc">Esc to close</span><button type="button" class="peek-x" id="keysx" aria-label="Close"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><path d="M6 6l12 12"/><path d="M18 6 6 18"/></svg></button></div><table class="keys-t"><tbody><tr><td>Search and jump</td><td><kbd>Ctrl</kbd><kbd>K</kbd></td></tr><tr><td>Filter the list on this page (search when there is none)</td><td><kbd>/</kbd></td></tr><tr><td>Previous and next version tab or scenario</td><td><kbd>[</kbd><kbd>]</kbd></td></tr><tr><td>Next and previous step</td><td><kbd>J</kbd><kbd>K</kbd></td></tr><tr><td>Move between objects, tabs and steps in a list</td><td><kbd>←</kbd><kbd>→</kbd><kbd>↑</kbd><kbd>↓</kbd></td></tr><tr><td>Peek a source (on a clause tag)</td><td><kbd>Shift</kbd><kbd>Enter</kbd></td></tr><tr><td>Close a panel</td><td><kbd>Esc</kbd></td></tr><tr><td>Show this list</td><td><kbd>?</kbd></td></tr></tbody></table><p class="keys-n">Shortcuts with one key work when the cursor is not in a text field.</p></dialog>
<script id="data" type="application/json">__DATA__</script>
<script>
const D=JSON.parse(document.getElementById('data').textContent);
const T=(en,pl)=>en;
const $=s=>document.querySelector(s),esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
D.sources=Object.fromEntries(Object.entries(D.sources).map(([k,v])=>[k,Object.assign({},v,{cites:{length:v.cites}})]));
const MAIN=document.querySelector('main');
// Views: a static file embeds every view as <template data-view>. A page served by the server (D.server) embeds only the
// first screen and loads the other views from /site/views/<id> when they are first opened; dynamic views (Knowledge
// updates) are loaded again on every visit, because the server renders them from the database.
const SRV=D.server||null,BASE=location.pathname.replace(/\/(index\.html|site\/?)?$/,'')+'/site/';
const VIEWS=new Set(SRV?SRV.views:[]),DYN=new Set(SRV?SRV.dynamic:[]),PFX=SRV&&SRV.prefixes||[],VC=new Map();
// A view whose id carries a key (the report of one audit run) is served per request, like a dynamic view.
function keyed(id){return PFX.some(p=>id.startsWith(p)&&id.length>p.length)}
function isDyn(id){return DYN.has(id)||keyed(id)}
function tpl(id){return document.querySelector('template[data-view="'+CSS.escape(id)+'"]')}
function known(id){return VIEWS.has(id)||keyed(id)||!!tpl(id)}
function get(path,as){return fetch(BASE+path,{credentials:'same-origin',headers:{accept:as==='json'?'application/json':'text/html'}})
  .then(r=>{if(!r.ok)throw new Error('HTTP '+r.status);return as==='json'?r.json():r.text()})}
function viewSource(id){const t=tpl(id);if(t)return Promise.resolve(t.content);
  if(!SRV||!(VIEWS.has(id)||keyed(id)))return Promise.resolve(null);
  if(VC.has(id))return VC.get(id);
  const p=get('views/'+encodeURIComponent(id)).then(h=>{const t=document.createElement('template');t.innerHTML=h;return t.content});
  if(!isDyn(id)){VC.set(id,p);p.catch(()=>VC.delete(id))}
  return p}
function failed(id,err){const s=document.createElement('section');s.id=id;
  s.innerHTML='<div class=crumb><span class=crumb-current></span></div><h1></h1><p class=warn-box></p><p><button type=button class=retry></button></p>';
  s.querySelector('.crumb-current').textContent=T('Not loaded','');s.querySelector('h1').textContent=T('This view could not be loaded','');
  s.querySelector('.warn-box').textContent=T('The server did not send this view ('+err.message+'). Check the connection or sign in again, then retry.','');
  s.querySelector('.retry').textContent=T('Try again','');s.dataset.failed='1';return s}
async function mount(id){let s=document.getElementById(id);if(s&&!isDyn(id)&&!s.dataset.failed)return s;
  let n;MAIN.setAttribute('aria-busy','true');
  try{const c=await viewSource(id);if(!c)return null;n=document.importNode(c,true).firstElementChild}catch(e){n=failed(id,e)}
  finally{MAIN.removeAttribute('aria-busy')}
  s=document.getElementById(id);if(s&&!isDyn(id)&&!s.dataset.failed&&!n.dataset.failed)return s;   // loaded meanwhile
  n.querySelectorAll('a[data-site-href]').forEach(a=>a.href=BASE+a.dataset.siteHref);   // downloads: next to the views
  n.hidden=true;if(s)s.replaceWith(n);else MAIN.appendChild(n);return n}
function curId(){let h=location.hash.slice(1);try{h=decodeURIComponent(h)}catch(e){}return h&&known(h)?h:'start'}
function CUR(){return document.getElementById(curId())}
let NAV=0;
async function show(id){const n=++NAV,s=await mount(id);if(n!==NAV)return null;   // a later navigation won
  for(const x of MAIN.children)if(x.tagName==='SECTION')x.hidden=x!==s;return s}
let SF='all',TX=null,TXP=null;
// Text of skill files for search: from the embedded views (static file) or once from /site/api/texts (server).
function loadTexts(){if(!TXP)TXP=get('api/texts','json').then(t=>{TX=t;return t}).catch(()=>{TXP=null;return null});return TXP}
function ftext(f){if(f.text===undefined){if(SRV){if(!TX)return '';f.text=TX[f.skill+'--'+f.file]||''}
  else{const t=tpl('plik--'+f.skill+'--'+f.file),a=t&&t.content.querySelector('article');f.text=a?a.textContent.replace(/\s+/g,' '):''}}
  return f.text}
// Query words as in ev_search: groups of alternatives (the word, its stem, the glossary words); a record scores
// per matched group, more in the title, weighted by how rare the group is (idf); weak matches below a share of the best drop out.
function qwords(q){const Q=D.q||{stop:[],short:[],expand:[]},st=new Set(Q.stop),sh=new Set(Q.short);
  const w=(q.toLowerCase().match(/[\p{L}\p{N}][\p{L}\p{N}._-]*/gu)||[]).map(x=>x.replace(/[.-]+$/,'')).filter(x=>(x.length>=3||sh.has(x)));
  const keep=w.filter(x=>!st.has(x));return keep.length?keep:w}
function qstem(w){return w.length<=5||!/^\p{L}+$/u.test(w)?w:w.slice(0,Math.max(5,w.length-3))}
function qgroups(q){const Q=D.q||{expand:[]};return qwords(q).map(w=>{const alts=[w],e=Q.expand.find(([k])=>w.startsWith(k)),s=qstem(w);
  if(s!==w&&!e)alts.push(s);   // a glossary word brings its own variants; a bare stem could mean something else (płatność ~ płatny)
  if(e){for(const x of e[1])if(!alts.includes(x))alts.push(x);
    for(const [k,v] of Q.expand)if(k!==e[0]&&k.slice(0,3)===w.slice(0,3)&&v.every(x=>e[1].includes(x))&&!alts.includes(k))alts.push(k)}   // other forms of the same word: kabel ~ kabl
  return {w,alts}})}
const QN=new Map();   // normalized texts: words separated by single spaces, so a query word matches only at a word start
function qnorm(t){let v=QN.get(t);if(v===undefined){v=' '+t.replace(/[^\p{L}\p{N}]+/gu,' ');if(QN.size>5000)QN.clear();QN.set(t,v)}return v}
function qrank(G,list){const n=list.length||1,hit=(g,t)=>{t=qnorm(t);return g.alts.some(a=>t.includes(' '+a))};
  const idf=G.map(g=>{let df=0;for(const [,,t] of list)if(hit(g,t))df++;return df?Math.log(1+n/df):0});
  const sc=list.map(([x,ti,t])=>{let s=0,m=0;G.forEach((g,i)=>{if(hit(g,t)){m++;s+=idf[i]*(hit(g,ti)?2.5:1)}});
    return [x,m===G.length?s*1.5:s]}).filter(([,s])=>s>0);
  const top=Math.max(0,...sc.map(([,s])=>s));return sc.filter(([,s])=>s>=top*0.35).sort((a,b)=>b[1]-a[1]).map(([x])=>[x])}
function szukaj(q){
  q=q.trim();const out=$('#wyniki');if(!out)return;
  if(SRV&&!TX&&q.length>=2)loadTexts().then(t=>{if(t)szukaj($('#q').value)});   // files join the results once loaded
  if(q.length<2){out.innerHTML='<p class="muted">'+T('Type at least 2 characters.','Wpisz co najmniej 2 znaki.')+'</p>';return}
  const G=qgroups(q),words=G.flatMap(g=>g.alts).filter((w,i,a)=>a.indexOf(w)===i);
  if(!G.length){out.innerHTML='<p class="muted">'+T('Type a more specific word.','Wpisz konkretniejsze słowo.')+'</p>';return}
  const re=new RegExp('('+words.map(w=>w.replace(/[.*+?^${}()|[\]\\]/g,'\\$&')).join('|')+')','gi');
  const rank=list=>qrank(G,list);
  const snip=(text,lo)=>{const i=Math.max(0,words.map(w=>lo.indexOf(w)).filter(n=>n>=0).sort((a,b)=>a-b)[0]||0);return '<br><span class="muted">…'+esc(text.slice(Math.max(0,i-90),i+200)).replace(re,'<mark>$1</mark>')+'…</span>'};
  // fragment tylko z pól opisowych (bez list aktorów i identyfikatorów); gdy słowa tam nie ma, początek opisu
  const psnip=x=>{const t=x.snip||'',lo=t.toLowerCase(),i=words.map(w=>lo.indexOf(w)).filter(n=>n>=0).sort((a,b)=>a-b)[0];
    if(!t)return '';if(i===undefined)return '<br><span class="muted">'+esc(t.slice(0,200))+(t.length>200?'…':'')+'</span>';
    return '<br><span class="muted">'+(i>90?'…':'')+esc(t.slice(Math.max(0,i-90),i+200)).replace(re,'<mark>$1</mark>')+'…</span>'};
  const KIND={proces:['Process','Proces'],akcja:['Action','Akcja'],komunikat:['Message','Komunikat'],wymagania:['Requirements','Wymagania']};
  const href=x=>x.k==='komunikat'?'#komunikat--'+x.id.replace('/','--'):'#'+x.k+'--'+x.id;
  const kbAll=rank(D.kb.map(x=>[x,(x.id+' '+x.title).toLowerCase(),(x.id+' '+x.title+' '+x.text).toLowerCase()])),
    src=rank(Object.entries(D.sources).map(([i,s])=>[[i,s],(i+' '+s.title+' '+s.title_en).toLowerCase(),(i+' '+s.title+' '+s.title_en).toLowerCase()])).map(([x])=>x),
    hits=rank(D.files.map(f=>{const low=ftext(f).toLowerCase();return [[f,low],(f.skill+' '+f.file+' '+f.title+' '+f.title_en).toLowerCase(),low]})).map(([x])=>x);
  const cnt={all:kbAll.length+src.length+hits.length,src:src.length,files:hits.length};
  for(const k in KIND)cnt[k]=kbAll.filter(([x])=>x.k===k).length;
  const F=[['all','All'],['proces','Processes'],['akcja','Actions'],['komunikat','Messages'],['wymagania','Requirements'],['src','Sources'],['files','Skill files']];
  if(!cnt[SF])SF='all';
  const kbF=SF==='all'?kbAll:KIND[SF]?kbAll.filter(([x])=>x.k===SF):[],show=k=>SF==='all'||SF===k;
  // the lens: results of other versions are hidden and counted; with nothing in the stack the bar offers them
  const lensOn=STACK.length&&!LALL.has('szukaj'),inS=x=>!(x.p||[]).length||x.p.some(p=>STACK.includes(p));
  const kb=lensOn?kbF.filter(([x])=>inS(x)):kbF,out2=kbF.length-kb.length;
  const oth=[...new Set(kbF.filter(([x])=>!inS(x)).flatMap(([x])=>x.p))].sort().map(p=>LNAME[p]||p);
  // UX v4, stage V2: a summary line, kind tabs with counts, the best match, results grouped by kind in cards,
  // and an aside with the protocols of the results and the skills whose files mention the query.
  const KN={proces:'Processes',akcja:'Actions',komunikat:'Messages',wymagania:'Requirements'},KI={proces:'flow',akcja:'bolt',komunikat:'code',wymagania:'check'};
  const sq=$('#sq');if(sq&&document.activeElement!==sq)sq.value=q;
  let html=`<p class="s4sum"><b>${cnt.all}</b> ${cnt.all===1?'result':'results'} for <b>“${esc(q)}”</b> across `+esc(andList(F.slice(1).filter(([k])=>cnt[k]).map(([,l])=>l.toLowerCase()))||'the base')+`</p><div class="sfilter s4tabs" role="group" aria-label="${T('Filter results','Filtruj wyniki')}">`
    +F.filter(([k])=>k==='all'||cnt[k]).map(([k,l])=>`<button type="button" data-sf="${k}" aria-pressed="${SF===k}">${l} <span class="n">${cnt[k]}</span></button>`).join('')+'</div>';
  if(out2&&kb.length)html+='<div class="lensbar"><span>Your stack first: '+out2+' more '+(out2===1?'result':'results')+' in '+esc(andList(oth))+'.</span><button type="button" class="linkbtn" data-lens-all>Show all</button></div>';
  else if(out2)html+='<div class="lensbar lens-empty"><span><b>No match for “'+esc(q)+'” in your stack.</b> It exists in other versions of this base.</span><button type="button" class="lens-other" data-lens-all>Show '+out2+' '+(out2===1?'result':'results')+' in '+esc(andList(oth))+'</button></div>';
  else if(STACK.length&&LALL.has('szukaj'))html+='<div class="lensbar"><span>Showing all versions.</span><button type="button" class="linkbtn" data-lens-back>Back to your stack</button></div>';
  const lo=q.toLowerCase(),idq=i=>{i=i.toLowerCase();return i===lo||i.split('/').pop()===lo};
  const best=SF==='all'||KIND[SF]?(kb.find(([x])=>idq(x.id))||kb[0]):null;
  const row=x=>`<a class="s4hit" href="${esc(href(x))}"><span class="s4i">${_svg(KI[x.k])}</span><span class="s4b"><b>${esc(x.title)}</b>`
    +`<span class="s4m">${esc(T(...KIND[x.k]))} · ${esc(x.id)} ${(x.p||[]).map(chip).join('')}</span>${psnip(x).replace('<br>','')}</span></a>`;
  const more=(k,n,lim)=>n>lim?`<button type="button" class="linkbtn s4more" data-sf="${k}">Show all ${n}</button>`:'';
  const sec=(k,title,n,body)=>n?`<section class="s4g"><h2>${title} <span class="n">${n}</span></h2><div class="s4card">${body}</div></section>`:'';
  let main='';
  if(best){const [x]=best;main+=`<a class="s4best" href="${esc(href(x))}"><span class="s4bl">${lensOn?'Best match in your stack':'Best match'}</span>`
    +`<b>${esc(x.title)}</b>${x.snip?'<span class="s4bd">'+esc(x.snip.slice(0,220))+(x.snip.length>220?'…':'')+'</span>':''}`
    +`<span class="s4m">${esc(T(...KIND[x.k]))} · ${esc(x.id)} ${(x.p||[]).map(chip).join('')}</span></a>`}
  const lim=SF==='all'?6:40;
  for(const k of ['komunikat','proces','akcja','wymagania']){if(!show(k))continue;const l=kb.filter(([x])=>x.k===k&&(!best||x!==best[0]));
    main+=sec(k,KN[k],l.length,l.slice(0,lim).map(([x])=>row(x)).join('')+(SF==='all'?more(k,l.length,lim):''))}
  if(show('src'))main+=sec('src','Sources',src.length,src.slice(0,SF==='all'?6:15).map(([i,s])=>`<a class="s4hit" href="#zrodlo--${esc(i)}"><span class="s4i">${_svg('book')}</span><span class="s4b"><b>${esc(i)}</b><span class="s4m">${esc(T(s.title_en,s.title))}</span></span></a>`).join('')+(SF==='all'?more('src',src.length,6):''));
  if(show('files'))main+=sec('files','Skill files',hits.length,hits.slice(0,lim).map(([f,low])=>`<a class="s4hit" href="#plik--${esc(f.skill)}--${esc(f.file)}"><span class="s4i">${_svg('file')}</span><span class="s4b"><b>${esc(T(f.title_en,f.title))}</b><span class="s4m">${esc(f.skill)} / ${esc(f.file.replace(/\.md$/,''))}</span>${snip(f.text,low).replace('<br>','')}</span></a>`).join('')+(SF==='all'?more('files',hits.length,lim):''));
  if(SRV&&!TX)main+='<p class="muted">'+T('Searching skill files…','')+'</p>';
  // aside: counted from the results themselves
  const pc={};for(const [x] of kb)for(const p of x.p||[])pc[p]=(pc[p]||0)+1;
  const sk={};for(const [f] of hits)sk[f.skill]=(sk[f.skill]||0)+1;
  const skl=Object.entries(sk).sort((a,b)=>b[1]-a[1]).slice(0,6),skm=skl.length?skl[0][1]:1;
  let side='';
  if(Object.keys(pc).length)side+='<div class="s4side"><h3>Protocols in these results</h3>'+LIDS.filter(p=>pc[p]).map(p=>`<div class="s4pr">${chip(p)}<span>${pc[p]}</span></div>`).join('')+'</div>';
  if(skl.length)side+='<div class="s4side"><h3>Skills that mention it</h3>'+skl.map(([k,n])=>`<a class="s4sk" href="#skill--${esc(k)}"><span class="s4skn">${esc(k)}</span><span>${n} ${n===1?'file':'files'}</span><i style="width:${Math.round(100*n/skm)}%"></i></a>`).join('')+'</div>';
  side+='<div class="s4side s4tip"><h3>Tip</h3><p>Type an ID such as <code>unlock-connector</code> or <code>201-P2</code> and press <kbd class="kbd">Ctrl K</kbd> to jump straight to it.</p></div>';
  html+=`<div class="s4wrap"><div class="s4main">${main||'<p class="muted">No results. Try another word or an ID.</p>'}</div><aside class="s4aside">${side}</aside></div>`;
  out.innerHTML=html}
// The query box on the Explore page and its example questions run the same search as the box at the top.
function ask(v){v=(v||'').trim();if(!v)return;$('#q').value=v;$('#q').dispatchEvent(new Event('input'))}
document.addEventListener('submit',e=>{if(e.target.id==='askf'){e.preventDefault();ask($('#ask').value)}else if(e.target.id==='sbigf')e.preventDefault()});
document.addEventListener('input',e=>{if(e.target.id==='sq'){$('#q').value=e.target.value;$('#q').dispatchEvent(new Event('input'))}});
document.addEventListener('click',e=>{const c=e.target.closest('.qchip');if(c)ask(c.dataset.q)});
let tm;$('#q').addEventListener('input',e=>{clearTimeout(tm);tm=setTimeout(()=>{SF='all';show('szukaj').then(()=>szukaj(e.target.value));if(location.hash!=='#szukaj')location.hash='#szukaj'},250)});
document.addEventListener('keydown',e=>{const t=e.target,typing=t.isContentEditable||/^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName);
  if(e.key==='/'&&!typing&&!e.ctrlKey&&!e.metaKey&&!e.altKey){e.preventDefault();const f=pageFilter();if(f){f.focus();f.select&&f.select()}else palOpen($('#q').value)}
  else if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='k'){e.preventDefault();palOpen($('#q').value)}
  else if(e.key==='Escape'&&t.id==='q')t.blur()});
// Command palette (UX v3.2, stage U5): one search for the whole site over the same index and ranking as the search
// page, grouped by kind, with the lens; the top search box and Ctrl K or / open it. "See all results" opens the page.
const PAL=$('#pal'),PQ=$('#palq'),PLIST=$('#pallist');let palShut=0,PF='all',PALL=false,PITEMS=[],PCUR=0;
const PKIND=[['all','All'],['page','Pages'],['proces','Processes'],['akcja','Actions'],['komunikat','Messages'],['wymagania','Requirements'],['src','Sources'],['files','Skill files']];
const PGROUP={page:'Pages',proces:'Processes',akcja:'Actions',komunikat:'Messages',wymagania:'Requirements',src:'Sources',files:'Skill files',recent:'Recent'};
const PICO={proces:'flow',akcja:'bolt',komunikat:'code',wymagania:'check',src:'book',files:'file',page:'search',recent:'sync'};
function palOpen(v){if(PAL.open)return;PQ.value=v||'';PF='all';PALL=false;$('#palstack').innerHTML=STACK.map(chip).join('');
  PAL.showModal();PQ.focus();PQ.select();palRun()}
function palClose(){if(PAL.open){palShut=Date.now();PAL.close()}}
function palPages(){return [...document.querySelectorAll('.ctx a.top[href^="#"]')].map(a=>({k:'page',href:a.getAttribute('href'),
  t:(a.querySelector('span')||a).textContent.trim(),sub:D.nav.labels[navOf(a.getAttribute('href').slice(1)).sp]}))}
function palRun(){const q=PQ.value.trim(),lo=q.toLowerCase();let groups=[];
  if(q.length<2){const r=recent().map(x=>({k:'recent',href:'#'+x.id,t:x.t,sub:x.k}));
    groups=[['recent',r],['page',palPages().slice(0,8)]]}
  else{const G=qgroups(q);
    const kb=G.length?qrank(G,D.kb.map(x=>[x,(x.id+' '+x.title).toLowerCase(),(x.id+' '+x.title+' '+x.text).toLowerCase()])).map(([x])=>x):[];
    const src=G.length?qrank(G,Object.entries(D.sources).map(([i,s])=>[[i,s],(i+' '+s.title+' '+s.title_en).toLowerCase(),(i+' '+s.title+' '+s.title_en).toLowerCase()])).map(([x])=>x):[];
    const fl=G.length?qrank(G,D.files.map(f=>[f,(f.skill+' '+f.file+' '+f.title+' '+f.title_en).toLowerCase(),(f.skill+' '+f.file+' '+f.title+' '+f.title_en).toLowerCase()])).map(([x])=>x):[];
    const pages=palPages().filter(p=>p.t.toLowerCase().includes(lo));
    const href=x=>x.k==='komunikat'?'#komunikat--'+x.id.replace('/','--'):'#'+x.k+'--'+x.id;
    const KN={proces:'Process',akcja:'Action',komunikat:'Message',wymagania:'Requirements'};
    // an ID typed in full (a hyphen or slash in it splits it into words for the ranking) is looked up as it stands
    const idq=x=>{const i=x.toLowerCase();return i===lo||i.split('/').pop()===lo};
    for(const x of D.kb)if(idq(x.id)&&!kb.includes(x))kb.unshift(x);
    for(const e of Object.entries(D.sources))if(idq(e[0])&&!src.some(y=>y[0]===e[0]))src.unshift(e);
    const kbI=kb.map(x=>({k:x.k,href:href(x),t:x.title,sub:KN[x.k]+' · '+x.id,p:x.p||[],id:x.id.toLowerCase(),pl:!!x.pl}));
    const srcI=src.map(([i,s])=>({k:'src',href:'#zrodlo--'+i,t:i,sub:s.title_en||s.title,id:i.toLowerCase()}));
    const flI=fl.map(f=>({k:'files',href:'#plik--'+f.skill+'--'+f.file,t:f.skill+' / '+f.file.replace(/\.md$/,''),sub:f.title_en||f.title}));
    // an exact ID wins; otherwise the best ranked record, then a page whose name matches
    const KO=['akcja','komunikat','proces','wymagania','src'],exact=[...kbI,...srcI].filter(x=>idq(x.id)).sort((a,b)=>KO.indexOf(a.k)-KO.indexOf(b.k))[0];
    const best=exact||kbI[0]||pages[0]||srcI[0]||flI[0];
    const by={page:pages,src:srcI,files:flI};for(const k of ['proces','akcja','komunikat','wymagania'])by[k]=kbI.filter(x=>x.k===k);
    groups=[['best',best?[best]:[]]].concat(PKIND.slice(1).map(([k])=>[k,by[k].filter(x=>x!==best)]))}
  // filter chips: only the kinds that have results
  const cnt=Object.fromEntries(groups.map(([k,l])=>[k,l.length]));
  $('#palf').innerHTML=q.length<2?'':PKIND.filter(([k])=>k==='all'||cnt[k]).map(([k,l])=>'<button type="button" tabindex="-1" data-pf="'+k+'" aria-pressed="'+(PF===k)+'">'+l+(k!=='all'?' <span>'+cnt[k]+'</span>':'')+'</button>').join('');
  if(PF!=='all'&&!cnt[PF])PF='all';
  let html='',n=0;PITEMS=[];
  for(const [k,list0] of groups){if(PF!=='all'&&k!==PF&&k!=='best')continue;if(PF!=='all'&&k==='best')continue;
    let list=list0,hid=[];
    if(STACK.length&&!PALL){hid=list.filter(x=>x.p&&x.p.length&&!x.p.some(p=>STACK.includes(p)));list=list.filter(x=>!hid.includes(x))}
    const lim=q.length<2?8:PF==='all'?(k==='best'?1:5):40,shown=list.slice(0,lim);if(!shown.length&&!hid.length)continue;
    html+='<div class="pal-g" role="presentation"><div class="pal-gh"><span>'+(k==='best'?'Best match':PGROUP[k])+'</span>'
      +(list.length>lim?'<span>'+list.length+' found</span>':'')+'</div>';
    for(const x of shown){PITEMS.push(x);html+='<a class="pal-i" role="option" id="po'+n+'" href="'+esc(x.href)+'" tabindex="-1">'
      +_svg(PICO[x.k]||'search')+'<span class="pal-t"><span class="pal-tt"><b>'+esc(x.t)+'</b>'+(x.pl?'<span class="lang" title="Written in Polish; the English translation is planned">PL</span>':'')+'</span><span>'+esc(x.sub||'')+'</span></span>'
      +'<span class="pal-p">'+(x.p||[]).map(chip).join('')+'</span></a>';n++}
    if(hid.length)html+='<div class="pal-more">'+hid.length+' more outside your stack: '+esc(andList([...new Set(hid.flatMap(x=>x.p))].sort().map(p=>LNAME[p]||p)))+' <button type="button" class="linkbtn" data-pal-all tabindex="-1">Show</button></div>';
    html+='</div>'}
  if(q.length>=2){PITEMS.push({k:'all',href:'#szukaj',q});html+='<a class="pal-i pal-all" role="option" id="po'+n+'" href="#szukaj" tabindex="-1">'+_svg('search')+'<span class="pal-t"><b>See all results for “'+esc(q)+'”</b><span>The search page with snippets and the files of the skills</span></span></a>'}
  if(!PITEMS.length)html='<p class="pal-empty">Type at least 2 characters, or an ID.</p>';
  PLIST.innerHTML=html;palMove(0,true)}
function _svg(n){return (D.ico||{})[n]||''}
function palMove(i,abs){const els=PLIST.querySelectorAll('.pal-i');if(!els.length){PQ.removeAttribute('aria-activedescendant');return}
  PCUR=abs?i:(PCUR+i+els.length)%els.length;els.forEach((el,j)=>{el.classList.toggle('on',j===PCUR);el.setAttribute('aria-selected',j===PCUR)});
  const el=els[PCUR];PQ.setAttribute('aria-activedescendant',el.id);el.scrollIntoView({block:'nearest'})}
function palGo(i){const x=PITEMS[i];if(!x)return;palClose();if(x.k==='all'){ask(x.q);return}location.hash=x.href}
PQ.addEventListener('input',()=>{PALL=false;palRun()});
PQ.addEventListener('keydown',e=>{if(e.key==='ArrowDown'){e.preventDefault();palMove(1)}else if(e.key==='ArrowUp'){e.preventDefault();palMove(-1)}
  else if(e.key==='Enter'&&e.shiftKey&&PITEMS[PCUR]&&PITEMS[PCUR].k==='src'){e.preventDefault();const a=document.createElement('a');a.className='tag';
    a.setAttribute('href',PITEMS[PCUR].href);a.textContent='['+PITEMS[PCUR].t+']';palClose();peekOpen(a)}   // U6: a source opens in the peek
  else if(e.key==='Enter'){e.preventDefault();palGo(PCUR)}
  else if(e.key==='Tab'){e.preventDefault();const b=[...$('#palf').querySelectorAll('[data-pf]')].map(x=>x.dataset.pf);if(b.length){PF=b[(b.indexOf(PF)+(e.shiftKey?b.length-1:1))%b.length];palRun()}}});
PAL.addEventListener('click',e=>{if(e.target===PAL||e.target.id==='palx'){palClose();return}const f=e.target.closest('[data-pf]');if(f){PF=f.dataset.pf;palRun();PQ.focus();return}
  if(e.target.closest('[data-pal-all]')){PALL=true;palRun();PQ.focus();return}
  const a=e.target.closest('.pal-i');if(a){e.preventDefault();palGo([...PLIST.querySelectorAll('.pal-i')].indexOf(a))}});
// closing gives the focus back to the top search box, before the close event: that must not open the palette again
PAL.addEventListener('cancel',()=>{palShut=Date.now()});
PAL.addEventListener('close',()=>{palShut=Date.now();$('#q').blur()});
$('#q').addEventListener('focus',()=>{if(Date.now()-palShut>300)palOpen($('#q').value)});
document.addEventListener('click',e=>{
  const f=e.target.closest('[data-sf]');if(f){SF=f.dataset.sf;szukaj($('#q').value);return}
  if(e.target.closest('.retry')){onHash();return}
  const st=e.target.closest('a[data-step]');if(st){e.preventDefault();const sec=st.closest('section'),sm=sec&&sec.querySelector('summary[data-step="'+CSS.escape(st.dataset.step)+'"]');
    if(sm){const pt=sm.closest('.pt');if(pt&&!pt.classList.contains('on')){const b=pt.parentElement.previousElementSibling.querySelector('[data-tab="'+pt.dataset.tab+'"]');if(b)ptab(b)}
      sm.parentElement.open=true;sm.scrollIntoView({block:'center'});sm.focus()}return}
  const xb=e.target.closest('.xall');if(xb){const g=xb.closest('h2').nextElementSibling,open=xb.getAttribute('aria-expanded')!=='true';
    g.querySelectorAll(':scope>details').forEach(x=>x.open=open);xb.setAttribute('aria-expanded',open);xb.textContent=open?T('Collapse all','Zwiń wszystkie'):T('Expand all','Rozwiń wszystkie')}});
document.addEventListener('click',e=>{const b=e.target.closest('.fchips button');if(!b)return;const g=b.parentElement,t=document.getElementById(g.dataset.target);
  g.querySelectorAll('button').forEach(x=>{x.classList.toggle('on',x===b);x.setAttribute('aria-pressed',x===b)});
  if(t)t.querySelectorAll('tr[data-f],details[data-f]').forEach(r=>r.hidden=!!b.dataset.f&&!r.dataset.f.split(' ').includes(b.dataset.f))});
const G={};
document.addEventListener('click',e=>{const j=e.target.closest('[data-jump]');if(!j)return;e.preventDefault();
  const t=document.getElementById(j.dataset.jump);if(t&&t.tagName==='DETAILS')t.open=true;if(t)t.scrollIntoView({behavior:'smooth',block:'start'})});
// The right panel: the button opens it, Escape or a click outside closes it, Pin keeps it beside the content.
try{if(localStorage.getItem('ev-aside-pin')==='1')document.documentElement.classList.add('pin-aside')}catch(e){}
function pinLabels(){const on=document.documentElement.classList.contains('pin-aside');document.querySelectorAll('.aside-pin').forEach(b=>{b.setAttribute('aria-pressed',on);b.textContent=on?'Unpin':'Pin'})}
function asideOpen(c,o){c.classList.toggle('aopen',o);const b=c.querySelector('.aside-btn');if(b)b.setAttribute('aria-expanded',o)}
document.addEventListener('click',e=>{const b=e.target.closest('.aside-btn');if(b){const c=b.closest('.cols');asideOpen(c,!c.classList.contains('aopen'));return}
  if(e.target.closest('.aside-x')){asideOpen(e.target.closest('.cols'),false);return}
  if(e.target.closest('.aside-pin')){const r=document.documentElement,on=!r.classList.contains('pin-aside');r.classList.toggle('pin-aside',on);
    try{localStorage.setItem('ev-aside-pin',on?'1':'0')}catch(err){}document.querySelectorAll('.cols.aopen').forEach(c=>asideOpen(c,false));pinLabels();return}
  const o=document.querySelector('.cols.aopen');if(o&&!e.target.closest('.has-aside>aside'))asideOpen(o,false)
  else if(o&&e.target.closest('.has-aside>aside a[href]'))asideOpen(o,false)});
document.addEventListener('keydown',e=>{if(e.key!=='Escape')return;const o=document.querySelector('.cols.aopen');if(o){asideOpen(o,false);const b=o.querySelector('.aside-btn');if(b)b.focus()}});
// Page tabs and variant toggles on the process page.
function ptab(b){const bar=b.parentElement,sec=bar.nextElementSibling;
  bar.querySelectorAll('button').forEach(x=>{const on=x===b;x.setAttribute('aria-selected',on);x.tabIndex=on?0:-1});
  sec.querySelectorAll(':scope>.pt').forEach(p=>p.classList.toggle('on',p.dataset.tab===b.dataset.tab));
  if(b.dataset.tab==='mm'){const m=sec.querySelector(':scope>.pt.on .mm');if(m)mmInit(m)}}
// Mind map tab: draws the nested list the page carries (.mmtree) as an SVG tree. Click opens a node and shows its
// description from .mmdata; drag moves the map, the wheel zooms.
const MMK={root:'Process',br:'Branch','br-un':'Branch',grp:'Group','var':'Variant',step:'Step','un-step':'Step',proto:'Protocol',
  msg:'Message',dmv:'Configuration variable',doc:'Source document',sec:'Cited section',un:'Unavailable standard'};
function mmInit(box){if(box.dataset.on)return;box.dataset.on=1;
  const NS='http://www.w3.org/2000/svg',svg=box.querySelector('.mmsvg'),info=box.querySelector('.mminfo'),data=box.querySelector('.mmdata');
  const parse=(li,d,up)=>{const n={l:li.querySelector(':scope>.mml').textContent,k:li.dataset.k,c:li.dataset.c||'',i:li.dataset.i||'',d,up,o:false};
    const u=li.querySelector(':scope>ul');n.ch=u?[...u.children].map(x=>parse(x,d+1,n)):[];n.n=li.dataset.n||String(n.ch.length);return n};
  const R=parse(box.querySelector('.mmtree>li'),0,null);R.o=true;
  const mb=R.ch.find(x=>x.ch.some(y=>y.k==='proto'));if(mb){mb.o=true;mb.ch[0].o=true}
  const all=f=>{(function w(n){f(n);n.ch.forEach(w)})(R)};
  const cv=document.createElement('canvas').getContext('2d'),ff=getComputedStyle(svg).fontFamily;
  const tw=(t,b)=>{cv.font=(b?'600 ':'')+'13px '+ff;return cv.measureText(t).width};
  all(n=>{const b=['root','br','br-un','un'].includes(n.k);let t=n.l;if(tw(t,b)>300){while(t.length>4&&tw(t+'…',b)>300)t=t.slice(0,-1);t+='…'}
    n.t=t;n.lw=tw(t,b);n.cw=n.ch.length?tw(n.n,1)+10:0;n.w=Math.round(12+n.lw+n.cw+(n.ch.length?30:14))});
  const g=document.createElementNS(NS,'g');svg.appendChild(g);const V={x:0,y:0,k:1};let sel=null;
  const ap=()=>g.setAttribute('transform','translate('+V.x+','+V.y+') scale('+V.k+')');
  function lay(){const cw=[];let row=0;(function w(n){cw[n.d]=Math.max(cw[n.d]||0,n.w);if(n.o)n.ch.forEach(w)})(R);
    const xs=[0];cw.forEach((w,i)=>xs[i+1]=xs[i]+w+56);
    (function p(n){n.x=xs[n.d];if(n.o&&n.ch.length){n.ch.forEach(p);n.y=(n.ch[0].y+n.ch[n.ch.length-1].y)/2}else n.y=row++*34})(R)}
  function draw(){lay();g.textContent='';const L=document.createElementNS(NS,'g');g.appendChild(L);let ps='';
    (function f(n){if(!n.o)return;n.ch.forEach(c=>{const x1=n.x+n.w,x2=c.x,m=(x1+x2)/2;ps+='M'+x1+','+n.y+'C'+m+','+n.y+' '+m+','+c.y+' '+x2+','+c.y;f(c)})})(R);
    const pa=document.createElementNS(NS,'path');pa.setAttribute('class','mmlink');pa.setAttribute('d',ps);L.appendChild(pa);
    (function f(n){const e=document.createElementNS(NS,'g');e.setAttribute('class','mmn k-'+n.k+(n===sel?' sel':'')+(n.hit?' hit':''));
      e.setAttribute('transform','translate('+n.x+','+(n.y-13)+')');e.setAttribute('tabindex','0');e.setAttribute('role','button');
      if(n.ch.length)e.setAttribute('aria-expanded',n.o);e._n=n;
      e.innerHTML='<title></title><rect class="b" width="'+n.w+'" height="26" rx="13"/>'+(n.c?'<rect x="1" y="4" width="4" height="18" rx="2" style="fill:var('+n.c+')"/>':'')
        +'<text x="12" y="17.5"></text>'+(n.ch.length?'<text class="cnt" x="'+(18+n.lw)+'" y="17.5">'+n.n+'</text><g class="tg" transform="translate('+(n.w-15)+',13)"><circle r="8"/><text y="4.5" text-anchor="middle">'+(n.o?'−':'+')+'</text></g>':'');
      e.querySelector('text').textContent=n.t;e.querySelector('title').textContent=n.l+' ('+(MMK[n.k]||n.k)+')';g.appendChild(e);if(n.o)n.ch.forEach(f)})(R);ap()}
  function show(n){sel=n;const src=n.i&&[...data.children].find(x=>x.dataset.i===n.i);
    info.innerHTML='<button type="button" class="mmx" aria-label="Close">×</button><h4></h4><div class="muted"></div>'+(src?src.innerHTML:'');
    info.querySelector('h4').textContent=n.l;info.querySelector('.muted').textContent=(MMK[n.k]||n.k)+(n.k==='msg'&&n.up?' · '+n.up.l:'')+(n.ch.length?' · '+n.n+' '+(n.n==='1'?'item':'items'):'');info.hidden=false}
  function keep(n,f){const x=n.x,y=n.y;f();draw();V.x-=(n.x-x)*V.k;V.y-=(n.y-y)*V.k;ap()}
  function fit(){const bb=g.getBBox(),W=svg.clientWidth,H=svg.clientHeight;V.k=Math.max(.3,Math.min(1,(W-40)/bb.width,(H-40)/bb.height));
    V.x=(W-bb.width*V.k)/2-bb.x*V.k;V.y=(H-bb.height*V.k)/2-bb.y*V.k;ap()}
  draw();{const bb=g.getBBox(),H=svg.clientHeight;V.x=20-bb.x;V.y=bb.height+40<H?(H-bb.height)/2-bb.y:H/2-R.y;ap()}
  let drag=null,moved=0;
  svg.addEventListener('pointerdown',e=>{drag={x:e.clientX,y:e.clientY,vx:V.x,vy:V.y};moved=0});
  svg.addEventListener('pointermove',e=>{if(!drag)return;const dx=e.clientX-drag.x,dy=e.clientY-drag.y;moved=Math.max(moved,Math.abs(dx)+Math.abs(dy));
    if(moved>4){if(!svg.classList.contains('drag')){svg.classList.add('drag');svg.setPointerCapture(e.pointerId)}V.x=drag.vx+dx;V.y=drag.vy+dy;ap()}});
  const end=()=>{drag=null;svg.classList.remove('drag')};svg.addEventListener('pointerup',end);svg.addEventListener('pointercancel',end);
  svg.addEventListener('wheel',e=>{e.preventDefault();const r=svg.getBoundingClientRect(),px=e.clientX-r.left,py=e.clientY-r.top,k=Math.max(.3,Math.min(2,V.k*(e.deltaY<0?1.1:1/1.1)));
    V.x=px-(px-V.x)*k/V.k;V.y=py-(py-V.y)*k/V.k;V.k=k;ap()},{passive:false});
  const act=n=>{show(n);if(n.ch.length)keep(n,()=>{n.o=!n.o});else draw()};
  svg.addEventListener('click',e=>{if(moved>4)return;const el=e.target.closest('.mmn');if(el)act(el._n)});
  svg.addEventListener('keydown',e=>{const el=e.target.closest('.mmn');if(el&&(e.key==='Enter'||e.key===' ')){e.preventDefault();const n=el._n;act(n);
    const f=[...g.querySelectorAll('.mmn')].find(x=>x._n===n);if(f)f.focus()}});
  info.addEventListener('click',e=>{if(e.target.closest('.mmx')){info.hidden=true;sel=null;draw()}});
  box.querySelector('.mmbar').addEventListener('click',e=>{const b=e.target.closest('[data-mm]');if(!b)return;const a=b.dataset.mm;
    if(a==='expand'){all(n=>n.o=true);draw();fit()}else if(a==='collapse'){all(n=>n.o=n===R);draw();fit()}else fit()});
  box.querySelector('.mmq').addEventListener('input',e=>{const q=e.target.value.trim().toLowerCase();let first=null;
    all(n=>{n.hit=q.length>1&&n.l.toLowerCase().includes(q);if(n.hit){first=first||n;for(let u=n.up;u;u=u.up)u.o=true}});draw();
    if(first){V.x=svg.clientWidth/2-(first.x+first.w/2)*V.k;V.y=svg.clientHeight/2-first.y*V.k;ap()}})}
document.addEventListener('click',e=>{const a=e.target.closest('a[data-mmv]');if(!a)return;e.preventDefault();const sec=a.closest('section');if(!sec)return;
  const t=sec.querySelector('.ptabs button[data-tab="seq"]');if(t)ptab(t);const v=sec.querySelector('.vtabs button[data-v="'+a.dataset.mmv+'"]');
  if(v){v.click();v.scrollIntoView({block:'center'})}});
document.addEventListener('click',e=>{const b=e.target.closest('.ptabs button');if(b)ptab(b);
  const mr=e.target.closest('.more');if(mr){const l=mr.previousElementSibling,o=!l.classList.contains('open');l.classList.toggle('open',o);mr.setAttribute('aria-expanded',o);mr.textContent=o?'Show less':'Read more'}
  const v=e.target.closest('.vtabs button');if(v){const bar=v.closest('.vtabs');bar.querySelectorAll('button').forEach(x=>x.setAttribute('aria-pressed',x===v));
    const w=bar.closest('.vwrap')||bar.parentElement;w.querySelectorAll('.vpanel').forEach(p=>p.classList.toggle('on',p.dataset.v===v.dataset.v));
    if(w.classList.contains('pw'))pwSel(w,w.dataset.sid)}});
// Requirements checklist (UX v3.2, stage U9): the chosen topics and the marks live in this browser (localStorage).
const CK={key:'ev-checklist',f:'all'},CKS={todo:'To check',done:'Done',na:'Not applicable'};
function ckLoad(){try{const o=JSON.parse(localStorage.getItem(CK.key)||'{}');
  return{topics:Array.isArray(o.topics)?o.topics.filter(t=>typeof t==='string'):[],marks:o.marks&&typeof o.marks==='object'?o.marks:{}}}catch(e){return{topics:[],marks:{}}}}
function ckSave(s){try{localStorage.setItem(CK.key,JSON.stringify(s))}catch(e){}}
function ckSec(){return document.getElementById('checklist')}
function ckRender(sec){sec=sec||ckSec();const root=sec&&sec.querySelector('.ck');if(!root)return;const s=ckLoad();
  const all=[...root.querySelectorAll('.ck-topic')],known=new Set(all.map(t=>t.dataset.topic));s.topics=s.topics.filter(t=>known.has(t));
  const box=root.querySelector('.ck-topics');all.forEach(t=>t.hidden=!s.topics.includes(t.dataset.topic));
  s.topics.forEach(t=>box.appendChild(root.querySelector('.ck-topic[data-topic="'+CSS.escape(t)+'"]')));
  let tot=0,done=0,na=0,must=0,other=0;
  root.querySelector('.ck-chips').innerHTML=s.topics.map(t=>{const el=root.querySelector('.ck-topic[data-topic="'+CSS.escape(t)+'"]'),n=el.querySelectorAll('tbody tr').length;
    return '<span class="ck-chip"><a href="#wymagania--'+esc(t)+'" title="'+esc(el.dataset.title)+'">'+esc(t)+'</a><span class="cnt">'+n+'</span>'
      +'<button type="button" data-ck-rm="'+esc(t)+'" aria-label="'+T('Remove topic','')+' '+esc(t)+'">'+D.ico.close+'</button></span>'}).join('');
  root.querySelectorAll('.ck-add option[value]').forEach(o=>{if(o.value)o.disabled=s.topics.includes(o.value)});
  root.querySelector('.ck-of').textContent=s.topics.length+' '+T('of','')+' '+all.length;
  all.forEach(t=>{if(t.hidden)return;let td=0,tn=0,tt=0;t.querySelectorAll('tbody tr').forEach(r=>{const st=CKS[s.marks[r.dataset.id]]?s.marks[r.dataset.id]:'todo';
      r.dataset.st=st;r.querySelector('.ck-cb').checked=st==='done';r.querySelector('.ck-st').value=st;
      r.hidden=CK.f!=='all'&&(CK.f==='done'?st!=='done':st!=='todo');tt++;if(st==='done')td++;if(st==='na')tn++;
      if(r.dataset.kind==='must')must++;else other++});
    tot+=tt;done+=td;na+=tn;t.querySelector('.ck-tn').textContent=td+' '+T('of','')+' '+(tt-tn)+' '+T('done','')+(tn?' · '+tn+' '+T('not applicable',''):'')});
  const has=s.topics.length>0,base=tot-na;root.querySelector('.ck-empty').hidden=has;root.querySelector('.ck-prog').hidden=!has;
  root.querySelectorAll('.ck-acts button').forEach(b=>b.disabled=!has);
  root.querySelector('.ck-done').textContent=done+' / '+base;root.querySelector('.ck-bar i').style.width=(base?Math.round(100*done/base):0)+'%';
  root.querySelector('.ck-sum').textContent=tot+' '+T('requirements in','')+' '+s.topics.length+' '+(s.topics.length===1?T('topic',''):T('topics',''))+': '
    +must+' must, '+other+' '+T('should, may or undefined','')+(na?'; '+na+' '+T('not applicable',''):'')+'. '+T('Musts first.','');
  root.querySelectorAll('[data-ckf]').forEach(b=>b.setAttribute('aria-pressed',b.dataset.ckf===CK.f))}
function ckMark(id,st){const s=ckLoad();if(st==='todo')delete s.marks[id];else s.marks[id]=st;ckSave(s);ckRender()}
function ckTopic(t,add){const s=ckLoad();s.topics=s.topics.filter(x=>x!==t);if(add)s.topics.push(t);ckSave(s);ckRender()}
function ckRows(){const s=ckLoad(),root=ckSec(),out=[];if(!root)return out;
  s.topics.forEach(t=>{const el=root.querySelector('.ck-topic[data-topic="'+CSS.escape(t)+'"]');if(!el)return;
    el.querySelectorAll('tbody tr').forEach(r=>{const st=CKS[s.marks[r.dataset.id]]?s.marks[r.dataset.id]:'todo';
      out.push({topic:t,title:el.dataset.title,id:r.dataset.id,kind:r.dataset.kind,text:r.querySelector('.ck-txt').textContent.trim(),
        for:r.querySelector('.ck-for').textContent.trim(),src:[...r.querySelectorAll('.ck-src .tag')].map(x=>x.textContent.trim()).join(' '),st})})});return out}
function ckFile(name,text,type){const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([text],{type}));a.download=name;document.body.appendChild(a);a.click();
  setTimeout(()=>{URL.revokeObjectURL(a.href);a.remove()},500)}
function ckSay(m){const e=ckSec()&&ckSec().querySelector('.ck-msg');if(e)e.textContent=m}
function ckCSV(){const q=v=>'"'+String(v).replace(/"/g,'""')+'"',rows=ckRows();
  const lines=[['topic','id','strength','requirement','for','sources','state'].join(',')].concat(rows.map(r=>[r.topic,r.id,r.kind,r.text,r.for,r.src,CKS[r.st]].map(q).join(',')));
  ckFile('requirements-checklist.csv','\ufeff'+lines.join('\r\n')+'\r\n','text/csv;charset=utf-8');ckSay(T('Exported','')+' '+rows.length+' '+T('requirements to CSV.',''))}
function ckMD(){const rows=ckRows();let md='# '+T('Requirements checklist','')+'\n',cur='';
  rows.forEach(r=>{if(r.topic!==cur){cur=r.topic;md+='\n## '+r.topic+' · '+r.title+'\n\n'}
    const t='**'+r.id+'** ('+r.kind+') '+r.text+(r.src?' '+r.src:'');md+=(r.st==='na'?'- [ ] ~~'+t+'~~ ('+T('not applicable','')+')':'- ['+(r.st==='done'?'x':' ')+'] '+t)+'\n'});
  const ok=()=>ckSay(T('Copied','')+' '+rows.length+' '+T('requirements as Markdown.','')),
    fail=()=>{ckFile('requirements-checklist.md',md,'text/markdown;charset=utf-8');ckSay(T('The clipboard is not available here: the Markdown was downloaded as a file.',''))};
  if(navigator.clipboard&&navigator.clipboard.writeText)navigator.clipboard.writeText(md).then(ok,fail);else fail()}
document.addEventListener('click',e=>{const a=e.target.closest('[data-ck-add]');if(a){const s=ckLoad();if(!s.topics.includes(a.dataset.ckAdd)){s.topics.push(a.dataset.ckAdd);ckSave(s)}return}
  const r=e.target.closest('[data-ck-rm]');if(r){ckTopic(r.dataset.ckRm,false);return}
  const f=e.target.closest('[data-ckf]');if(f){CK.f=f.dataset.ckf;ckRender();return}
  if(e.target.closest('.ck-csv'))ckCSV();else if(e.target.closest('.ck-md'))ckMD();
  else if(e.target.closest('.ck-clear')&&confirm(T('Clear all marks of this checklist? The topics stay.',''))){const s=ckLoad();s.marks={};ckSave(s);ckRender();ckSay(T('Marks cleared.',''))}});
document.addEventListener('change',e=>{const t=e.target;if(t.matches('.ck-cb'))ckMark(t.closest('tr').dataset.id,t.checked?'done':'todo');
  else if(t.matches('.ck-st'))ckMark(t.closest('tr').dataset.id,t.value);
  else if(t.matches('.ck-add')&&t.value){ckTopic(t.value,true);t.value=''}});
window.addEventListener('storage',e=>{if(e.key===CK.key)ckRender()});
// Process page scenarios (UX v3.2, stage U8): scenario filter, Diagram or Steps list, and the step inspector.
const PW={want:null};
function pwPanel(w){return w.querySelector('.vpanel.on')||w.querySelector('.vpanel')}
function pwSel(w,sid){const P=pwPanel(w);if(!P)return;const seq=(P.dataset.seq||'').split(' ').filter(Boolean);
  if(!sid||!seq.includes(sid))sid=seq[0];if(!sid)return;w.dataset.sid=sid;
  P.querySelectorAll('.sq-step,.vs-b').forEach(x=>{const on=x.dataset.step===sid;x.classList.toggle('sel',on);if(on)x.setAttribute('aria-current','step');else x.removeAttribute('aria-current')});
  const t=w.querySelector('template[data-insp="'+CSS.escape(sid)+'"]'),b=w.querySelector('.vi-body');if(!t||!b)return;
  const k=seq.indexOf(sid),g=P.querySelector('.sq-step[data-step="'+CSS.escape(sid)+'"]'),n=g&&g.dataset.n;
  b.innerHTML='<div class="vi-head"><span class="stepn">'+(n||'&middot;')+'</span><span class="vi-pos">'+T('Step','')+' '+(k+1)+' '+T('of','')+' '+seq.length+'</span>'
    +'<button type="button" class="vi-nav" data-d="-1" aria-label="'+T('Previous step','')+'"'+(k<1?' disabled':'')+'>'+D.ico.prev+'</button>'
    +'<button type="button" class="vi-nav" data-d="1" aria-label="'+T('Next step','')+'"'+(k>=seq.length-1?' disabled':'')+'>'+D.ico.next+'</button></div>';
  b.appendChild(t.content.cloneNode(true));
  b.querySelectorAll('.ins-v').forEach(x=>{const on=x.dataset.v===P.dataset.v;x.classList.toggle('on',on);x.disabled=on});
  const sec=w.closest('section'),pb=sec&&sec.querySelector('.pbtn');if(pb)pb.dataset.presV=P.dataset.vid}
function pwInit(sec){sec.querySelectorAll('.vwrap.pw').forEach(w=>{const want=PW.want&&sec.id==='proces--'+PW.want.pid?PW.want:null;
  if(want){PW.want=null;const P=w.querySelector('.vpanel[data-vid="'+CSS.escape(want.vid||'')+'"]'),b=P&&w.querySelector('.vtabs button[data-v="'+P.dataset.v+'"]');
    if(b)b.click();pwSel(w,want.sid);const g=want.sid&&w.querySelector('.vpanel.on .sq-step.sel');if(g)g.scrollIntoView({block:'center'})}
  else if(!w.dataset.sid)pwSel(w);
  if(!w.dataset.vm0){w.dataset.vm0='1';if(matchMedia('(max-width:640px)').matches){const l=w.querySelector('[data-vm="l"]');if(l)l.click()}}})}
MAIN.addEventListener('click',e=>{const w=e.target.closest('.vwrap.pw');if(!w)return;
  const s=e.target.closest('.sq-step,.vs-b');if(s){pwSel(w,s.dataset.step);return}
  const nv=e.target.closest('.vi-nav');if(nv){const seq=(pwPanel(w).dataset.seq||'').split(' ').filter(Boolean),k=seq.indexOf(w.dataset.sid)+ +nv.dataset.d;
    if(seq[k]){pwSel(w,seq[k]);const f=w.querySelector('.vi-nav[data-d="'+nv.dataset.d+'"]');if(f&&!f.disabled)f.focus()}return}
  const iv=e.target.closest('.ins-v');if(iv){const b=w.querySelector('.vtabs button[data-v="'+iv.dataset.v+'"]');if(b){b.click();b.scrollIntoView({block:'nearest'})}return}
  const m=e.target.closest('[data-vm]');if(m){const l=m.dataset.vm==='l';w.classList.toggle('lmode',l);
    w.querySelectorAll('[data-vm]').forEach(x=>x.setAttribute('aria-pressed',(x.dataset.vm==='l')===l))}});
MAIN.addEventListener('keydown',e=>{const g=e.target.closest&&e.target.closest('.sq-step');if(!g||!['Enter',' '].includes(e.key))return;
  e.preventDefault();pwSel(g.closest('.vwrap.pw'),g.dataset.step)});
MAIN.addEventListener('input',e=>{const f=e.target.closest('.vfilter');if(!f)return;const q=f.value.trim().toLowerCase(),bar=f.closest('.vtabs');
  bar.querySelectorAll('button[data-v]').forEach(b=>b.hidden=!!q&&!b.textContent.toLowerCase().includes(q));
  bar.querySelectorAll('.vgrp').forEach(g=>{const any=[...g.querySelectorAll('button[data-v]')].some(b=>!b.hidden);g.hidden=!any;if(q&&any)g.open=true})});
document.addEventListener('keydown',e=>{const b=e.target.closest&&e.target.closest('.ptabs button');if(!b||!['ArrowLeft','ArrowRight'].includes(e.key))return;
  const all=[...b.parentElement.querySelectorAll('button')],n=all[(all.indexOf(b)+(e.key==='ArrowRight'?1:all.length-1))%all.length];n.focus();ptab(n)});
document.addEventListener('click',e=>{const b=e.target.closest('.seq-full');if(!b)return;
  const fig=b.closest('figure'),svg=fig.querySelector('svg'),dlg=document.createElement('dialog');dlg.className='seqdlg';
  dlg.innerHTML='<div class="seqdlg-bar"><b></b><button type="button" class="seqdlg-x"></button></div><div class="seqdlg-body"></div>';
  dlg.querySelector('b').textContent=svg.getAttribute('aria-label')||'';dlg.querySelector('.seqdlg-x').textContent=T('Close','Zamknij');
  dlg.querySelector('.seqdlg-body').appendChild(fig.querySelector('.seqwrap').cloneNode(true));
  dlg.addEventListener('click',ev=>{if(ev.target===dlg||ev.target.closest('.seqdlg-x')||ev.target.closest('a'))dlg.close()});
  dlg.addEventListener('close',()=>dlg.remove());document.body.appendChild(dlg);dlg.showModal()});
__GRAPH__
// Spaces (UX v3.2, stage U2): the current view gives the space and, for a view with a key, the list view that stays
// marked in the context panel. Wide screens (1100 px and more) keep the panel docked next to the content unless the
// reader hid it; narrower screens open it over the content from the rail or the bottom bar.
function navOf(id){const N=D.nav;if(N.views[id])return{sp:N.views[id],up:''};
  const p=N.prefixes.find(x=>id.startsWith(x[0]));return p?{sp:p[1],up:p[2]}:{sp:'explore',up:''}}
const SHELL=$('.shell'),TW=$('.treewrap'),DOCK=()=>matchMedia('(min-width:861px)').matches;   // UX v4: docked from 861 px
let ctxHidden=false;   // UX v4: the sidebar is always shown on wide screens
function docked(){return DOCK()}
function setTree(o){TW.open=o}
let wasDock=false;   // leaving a docked page (e.g. for Explore) closes the panel instead of leaving it over the content
function layoutCtx(){const d=docked();SHELL.classList.toggle('dock',d&&!ctxHidden);SHELL.classList.toggle('overlay',!d);if(d)setTree(!ctxHidden);else if(wasDock)setTree(false);wasDock=d}
function markNav(id){const n=navOf(id);SHELL.dataset.space=n.sp;
  document.querySelectorAll('.bnav a,.rail a.ri,.spaces a.sp').forEach(a=>{const on=(a.dataset.space||a.dataset.sp)===n.sp;a.classList.toggle('cur',on);if(on)a.setAttribute('aria-current','true');else a.removeAttribute('aria-current')});
  layoutCtx();return n}
$('#bmenu').addEventListener('click',()=>{setTree(!TW.open);if(TW.open)window.scrollTo(0,0)});
$('#ctxbtn').addEventListener('click',e=>{e.stopPropagation();
  if(docked()){ctxHidden=!ctxHidden;try{localStorage.setItem('ev-ctx',ctxHidden?'hidden':'shown')}catch(e){}layoutCtx()}else setTree(!TW.open)});
TW.addEventListener('click',e=>{if(e.target.closest('.tree a[href],.brand')&&!docked())setTree(false)});
TW.addEventListener('toggle',()=>{$('#bmenu').setAttribute('aria-expanded',TW.open);$('#ctxbtn').setAttribute('aria-expanded',TW.open)});
document.addEventListener('click',e=>{if(TW.open&&WIDE()&&!docked()&&!e.target.closest('.treewrap,#ctxbtn'))setTree(false)});
document.addEventListener('keydown',e=>{if(e.key==='Escape'&&TW.open&&WIDE()&&!docked()){setTree(false);$('#ctxbtn').focus()}});
matchMedia('(min-width:861px)').addEventListener('change',()=>{if(!docked())setTree(false);layoutCtx()});
function WIDE(){return !matchMedia('(max-width:860px)').matches}
$('.skip').addEventListener('click',e=>{e.preventDefault();const s=CUR(),h=s&&s.querySelector('h1');
  if(h){h.tabIndex=-1;h.focus();h.scrollIntoView({block:'start'})}});
function markTree(){
  document.querySelectorAll('.tree a.cur').forEach(a=>a.classList.remove('cur'));
  const id=curId(),n=markNav(id),box=document.querySelector('.ctx[data-space="'+n.sp+'"]')||document;
  const a=[...box.querySelectorAll('.tree a')].find(x=>x.getAttribute('href')==='#'+id)||(n.up&&box.querySelector('.tree a[href="#'+n.up+'"]'));
  if(a){a.classList.add('cur');let p=a.parentElement;while(p&&!p.classList.contains('tree')){if(p.tagName==='DETAILS')p.open=true;p=p.parentElement}
    const r=a.getBoundingClientRect(),w=document.querySelector('.treewrap');if(w&&(r.top<60||r.bottom>innerHeight))a.scrollIntoView({block:'center'})}}
function labels(){const dark=document.documentElement.dataset.theme==='dark';
  document.getElementById('theme').setAttribute('aria-pressed',dark);
  document.getElementById('theme-label').textContent=dark?T('Light','Jasny'):T('Dark','Ciemny');
  document.getElementById('theme').title=T('Light / dark theme','Motyw jasny / ciemny');document.getElementById('theme').setAttribute('aria-label',T('Dark theme','Ciemny motyw'));
  $('#q').placeholder=T('Search processes, messages, requirements…','Szukaj w treści…');
  {const mac=/Mac|iPhone|iPad/.test(navigator.platform||navigator.userAgent),k=$('#qkbd');k.textContent=mac?'⌘K':'Ctrl K';k.title=T('Press / or '+(mac?'⌘K':'Ctrl+K')+' to search','')}$('#q').setAttribute('aria-label',T('Search','Szukaj'));
  document.title=T('EV Intelligence: knowledge browser','EV Intelligence: przeglądarka wiedzy')}
function setTheme(dark,save){const r=document.documentElement;if(dark)r.dataset.theme='dark';else delete r.dataset.theme;
  labels();
  if(save){try{localStorage.setItem('ev-theme',dark?'dark':'light')}catch(e){}}
  if(G.stop){G.stop();initGraf()}}   // graf czyta kolory z CSS tylko przy starcie
document.getElementById('theme').addEventListener('click',()=>setTheme(document.documentElement.dataset.theme!=='dark',true));
function syncCrumbs(){const s=CUR(),c=s&&s.querySelector('.crumb');
  const up=D.nav.labels[navOf(curId()).sp];
  document.getElementById('crumbs').innerHTML=c?(c.textContent.trim()===up?'':'<span class="crumb-up">'+esc(up)+'</span><span class="crumb-sep" aria-hidden="true">/</span>')+c.innerHTML:'';const cc=document.querySelector('#crumbs .crumb-current');if(cc)cc.title=cc.textContent}
labels();
if('scrollRestoration' in history)history.scrollRestoration='manual';
window.addEventListener('load',()=>setTimeout(()=>window.scrollTo(0,0),0));
async function onHash(){const id=curId(),s=await show(id);if(!s)return;
  document.querySelectorAll('.cols.aopen').forEach(c=>asideOpen(c,false));pinLabels();
  syncCrumbs();if(id==='graf'){if(!G.stop)initGraf()}else if(G.stop)G.stop();if(id==='prezentacja')prInit(s);else if(PR.sec){prStop();prClear()}markTree();window.scrollTo(0,0);requestAnimationFrame(()=>window.scrollTo(0,0));
  if(id==='aktualizacje')syncState();remember(id,s);if(id==='start')showContinue(s);applyLens(s)}
// Protocol lens "Your stack" (UX v3.2, stage U4): the chosen versions are kept in local storage (ev-stack) and in the
// link (?stack=). A list ([data-lens]) hides the items ([data-protos]) of other versions and says how many it hides;
// "Show all" lifts the lens for that view until the stack changes. No choice means all versions.
const LV=D.lens||[],LIDS=LV.map(v=>v.id),LNAME=Object.fromEntries(LV.map(v=>[v.id,v.name]));
function readStack(){let v=new URLSearchParams(location.search).get('stack');if(v===null){try{v=localStorage.getItem('ev-stack')}catch(e){}}
  return (v||'').split(',').filter(x=>LIDS.includes(x))}
let STACK=readStack();const LALL=new Set();
function saveStack(){try{localStorage.setItem('ev-stack',STACK.join(','))}catch(e){}
  try{const q=new URLSearchParams(location.search);q.delete('stack');const rest=q.toString(),st=STACK.length?'stack='+STACK.join(','):'';
    history.replaceState(null,'',location.pathname+((st||rest)?'?'+[st,rest].filter(Boolean).join('&'):'')+location.hash)}catch(e){}}
const chip=x=>{const v=LV.find(y=>y.id===x);return '<span class="pchip"'+(v&&v.c?' style="--c:var('+v.c+')"':'')+'>'+esc(LNAME[x]||x)+'</span>'};
function lensChips(){$('#lenschips').innerHTML=STACK.length?STACK.map(chip).join(''):'<span class="lens-all">All versions</span>';
  $('#lensbtn').setAttribute('aria-label','Your stack: '+(STACK.length?STACK.map(x=>LNAME[x]).join(', '):'all versions'))}
const inStack=el=>{const p=(el.dataset.protos||'').split(' ').filter(Boolean);return !p.length||p.some(x=>STACK.includes(x))};
const andList=a=>a.length<2?a.join(''):a.slice(0,-1).join(', ')+' and '+a[a.length-1];
const NOUN={processes:['process','processes'],actions:['action','actions'],versions:['version','versions']};
// Version tabs (UX v3.2, stage U6): an action page shows one version card at a time, the first one in your stack;
// a message page links to the same message in the other versions. "your stack" follows the lens.
function vtabsInit(sec){sec.querySelectorAll('.otabs').forEach(t=>{
  t.querySelectorAll('[data-proto]').forEach(b=>{const s=b.querySelector('.vstack');if(s)s.textContent=STACK.includes(b.dataset.proto)?'your stack':''});
  const bs=[...t.querySelectorAll('button[role=tab]')];if(!bs.length||t.dataset.done)return;
  t.dataset.done='1';vsel(bs.find(b=>STACK.includes(b.dataset.proto))||bs[0])})}
function vsel(b){b.closest('.otabs').querySelectorAll('button[role=tab]').forEach(x=>{const on=x===b;x.setAttribute('aria-selected',on);x.tabIndex=on?0:-1;
  const p=document.getElementById(x.getAttribute('aria-controls'));if(p)p.hidden=!on})}
document.addEventListener('click',e=>{const b=e.target.closest('.otabs button[role=tab]');if(b)vsel(b)});
document.addEventListener('keydown',e=>{const b=e.target.closest&&e.target.closest('.otabs button[role=tab]');if(!b||!/^(ArrowLeft|ArrowRight|Home|End)$/.test(e.key))return;
  e.preventDefault();const all=[...b.parentElement.querySelectorAll('button[role=tab]')],i=all.indexOf(b);
  const n=all[e.key==='Home'?0:e.key==='End'?all.length-1:(i+(e.key==='ArrowRight'?1:all.length-1))%all.length];n.focus();vsel(n)});
// Source peek (UX v3.2, stage U6): a clause tag opens the registry entry of its document in a side sheet, without
// leaving the page; a tag outside the registry and an unavailable standard open it in amber and say why. A click with
// a modifier key still follows the link to the source page.
const PEEK=$('#peek'),PLRE=/[ąćęłńśźż]|(^|[^\p{L}])(oraz|się|dla|przez|jest|lub|albo|między|i|z|ze|w|we|na|od|po)(?=[^\p{L}.-]|$)/iu;   // as _pl() on the server, roughly
function peekCtx(t){let x='';const row=t.closest('tr');
  if(row){const c=[...row.cells].filter(c=>!c.contains(t)&&!c.querySelector('.tag')).map(c=>{const k=c.cloneNode(true);k.querySelectorAll('.muted').forEach(z=>z.remove());return k.textContent.replace(/\s+/g,' ').trim()});
    x=c.sort((a,b)=>b.length-a.length)[0]||''}
  else{const b=t.closest('li,p,dd');if(b){const k=b.cloneNode(true);k.querySelectorAll('.tag,.pchip').forEach(z=>z.remove());x=k.textContent.replace(/\s+/g,' ').trim()}}
  return x.length>=20?(x.length>600?x.slice(0,600)+'…':x):''}
function pkRow(k,v,raw){return v?'<dt>'+k+'</dt><dd>'+(raw?v:esc(v))+'</dd>':''}
function peekSource(t){const id=decodeURIComponent(t.getAttribute('href').slice(9)),s=D.sources[id]||{},inner=t.textContent.trim().replace(/^\[|\]$/g,''),
  sec=inner.startsWith(id)?inner.slice(id.length).trim():'',ctx=peekCtx(t),name=s.title_en||s.title||'';
  return '<div class="pk-head"><span class="pk-tag"><b>'+esc(id)+'</b>'+(sec?'<span>'+esc(sec)+'</span>':'')+'</span><span class="pk-st ok">'+_svg('check')+'In the registry</span></div>'
    +'<h2 class="pk-t">'+esc(s.file||name||id)+'</h2>'+(s.file&&name?'<p class="pk-sub">'+esc(name)+'</p>':s.file?'<p class="pk-sub">File name from the registry entry of '+esc(id)+'</p>':'')
    +(ctx?'<h3>What this base says here</h3><p class="pk-ctx">'+esc(ctx)+(PLRE.test(ctx)?' <span class="lang">PL</span>':'')+'</p>'
      +'<p class="pk-note">Paraphrase, not a quotation.'+(sec?' Open the document at '+esc(sec)+' to read the clause itself.':'')+'</p>':'')
    +'<h3>Registry entry</h3><dl class="pk-dl">'+pkRow('Document date',s.published)+pkRow('Retrieved',s.retrieved)
    +pkRow('Registry',s.registry?'<code>sources/'+esc(s.registry)+'</code>':'',1)+pkRow('Package',s.package?'<code>'+esc(s.package)+'</code>':'',1)
    +pkRow('Licence',s.licence)+pkRow('SHA-256',s.sha256?'<code title="'+esc(s.sha256)+'">'+esc(s.sha256.slice(0,16))+'…</code>':'',1)+'</dl>'
    +'<div class="pk-btns">'+(s.url?'<a class="pk-btn pri" href="'+esc(s.url)+'" target="_blank" rel="noopener noreferrer">Open document</a>':'')
    +'<button type="button" class="pk-btn" data-copy="'+esc('['+inner+']')+'">Copy citation</button></div>'
    +'<a class="pk-all" href="#zrodlo--'+esc(id)+'">'+(s.cites&&s.cites.length?'All '+s.cites.length+' citations of '+esc(id):'The source page of '+esc(id))+'</a>'}
function peekUnav(key){const u=(D.unav||{})[key]||{name:key};
  return '<div class="pk-head"><span class="pk-tag"><b>'+esc(key)+'</b></span><span class="pk-st warn">'+_svg('alert')+'Unavailable</span></div>'
    +'<h2 class="pk-t">'+esc(u.name||key)+'</h2>'
    +'<p class="pk-why">'+(u.paid?'A paid standard'+(u.no_purchase?' with no purchase planned (owner decision)':'')+'.':esc(u.access||'Not in the registry')+'.')
    +' Its text is not in this base, so nothing here is written from it.</p>'
    +(u.topic?'<h3>What it covers</h3><p>'+esc(u.topic)+'</p>':'')
    +(u.cited_by&&u.cited_by.length?'<h3>Documents that point to it</h3><ul class="pk-list">'+u.cited_by.map(x=>'<li>'+esc(x)+'</li>').join('')+'</ul>':'')
    +(u.links&&u.links.length?'<h3>Where to get it</h3><ul class="pk-list">'+u.links.map(x=>'<li><a href="'+esc(x.u)+'" target="_blank" rel="noopener noreferrer">'+esc(x.t)+'</a></li>').join('')+'</ul>':'')
    +'<a class="pk-all" href="#niedostepne">All unavailable standards</a>'}
function peekBad(t){return '<div class="pk-head"><span class="pk-tag"><b>'+esc(t.textContent.trim().replace(/^\[|\]$/g,''))+'</b></span><span class="pk-st warn">'+_svg('alert')+'Not in the registry</span></div>'
  +'<p class="pk-why">This tag names no document in <code>sources/*.yaml</code>, so the clause cannot be checked here.</p><a class="pk-all" href="#zrodla">All sources</a>'}
function peekOpen(t){const amber=!t.matches('a.tag');PEEK.classList.toggle('amber',amber);$('#peekh').textContent=amber?'Unavailable':'Source';
  $('#peekb').innerHTML=t.matches('a.tag')?peekSource(t):t.classList.contains('ndpeek')?peekUnav(t.dataset.unav):peekBad(t);
  PEEK.dataset.from='';if(!PEEK.open)PEEK.showModal();$('#peekb').scrollTop=0;$('#peekx').focus()}
document.addEventListener('click',e=>{if(e.button||e.ctrlKey||e.metaKey||e.shiftKey||e.altKey)return;
  const t=e.target.closest('a.tag[href^="#zrodlo--"],button.tag-bad,button.ndpeek');if(!t||t.closest('#peek'))return;e.preventDefault();peekOpen(t)});
addEventListener('hashchange',()=>{if(PEEK.open)PEEK.close()});
PEEK.addEventListener('click',e=>{if(e.target===PEEK||e.target.closest('#peekx')){PEEK.close();return}
  const c=e.target.closest('[data-copy]');if(c){const v=c.dataset.copy,done=()=>{c.textContent='Copied';setTimeout(()=>c.textContent='Copy citation',1500)};
    if(navigator.clipboard)navigator.clipboard.writeText(v).then(done,()=>{});return}
  if(e.target.closest('a[href^="#"]'))PEEK.close()});
// Keyboard (UX v3.2, stage U12, board States): one-key shortcuts outside text fields; the list is in the "?" dialog.
const KEYS=$('#keys');
function curSec(){return MAIN.querySelector('section:not([hidden])')}
function pageFilter(){const s=curSec();if(!s)return null;
  return [...s.querySelectorAll('.scf-q,.vfilter,input[type=search],input.filter')].find(x=>x.offsetParent!==null)||null}
function keyTabs(d){const s=curSec();if(!s)return false;
  const o=[...s.querySelectorAll('.otabs')].find(x=>x.offsetParent!==null);
  if(o){const all=[...o.querySelectorAll('button[role=tab]')],i=all.findIndex(b=>b.getAttribute('aria-selected')==='true'),n=all[(i+d+all.length)%all.length];if(n){n.focus();vsel(n)}return true}
  const v=[...s.querySelectorAll('.vtabs')].find(x=>x.offsetParent!==null);
  if(v){const all=[...v.querySelectorAll('button[data-v]')].filter(b=>!b.hidden),i=all.findIndex(b=>b.getAttribute('aria-pressed')==='true'),n=all[(i+d+all.length)%all.length];
    if(n){const g=n.closest('details');if(g)g.open=true;n.click();n.focus()}return true}
  const c=[...s.querySelectorAll('.c4tabs')].find(x=>x.offsetParent!==null);
  if(c){const all=[...c.querySelectorAll('button[data-ct]')],i=all.findIndex(b=>b.getAttribute('aria-selected')==='true'),n=all[(i+d+all.length)%all.length];if(n){n.click();n.focus()}return true}
  const p=[...s.querySelectorAll('.ptabs')].find(x=>x.offsetParent!==null);
  if(p){const all=[...p.querySelectorAll('button')],i=all.findIndex(b=>b.getAttribute('aria-selected')==='true'||b.classList.contains('on')),n=all[(i+d+all.length)%all.length];if(n){n.focus();ptab(n)}return true}
  return false}
function keyStep(d){const s=curSec(),b=s&&s.querySelector('.vwrap.pw .vi-nav[data-d="'+d+'"]');if(b&&!b.disabled){b.click();return true}return false}
document.addEventListener('keydown',e=>{const t=e.target;
  if(e.key==='Enter'&&e.shiftKey&&t.matches&&t.matches('a.tag[href^="#zrodlo--"],button.tag-bad,button.ndpeek')&&!t.closest('#peek')){e.preventDefault();peekOpen(t);return}
  if(e.ctrlKey||e.metaKey||e.altKey||t.isContentEditable||/^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName)||document.querySelector('dialog[open]:not(#keys)'))return;
  if(e.key==='?'){e.preventDefault();if(KEYS.open)KEYS.close();else{KEYS.showModal();$('#keysx').focus()}return}
  if(KEYS.open)return;
  if((e.key==='['||e.key===']')&&keyTabs(e.key===']'?1:-1)){e.preventDefault();return}
  if((e.key==='j'||e.key==='k')&&keyStep(e.key==='j'?1:-1))e.preventDefault()});
KEYS.addEventListener('click',e=>{if(e.target===KEYS||e.target.closest('#keysx'))KEYS.close()});
// Compare versions (UX v3.2, stage U7): "Changes only" hides the rows without a difference
document.addEventListener('click',e=>{const b=e.target.closest('[data-cmp]');if(!b)return;const t=b.closest('section').querySelector('.tbl.cmp');
  b.parentElement.querySelectorAll('[data-cmp]').forEach(x=>x.setAttribute('aria-pressed',x===b));if(t)t.classList.toggle('only-chg',b.dataset.cmp==='changes')});
// Processes toolbar (UX v4, stage V3): a text filter, one protocol, only processes with unavailable steps, the sort
// (A to Z or the most recently verified first) and the layout (grid or list, kept in this browser). The filter hides
// with a class, so the lens "Your stack" keeps its own hidden state.
function pfApply(bar){const sec=bar.closest('section'),g=sec&&sec.querySelector('.p4grid');if(!g)return;
  const q=bar.querySelector('input').value.trim().toLowerCase(),p=bar.dataset.p||'',u=bar.dataset.u==='1';let n=0;
  [...g.children].forEach(c=>{const ok=(!q||c.dataset.t.includes(q))&&(!p||c.dataset.protos.split(' ').includes(p))&&(!u||+c.dataset.u>0);
    c.classList.toggle('pf-off',!ok);if(ok&&!c.hidden)n++});
  const none=sec.querySelector('.p4none');if(none)none.hidden=n>0}
function pfSort(bar,k){const g=bar.closest('section').querySelector('.p4grid');if(!g)return;
  [...g.children].sort((a,b)=>k==='v'?(b.dataset.v.localeCompare(a.dataset.v)||a.dataset.s.localeCompare(b.dataset.s)):a.dataset.s.localeCompare(b.dataset.s)).forEach(c=>g.appendChild(c))}
function pfLayout(bar,l){const g=bar.closest('section').querySelector('.p4grid');if(g)g.classList.toggle('p4list',l==='list');
  bar.querySelectorAll('[data-pf-l]').forEach(x=>x.setAttribute('aria-pressed',x.dataset.pfL===l))}
function pfInit(sec){sec.querySelectorAll('[data-pf]').forEach(bar=>{let l='grid';try{l=localStorage.getItem('ev-plist')||'grid'}catch(e){}pfLayout(bar,l);pfApply(bar)})}
document.addEventListener('click',e=>{const b=e.target.closest('[data-pf-p],[data-pf-u],[data-pf-s],[data-pf-l]');if(!b)return;const bar=b.closest('[data-pf]');
  const press=a=>bar.querySelectorAll('['+a+']').forEach(x=>x.setAttribute('aria-pressed',x===b));
  if(b.hasAttribute('data-pf-p')){press('data-pf-p');bar.dataset.p=b.dataset.pfP}
  else if(b.hasAttribute('data-pf-u')){const on=b.getAttribute('aria-pressed')!=='true';b.setAttribute('aria-pressed',on);bar.dataset.u=on?'1':''}
  else if(b.hasAttribute('data-pf-s')){press('data-pf-s');pfSort(bar,b.dataset.pfS)}
  else{try{localStorage.setItem('ev-plist',b.dataset.pfL)}catch(e){}pfLayout(bar,b.dataset.pfL)}
  pfApply(bar)});
document.addEventListener('input',e=>{const bar=e.target.closest('[data-pf]');if(bar)pfApply(bar)});
// Actions (UX v4, stage V3): the protocol tabs keep the actions of one protocol, a category with none left is hidden and
// the counts follow; "Expand all" and "Collapse all" open or close every category of the page.
document.addEventListener('click',e=>{const b=e.target.closest('[data-af-p]');if(!b)return;const sec=b.closest('section'),p=b.dataset.afP;
  b.parentElement.querySelectorAll('[data-af-p]').forEach(x=>x.setAttribute('aria-pressed',x===b));
  sec.querySelectorAll('.a4acc').forEach(g=>{let n=0;g.querySelectorAll('.a4row').forEach(r=>{const ok=!p||r.dataset.protos.split(' ').includes(p);r.classList.toggle('pf-off',!ok);if(ok)n++});
    g.classList.toggle('pf-off',!n);const c=g.querySelector('.a4n');if(c)c.textContent=n+' '+(n===1?'action':'actions')})});
document.addEventListener('click',e=>{const b=e.target.closest('[data-acc]');if(!b)return;
  b.closest('section').querySelectorAll('details.a4acc,details.c4acc').forEach(x=>x.open=b.dataset.acc==='open')});
// Compare versions (UX v4, stage V3): one tab per pair of versions; without the script every pair shows.
document.addEventListener('click',e=>{const b=e.target.closest('[data-ct]');if(!b)return;const sec=b.closest('section');
  sec.querySelectorAll('[data-ct]').forEach(x=>x.setAttribute('aria-selected',x===b));
  sec.querySelectorAll('.c4panel').forEach(p=>p.classList.toggle('on',p.id===b.dataset.ct))});
function applyLens(sec){if(!sec)return;vtabsInit(sec);pwInit(sec);if(sec.id==='checklist')ckRender(sec);if(typeof scfApply==='function')scfApply(sec.querySelector('[data-scf]'));const id=sec.id,off=!STACK.length||LALL.has(id);
  sec.querySelectorAll('[data-lens]').forEach(c=>{const items=[...c.querySelectorAll('[data-protos]')];let hid=[];
    items.forEach(el=>{const h=!off&&!inStack(el);el.hidden=h;if(h)hid.push(el)});
    c.querySelectorAll('.lgroup').forEach(g=>{const it=[...g.querySelectorAll('[data-protos]')];g.hidden=it.length>0&&it.every(x=>x.hidden)});
    let bar=c.previousElementSibling;if(!bar||!bar.classList.contains('lensbar')){bar=document.createElement('div');bar.className='lensbar';c.before(bar)}
    const n=NOUN[c.dataset.lens]||['item','items'],nn=k=>k+' '+(k===1?n[0]:n[1]),shown=items.length-hid.length;
    const other=[...new Set(hid.flatMap(el=>el.dataset.protos.split(' ')).filter(x=>x&&!STACK.includes(x)))].sort().map(x=>LNAME[x]||x);
    let t='';
    if(STACK.length&&LALL.has(id))t='<span>Showing all versions.</span><button type="button" class="linkbtn" data-lens-back>Back to your stack</button>';
    else if(hid.length&&shown)t='<span>'+(c.dataset.lens==='versions'?'Your stack first. '+nn(hid.length)+' outside it: '+esc(andList(other))+'.'
        :'Showing '+nn(shown)+' in your stack; '+hid.length+' more in '+esc(andList(other))+'.')+'</span><button type="button" class="linkbtn" data-lens-all>Show all '+items.length+'</button>';
    else if(hid.length)t='<span><b>No '+n[1]+' in your stack.</b> They exist in other versions of this base.</span><button type="button" class="lens-other" data-lens-all>Show '+nn(hid.length)+' in '+esc(andList(other))+'</button>';
    bar.innerHTML=t?'<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 5h18l-7 8v6l-4 2v-8z"/></svg>'+t:'';bar.hidden=!t});pfInit(sec)}
MAIN.addEventListener('click',e=>{const a=e.target.closest('[data-lens-all],[data-lens-back]');if(!a)return;const sec=a.closest('section');
  if(a.hasAttribute('data-lens-all'))LALL.add(sec.id);else LALL.delete(sec.id);
  if(sec.id==='szukaj')szukaj($('#q').value);else applyLens(sec)});
function setStack(list){STACK=LIDS.filter(x=>list.includes(x));LALL.clear();saveStack();lensChips();const s=CUR();applyLens(s);if(s&&s.id==='szukaj')szukaj($('#q').value)}
const LP=$('#lenspop'),LB=$('#lensbtn');
function lensOpen(o){LP.hidden=!o;LB.setAttribute('aria-expanded',o);if(o){LP.querySelectorAll('input').forEach(i=>i.checked=STACK.includes(i.value));LP.querySelector('input').focus()}}
LB.addEventListener('click',e=>{e.stopPropagation();lensOpen(LP.hidden)});
$('#lensapply').addEventListener('click',()=>{setStack([...LP.querySelectorAll('input:checked')].map(i=>i.value));lensOpen(false);LB.focus()});
$('#lensnone').addEventListener('click',()=>{LP.querySelectorAll('input').forEach(i=>i.checked=false)});
document.addEventListener('click',e=>{if(!LP.hidden&&!e.target.closest('.lens'))lensOpen(false)});
document.addEventListener('keydown',e=>{if(e.key==='Escape'&&!LP.hidden){lensOpen(false);LB.focus()}});
lensChips();if(new URLSearchParams(location.search).has('stack'))saveStack();
// "Continue" on Explore (UX v3.2, stage U3): the pages opened last, kept in this browser only (local storage ev-recent).
const KIND=[['proces--','Process'],['akcja--','Action'],['komunikat--','Message'],['wymagania--','Requirements'],['aktor--','Actor'],
  ['protokol--','Protocol'],['porownaj--','Comparison'],['checklist','Checklist'],['konfiguracja--','Site configuration'],['skill--','Skill'],['plik--','File'],['zrodlo--','Source'],['dom--','Domain'],['sub--','Subdomain']];
function recent(){try{return JSON.parse(localStorage.getItem('ev-recent')||'[]').filter(r=>r&&r.id&&known(r.id))}catch(e){return[]}}
function remember(id,s){if(navOf(id).sp==='explore')return;const h=s.querySelector('h1');if(!h)return;const c=h.cloneNode(true);
  c.querySelectorAll('.lang,.id,.pchip,button').forEach(x=>x.remove());const t=c.textContent.replace(/\s+/g,' ').trim();if(!t)return;
  const k=(KIND.find(x=>id.startsWith(x[0]))||[0,D.nav.labels[navOf(id).sp]])[1];
  const list=[{id,t,k}].concat(recent().filter(r=>r.id!==id)).slice(0,5);try{localStorage.setItem('ev-recent',JSON.stringify(list))}catch(e){}}
function showContinue(s){const ul=s.querySelector('#cont-list');if(!ul)return;const list=recent();
  ul.innerHTML=list.map(r=>'<li><span class="ck">'+esc(r.k)+'</span><a href="#'+esc(r.id)+'">'+esc(r.t)+'</a></li>').join('');
  s.querySelector('#cont-empty').hidden=list.length>0;s.querySelector('#cont-clear').hidden=!list.length}
MAIN.addEventListener('click',e=>{if(!e.target.closest('#cont-clear'))return;try{localStorage.removeItem('ev-recent')}catch(x){}showContinue(e.target.closest('section'))});
// The server also serves the large Explore photo; the static page keeps the small one embedded.
// "Knowledge synced" (F5-15): computed from last_successful_sync_at of the sources in the platform database, from
// /site/api/status. A static file has no such data, so the indicator stays hidden there.
function ago(iso){const m=Math.round((Date.now()-Date.parse(iso))/60000);
  return m<1?T('just now',''):m<60?m+' min '+T('ago',''):m<2880?Math.round(m/60)+' h '+T('ago',''):Math.round(m/1440)+' '+T('days ago','')}
function syncState(){if(!SRV)return;get('api/status','json').then(st=>{const el=$('#sync'),tx=$('#sync-text');let text,tip,warn=false;
  const s=st.summary||{};
  if(st.database==='not_configured'){text=T('Sync: no database','');tip=T('The server runs without the platform database (EV_DB_URL), so the sync state is unknown.','')}
  else if(st.database!=='ok'){text=T('Sync state unavailable','');tip=T('The platform database did not answer.','');warn=true}
  else if(!s.last_successful_sync_at){text=T('Never synced','');tip=T('No source has a successful sync yet.','');warn=true}
  else{text=T('Knowledge synced','')+' '+ago(s.last_successful_sync_at);
    tip=T('Last successful sync','')+': '+s.last_successful_sync_at.slice(0,16).replace('T',' ')+' UTC · '+s.synced+'/'+s.enabled+' '+T('fetched sources synced','')
      +(s.failed?' · '+s.failed+' '+T('failed or waiting for a person',''):'')+(s.never_synced?' · '+s.never_synced+' '+T('never synced',''):'');
    warn=!!(s.failed||s.never_synced)}
  tx.textContent=text;el.title=tip;el.setAttribute('aria-label',text+'. '+tip);el.classList.toggle('warn',warn);el.hidden=false})
  .catch(()=>{})}
if(SRV){syncState();setInterval(()=>{if(!document.hidden)syncState()},300000)}
const NARROW=matchMedia('(max-width:860px)').matches;TW.open=false;markNav(curId());   // open only for a page without JavaScript
addEventListener('hashchange',onHash);onHash();   // :target bywa gotowe dopiero po load
</script></body></html>
"""


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", default=str(DEFAULT_OUT), help="plik wynikowy HTML")
    a = ap.parse_args(argv)
    data = build_data(ROOT)
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render(data), encoding="utf-8")
    n_tags = sum(s["tags"] for s in data["skills"].values())
    print(f"✓ {out} — {len(data['skills'])} skilli, {len(data['files'])} plików, {n_tags} znaczników, "
          f"{len(data['sources'])} dokumentów, {len(data['unavailable'])} wpisów niedostępnych")
    return 0


if __name__ == "__main__":
    import sys as _sys
    for _stream in (_sys.stdin, _sys.stdout, _sys.stderr):   # Windows: konsola/rura bywa w cp125x, a narzędzia mówią UTF-8
        if _stream is not None and hasattr(_stream, "reconfigure"):
            _stream.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
