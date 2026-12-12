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
import html
import json
import re
import sys
import urllib.parse
from collections import defaultdict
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
        if "notka" in st:
            lines = _wrap(str(st["notka"]), width - 2 * SQ_PAD - 28)
            chips, ch = _chips(str(st.get("zrodla", "")), SQ_PAD + 14, y + 12 + 18 * len(lines), linker, width - 2 * SQ_PAD - 28)
            h = 16 + 18 * len(lines) + (ch + 8 if ch else 0)
            body.append(f'<rect class="sq-note" x="{SQ_PAD}" y="{y}" width="{width - 2 * SQ_PAD}" height="{h}" rx="8"/>')
            body += [f'<text class="sq-notet" x="{SQ_PAD + 14}" y="{y + 20 + 18 * k}">{html.escape(l)}</text>' for k, l in enumerate(lines)]
            body.append(chips)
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
        chips, ch = _chips(str(st.get("zrodla", "")), left + 30, ay + 8, linker, span - 40)
        body.append(chips)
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
            unavailable.append({"name": _tr(en_e.get("name_en"), name), "access": _tr(en_access.get(access), access),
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


# Ikony kreskowe (siatka 24 px) w stylu repozytorium internal-repo.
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
}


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


def _note(crumb: str | list[str], article: str, aside: str = "") -> str:
    """Okruszki: lista elementów HTML (ostatni = bieżący) albo jeden element. JS kopiuje je do górnego paska."""
    parts = [crumb] if isinstance(crumb, str) else crumb
    sep = '<span class="crumb-sep" aria-hidden="true">/</span>'
    trail = sep.join(f'<span class="{"crumb-current" if i == len(parts) - 1 else "crumb-up"}">{p}</span>'
                     for i, p in enumerate(parts))
    return (f'<div class="crumb">{trail}</div><div class="cols"><article>{article}</article>'
            + (f'<aside>{aside}</aside>' if aside else "") + "</div>")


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


def tree(d: dict) -> str:
    h = ['<nav class="tree" aria-label="Categories">', _a("start", L("Explore", "Przeglądaj"), "top", icon="search"),
         _a("procesy", L("Processes", "Procesy"), "top", icon="flow"), _a("akcje", L("Actions", "Akcje"), "top", icon="bolt"),
         _a("aktorzy", L("Actors", "Uczestnicy"), "top", icon="users"), _a("techniczny", L("Technical", "Technical"), "top", icon="code"),
         _a("konfiguracje", L("Site configurations"), "top", icon="home"),
         _a("prezentacja", L("Processes step by step"), "top", icon="flow"),
         '<div class="sb-sep" role="separator"></div>',
         _a("wymagania", L("Requirements", "Wymagania"), "top", icon="file"),
         _a("mapa", L("Coverage map", "Mapa pokrycia"), "top", icon="overview"),
         _a("graf", L("Dependency graph", "Graf zależności"), "top js-on", icon="graph"),
         _a("aktualizacje", L("Knowledge updates"), "top", icon="sync"),
         _a("systems", L("Company systems"), "top", icon="server"),
         _a("audits", L("Audit runs"), "top", icon="check"),
         _a("company-processes", L("Company processes"), "top", icon="flow"),
         '<div class="sb-sep" role="separator"></div>',
         f'<details open><summary>{L("Categories (taxonomy)", "Kategorie (taksonomia)")}</summary>']
    for dom in d["domains"]:
        g = _gaps(dom)
        tip = _n(g, "subdomain") + " without a skill"
        badge = f' <span class="gap" title="{tip}" aria-label="{tip}">{g}</span>' if g else ""
        h.append(f'<details><summary>{_a(f"dom--{dom["id"]}", dom["name"], title=_txt(dom["name"], "en") + " · " + dom["id"])}{badge}</summary>')
        for s in dom["subdomains"]:
            gap = f' <span class="gap" title="no skill covers this subdomain">{L("gap", "luka")}</span>' if not s["skills"] else ""
            h.append(f'<div class="leaf">{_a(f"sub--{s["id"]}", s["name"], title=_txt(s["name"], "en") + " · " + s["id"])}{gap}</div>')
        h.append("</details>")
    h.append(f'</details><details><summary>{L("Skills", "Skille")}</summary>')
    for n, s in d["skills"].items():
        h.append(f'<details><summary>{_a(f"skill--{n}", n)}</summary>')
        for f in s["files"]:
            h.append(f'<div class="leaf">{_a(f"plik--{n}--{f}", _stem(f))}</div>')
        h.append("</details>")
    ns, nu = len(d["sources"]), len(d["unavailable"])
    h.append(f'</details><div class="sb-sep" role="separator"></div>'
             f'{_a("zrodla", L(f"Sources ({ns})", f"Źródła ({ns})"), "top", icon="file")}'
             f'{_a("niedostepne", L(f"Unavailable ({nu})", f"Niedostępne ({nu})"), "top", icon="lock")}</nav>')
    return "".join(h)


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
    art = (f'<h1>{L("Knowledge about electric vehicle charging", "Wiedza o ładowaniu pojazdów elektrycznych")}</h1>'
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


def view_dom(d: dict, dom: dict) -> str:
    files = [f for f in d["files"] if f["skill"] in dom["skills"]]
    gap_html = f'<span class=gap>{L("gap", "luka")}</span>'
    rows = "".join(f'<tr><td>{_a_sub(s)}</td><td>{", ".join(_a_skill(k) for k in s["skills"]) or gap_html}'
                   f'</td><td>{"; ".join(_e(t) for t in s["topics"])}</td></tr>' for s in dom["subdomains"])
    art = (f'<h1>{_e(dom["name"])} <span class="id" title="{ID_TITLE}">{_e(dom["id"])}</span></h1>'
           + _props(L("priority", "priorytet") + f": {_e(dom['priority'])}",
                    L("skills", "skille") + ": " + (", ".join(_a_skill(k) for k in dom["skills"]) or "—"))
           + _tags(L("domain", "domena"), dom["id"], dom["priority"]) + f'<p>{_e(dom["description"])}</p>'
           + f'<h2>{L("Subdomains", "Poddomeny")}</h2><div class="tbl"><table><tr><th>{L("Subdomain", "Poddomena")}</th>'
             f'<th>{L("Skill", "Skill")}</th><th>{L("Topics", "Tematy")}</th></tr>{rows}</table></div>'
           + f'<h2>{L("Content files", "Pliki z treścią")}</h2><ul>'
           + "".join(f'<li>{_a_file(f["skill"], f["file"], f["skill"] + " / " + _stem(f["file"]))}'
                     f' <span class="muted">— {_e(f["title"])} ({L(f"{f["tags"]} tags", f"{f["tags"]} znaczników")})</span></li>'
                     for f in files) + "</ul>")
    counts: dict[str, int] = defaultdict(int)
    for i, s in d["sources"].items():
        n = sum(1 for c in s["cites"] if c["skill"] in dom["skills"])
        if n:
            counts[i] = n
    ids = sorted(counts, key=lambda i: -counts[i])
    gaps = [s for s in dom["subdomains"] if not s["skills"]]
    aside = (_panel(L("Documents the domain is based on", "Dokumenty, na których opiera się domena"), _doc_list(d, ids, counts))
             + (_panel(L("Gaps", "Luki"), "".join(f'<div class="li">{_a_sub(s)}</div>' for s in gaps)) if gaps else ""))
    return _note([L("Categories", "Kategorie"), _e(dom["name"])], art, aside)


def view_sub(d: dict, dom: dict, s: dict) -> str:
    owner = (", ".join(_a_skill(k) for k in s["skills"]) if s["skills"]
             else f'<span class="gap">{L("gap: no skill covers this subdomain", "luka: żaden skill nie obejmuje tej poddomeny")}</span>')
    files = [f for f in d["files"] if f["skill"] in s["skills"]]
    art = (f'<h1>{_e(s["name"])} <span class="id" title="{ID_TITLE}">{_e(s["id"])}</span></h1>'
           + _props(L("domain", "domena") + ": " + _a_dom(dom), L("priority", "priorytet") + f": {_e(s['priority'])}",
                    "skill: " + owner)
           + _tags(L("subdomain", "poddomena"), dom["id"], s["id"], L("gap", "luka") if not s["skills"] else "")
           + f'<h2>{L("Topics", "Tematy")}</h2><ul>' + "".join(f"<li>{_e(t)}</li>" for t in s["topics"]) + "</ul>"
           + (f'<h2>{L("Skill files of this subdomain", "Pliki skilli tej poddomeny")}</h2><ul>' + "".join(
               f'<li>{_a_file(f["skill"], f["file"], f["skill"] + " / " + _stem(f["file"]))} <span class="muted">— '
               f'{_e(f["title"])}</span></li>' for f in files) + "</ul>" if files else "")
           + '<p class="muted">' + LH("A skill is responsible for the subdomain according to the taxonomy; not every topic has "
                                      "to be described yet.",
                                      "Skill odpowiada za poddomenę według taksonomii; nie każdy temat musi być już opisany.") + '</p>')
    sib = "".join(f'<div class="li{" cur" if x is s else ""}">{_a_sub(x)}</div>' for x in dom["subdomains"])
    return _note([L("Categories", "Kategorie"), _a(f"dom--{dom["id"]}", dom["name"]), _e(s["name"])], art,
                 _panel(L("Other subdomains", "Inne poddomeny"), sib))


def view_skill(d: dict, n: str) -> str:
    s = d["skills"][n]
    files = {(f["skill"], f["file"]): f for f in d["files"]}
    art = (f'<h1>{_e(n)}</h1>' + _props(L(f"{s['tags']} tags", f"{s['tags']} znaczników"),
                                        L("reviewed", "przegląd") + f" {_e(s['przeglad'])}")
           + f'<p>{_e(s["description"])}</p><p class="muted">{_e(s["katalog"])}</p><h2>{L("Files", "Pliki")}</h2><ul>'
           + "".join(f'<li>{_a_file(n, f)} <span class="muted">— {_e(files[(n, f)]["title"])} · '
                     f'{L(f"{files[(n, f)]["tags"]} tags", f"{files[(n, f)]["tags"]} znaczników")}</span></li>'
                     for f in s["files"]) + "</ul>")
    subs = [x for dom in d["domains"] for x in dom["subdomains"] if n in x["skills"]]
    aside = (_panel(L("Categories", "Kategorie"), "".join(f'<div class="li">{_a_dom(x)}</div>' for x in _skill_domains(d, n))
                    + "".join(f'<div class="li sub">{_a_sub(x)}</div>' for x in subs))
             + _panel(L("Source documents", "Dokumenty źródłowe"),
                      _doc_list(d, s["docs"], {i: sum(1 for c in d["sources"][i]["cites"] if c["skill"] == n)
                                               for i in s["docs"]})))
    return _note([L("Skills", "Skille"), _e(n)], art, aside)


def view_file(d: dict, f: dict) -> str:
    doms = _skill_domains(d, f["skill"])
    art = (_props("skill: " + _a_skill(f["skill"]), L("categories", "kategorie") + ": " + ", ".join(_a_dom(x) for x in doms),
                  L(f"{f['tags']} tags", f"{f['tags']} znaczników")) + _tags(*[x["id"] for x in doms]) + f["html"])
    counts = defaultdict(int)
    for i, s in d["sources"].items():
        counts[i] = sum(1 for c in s["cites"] if c["skill"] == f["skill"] and c["file"] == f["file"])
    back = "".join(f'<div class="li">{_a_file(b["skill"], b["file"], b["skill"] + " / " + _stem(b["file"]))}'
                   f'<div class="snip">…{_e(b["snippet"])}…</div></div>' for b in f["backlinks"])
    nb = len(f["backlinks"])
    aside = (_panel(L(f"Backlinks ({nb})", f"Linki zwrotne ({nb})"), back)
             + _panel(L("Outgoing links: sources", "Linki wychodzące — źródła"), _doc_list(d, f["docs"], counts)))
    return _note([L("Skills", "Skille"), _a(f"skill--{f["skill"]}", f["skill"]), _e(_stem(f["file"]))], art, aside)


def view_zrodla(d: dict) -> str:
    by = defaultdict(list)
    for i, s in d["sources"].items():
        by[s["registry"]].append((i, s))
    h = [f'<h1>{L("Source documents", "Dokumenty źródłowe")}</h1><p class="muted">'
         + LH("The <code>sources/*.yaml</code> registry: address, retrieval date, SHA-256, licence. The texts of the "
              "documents are not part of the browser.",
              "Rejestr <code>sources/*.yaml</code>: adres, data pobrania, SHA-256, licencja. Teksty dokumentów nie są częścią "
              "przeglądarki.") + '</p>']
    for r, items in by.items():
        h.append(f'<h2>{_e(r)}</h2><div class="tbl"><table><tr><th>ID</th><th>{L("Document", "Dokument")}</th>'
                 f'<th>{L("Citations", "Cytowań")}</th></tr>')
        h += [f'<tr><td>{_a_src(i)}</td><td>{_e(s["title"])}</td><td>{len(s["cites"]) or "<span class=warn>0</span>"}</td></tr>'
              for i, s in items]
        h.append("</table></div>")
    return _note(L("Sources", "Źródła"), "".join(h))


def view_zrodlo(d: dict, i: str, s: dict) -> str:
    url = f'<a href="{_e(s["url"])}" target="_blank" rel="noopener noreferrer">{_e(s["url"])}</a>' if s["url"] else "—"
    by = defaultdict(list)
    for c in s["cites"]:
        by[(c["skill"], c["file"])].append(c)
    art = (f'<h1>{_e(i)}</h1><p><b>{_e(s["title"])}</b></p>'
           + _props(L("document date", "data dokumentu") + f" {_e(s['published'])}" if s.get("published") else "",
                    L("retrieved", "pobrano") + f" {_e(s.get('retrieved') or '—')}",
                    L("registry", "rejestr") + f" <code>sources/{_e(s['registry'])}</code>",
                    L("package", "pakiet") + f" {_e(s['package'])}" if s["package"] else "")
           + f'<p>URL: {url}</p><p>{L("Licence", "Licencja")}: {_e(s["licence"]) or "—"}</p>'
             f'<p class="muted">SHA-256: <code>{_e(s["sha256"]) or "—"}</code></p>'
           + (f'<p class="muted">{_e(s["note"])}</p>' if s["note"] else "")
           + (f'<p class="warn-box">{L("A newer snapshot of this data set is registered")}: {_a_src(s["superseded_by"])}. '
              f'{L("Figures cited from this entry keep its date.")}</p>' if s.get("superseded_by") else "")
           + f'<h2>{L(f"Cited in ({len(s["cites"])})", f"Cytowany w ({len(s["cites"])})")}</h2>'
           + "".join(f'<details class="card"><summary>{_a_file(sk, f, sk + " / " + _stem(f))} <span class="muted">· {len(cs)}</span>'
                     "</summary><ul>" + "".join(f'<li><code>[{_e(c["tag"])}]</code> <span class="muted">{L("line", "linia")} {c["line"]}</span></li>'
                                                for c in cs) + "</ul></details>" for (sk, f), cs in by.items()))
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
    rows = "".join(f'<tr><td>{badge(u)}{_e(u["name"])}{f"<br><span class=muted>{_e(u["note"])}</span>" if u["note"] else ""}</td>'
                   f'<td>{_e(u["access"])}{nobuy(u)}</td><td>{_e(u["topic"])}</td><td>{"<br>".join(_e(x) for x in u["cited_by"])}</td>'
                   f'<td>{"<br>".join(_a_skill(x) if x in d["skills"] else _e(x) for x in u["skills"])}</td>'
                   f'<td>{_where(u)}</td></tr>'
                   for u in d["unavailable"])
    return _note(L("Unavailable", "Niedostępne"),
                 f'<h1>{L("Unavailable standards and documents", "Normy i dokumenty niedostępne")}</h1><p class="muted">'
                 + LH("Entries from <code>sources/niedostepne.yaml</code>. These are not sources: the knowledge base does not "
                      "describe their content and says so in the first sentence of an answer.",
                      "Wpisy z <code>sources/niedostepne.yaml</code>. To nie są źródła: baza nie opisuje ich treści i mówi o tym "
                      "w pierwszym zdaniu odpowiedzi.")
                 + '</p><div class="tbl"><table>'
                 f'<tr><th>{L("Document", "Dokument")}</th><th>{L("Access", "Dostęp")}</th><th>{L("Topic", "Temat")}</th>'
                 f'<th>{L("Referenced by", "Przywołany przez")}</th><th>{L("In skills", "W skillach")}</th>'
                 f'<th>{L("Where to look", "Gdzie szukać")}</th></tr>'
                 + rows + "</table></div>")


def view_mapa(d: dict) -> str:
    gap_html = f'<span class=gap>{L("gap", "luka")}</span>'
    h = [f'<h1>{L("Coverage map", "Mapa pokrycia")}</h1><p class="muted">'
         + LH("All subdomains with their owner from the taxonomy; gap = a subdomain without a skill.",
              "Wszystkie poddomeny z właścicielem z taksonomii; luka = poddomena bez skilla.") + '</p>']
    for dom in d["domains"]:
        g = _gaps(dom)
        h.append(f'<h2>{_a_dom(dom)}{f" <span class=gap>· {L(f"{g} gaps", f"{g} luk")}</span>" if g else ""}</h2>'
                 f'<div class="tbl"><table><tr><th>{L("Subdomain", "Poddomena")}</th><th>Skill</th><th>{L("Topics", "Tematy")}</th></tr>')
        h += [f'<tr><td>{_a_sub(s)}</td><td>{", ".join(_a_skill(k) for k in s["skills"]) or gap_html}</td>'
              f'<td class="muted">{"; ".join(_e(t) for t in s["topics"])}</td></tr>' for s in dom["subdomains"]]
        h.append("</table></div>")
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
            out.append(f'<span class="tag tag-bad">[{_e(inner)}]</span>')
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
                + (f'<span class="gap">{L("paid standard", "norma płatna")}</span> ' if paid else "") + f'<b>{_e(n)}</b>')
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
            + (f'<p class="muted">{L("Used in variants", "Występuje w wariantach")}:</p>' + _list(used) if used else ""))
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
        zr = " ".join(f"[{str(t).strip('[]')}]" for t in s.get("sources") or [])
        if s.get("from") and s.get("to") and s["from"] != s["to"]:
            kl = (f"sqb-{s['boundary']}" if s.get("boundary") else "") + (" sq-nd" if s.get("unavailable") else "")
            rows.append({"od": s["from"], "do": s["to"], "tekst": text, "zrodla": zr, "klasa": kl.strip()})
        else:
            rows.append({"notka": text, "zrodla": zr})
    if len(people) < 2:
        return ""
    spec = {"tytul": v.get("title", v["id"]), "uczestnicy": [{"id": a, "nazwa": _txt(_actor_name(a), "en")} for a in people],
            "kroki": rows}
    return render_sequence(yaml.safe_dump(spec, allow_unicode=True, sort_keys=False), linker, col=290)


def _split_title(t: str) -> tuple[str, str]:
    """Tytuł procesu „Nazwa (OCPP 1.6: A, B, C)” → („Nazwa”, „OCPP 1.6: A, B, C”); bez nawiasu na końcu bez zmian."""
    m = re.match(r"^(.+?)\s*\((.+)\)\s*$", t)
    return (m[1], m[2]) if m else (t, "")


def _proto_name(x: str) -> str:
    name, _, ver = x.partition("-")
    return f"{name.upper()} {ver}".strip()


def _a_proto(x: str) -> str:
    return f'<a class="pchip" href="#protokol--{_e(x)}">{_e(_proto_name(x))}</a>'


def _proc_protocols(p: dict) -> list[str]:
    return sorted({x for s in p.get("steps") or [] for x in s.get("protocols") or []})


def protocol_ids(d: dict) -> list[str]:
    kb = d["kb"]
    out = {x for p in kb["processes"].values() for x in _proc_protocols(p)}
    out |= {v.get("protocol") for a in kb["actions"].values() for v in a.get("variants") or [] if v.get("protocol")}
    out |= {m.get("protocol") for m in kb["messages"].values() if m.get("protocol")}
    return sorted(out)


def _proc_card(i: str, p: dict) -> str:
    """Karta procesu: metadane nad tytułem, tytuł bez listy komunikatów (ta w szarym podtytule), chipy protokołów, opis
    przycięty do kilku linii (pełny opis jest na stronie procesu)."""
    main, sub = _split_title(str(p.get("title", i)))
    sub = sub.partition(":")[2].strip()               # protokół jest w chipach; zostaje lista komunikatów po dwukropku
    steps, variants = p.get("steps") or [], p.get("variants") or []
    meta = f'{_n(len(steps), "step")} · {_n(len(variants), "variant")} · ' + ", ".join(_e(_actor_name(a)) for a in p.get("actors") or [])
    return (f'<div class="card pcard"><div class="pmeta muted">{meta}</div><a href="#proces--{_e(i)}"><b>{_e(main)}</b></a>{_pl(str(p.get("title", i)) + " " + str(p.get("summary", "")))}'
            + (f'<div class="psub muted" title="{_e(sub)}">{_e(sub)}</div>' if sub else "")
            + f'<div class="pchips">{"".join(_a_proto(x) for x in _proc_protocols(p))}</div>'
            + f'<p class="clamp">{_e(p.get("summary", ""))}</p></div>')


def view_procesy(d: dict) -> str:
    cards = "".join(_proc_card(i, p) for i, p in d["kb"]["processes"].items())
    art = (f'<h1>{L("Processes", "Procesy")}</h1><p class="muted">'
           + LH("End-to-end flows with the communication boundaries between participants. Every step has a source tag or the "
                "mark that the source does not specify it.",
                "Przepływy od początku do końca z granicami komunikacji między uczestnikami. Każdy krok ma znacznik źródła "
                "albo informację, że źródło go nie określa.") + '</p><div class="grid">' + (cards or "—") + "</div>")
    return _note(L("Processes", "Procesy"), art)


def view_protokol(d: dict, x: str) -> str:
    kb = d["kb"]
    procs = [(i, p) for i, p in kb["processes"].items() if x in _proc_protocols(p)]
    acts = [(i, a) for i, a in kb["actions"].items() if any(v.get("protocol") == x for v in a.get("variants") or [])]
    msgs = [i for i, m in kb["messages"].items() if m.get("protocol") == x]
    art = (f'<h1>{_e(_proto_name(x))} <span class="id">{_e(x)}</span></h1>'
           + _props(_n(len(procs), "process", "processes"), _n(len(acts), "action"), _n(len(msgs), "message"))
           + f'<h2>{L("Processes", "Procesy")}</h2>'
           + (f'<div class="grid">{"".join(_proc_card(i, p) for i, p in procs)}</div>' if procs
              else f'<p class="muted">{L("No process uses this protocol yet.", "Żaden proces nie używa jeszcze tego protokołu.")}</p>')
           + (f'<h2>{L("Actions", "Akcje")}</h2><ul>' + "".join(f'<li><a href="#akcja--{_e(i)}">{_e(a.get("title", i))}</a></li>' for i, a in acts) + "</ul>" if acts else "")
           + (f'<h2>{L("Messages", "Komunikaty")} <span class="muted">· {len(msgs)}</span></h2><p class="mlist">'
              + " ".join(_a_msg(m) for m in msgs) + "</p>" if msgs else ""))
    return _note([L("Protocols", "Protokoły"), _e(_proto_name(x))], art)


def _structurizr_link(pid: str, p: dict) -> str:
    """Pobranie procesu jako Structurizr DSL (widok dynamiczny na wariant); plik jest w stronie, nic nie jest wysyłane."""
    dsl = export_structurizr.process_to_dsl(pid, p, {k: v[0] for k, v in ACTORS.items()})
    href = "data:text/plain;charset=utf-8," + urllib.parse.quote(dsl)
    return (f'<p><a class="btn" download="{_e(pid)}.dsl" href="{href}">{L("Download Structurizr DSL", "Pobierz Structurizr DSL")}</a> '
            f'<span class="muted">{L("dynamic views, one per variant; open in Structurizr (Lite or on-premises)", "widoki dynamiczne, po jednym na wariant; otwórz w Structurizr (Lite albo on-premises)")}</span></p>')


def view_proces(d: dict, pid: str, p: dict, linker: Linker) -> str:
    steps = p.get("steps") or []
    n_unav = sum(1 for s in steps if s.get("unavailable"))
    legend = " ".join(_bd(b) for b in dict.fromkeys(s.get("boundary") for s in steps if s.get("boundary")))
    def variant_panel(v: dict) -> str:
        bds = list(dict.fromkeys(s.get("boundary") for i in v.get("sequence") or [] for s in steps if s["id"] == i and s.get("boundary")))
        legend = " ".join(_bd(b) for b in bds) + (f' <span class="nd">{L("dashed red = standard not available", "czerwona przerywana = norma niedostępna")}</span>'
                                                  if any(s.get("unavailable") for i in v.get("sequence") or [] for s in steps if s["id"] == i) else "")
        return (f'<p class="muted">{_e(v.get("condition", ""))}</p><p>{legend}</p>' + _variant_diagram(d, p, v, linker)
                + "<ol>" + "".join(f'<li>{_e(next((s["name"] for s in steps if s["id"] == i), i))}</li>' for i in v.get("sequence") or [])
                + "</ol>" + _not_specified(v.get("not_specified")) + f'<p>{_tag_refs(d, v.get("sources"))}</p>' + _unavail(d, v.get("unavailable")))
    variants = "".join(f'<details class="card vcard"{" open" if k == 0 else ""}><summary><b>{_e(v.get("title", v["id"]))}</b></summary>{variant_panel(v)}</details>'
                       for k, v in enumerate(p.get("variants") or []))
    unav_steps = [s for s in steps if s.get("unavailable")]
    unav_box = ""
    if unav_steps:
        verb = "depends" if n_unav == 1 else "depend"
        items = "".join(f'<li><a href="#proces--{_e(pid)}" data-step="{_e(s["id"])}">{_e(s["name"])}</a>'
                        f' <span class="muted">— {", ".join(_e(x) for x in s["unavailable"])}</span></li>' for s in unav_steps)
        unav_box = (f'<div class="warn-box"><b>{_n(n_unav, "step")} {verb} on a standard that is not available here '
                    f'(marked UNAVAILABLE):</b><ul>{items}</ul></div>')
    xall = f' <button type="button" class="xall js-on" aria-expanded="false">{L("Expand all", "Rozwiń wszystkie")}</button>'
    actors = ", ".join(_a(f"aktor--{a}", _txt(_actor_name(a), "en"), "wl") for a in p.get("actors") or [])
    art = (f'<h1>{_e(p.get("title", pid))} <span class="id">{_e(pid)}</span>{_pl(str(p.get("title", pid)) + " " + str(p.get("summary", "")))}</h1>'
           + _props(L("participants", "uczestnicy") + ": " + actors,
                    L("confidence", "pewność") + f": {_e(p.get('confidence', ''))}", L("verified", "sprawdzono") + f" {_e(p.get('last_verified', ''))}")
           + f'<div class="pchips">{"".join(_a_proto(x) for x in _proc_protocols(p))}</div>'
           + f'<p>{_e(p.get("summary", ""))}</p>'
           + f'<p><a class="wl pr-link" href="#prezentacja" data-pres="{_e(pid)}">{L("Present step by step")} &rarr;</a></p>'
           + _structurizr_link(pid, p)
           + unav_box
           + f'<h2>{L("Communication boundaries", "Granice komunikacji")}</h2><p>{legend}</p>'
           + f'<h2>{L("Variants", "Warianty")}{xall}</h2><div class="xgroup">' + (variants or "—") + "</div>"
           + f'<h2>{L("Steps", "Kroki")}{xall}</h2><div class="xgroup">' + "".join(_step_panel(d, pid, p, s) for s in steps) + "</div>")
    msgs = list(dict.fromkeys(m for s in steps for m in s.get("messages") or []))
    rows, used = [], set()
    for m in msgs:                                    # para żądanie → odpowiedź w jednym wierszu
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
    return _note([_a("procesy", L("Processes", "Procesy")), _e(p.get("title", pid))], art, aside)


def view_akcje(d: dict) -> str:
    by: dict[str, list] = defaultdict(list)
    for i, a in d["kb"]["actions"].items():
        by[a.get("category", "")].append((i, a))
    h = [f'<h1>{L("Actions", "Akcje")}</h1><p class="muted">'
         + LH("Operations the CSMS or the station performs, by category. A card shows the behaviour per protocol and version.",
              "Operacje, które wykonuje CSMS albo stacja, według kategorii. Karta pokazuje zachowanie dla protokołu i wersji.") + "</p>"]
    for cat, (en, pl) in CATEGORIES.items():
        items = by.get(cat, [])
        h.append(f'<h2>{L(en, pl)} <span class="muted">· {len(items)}</span></h2>')
        h.append("<ul>" + "".join(f'<li><a href="#akcja--{_e(i)}">{_e(a.get("title", i))}</a>{_pl(str(a.get("title", i)) + " " + str(a.get("summary", "")))} <span class="muted">— {_e(a.get("summary", ""))}</span></li>'
                                  for i, a in items) + "</ul>" if items
                 else f'<p class="muted">{L("Not described yet.", "Jeszcze nieopisane.")}</p>')
    return _note(L("Actions", "Akcje"), "".join(h))


def view_akcja(d: dict, aid: str, a: dict) -> str:
    cards = []
    for v in a.get("variants") or []:
        cards.append(
            f'<div class="card"><h3>{_e(v.get("protocol", ""))} <span class="muted">{_e(v.get("version", ""))}</span></h3>'
            f'<p><b>{L("Trigger", "Wyzwalacz")}:</b> {_e(v.get("trigger", ""))}</p>'
            + (f'<p><b>{L("Preconditions", "Warunki wstępne")}:</b></p>{_list(v.get("preconditions"))}' if v.get("preconditions") else "")
            + f'<p><b>{L("Expected behaviour", "Oczekiwane zachowanie")}:</b> {_e(v.get("expected_behaviour", ""))}</p>'
            + (f'<p><b>{L("Impact on the session", "Wpływ na sesję")}:</b> {_e(v["impact_on_session"])}</p>' if v.get("impact_on_session") else "")
            + (f'<p><b>{L("Failure scenarios", "Scenariusze błędów")}:</b></p>{_list(v.get("failure_scenarios"))}' if v.get("failure_scenarios") else "")
            + (f'<p><b>{L("Dependencies", "Zależności")}:</b></p>{_list(v.get("dependencies"))}' if v.get("dependencies") else "")
            + (f'<p>{L("Messages", "Komunikaty")}: ' + ", ".join(_a_msg(m) for m in v["messages"]) + "</p>" if v.get("messages") else "")
            + (f'<p class="muted">{L("Variables", "Zmienne")}: ' + ", ".join(f"<code>{_e(x)}</code>" for x in v["variables"]) + "</p>" if v.get("variables") else "")
            + _not_specified(v.get("not_specified")) + f'<p>{_tag_refs(d, v.get("sources"))}</p>' + _unavail(d, v.get("unavailable")) + "</div>")
    en, pl = CATEGORIES.get(a.get("category", ""), (a.get("category", ""), a.get("category", "")))
    art = (f'<h1>{_e(a.get("title", aid))} <span class="id">{_e(aid)}</span>{_pl(str(a.get("title", aid)) + " " + str(a.get("summary", "")))}</h1>'
           + _props(L("category", "kategoria") + ": " + str(L(en, pl)), L("confidence", "pewność") + f": {_e(a.get('confidence', ''))}",
                    L("verified", "sprawdzono") + f" {_e(a.get('last_verified', ''))}")
           + f'<p>{_e(a.get("summary", ""))}</p>' + "".join(cards))
    return _note([_a("akcje", L("Actions", "Akcje")), _e(a.get("title", aid))], art)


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
    used = [(i, p) for i, p in d["kb"]["processes"].items() if any(mid in (s.get("messages") or []) for s in p.get("steps") or [])]
    aside = _panel(L("Used in processes", "Używany w procesach"), "".join(f'<div class="li"><a href="#proces--{_e(i)}">{_e(p.get("title", i))}</a></div>' for i, p in used))
    return _note([L("Messages", "Komunikaty"), _e(m.get("name", mid))], art, aside)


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
    rows = "".join(f'<tr><td><a href="#wymagania--{_e(i)}">{_e(r.get("title", i))}</a> <span class="id">{_e(i)}</span>{_pl(r.get("title", i))}</td>'
                   f'<td>{len(r.get("requirements") or [])}</td></tr>' for i, r in d["kb"]["requirements"].items())
    art = (f'<h1>{L("Requirements", "Wymagania")}</h1><p class="muted">'
           + LH("Checkable requirements as paraphrases of official documents, by topic. The strength (must, should, may, undefined) comes from the source.",
                "Sprawdzalne wymagania jako parafrazy dokumentów oficjalnych, według tematów. Siła (must, should, may, undefined) pochodzi ze źródła.")
           + f'</p><div class="tbl"><table><tr><th>{L("Topic", "Temat")}</th><th>{L("Requirements", "Wymagania")}</th></tr>{rows}</table></div>')
    return _note(L("Requirements", "Wymagania"), art)


def view_wymagania_temat(d: dict, tid: str, r: dict) -> str:
    rows = "".join(
        f'<tr><td><code>{_e(x.get("id", ""))}</code></td><td><span class="bd">{_e(x.get("kind", ""))}</span></td>'
        f'<td>{_e(x.get("text", ""))}'
        + (f'<div class="muted">{_e(x["check_hint"])}</div>' if x.get("check_hint") else "") + "</td>"
        f'<td>{", ".join(_e(a) for a in x.get("artifacts") or [])}</td><td>{_tag_refs(d, x.get("sources"))}{_unavail(d, x.get("unavailable"))}</td></tr>'
        for x in r.get("requirements") or [])
    art = (f'<h1>{_e(r.get("title", tid))} <span class="id">{_e(tid)}</span>{_pl(r.get("title", tid))}</h1>'
           + _props(L("confidence", "pewność") + f": {_e(r.get('confidence', ''))}", L("verified", "sprawdzono") + f" {_e(r.get('last_verified', ''))}")
           + f'<div class="tbl"><table><tr><th>ID</th><th>{L("Strength", "Siła")}</th><th>{L("Requirement", "Wymaganie")}</th>'
             f'<th>{L("For", "Dla")}</th><th>{L("Sources", "Źródła")}</th></tr>{rows}</table></div>')
    return _note([_a("wymagania", L("Requirements", "Wymagania")), _e(r.get("title", tid))], art)


# ───────────── site configurations with interactive isometric pictures (G-059 S7, library tools/ev_iso.py) ─────────────
def _ev_iso():
    import ev_iso
    return ev_iso


def view_konfiguracje(d: dict) -> str:
    iso, cards = _ev_iso(), []
    for i, c in d["kb"].get("sites", {}).items():
        meta = ", ".join(_e(_actor_name(a)) for a in c.get("actors") or [])
        if iso.variant_for_site(i):
            meta = f'{L("illustrated")} · ' + meta
        cards.append(f'<div class="card pcard"><div class="pmeta muted">{meta}</div>'
                     f'<a href="#konfiguracja--{_e(i)}"><b>{_e(c.get("title", i))}</b></a>'
                     f'<div class="pchips">{"".join(_a_proto(x) for x in c.get("protocols") or [])}</div>'
                     f'<p class="clamp">{_e(c.get("summary", ""))}</p></div>')
    art = (f'<h1>{L("Site configurations")}</h1><p class="muted">'
           + LH("How a charging site is put together: equipment, supply, controllers and back office, each configuration "
                "with its sources. Illustrated configurations have an interactive picture: hover an object to highlight "
                "it, click it to open its equipment entry.") + '</p><div class="grid">' + ("".join(cards) or "—") + "</div>")
    return _note(L("Site configurations"), art)


def _iso_entry(d: dict, key: str, name: str, body: str) -> str:
    back = f'<button type="button" class="iso-back">&larr; {L("All objects")}</button>'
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


def view_konfiguracja(d: dict, sid: str, c: dict) -> str:
    iso = _ev_iso()
    vid = iso.variant_for_site(sid)
    kinds = iso.kinds_in(vid) if vid else []
    keys: dict[str, str] = {}                         # panel key -> name, in display order
    for k in kinds:
        eid = iso.KIT[k]
        keys[eid or f"kit:{k}"] = (d["kb"]["equipment"].get(eid) or {}).get("title", eid) if eid else iso.ILLUSTRATIVE_NAMES[k][0]
    for eid in c.get("equipment") or []:
        keys.setdefault(eid, (d["kb"]["equipment"].get(eid) or {}).get("title", eid))
    tabs = "".join(f'<a class="iso-tab{" on" if v.site == sid else ""}" href="#konfiguracja--{_e(v.site)}"'
                   f'{" aria-current=page" if v.site == sid else ""}>{_e(v.title)}</a>' for v in iso.VARIANTS.values())
    picture = ""
    if vid:
        picture = (f'<div class="iso" data-variant="{_e(vid)}"><div class="iso-stage">{iso.render(vid, framed=False)}'
                   f'<div class="iso-tip" hidden></div></div>'
                   f'<p class="muted iso-help">{L("Hover an object to highlight it; click it to open its entry on the "
                                                  "right. Objects marked illustrative have no equipment entry. "
                                                  "Schematic, not to scale; the set of objects is an example.")}</p></div>')
    procs = ", ".join(_a(f"proces--{p}", _e((d["kb"]["processes"].get(p) or {}).get("title", p)), "wl")
                      for p in c.get("processes") or [])
    actors = ", ".join(_a(f"aktor--{a}", _txt(_actor_name(a), "en"), "wl") for a in c.get("actors") or [])
    art = (f'<nav class="iso-tabs" aria-label="{L("Illustrated configurations")}">{tabs}</nav>'
           f'<h1>{_e(c.get("title", sid))} <span class="id">{_e(sid)}</span></h1>'
           + _props(L("participants", "uczestnicy") + ": " + actors,
                    L("confidence", "pewność") + f": {_e(c.get('confidence', ''))}",
                    L("verified", "sprawdzono") + f" {_e(c.get('last_verified', ''))}")
           + f'<div class="pchips">{"".join(_a_proto(x) for x in c.get("protocols") or [])}</div>'
           + picture + f'<p>{_e(c.get("summary", ""))}</p>'
           + (f'<h2>{L("Other elements")}</h2>{_list(c.get("other_elements"))}' if c.get("other_elements") else "")
           + (f'<h2>{L("Processes", "Procesy")}</h2><p>{procs}</p>' if procs else "")
           + _not_specified(c.get("not_specified"))
           + _unavail(d, c.get("unavailable"))
           + f'<h2>{L("Sources", "Źródła")}</h2><p>{_tag_refs(d, c.get("sources"))}</p>')
    items = "".join(f'<li data-key="{_e(k)}" tabindex="0" role="button"><span>{_e(n)}</span>'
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
    aside = (f'<div class="iso-default">' + _panel(L("Objects and equipment"), f'<ul class="iso-list">{items}</ul>') + "</div>"
             + f'<div class="iso-panel">{"".join(entries)}</div>')
    return _note([_a("konfiguracje", L("Site configurations")), _e(c.get("title", sid))], art, aside)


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
    art = (f'<h1>{L("Processes step by step")}</h1><p class="muted">'
           + LH("Each step of a process as a move between roles: who sends, who receives, with the messages and sources "
                "of that step. The picture is schematic; the steps, messages and source tags come from the process entries.")
           + '</p><div class="pr-bar"><label>' + L("Process", "Proces") + f' <select class="pr-proc">{opts}</select></label>'
           + '<label>' + L("Scenario") + ' <select class="pr-var"></select></label></div>'
           + f'<div class="pr-stage iso-stage" data-anchors="{_e(anch)}">{iso.render_process_scene()}</div>'
           + f'<div class="pr-ctl"><button type="button" class="pr-prev">&larr; {L("Back")}</button><div class="pr-dots"></div>'
             f'<button type="button" class="pr-next primary">{L("Start")} &rarr;</button>'
             f'<button type="button" class="pr-play" aria-pressed="false">{L("Play")}</button></div>')
    aside = ('<div class="pane pr-panel" aria-live="polite">' + "".join(_pres_process(d, i, p) for i, p in procs.items())
             + actor_rows + "</div>")
    return _note(L("Processes step by step"), art, aside)


def view_explore(d: dict) -> str:
    kb = d["kb"]
    by_cat: dict[str, int] = defaultdict(int)
    for a in kb["actions"].values():
        by_cat[a.get("category", "")] += 1
    tiles = "".join(f'<a class="tile" href="#akcje"><b>{L(en, pl)}</b><span class="muted">{L(f"{by_cat[c]} actions", f"{by_cat[c]} akcji")}</span></a>'
                    for c, (en, pl) in CATEGORIES.items())
    protos = []
    for x in protocol_ids(d):
        n_p = sum(1 for p in kb["processes"].values() if x in _proc_protocols(p))
        n_m = sum(1 for m in kb["messages"].values() if m.get("protocol") == x)
        protos.append(f'<a class="tile" href="#protokol--{_e(x)}"><b>{_e(_proto_name(x))}</b>'
                      f'<span class="muted">{_n(n_p, "process", "processes")} · {_n(n_m, "message")}</span></a>')
    roles = "".join(f'<a class="tile" href="#aktor--{_e(a)}"><b>{_e(_actor_name(a))}</b><span class="muted">{_n(len(_actor_steps(d, a)), "step")}</span></a>'
                    for a in actor_ids(d))
    procs = "".join(_proc_card(i, p) for i, p in kb["processes"].items())
    doms = "".join(f'<a class="tile" href="#dom--{_e(x["id"])}"><b>{_e(x["name"])}</b><span class="muted">{_e(x["id"])}</span></a>' for x in d["domains"])
    n_un = sum(1 for p in kb["processes"].values() for s in p.get("steps") or [] if s.get("unavailable"))
    art = (f'<h1>{L("Explore", "Przeglądaj")}</h1>'
           + _props(L(f"{len(kb['processes'])} processes", f"{len(kb['processes'])} procesów"), L(f"{len(kb['actions'])} actions", f"{len(kb['actions'])} akcji"),
                    L(f"{len(kb['messages'])} messages", f"{len(kb['messages'])} komunikatów"),
                    L(f"{n_un} steps need unavailable standards", f"{n_un} kroków wymaga norm niedostępnych"))
           + f'<p class="muted js-on">{LH("Search everything with the box at the top (press <kbd class=kbd>/</kbd>), or start from a protocol or a role.", "Szukaj polem u góry (klawisz /) albo zacznij od protokołu lub roli.")}</p>'
           + f'<h2>{L("By protocol", "Według protokołu")}</h2><div class="tiles">{"".join(protos)}</div>'
           + f'<h2>{L("By role", "Według roli")}</h2><div class="tiles">{roles}</div>'
           + f'<h2>{L("Processes", "Procesy")}</h2><div class="grid">{procs or "—"}</div>'
           + f'<h2>{L("Action categories", "Kategorie akcji")}</h2><div class="tiles">{tiles}</div>'
           + f'<h2>{L("Knowledge domains", "Domeny wiedzy")}</h2><div class="tiles">{doms}</div>'
           + f'<p class="muted">{L("The technical browser (skills, files, sources, coverage map) is under Technical.", "Przeglądarka techniczna (skille, pliki, źródła, mapa pokrycia) jest w widoku Technical.")}</p>')
    return _note(L("Explore", "Przeglądaj"), art)


VIEW_GRAF = (f'<h1>{L("Dependency graph", "Graf zależności")}</h1><p class="muted">'
             + LH("Skills (large circles on a ring) and source documents (colour = registry, size = number of citations). "
                  "Hover a node to see its connections; click to open it; drag nodes and the background; zoom with the mouse wheel.",
                  "Skille (duże koła na okręgu) i dokumenty źródłowe (kolor = rejestr, wielkość = liczba cytowań). Najedź na węzeł, "
                  "żeby zobaczyć jego połączenia; kliknij, aby otworzyć; przeciągaj węzły i tło, kółkiem myszy przybliżaj.")+ '</p>'
             f'<p><label><input type="checkbox" id="gss"> {L("skill–skill edges", "krawędzie skill–skill")}</label> · '
             f'<label>{L("min. citations", "min. cytowań")} <input type="number" id="gmin" value="3" min="1" style="width:5em"></label>'
             f' · <span id="ginfo" class="muted"></span></p><details id="glegwrap" open><summary>{L("Colours: source registries", "Kolory: rejestry źródeł")}</summary><div id="glegend" class="muted"></div></details>'
             f'<canvas id="gc" role="img" aria-label="{L("Dependency graph of skills and source documents; the same links are listed on each skill and source page.", "Graf zależności skilli i dokumentów źródłowych.")}"></canvas>')

VIEW_SZUKAJ = f'<h1>{L("Search", "Wyszukiwanie")}</h1><div id="wyniki"></div>'


CSS = """
/* Motyw „Soft” z internal-repo: ciepłe szare tło, biały panel boczny, karty z cienką ramką,
   neutralne kolory w układzie, pomarańczowy akcent tylko dla zaznaczenia. Nazwy zmiennych (--bg, --card, --fg,
   --muted, --accent) są używane także przez skrypt grafu. */
:root{
  --bg:#f8f7f5; --side:#ffffff; --card:#ffffff; --raise:#faf9f7; --frame:#faf9f7;
  --fg:#1a1816; --fg2:#3d3a36; --muted:#6b665f; --faint:#b9b4aa;
  --line:#e6e3dc; --line2:#d6d2c9;
  --accent:#e8710a; --accent-ink:#b45309; --accent-dim:#fff1d9; --act:#ecebe6; --soft:#f3f1ed; --chip:#f1efeb;
  --gap:#b42318; --gap-bg:#fdeeee; --gap-bd:#f5cccc; --warn:#8a5a00; --warn-bg:#fef7e0; --warn-bd:#f3dea0;
  --ok:#15803d; --ok-bg:#ecfdf3;
  --hover:#efede8; --brand-bg:#fff3dc; --num-bd:#f3c98b; --thumb:#d9d5cc; --topbar-bg:#f8f7f5;
  --r-s:8px; --r-m:10px; --r-l:16px; --r-xl:20px;
  --font:Figtree,Inter,system-ui,-apple-system,"Segoe UI",sans-serif;
  --mono:ui-monospace,"SF Mono",Menlo,Consolas,monospace;
  color-scheme:light;
}
/* Tryb ciemny: dawna paleta (ciemne tło, turkusowy akcent); domyślnie według ustawień systemu, przycisk w górnym pasku zapamiętuje wybór */
html[data-theme="dark"]{
  --bg:#0c0e11; --side:#0f1215; --card:#151920; --raise:#1b2028; --frame:#1b2028;
  --fg:#e6e9ee; --fg2:#a6aeb9; --muted:#77808c; --faint:#4a525c;
  --line:rgba(255,255,255,.08); --line2:rgba(255,255,255,.14);
  --accent:#5ee0c6; --accent-ink:#5ee0c6; --accent-dim:rgba(94,224,198,.12); --act:rgba(94,224,198,.10);
  --soft:rgba(255,255,255,.05); --chip:rgba(255,255,255,.07);
  --gap:#ff8f87; --gap-bg:rgba(255,120,110,.12); --gap-bd:rgba(255,120,110,.3);
  --warn:#f2c46b; --warn-bg:rgba(242,196,107,.07); --warn-bd:rgba(242,196,107,.28);
  --ok:#62c08a; --ok-bg:rgba(98,192,138,.12);
  --hover:rgba(255,255,255,.05); --brand-bg:rgba(94,224,198,.12); --num-bd:rgba(94,224,198,.5); --thumb:rgba(255,255,255,.12);
  --topbar-bg:#0c0e11;
  color-scheme:dark;
}
*{box-sizing:border-box}
html,body{margin:0;background:var(--bg);color:var(--fg);font:14px/1.5 var(--font);-webkit-font-smoothing:antialiased}
a{color:var(--fg);text-decoration:none}
a:hover{text-decoration:underline}
:focus-visible{outline:2px solid var(--accent);outline-offset:2px;border-radius:6px}
::selection{background:var(--accent-dim)}
.muted{color:var(--muted)}
.warn{color:var(--warn)}
html.js .js-off{display:none}html:not(.js) .js-on{display:none}

/* układ: biały panel boczny + szary obszar roboczy */
.shell{display:flex;min-height:100vh;align-items:flex-start}
.sidebar{flex:0 0 264px;position:sticky;top:0;height:100vh;overflow-y:auto;background:var(--side);border-right:1px solid var(--line);padding:14px 10px 40px}
.sidebar>summary{display:none}
.brand{display:flex;align-items:center;gap:12px;padding:8px 8px 14px}
.brand-mark{flex:none;display:inline-flex;align-items:center;justify-content:center;width:38px;height:38px;color:var(--accent);background:var(--brand-bg);border:1px solid var(--line);border-radius:var(--r-m)}
.brand-text{display:flex;flex-direction:column;min-width:0}
.brand-text strong{font-size:16px;font-weight:600;line-height:1.2}
.brand-text span{font-size:12px;color:var(--muted);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
main{flex:1;min-width:0;min-height:100vh;background:var(--bg)}
main>section[hidden]{display:none}
.nojs{margin:24px 32px;max-width:60ch}

/* górny pasek: okruszki i wyszukiwarka */
.topbar{position:sticky;top:0;z-index:3;display:flex;align-items:center;gap:10px;padding:12px 24px;background:var(--topbar-bg);border-bottom:1px solid var(--line)}
.crumbs,.crumb{display:flex;align-items:center;flex-wrap:wrap;gap:0;min-width:0;font-size:14px}
.crumbs{flex-wrap:nowrap;flex:0 1 auto}.crumbs>span{white-space:nowrap;flex:none}
.crumbs>.crumb-current{flex:0 1 auto;min-width:0;max-width:52ch;overflow:hidden;text-overflow:ellipsis}
.crumb-up,.crumb-up a{color:var(--muted)}
.crumb-sep{color:var(--faint);margin:0 6px}
.crumb-current{background:var(--chip);border-radius:var(--r-s);padding:3px 10px;font-weight:600}
html.js .crumb{display:none}
html:not(.js) .crumb{padding:12px 24px;border-bottom:1px solid var(--line)}
.top-search{margin-left:auto;width:min(300px,40vw);height:38px;display:flex;align-items:center;gap:8px;padding:0 12px;border-radius:var(--r-m);background:var(--card);border:1px solid var(--line);color:var(--muted);flex:none}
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
.iso{margin:14px 0}.iso-stage{position:relative;border-radius:12px;overflow:hidden;background:#eeeae4}.iso-stage svg{display:block;width:100%;height:auto}
.iso [data-kit]{cursor:pointer;transition:opacity .15s,filter .15s}.iso svg.focus [data-kit]:not(.hot){opacity:.35}
.iso [data-kit].hot{filter:drop-shadow(0 0 5px rgba(242,140,0,.9))}.iso [data-kit].sel{filter:drop-shadow(0 0 3px #f28c00) drop-shadow(0 0 9px rgba(242,140,0,.8))}
.iso-tip{position:absolute;pointer-events:none;background:#3b3733;color:#fff;padding:4px 9px;border-radius:7px;font-size:12px;white-space:nowrap;transform:translate(-50%,-135%)}
.iso-tabs{display:flex;flex-wrap:wrap;gap:6px;margin-bottom:12px}.iso-tab{border:1px solid var(--line);border-radius:999px;padding:3px 12px;font-size:13px;text-decoration:none;color:var(--fg)}
.iso-tab.on{background:var(--fg);color:var(--bg);border-color:var(--fg)}
.iso-list{list-style:none;margin:0;padding:0}.iso-list li{display:flex;justify-content:space-between;gap:8px;padding:5px 8px;border-radius:8px;cursor:pointer}
.iso-list li:hover,.iso-list li.hot,.iso-list li:focus-visible{background:var(--hover,rgba(127,127,127,.12))}.iso-list li.sel{background:rgba(242,140,0,.18)}
.iso-link{background:rgba(242,140,0,.18)}.iso-back{border:0;background:none;color:var(--accent);cursor:pointer;padding:0;font:inherit}
.pr-bar{display:flex;flex-wrap:wrap;gap:10px 18px;margin:10px 0}.pr-bar label{display:flex;flex-direction:column;gap:3px;min-width:0;flex:1 1 260px;font-size:13px;color:var(--muted)}.pr-bar select{width:100%;min-width:0;font:inherit;padding:4px 8px;border-radius:8px;border:1px solid var(--line);background:var(--bg);color:var(--fg)}
.pr-stage{position:relative;border-radius:12px;overflow:hidden;background:#eeeae4}.pr-stage svg{display:block;width:100%;height:auto}
.pr-stage [data-actor]{cursor:pointer;transition:opacity .3s,filter .3s}.pr-stage svg.focus [data-actor]:not(.on){opacity:.32}
.pr-stage [data-actor].on{filter:drop-shadow(0 0 6px rgba(242,140,0,.8))}.pr-stage .pill rect{fill:#fff;stroke:#ddd6cc}.pr-stage .pill text{font-size:12px;font-weight:600;fill:#3b3733}
.pr-stage .pill.on rect{fill:#f28c00;stroke:#f28c00}.pr-stage .pill.on text{fill:#fff}.pr-stage svg.focus .pill.on{filter:none}
.pr-flow path{fill:none;stroke:#f28c00;stroke-width:3;stroke-dasharray:8 7;animation:prdash 1s linear infinite}.pr-flow .dot{fill:#f28c00;stroke:#fff;stroke-width:2}
.pr-flow .ring{fill:none;stroke:#f28c00;stroke-width:3;animation:prpulse 1.4s ease-out infinite;transform-box:fill-box;transform-origin:center}
@keyframes prdash{to{stroke-dashoffset:-30}}@keyframes prpulse{from{opacity:1;transform:scale(.6)}to{opacity:0;transform:scale(1.6)}}
@media (prefers-reduced-motion:reduce){.pr-flow path,.pr-flow .ring{animation:none}}
.pr-ctl{display:flex;align-items:center;justify-content:center;flex-wrap:wrap;gap:10px;margin:10px 0}
.pr-ctl button{font:inherit;border:1px solid var(--line);background:var(--bg);color:var(--fg);border-radius:10px;padding:5px 14px;cursor:pointer}
.pr-ctl button.primary{background:#f28c00;border-color:#f28c00;color:#fff;font-weight:600}.pr-ctl button:disabled{opacity:.4;cursor:default}
.pr-dots{display:flex;flex-wrap:wrap;gap:5px;max-width:420px;justify-content:center}.pr-dots button{width:11px;height:11px;padding:0;border-radius:50%;border:0;background:#d6cfc5;cursor:pointer}
.pr-dots button.on{background:#f28c00}.pr-dots button.done{background:#c4a27a}
.pr-eye{font-size:11px;font-weight:700;letter-spacing:.08em;text-transform:uppercase;color:var(--muted)}.pr-panel h2{margin:4px 0 10px;font-size:18px}
.pr-dir{display:inline-block;background:rgba(242,140,0,.18);border-radius:999px;padding:3px 12px;font-weight:600}
.pr-panel h4{margin:12px 0 4px;font-size:12px;text-transform:uppercase;letter-spacing:.05em;color:var(--muted)}
.pr-plist{list-style:none;margin:0;padding:0}.pr-plist button{border:0;background:none;color:var(--accent);cursor:pointer;padding:4px 0;font:inherit;text-align:left}
.iso-chips code{display:inline-block;margin:0 4px 4px 0}.iso-entry h4{margin:12px 0 4px;font-size:12px;text-transform:uppercase;letter-spacing:.05em;color:var(--muted)}
.cols:not(:has(aside)){grid-template-columns:minmax(0,1fr)}
.cols>article{padding:28px 32px 64px;min-width:0;max-width:1000px}
.cols>aside{padding:28px 32px 28px 0;font-size:13px;min-width:0}
article h1{font-size:30px;line-height:1.15;font-weight:700;letter-spacing:-.025em;margin:0 0 .5em}
article h2{font-size:20px;line-height:1.3;font-weight:600;letter-spacing:-.01em;margin:1.8em 0 .5em}
article h3{font-size:16px;font-weight:600;margin:1.5em 0 .4em}
article p{max-width:75ch;margin:4px 0 10px}
article li{margin:2px 0}
article strong{font-weight:600}
article a:not(.tag){text-decoration:underline;text-decoration-color:var(--line2);text-underline-offset:2px}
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
.card{background:var(--card);border:1px solid var(--line);border-radius:var(--r-l);padding:16px 18px;margin:8px 0;transition:border-color .15s}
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
.step{border:1px solid var(--line);border-radius:var(--r-m);background:var(--card);margin:8px 0;padding:0}
.step>summary{cursor:pointer;padding:10px 14px;display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.tabs{padding:0 14px 12px}
.step p,.step .warn-box,.card p{max-width:none}
.tabs>input{position:absolute;opacity:0;pointer-events:none}
.tabs>label{display:inline-block;padding:5px 12px;margin:0 4px 8px 0;border-radius:var(--r-s);cursor:pointer;color:var(--muted);font-weight:600;font-size:13px}
.tabs>input:checked+label{background:var(--act);color:var(--fg)}
.tabs>input:focus-visible+label{outline:2px solid var(--accent)}
.tabs>.tp{display:none;border-top:1px solid var(--line);padding-top:8px}
.tabs>input.k0:checked~.tp.k0,.tabs>input.k1:checked~.tp.k1,.tabs>input.k2:checked~.tp.k2,.tabs>input.k3:checked~.tp.k3,.tabs>input.k4:checked~.tp.k4,.tabs>input.k5:checked~.tp.k5,.tabs>input.k6:checked~.tp.k6,.tabs>input.k7:checked~.tp.k7,.tabs>input.k8:checked~.tp.k8,.tabs>input.k9:checked~.tp.k9,.tabs>input.k10:checked~.tp.k10,.tabs>input.k11:checked~.tp.k11,.tabs>input.k12:checked~.tp.k12,.tabs>input.k13:checked~.tp.k13,.tabs>input.k14:checked~.tp.k14,.tabs>input.k15:checked~.tp.k15,.tabs>input.k16:checked~.tp.k16,.tabs>input.k17:checked~.tp.k17,.tabs>input.k18:checked~.tp.k18,.tabs>input.k19:checked~.tp.k19{display:block}
a.sk{white-space:nowrap}
.cols>article td a{overflow-wrap:normal}
.clamp{display:-webkit-box;-webkit-line-clamp:4;-webkit-box-orient:vertical;overflow:hidden}
.pcard{display:flex;flex-direction:column;gap:2px}.pcard .pmeta{font-size:12.5px;margin-bottom:4px}
.pcard .psub{font-size:13px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.pchips{display:flex;flex-wrap:wrap;gap:6px;margin:6px 0}
a.pchip{font-size:12px;font-weight:600;background:var(--accent-dim);color:var(--accent-ink);border-radius:999px;padding:1px 9px;text-decoration:none!important}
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
        msg = LH("This copy of the page is a static file, so it has no update data. Knowledge updates come from the "
                 "platform server: run <code>python3 tools/run_app.py</code> with <code>EV_DB_URL</code> set and open the page "
                 "it serves.")
        return _note(crumb, head + f'<p class="warn-box">{msg}</p>')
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
    parts = [_n(sm["enabled"], "fetched source"), f'{sm["synced"]} synced',
             _n(sm.get("manual", 0), "manual source") if sm.get("manual") else "",
             f'{sm["never_synced"]} never synced' if sm["never_synced"] else "",
             f'<span class="gap">{sm["failed"]} failed or waiting for a person</span>' if sm["failed"] else "",
             f'{sm["running"]} running' if sm["running"] else "",
             _n(sm["pending_versions"], "version") + " waiting for review" if sm["pending_versions"] else ""]
    h = [head, _props(*parts),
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
            h.append(f'<tr><td>{src_link(c["document"] or "")}</td><td>{ver}</td><td>{_when(c["finished_at"] or c["created_at"])}</td>'
                     f'<td>{_e(c["sections"] if c["sections"] is not None else "—")}</td><td>{delta}{note}</td><td>{rec}</td></tr>')
        h.append("</table></div>")
    else:
        h.append(f'<p class="muted">{L("No document has been ingested yet.")}</p>')
    h.append(f'<h2>{L("Sources")}</h2>')
    if sources:
        h.append(f'<div class="tbl"><table><tr><th>{L("Source")}</th><th>{L("Delivery")}</th>'
                 f'<th>{L("Status")}</th><th>{L("Last checked")}</th>'
                 f'<th>{L("Last successful sync")}</th><th>{L("Current version")}</th></tr>')
        for r in sources:
            st = SYNC_STATUS.get(r["sync_status"], r["sync_status"])
            st = f'<span class="gap">{_e(st)}</span>' if r["sync_status"] in ("failed", "needs_human") else _e(st)
            off = f' <span class="muted">({L("disabled")})</span>' if not r["enabled"] else ""
            pend = f'<br><span class="muted">{_n(r["pending_versions"], "version")} waiting for review</span>' if r["pending_versions"] else ""
            why = "".join(f'<br><span class="muted">{_e(_cut(x, 140))}</span>' for x in r.get("attention") or [])
            h.append(f'<tr><td>{src_link(r["source"])}{off}<br><span class="muted">{_e(_cut(r["name"], 70))}</span></td>'
                     f'<td>{_e(r["delivery"])}<br><span class="muted">{_e(r["update_frequency"])}</span></td><td>{st}{why}</td>'
                     f'<td>{_when(r["last_checked_at"])}</td><td>{_when(r["last_successful_sync_at"])}</td>'
                     f'<td>{_e(r["current_version"] or "—")}{pend}</td></tr>')
        h.append("</table></div>")
    else:
        h.append(f'<p class="muted">{L("No sources in the database yet (import the registry first).")}</p>')
    return _note(crumb, "".join(h))


# ───────────────────────────── Company systems and audit runs (F5-14a) ─────────────────────────────
# Dynamic views like Knowledge updates: the server renders them per request from the platform database (catalog snapshots,
# evplatform.system.queries; audit runs, evplatform.audit.worker). Structure only: no configuration values, no record
# values, no trace content.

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
    msg = _db_message(state, "catalog snapshots")
    if msg:
        return _note(crumb, head + f'<p class="warn-box">{msg}</p>')
    repos = state.get("repositories") or []
    if not repos:
        return _note(crumb, head + f'<p class="muted">{LH("No repository has been imported yet "
                                                          "(<code>python -m evplatform.system.catalog import</code>).")}</p>')
    h = [head]
    for r in repos:
        h.append(f'<h2>{_e(r["repository"])} <span class="muted">· <code>{_e(r["commit"][:12])}</code></span></h2>')
        h.append(f'<div class="tbl"><table><tr><th>{L("Component")}</th><th>{L("Language")}</th>'
                 f'<th>{L("Endpoints")}</th><th>{L("Tables")}</th><th>{L("Depends on")}</th></tr>')
        out: dict[str, list[str]] = {}
        for e in r["dependencies"]:
            out.setdefault(e["source"], []).append(f'{_e(DEP_TYPES.get(e["type"], e["type"]))} <code>{_e(e["target"])}</code>')
        for c in r["components"]:
            h.append(f'<tr><td><code>{_e(c["component"])}</code></td><td>{_e(c["language"] or "—")}</td>'
                     f'<td>{c["endpoints"]}</td><td>{c["tables"]}</td>'
                     f'<td>{"<br>".join(out.get(c["component"], [])) or "<span class=muted>—</span>"}</td></tr>')
        h.append("</table></div>")
    return _note(crumb, "".join(h))


RUN_STATUS = {"queued": "queued", "running": "running", "awaiting_review": "awaiting review", "completed": "completed",
              "failed": "failed", "cancelled": "cancelled"}


def view_audits(state: dict | None = None) -> str:
    """`state`: {"database", "runs": [worker.recent rows]} (ev_web.db_state("audits"))."""
    head = (f'<h1>{L("Audit runs")}</h1><p class="muted">'
            + LH("Audit runs of the platform, newest first. The rules are deterministic; every finding is a proposal until "
                 "a reviewer decides it, and a run is completed only by a reviewer. Runs are queued and processed by the "
                 "audit worker (<code>python -m evplatform.audit.worker</code>); this page only reads.") + "</p>")
    crumb = L("Audit runs")
    msg = _db_message(state, "audit runs")
    if msg:
        return _note(crumb, head + f'<p class="warn-box">{msg}</p>')
    runs = state.get("runs") or []
    if not runs:
        return _note(crumb, head + f'<p class="muted">{L("No audit run yet.")}</p>')
    h = [head, f'<div class="tbl"><table><tr><th>{L("Created")}</th><th>{L("Scope")}</th><th>{L("Status")}</th>'
               f'<th>{L("Findings by review status")}</th><th>{L("Not checkable here")}</th><th>{L("Run")}</th></tr>']
    for r in runs:
        st = _e(RUN_STATUS.get(r["run_status"], r["run_status"]))
        if r["run_status"] in ("failed", "awaiting_review"):
            st = f'<span class="gap">{st}</span>'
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
        h.append(f'<tr><td>{_when(r["created_at"])}</td><td>{_e(r["audit_type"])}<br><span class="muted">{scope}</span>'
                 + (f"<br>{sk}" if sk else "") + f'</td><td>{st}{err}</td><td>{counts}</td><td>{unav}</td>'
                 f'<td><a href="#audit-report--{_e(r["audit_run_id"])}" title="{L("Report of this run")}">'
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
    h = [head, '<p class="muted">'
         + LH("The report as the platform stores it: evidence is given as a reference (locator and SHA-256), never as an "
              "excerpt of a log, code or standard. Every finding is a proposal until a reviewer decides it; this page "
              "only reads.") + "</p>", f'<p class="dl">{dl}</p>']
    st = _e(RUN_STATUS.get(run["status"], run["status"]))
    h.append(f'<div class="tbl"><table><tr><th>{L("Audit type")}</th><td><code>{_e(run["type"])}</code></td></tr>'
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
    counts = ", ".join(f"{_e(k)} {v}" for k, v in sorted(s["by_status"].items())) or "0"
    h.append(f'<h2>{L("Summary")}</h2><p>{s["findings"]} {L("findings")} ({counts}); {s["awaiting_review"]} '
             f'{L("awaiting review")}; {s["proposed_tests"]} {L("proposed tests")}.</p>')
    cov = r.get("coverage")
    if cov:
        h.append(f'<p>{L("Requirement coverage")}: '
                 + ", ".join(f"{_e(k)} {v}" for k, v in sorted(cov["by_status"].items())) + "</p>")
    h.append(f'<h2>{L("Findings")}</h2>')
    if not r["findings"]:
        h.append(f'<p class="muted">{L("No findings.")}</p>')
    for f in r["findings"]:
        fst = _e(FINDING_STATUS.get(f["status"], f["status"]))
        if f["status"] == "open":
            fst = f'<span class="gap">{fst}</span>'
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
        h.append(f'<details class="finding"><summary>{fst} · {_e(f["severity"])} · {_e(f["title"])}</summary>'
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
    msg = _db_message(state, "company processes")
    if msg:
        return _note(crumb, head + f'<p class="warn-box">{msg}</p>')
    procs = state.get("processes") or []
    if not procs:
        return _note(crumb, head + f'<p class="muted">{LH("No company process has been imported yet "
                                                          "(<code>evplatform.process.library</code>).")}</p>')
    doms = state.get("domains") or []
    h = [head]
    if doms:
        h.append(f'<h2>{L("Coverage per domain")}</h2><div class="tbl"><table><tr><th>{L("Domain")}</th>'
                 f'<th>{L("Company processes")}</th><th>{L("With an approved version")}</th><th>{L("Skills")}</th></tr>')
        for dm in doms:
            sk = " ".join(f'<a class="skill" href="#skill--{_e(s)}"><code>{_e(s)}</code></a>' for s in dm["skills"])
            n = dm["processes"]
            h.append(f'<tr><td><a href="#dom--{_e(dm["domain"])}">{_e(dm["domain"])} {_e(dm["name"])}</a></td>'
                     f'<td>{n if n else "<span class=muted>0</span>"}</td><td>{dm["approved"]}</td><td>{sk or "—"}</td></tr>')
        h.append("</table></div>")
        opts = "".join(f'<option value="{_e(dm["domain"])}">{_e(dm["domain"])} {_e(dm["name"])} ({dm["processes"]})</option>'
                       for dm in doms if dm["processes"])
        h.append(f'<p><label>{L("Domain")}: <select onchange="for(const r of this.closest(\'section\')'
                 f'.querySelectorAll(\'tr[data-dom]\'))r.hidden=!!this.value&&r.dataset.dom!==this.value">'
                 f'<option value="">{L("all")}</option>{opts}</select></label></p>')
    h.append(f'<div class="tbl"><table><tr><th>{L("Process")}</th><th>{L("Domain")}</th><th>{L("Versions")}</th>'
             f'<th>{L("Checks of the newest version")}</th></tr>')
    for p in procs:
        vers = "<br>".join(
            f'v{v["version"]} <span class="{"gap" if v["status"] == "review" else "muted"}">'
            f'{_e(PROCESS_STATUS.get(v["status"], v["status"]))}</span> · {v["steps"]} {L("steps")}'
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
    sections += [("konfiguracje", view_konfiguracje(d)), ("prezentacja", view_prezentacja(d))]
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
    js_data = {"version": d["version"], "skills": {n: {"tags": s["tags"]} for n, s in d["skills"].items()},
               "sources": {i: {"title": _txt(s["title"], "pl"), "title_en": _txt(s["title"], "en"), "registry": s["registry"],
                                "cites": len(s["cites"])}
                           for i, s in d["sources"].items()},
               # bez treści plików: wyszukiwarka czyta ją z sekcji strony (te same pliki są już w HTML), co skraca stronę o ok. 1 MB
               "files": [{"skill": f["skill"], "file": f["file"], "title": _txt(f["title"], "pl"), "title_en": _txt(f["title"], "en")}
                         for f in d["files"]],
               "graph": d["graph"],
               "kb": [{"k": k, "id": i, "title": str(x.get("title") or x.get("name") or i), "text": _kb_text(x),
                       "snip": _kb_prose(x)}
                      for k, items in (("proces", kb["processes"]), ("akcja", kb["actions"]), ("komunikat", kb["messages"]),
                                       ("wymagania", kb["requirements"]))
                      for i, x in items.items()]}
    if server:
        js_data["server"] = server
    blob = json.dumps(js_data, ensure_ascii=False).replace("</", "<\\/")
    return (PAGE.replace("__CSS__", CSS).replace("__TREE__", tree(d)).replace("__BODY__", body).replace("__DATA__", blob)
            .replace("__VERT__", _e(f'knowledge {d["version"]} · taxonomy {d["taxonomy_version"]} · view only'))
            .replace("__VER__", L(f'knowledge {d["version"]} · taxonomy {d["taxonomy_version"]} · view only',
                                  f'wiedza {d["version"]} · taksonomia {d["taxonomy_version"]} · tylko podgląd'))
            .replace("__GRAPH__", GRAPH_JS + ISO_JS + PRES_JS).replace("__BNAV__", BNAV))


BNAV = ('<nav class="bnav" aria-label="Main views">'
        + "".join(f'<a href="#{h}">{_ico(i, 22)}<span>{t}</span></a>' for h, i, t in
                  (("start", "search", "Explore"), ("procesy", "flow", "Processes"), ("akcje", "bolt", "Actions"), ("aktorzy", "users", "Actors")))
        + f'<button type="button" class="js-on" id="bmenu" aria-expanded="false">{_ico("menu", 22)}<span>Menu</span></button></nav>')


# Site configuration pictures: delegated handlers on <main>, so they work for views loaded later from the server.
ISO_JS = r"""
const ISO_SEL='.iso svg [data-kit]';
function isoKey(el){return el.dataset.key||el.dataset.equipment||('kit:'+el.dataset.kit)}
function isoHot(sec,k){const svg=sec&&sec.querySelector('.iso svg');if(!svg)return;svg.classList.toggle('focus',!!k);
  svg.querySelectorAll('[data-kit]').forEach(g=>g.classList.toggle('hot',!!k&&isoKey(g)===k));
  sec.querySelectorAll('.iso-list li').forEach(li=>li.classList.toggle('hot',!!k&&li.dataset.key===k))}
function isoPick(sec,k){if(!sec)return;let shown=null;
  sec.querySelectorAll('.iso-entry').forEach(p=>{p.hidden=p.dataset.key!==k;if(!p.hidden)shown=p});
  const def=sec.querySelector('.iso-default');if(def)def.hidden=!!shown;
  sec.querySelectorAll(ISO_SEL).forEach(g=>g.classList.toggle('sel',!!shown&&isoKey(g)===k));
  sec.querySelectorAll('.iso-list li').forEach(li=>li.classList.toggle('sel',!!shown&&li.dataset.key===k));
  if(shown&&NARROW)shown.scrollIntoView({block:'nearest'})}
function isoTip(sec,el,ev){const tip=sec.querySelector('.iso-tip');if(!tip)return;
  if(!el){tip.hidden=true;return}const p=sec.querySelector('.iso-entry[data-key="'+CSS.escape(isoKey(el))+'"]');
  if(!p){tip.hidden=true;return}tip.textContent=p.dataset.name;tip.hidden=false;
  const r=sec.querySelector('.iso-stage').getBoundingClientRect();tip.style.left=(ev.clientX-r.left)+'px';tip.style.top=(ev.clientY-r.top)+'px'}
MAIN.addEventListener('mouseover',e=>{const t=e.target.closest(ISO_SEL+',.iso-list li');if(!t)return;const sec=t.closest('section');
  isoHot(sec,isoKey(t));if(t.dataset.kit)isoTip(sec,t,e)});
MAIN.addEventListener('mousemove',e=>{const t=e.target.closest(ISO_SEL);if(t)isoTip(t.closest('section'),t,e)});
MAIN.addEventListener('mouseout',e=>{const t=e.target.closest(ISO_SEL+',.iso-list li');if(!t||(e.relatedTarget&&t.contains(e.relatedTarget)))return;
  const sec=t.closest('section');isoHot(sec,null);isoTip(sec,null)});
MAIN.addEventListener('click',e=>{const b=e.target.closest('.iso-back');if(b){isoPick(b.closest('section'),null);return}
  const t=e.target.closest(ISO_SEL+',.iso-list li');if(t){isoPick(t.closest('section'),isoKey(t));return}
  if(e.target.closest('.iso svg'))isoPick(e.target.closest('section'),null)});
MAIN.addEventListener('keydown',e=>{const t=e.target.closest('.iso-list li');if(t&&(e.key==='Enter'||e.key===' ')){e.preventDefault();isoPick(t.closest('section'),t.dataset.key)}});
"""


# Step-by-step process presentation: delegated handlers on <main>, like ISO_JS; state in PR.
PRES_JS = r"""
const PR={sec:null,p:null,seq:[],i:-1,timer:null,raf:null,want:null};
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
  prQ('.pr-prev').disabled=PR.i<0;const nx=prQ('.pr-next');nx.disabled=PR.i>=n-1;nx.innerHTML=(PR.i<0?T('Start',''):T('Next',''))+' &rarr;';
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
function prInit(sec){const want=PR.want;PR.want=null;const fresh=PR.sec!==sec;PR.sec=sec;
  if(want)prSet(want);else if(fresh||!PR.p)prSet(PR.p&&fresh?PR.p.dataset.pid:prQ('.pr-proc').value)}
document.addEventListener('click',e=>{const a=e.target.closest('a[data-pres]');if(a)PR.want=a.dataset.pres});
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
  else if(e.key===' '){e.preventDefault();prPlay()}});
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
<details class="treewrap sidebar" open><summary>Menu: categories, skills and sources</summary>
<a class="brand" href="#start" title="Start"><span class="brand-mark" aria-hidden="true"><svg aria-hidden="true" width="22" height="22" viewBox="0 0 24 24" fill="currentColor"><path d="M13 2.5 5 13.5h5.5L9.5 21.5 19 10h-5.8z"/></svg></span>
<span class="brand-text"><strong>EV Intelligence</strong><span title="__VERT__">__VER__</span></span></a>
__TREE__</details>
<main>
<header class="topbar"><span class="crumbs" id="crumbs"></span>
<form class="top-search js-on" role="search" onsubmit="return false"><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><path d="M4 11a7 7 0 1 0 14 0a7 7 0 1 0 -14 0"/><path d="m20 20-3.5-3.5"/></svg>
<input type="search" id="q" placeholder="Search the content…" autocomplete="off" aria-label="Search"><kbd class="kbd" title="Press / or Ctrl+K to search">/</kbd></form>
<button type="button" class="theme-btn js-on" id="theme" aria-pressed="false" title="Light / dark theme"><svg class="ico-moon" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M20 14.5A8 8 0 1 1 9.5 4a6.5 6.5 0 0 0 10.5 10.5z"/></svg><svg class="ico-sun" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/></svg><span id="theme-label">Dark</span></button>
<a class="sync" id="sync" href="#aktualizacje" hidden><span class="dot" aria-hidden="true"></span><span id="sync-text"></span></a></header>
<noscript><p class="nojs warn-box">This knowledge browser needs JavaScript. Open it in a regular browser with scripts enabled.</p></noscript>
__BODY__
</main></div>
__BNAV__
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
function szukaj(q){
  q=q.trim();const out=$('#wyniki');if(!out)return;
  if(SRV&&!TX&&q.length>=2)loadTexts().then(t=>{if(t)szukaj($('#q').value)});   // files join the results once loaded
  if(q.length<2){out.innerHTML='<p class="muted">'+T('Type at least 2 characters.','Wpisz co najmniej 2 znaki.')+'</p>';return}
  const words=q.toLowerCase().split(/\s+/).filter(Boolean),all=t=>words.every(w=>t.includes(w));
  const re=new RegExp('('+words.map(w=>w.replace(/[.*+?^${}()|[\]\\]/g,'\\$&')).join('|')+')','gi');
  const snip=(text,lo)=>{const i=lo.indexOf(words[0]);return '<br><span class="muted">…'+esc(text.slice(Math.max(0,i-90),i+200)).replace(re,'<mark>$1</mark>')+'…</span>'};
  // fragment tylko z pól opisowych (bez list aktorów i identyfikatorów); gdy słowa tam nie ma, początek opisu
  const psnip=x=>{const t=x.snip||'',lo=t.toLowerCase(),i=words.map(w=>lo.indexOf(w)).filter(n=>n>=0).sort((a,b)=>a-b)[0];
    if(!t)return '';if(i===undefined)return '<br><span class="muted">'+esc(t.slice(0,200))+(t.length>200?'…':'')+'</span>';
    return '<br><span class="muted">'+(i>90?'…':'')+esc(t.slice(Math.max(0,i-90),i+200)).replace(re,'<mark>$1</mark>')+'…</span>'};
  const KIND={proces:['Process','Proces'],akcja:['Action','Akcja'],komunikat:['Message','Komunikat'],wymagania:['Requirements','Wymagania']};
  const href=x=>x.k==='komunikat'?'#komunikat--'+x.id.replace('/','--'):'#'+x.k+'--'+x.id;
  const kbAll=D.kb.map(x=>[x,(x.id+' '+x.title+' '+x.text).toLowerCase()]).filter(([x,lo])=>all(lo)),
    src=Object.entries(D.sources).filter(([i,s])=>all((i+' '+s.title+' '+s.title_en).toLowerCase())),hits=[];
  for(const f of D.files){const low=ftext(f).toLowerCase();if(all(low))hits.push([f,low])}
  const cnt={all:kbAll.length+src.length+hits.length,src:src.length,files:hits.length};
  for(const k in KIND)cnt[k]=kbAll.filter(([x])=>x.k===k).length;
  const F=[['all','All'],['proces','Processes'],['akcja','Actions'],['komunikat','Messages'],['wymagania','Requirements'],['src','Sources'],['files','Skill files']];
  if(!cnt[SF])SF='all';
  const kb=SF==='all'?kbAll:KIND[SF]?kbAll.filter(([x])=>x.k===SF):[],show=k=>SF==='all'||SF===k;
  const h=(n,en,pl)=>n?`<h3>${T(en,pl)} <span class="muted">· ${n}</span></h3>`:'';
  let html=`<p class="muted">${esc(q)}: ${cnt.all} ${T('results','wyników')}</p><div class="sfilter" role="group" aria-label="${T('Filter results','Filtruj wyniki')}">`
    +F.filter(([k])=>k==='all'||cnt[k]).map(([k,l])=>`<button type="button" data-sf="${k}" aria-pressed="${SF===k}">${l} <span class="muted">${cnt[k]}</span></button>`).join('')+'</div>';
  html+=h(kb.length,'Processes, actions, messages, requirements','Procesy, akcje, komunikaty, wymagania')+kb.slice(0,40).map(([x])=>`<div class="hit"><a href="${esc(href(x))}">${esc(x.title)}</a> <span class="muted">— ${esc(T(...KIND[x.k]))} · ${esc(x.id)}</span>${psnip(x)}</div>`).join('');
  if(show('src'))html+=h(src.length,'Source documents','Dokumenty źródłowe')+src.slice(0,15).map(([i,s])=>`<div class="hit"><a href="#zrodlo--${esc(i)}">${esc(i)}</a> <span class="muted">— ${esc(T(s.title_en,s.title))}</span></div>`).join('');
  if(show('files'))html+=h(hits.length,'Skill files','Pliki skilli')+hits.slice(0,40).map(([f,low])=>`<div class="hit"><a href="#plik--${esc(f.skill)}--${esc(f.file)}">${esc(f.skill)} / ${esc(f.file.replace(/\.md$/,''))}</a> <span class="muted">— ${esc(T(f.title_en,f.title))}</span>${snip(f.text,low)}</div>`).join('');
  if(SRV&&!TX)html+='<p class="muted">'+T('Searching skill files…','')+'</p>';
  out.innerHTML=html}
let tm;$('#q').addEventListener('input',e=>{clearTimeout(tm);tm=setTimeout(()=>{SF='all';show('szukaj').then(()=>szukaj(e.target.value));if(location.hash!=='#szukaj')location.hash='#szukaj'},250)});
document.addEventListener('keydown',e=>{const t=e.target,typing=t.isContentEditable||/^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName);
  if((e.key==='/'&&!typing&&!e.ctrlKey&&!e.metaKey&&!e.altKey)||((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='k')){e.preventDefault();$('#q').focus();$('#q').select()}
  else if(e.key==='Escape'&&t.id==='q')t.blur()});
document.addEventListener('click',e=>{
  const f=e.target.closest('[data-sf]');if(f){SF=f.dataset.sf;szukaj($('#q').value);return}
  if(e.target.closest('.retry')){onHash();return}
  const st=e.target.closest('a[data-step]');if(st){e.preventDefault();const sec=st.closest('section'),sm=sec&&sec.querySelector('summary[data-step="'+CSS.escape(st.dataset.step)+'"]');
    if(sm){sm.parentElement.open=true;sm.scrollIntoView({block:'center'});sm.focus()}return}
  const xb=e.target.closest('.xall');if(xb){const g=xb.closest('h2').nextElementSibling,open=xb.getAttribute('aria-expanded')!=='true';
    g.querySelectorAll(':scope>details').forEach(x=>x.open=open);xb.setAttribute('aria-expanded',open);xb.textContent=open?T('Collapse all','Zwiń wszystkie'):T('Expand all','Rozwiń wszystkie')}});
const G={};
document.addEventListener('click',e=>{const b=e.target.closest('.seq-full');if(!b)return;
  const fig=b.closest('figure'),svg=fig.querySelector('svg'),dlg=document.createElement('dialog');dlg.className='seqdlg';
  dlg.innerHTML='<div class="seqdlg-bar"><b></b><button type="button" class="seqdlg-x"></button></div><div class="seqdlg-body"></div>';
  dlg.querySelector('b').textContent=svg.getAttribute('aria-label')||'';dlg.querySelector('.seqdlg-x').textContent=T('Close','Zamknij');
  dlg.querySelector('.seqdlg-body').appendChild(fig.querySelector('.seqwrap').cloneNode(true));
  dlg.addEventListener('click',ev=>{if(ev.target===dlg||ev.target.closest('.seqdlg-x')||ev.target.closest('a'))dlg.close()});
  dlg.addEventListener('close',()=>dlg.remove());document.body.appendChild(dlg);dlg.showModal()});
__GRAPH__
const BN={'#proces--':'#procesy','#akcja--':'#akcje','#aktor--':'#aktorzy','#protokol--':'#start'};
function markBnav(h){const k=Object.keys(BN).find(p=>h.startsWith(p)),t=k?BN[k]:h;
  document.querySelectorAll('.bnav a').forEach(a=>{const on=a.getAttribute('href')===t;a.classList.toggle('cur',on);if(on)a.setAttribute('aria-current','page');else a.removeAttribute('aria-current')})}
$('#bmenu').addEventListener('click',()=>{const w=$('.treewrap');w.open=!w.open;$('#bmenu').setAttribute('aria-expanded',w.open);if(w.open)window.scrollTo(0,0)});
$('.treewrap').addEventListener('click',e=>{if(e.target.closest('.tree a[href],.brand')&&matchMedia('(max-width:860px)').matches){$('.treewrap').open=false;$('#bmenu').setAttribute('aria-expanded',false)}});
$('.treewrap').addEventListener('toggle',()=>$('#bmenu').setAttribute('aria-expanded',$('.treewrap').open));
$('.skip').addEventListener('click',e=>{e.preventDefault();const s=CUR(),h=s&&s.querySelector('h1');
  if(h){h.tabIndex=-1;h.focus();h.scrollIntoView({block:'start'})}});
function markTree(){
  document.querySelectorAll('.tree a.cur').forEach(a=>a.classList.remove('cur'));
  const h=location.hash||'#start';markBnav(h);
  const a=[...document.querySelectorAll('.tree a')].find(x=>x.getAttribute('href')===decodeURIComponent(h));
  if(a){a.classList.add('cur');let p=a.parentElement;while(p&&!p.classList.contains('tree')){if(p.tagName==='DETAILS')p.open=true;p=p.parentElement}
    const r=a.getBoundingClientRect(),w=document.querySelector('.treewrap');if(w&&(r.top<60||r.bottom>innerHeight))a.scrollIntoView({block:'center'})}}
function labels(){const dark=document.documentElement.dataset.theme==='dark';
  document.getElementById('theme').setAttribute('aria-pressed',dark);
  document.getElementById('theme-label').textContent=dark?T('Light','Jasny'):T('Dark','Ciemny');
  document.getElementById('theme').title=T('Light / dark theme','Motyw jasny / ciemny');document.getElementById('theme').setAttribute('aria-label',T('Dark theme','Ciemny motyw'));
  $('#q').placeholder=T('Search the content…','Szukaj w treści…');$('#q').setAttribute('aria-label',T('Search','Szukaj'));
  document.title=T('EV Intelligence: knowledge browser','EV Intelligence: przeglądarka wiedzy')}
function setTheme(dark,save){const r=document.documentElement;if(dark)r.dataset.theme='dark';else delete r.dataset.theme;
  labels();
  if(save){try{localStorage.setItem('ev-theme',dark?'dark':'light')}catch(e){}}
  if(G.stop){G.stop();initGraf()}}   // graf czyta kolory z CSS tylko przy starcie
document.getElementById('theme').addEventListener('click',()=>setTheme(document.documentElement.dataset.theme!=='dark',true));
function syncCrumbs(){const s=CUR(),c=s&&s.querySelector('.crumb');
  document.getElementById('crumbs').innerHTML=c?'<span class="crumb-up">EV Intelligence</span><span class="crumb-sep" aria-hidden="true">/</span>'+c.innerHTML:'';const cc=document.querySelector('#crumbs .crumb-current');if(cc)cc.title=cc.textContent}
labels();
async function onHash(){const id=curId(),s=await show(id);if(!s)return;
  syncCrumbs();if(id==='graf'){if(!G.stop)initGraf()}else if(G.stop)G.stop();if(id==='prezentacja')prInit(s);else if(PR.sec){prStop();prClear()}markTree();window.scrollTo(0,0);
  if(id==='aktualizacje')syncState()}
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
const NARROW=matchMedia('(max-width:860px)').matches;if(NARROW)document.querySelector('.treewrap').open=false;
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
