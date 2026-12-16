#!/usr/bin/env python3
"""ev_iso: flat isometric illustrations of charging site configurations (G-059 S6).

Each drawn object is tied to the knowledge base:
- an object that has an equipment entry (knowledge/equipment/<id>.yaml) carries `data-equipment="<id>"`, so the
  presentation can open that entry on click;
- an object without an entry (power cabinet, dispenser, transformer, PV, EMS...) carries `data-illustrative="true"`
  and is drawn with the label "illustrative": no registered source describes it as equipment (S4).
Each variant names the site configuration (knowledge/site-configurations/<id>.yaml) it illustrates.

The pictures are schematic: the set of objects is an example, not a requirement of any standard.

process_scene() draws the scene of the step-by-step process presentation in the knowledge browser: one object per
process role (data-actor), with an anchor for the flow arrow; the steps themselves come from knowledge/processes/.

Usage:
  python3 tools/ev_iso.py list
  python3 tools/ev_iso.py render <variant>|all [--out DIR] [--style line|fill]
  python3 tools/ev_iso.py html [--out FILE]      interactive page: hover highlights, click opens the entry
  python3 tools/ev_iso.py check
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parent.parent

C, S = math.cos(math.radians(30)), 0.5
FONT = "font-family='Inter,Segoe UI,Helvetica,Arial,sans-serif'"

# Warm grey palette (owner's choice for the previews, 2026-12-12). Materials: (top, left face, right face).
# Since UX v4 the site shows every drawing as blue line art (line_art(), style "line"); this palette stays the
# source the line art is derived from and the look of style "fill".
BG, TEXT, MUTED = "#eeeae4", "#3b3733", "#7a736c"
ORANGE, LINK, SCREEN = "#f28c00", "#7a736c", "#4a4541"
SHADOW, BAY, HOLSTER = "rgba(70,52,34,0.15)", "#e4dfd8", "#7d766e"
PLINTH = ("#d9d4cc", "#948c82", "#b3ada4")
PAVING = ("#e5e1da", "#948c82", "#b3ada4")
PARKING = ("#c4bdb4", "#948c82", "#aaa39a")
DARK = ("#a59e95", "#7a736b", "#8f887f")
STEEL = ("#cfc9c0", "#958e85", "#b2aba1")
WHITE = ("#fdfcfa", "#d6d1ca", "#ebe8e3")
BATTERY = ("#c6bba9", "#8f8371", "#aa9e8c")
PANEL = ("#8c8f99", "#5f6168", "#74777f")
ACCENT = (ORANGE, "#b86600", "#d97a00")
CAR = [("#958e85", "#6a645c", "#7f786f"), ACCENT, ("#f0ede8", "#aaa49c", "#cdc8c1")]
TYRE = ("#66605a", "#48433e", "#57524c")

# Drawing kit: object name -> equipment id from S1 (None: no entry, drawn as illustrative).
KIT: dict[str, str | None] = {
    "station": "charging-station",
    "evse": "evse",
    "connector": "connector",
    "local-controller": "local-controller",
    "storage": "local-energy-storage",
    "vehicle": "connected-ev",
    "dispenser": None,
    "cabinet": None,
    "transformer": None,
    "switchboard": None,
    "kiosk": None,
    "pv": None,
    "ems": None,
    "person": None,
}
ILLUSTRATIVE = "illustrative"

# Names of the objects without an equipment entry. The note says only why there is no entry; it states no facts.
NO_ENTRY = "Drawn for orientation only. There is no equipment entry, because no registered source describes it."
ILLUSTRATIVE_NAMES = {
    "dispenser": ("Dispenser", "Searched in OCPP, OCPI 2.3.0, OICP 2.3 and AFIR: none defines a dispenser for charging "
                              "(plan S4)."),
    "cabinet": ("Power cabinet", "Searched in OCPP, OCPI 2.3.0, OICP 2.3 and AFIR: none defines a power cabinet (plan "
                                 "S4). IEC 61851-23 is listed as unavailable."),
    "transformer": ("Transformer station", NO_ENTRY),
    "switchboard": ("Switchboard", NO_ENTRY + " See the site configuration grid-connection-switchboard-pl."),
    "kiosk": ("Payment kiosk", NO_ENTRY + " See the site configuration stand-alone-payment-kiosk."),
    "pv": ("PV panels", NO_ENTRY + " OCPP 2.1 K27 treats their output as local generation."),
    "ems": ("Energy management system", NO_ENTRY + " See the site configuration ems-local-generation."),
    "person": ("Driver", "A person, not equipment."),
}


def equipment_ids(root: Path = ROOT) -> set[str]:
    return {p.stem for p in (root / "knowledge" / "equipment").glob("*.yaml") if not p.name.startswith("_")}


def site_ids(root: Path = ROOT) -> set[str]:
    return {p.stem for p in (root / "knowledge" / "site-configurations").glob("*.yaml") if not p.name.startswith("_")}


def _esc(t: str) -> str:
    return t.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace("'", "&apos;")


class Scene:
    """An isometric scene: ground layer, shadows, depth-sorted objects, overlays and labels."""

    def __init__(self, ox: float, oy: float, k: float = 1.0):
        self.ox, self.oy, self.k = ox, oy, k
        self.ground: list[str] = []
        self.shadows: list[str] = []
        self.items: list[tuple[float, str]] = []
        self.over: list[str] = []
        self.labels: list[str] = []
        self.objects: list[tuple[str, str | None]] = []      # (kit name, equipment id) in drawing order
        self.labelled: set[str] = set()                      # one "illustrative" label per kind and picture
        self.anchors: dict[str, tuple[float, float]] = {}    # kit name -> screen point of its first drawing (markers)

    # ---------- geometry ----------
    def p(self, x: float, y: float, z: float = 0) -> tuple[float, float]:
        return self.ox + (x - y) * C * self.k, self.oy + ((x + y) * S - z) * self.k

    def poly(self, pts3, fill: str) -> str:
        pts = " ".join(f"{a:.1f},{b:.1f}" for a, b in (self.p(*q) for q in pts3))
        return f"<polygon points='{pts}' fill='{fill}'/>"

    def box(self, x, y, z, w, d, h, m) -> str:
        top, left, right = m
        X, Y, Z = x + w, y + d, z + h
        return (self.poly([(X, y, z), (X, Y, z), (X, Y, Z), (X, y, Z)], right)
                + self.poly([(x, Y, z), (X, Y, z), (X, Y, Z), (x, Y, Z)], left)
                + self.poly([(x, y, Z), (X, y, Z), (X, Y, Z), (x, Y, Z)], top))

    def front(self, b, u0, v0, u1, v1, fill) -> str:
        x, y, z, _w, d, _h = b
        Y = y + d
        return self.poly([(x + u0, Y, z + v0), (x + u1, Y, z + v0), (x + u1, Y, z + v1), (x + u0, Y, z + v1)], fill)

    def side(self, b, u0, v0, u1, v1, fill) -> str:
        x, y, z, w, _d, _h = b
        X = x + w
        return self.poly([(X, y + u0, z + v0), (X, y + u1, z + v0), (X, y + u1, z + v1), (X, y + u0, z + v1)], fill)

    def path(self, pts3, col, sw=3.0, dash=None, opacity=1.0) -> None:
        d = " ".join(f"{'M' if i == 0 else 'L'}{a:.1f},{b:.1f}" for i, (a, b) in enumerate(self.p(*q) for q in pts3))
        da = f" stroke-dasharray='{dash}'" if dash else ""
        self.ground.append(f"<path d='{d}' fill='none' stroke='{col}' stroke-width='{sw}' stroke-linecap='round' "
                           f"stroke-linejoin='round' opacity='{opacity}'{da}/>")

    def plinth(self, x, y, w, d, h=26) -> None:
        self.ground.append(self.box(x, y, -h, w, d, h, PLINTH))

    def area(self, x, y, w, d, m, h=2) -> None:
        self.ground.append(self.box(x, y, -h, w, d, h, m))

    def bays(self, x0, x1, y0, y1, step) -> None:
        x = x0
        while x <= x1:
            self.path([(x, y0, 0), (x, y1, 0)], BAY, sw=2.4, opacity=0.9)
            x += step

    # ---------- objects ----------
    def add(self, kind: str, b, svg: str, label_at=None, shadow=True) -> None:
        """Adds a kit object with its knowledge link; objects without an equipment entry get the label."""
        if kind not in KIT:
            raise KeyError(f"unknown kit object {kind!r}")
        x, y, z, w, d, h = b
        if shadow:
            s = h * 0.55
            self.shadows.append(self.poly([(x, y, z), (x + w, y, z), (x + w + s, y + s * 0.35, z),
                                           (x + w + s, y + d + s * 0.35, z), (x + s, y + d + s * 0.35, z),
                                           (x, y + d, z)], SHADOW))
        eq = KIT[kind]
        attrs = f"data-kit='{kind}' " + (f"data-equipment='{eq}'" if eq else "data-illustrative='true'")
        self.items.append((x + w + y + d, f"<g class='kit' {attrs}>{svg}</g>"))
        self.objects.append((kind, eq))
        self.anchors.setdefault(kind, self.p(x + w / 2, y + d / 2, z + h))
        if eq is None and label_at is not None and kind not in self.labelled:
            self.labelled.add(kind)
            lx, ly = self.p(*label_at)
            wpx = 8 + 5.6 * len(ILLUSTRATIVE)
            self.labels.append(f"<g class='illustrative-label' data-kit='{kind}' transform='translate({lx:.1f},{ly:.1f})'>"
                               f"<rect x='{-wpx / 2:.1f}' y='-9' width='{wpx:.1f}' height='15' rx='7.5' fill='#fdfcfa' "
                               f"opacity='0.92'/><text y='2.5' text-anchor='middle' font-size='9.5' font-style='italic' "
                               f"fill='{MUTED}' {FONT}>{ILLUSTRATIVE}</text></g>")

    def cabinet_box(self, kind, x, y, w, d, h, m, doors=2, vents=False, sign=False) -> None:
        b = (x, y, 0, w, d, h)
        svg = self.box(*b, m)
        dw = w / doors
        for i in range(doors):
            svg += self.front(b, i * dw + 3, 5, (i + 1) * dw - 3, h - 6, "rgba(255,255,255,0.08)")
            svg += self.front(b, (i + 1) * dw - 7, h / 2 - 5, (i + 1) * dw - 5, h / 2 + 5, "rgba(255,255,255,0.4)")
        if vents:
            for k in range(4):
                v = 10 + k * (h - 20) / 4
                svg += self.side(b, 6, v, d - 6, v + 3, "rgba(40,30,20,0.18)")
        if sign:
            Y, cx, cz = y + d, x + w / 2, h - 12
            svg += self.poly([(cx - 5, Y, cz - 4), (cx + 5, Y, cz - 4), (cx, Y, cz + 5)], ORANGE)
        self.add(kind, b, svg, label_at=(x + w / 2, y + d / 2, h + 16))

    def transformer(self, x, y) -> None:
        self.cabinet_box("transformer", x, y, 52, 40, 54, DARK, doors=2, vents=True, sign=True)

    def switchboard(self, x, y) -> None:
        self.cabinet_box("switchboard", x, y, 40, 22, 48, STEEL)

    def cabinet(self, x, y) -> None:
        self.cabinet_box("cabinet", x, y, 96, 36, 64, STEEL, doors=4, vents=True)

    def storage(self, x, y) -> None:
        self.cabinet_box("storage", x, y, 70, 34, 44, BATTERY)

    def ems(self, x, y) -> None:
        self.cabinet_box("ems", x, y, 24, 14, 36, WHITE, doors=1)

    def local_controller(self, x, y) -> None:
        self.cabinet_box("local-controller", x, y, 28, 18, 42, DARK, doors=1)

    def station(self, x, y, connectors=2) -> None:
        """All-in-one charging station: an EVSE per side, connectors in holsters."""
        b = (x, y, 0, 26, 18, 70)
        svg = self.box(x - 3, y - 3, 0, 32, 24, 3, STEEL) + self.box(*b, WHITE)
        svg += self.front(b, 0, 62, 26, 70, ORANGE) + self.front(b, 4, 40, 22, 56, SCREEN)
        for i in range(connectors):
            svg += self.side(b, 3 + i * 8, 24, 8 + i * 8, 44, HOLSTER)
        self.add("station", b, svg)

    def dispenser(self, x, y) -> None:
        b = (x, y, 0, 14, 14, 64)
        svg = self.box(x - 3, y - 3, 0, 20, 20, 3, STEEL) + self.box(*b, WHITE)
        svg += self.front(b, 0, 58, 14, 64, ORANGE) + self.front(b, 2.5, 38, 11.5, 52, SCREEN)
        svg += self.side(b, 3, 22, 11, 44, HOLSTER)
        self.add("dispenser", b, svg, label_at=(x + 7, y + 7, 80))

    def kiosk(self, x, y) -> None:
        b = (x, y, 0, 16, 12, 56)
        svg = self.box(x - 3, y - 3, 0, 22, 18, 3, STEEL) + self.box(*b, WHITE)
        svg += self.box(x - 8, y - 8, 62, 32, 28, 4, ACCENT) + self.box(x + 6, y + 4, 56, 4, 4, 6, WHITE)
        svg += self.front(b, 2.5, 32, 13.5, 48, SCREEN) + self.front(b, 4.5, 20, 11.5, 28, HOLSTER)
        self.add("kiosk", (x - 8, y - 8, 0, 32, 28, 66), svg, label_at=(x + 8, y + 6, 84))

    def pv(self, x, y, rows=2, cols=3) -> None:
        svg, w, d = "", 30, 18
        for r in range(rows):
            for c in range(cols):
                px, py = x + c * (w + 4), y + r * (d + 6)
                svg += self.box(px + w / 2 - 1, py + d / 2 - 1, 0, 2, 2, 14, STEEL)
                svg += self.poly([(px, py, 24), (px + w, py, 24), (px + w, py + d, 14), (px, py + d, 14)], PANEL[0])
        W, D = cols * (w + 4), rows * (d + 6)
        self.add("pv", (x, y, 0, W, D, 24), svg, label_at=(x + W / 2, y + D / 2, 40))

    def vehicle(self, x, y, m) -> tuple[float, float, float]:
        w, d, svg = 46, 86, ""
        for wx, wy in ((x - 1, y + 12), (x - 1, y + d - 26), (x + w - 5, y + 12), (x + w - 5, y + d - 26)):
            svg += self.box(wx, wy, 0, 6, 15, 11, TYRE)
        body, cab = (x, y, 6, w, d, 15), (x + 5, y + 24, 21, w - 10, 38, 12)
        svg += self.box(*body, m) + self.box(*cab, m)
        svg += self.front(cab, 3, 2, cab[3] - 3, cab[5] - 2, SCREEN) + self.side(cab, 3, 2, cab[4] - 3, cab[5] - 2, SCREEN)
        self.add("vehicle", (x, y, 0, w, d, 33), svg)
        return x + w / 2, y + 2, 17

    def person(self, x, y) -> None:
        svg = self.box(x, y, 0, 6, 5, 14, ("#8f887f", "#5f5952", "#77706a"))
        svg += self.box(x - 1, y - 1, 14, 8, 7, 14, ACCENT)
        svg += self.box(x + 0.5, y + 0.5, 29, 5, 4, 6, ("#e9d2bb", "#b8957a", "#d1b296"))
        self.add("person", (x - 1, y - 1, 0, 8, 7, 35), svg)

    def cable(self, a, b) -> None:
        """Charging cable from a connector to the vehicle inlet; the connector itself is the linked object."""
        (ax, ay), (bx, by) = self.p(*a), self.p(*b)
        my = max(ay, by) + 22
        self.over.append(f"<g class='kit' data-kit='connector' data-equipment='{KIT['connector']}'>"
                         f"<path d='M{ax:.1f},{ay:.1f} C{ax:.1f},{my:.1f} {bx:.1f},{my:.1f} {bx:.1f},{by:.1f}' "
                         f"fill='none' stroke='{SCREEN}' stroke-width='3.2' stroke-linecap='round'/></g>")
        self.objects.append(("connector", KIT["connector"]))
        self.anchors.setdefault("connector", ((ax + bx) / 2, 0.25 * (ay + by) / 2 + 0.75 * my))

    def cloud(self, cx, cy, targets, text="CSMS") -> None:
        g = [f"<path d='M{cx:.1f},{cy + 20:.1f} L{tx:.1f},{ty:.1f}' stroke='{LINK}' stroke-width='1.6' "
             f"stroke-dasharray='1 6' stroke-linecap='round' fill='none'/>" for tx, ty in targets]
        g.append(f"<g class='system' data-actor='csms' transform='translate({cx},{cy})'>"
                 f"<path d='M-46,16 a18,18 0 0 1 6,-30 a24,24 0 0 1 42,-8 a18,18 0 0 1 32,10 a14,14 0 0 1 4,28 z' "
                 f"fill='#ffffff' opacity='0.9'/><text x='-4' y='8' text-anchor='middle' font-size='12' "
                 f"font-weight='700' fill='{TEXT}' {FONT}>{_esc(text)}</text></g>")
        self.over[:0] = g

    def render(self) -> str:
        items = "".join(s for _, s in sorted(self.items, key=lambda t: t[0]))
        return "".join(self.ground) + "".join(self.shadows) + items + "".join(self.over) + "".join(self.labels)


# ---------- variants ----------
@dataclass(frozen=True)
class Variant:
    id: str
    title: str
    subtitle: str
    site: str           # knowledge/site-configurations/<id>.yaml
    build: object


def _site(s: Scene, w: int, d: int) -> None:
    s.plinth(-14, -14, w + 28, d + 28)
    s.area(0, 0, w, 132, PAVING)
    s.area(0, 150, w, d - 150, PARKING)


def _cars(s: Scene, xs, plugged) -> None:
    for i, x in enumerate(xs):
        if i in plugged:
            inlet = s.vehicle(x - 62, 198, CAR[i % len(CAR)])
            s.cable((x + 2, 164, 34), inlet)


def individual_supply(s: Scene) -> None:
    _site(s, 506, 332)
    xs = [110, 230, 350]
    for i, x in enumerate(xs):
        s.path([(x + 13, -14, 0), (x + 13, 150, 0)], ORANGE, sw=3)
    s.bays(90, 450, 180, 318, 120)
    for x in xs:
        s.station(x, 150)
    _cars(s, xs, {0, 2})
    s.cloud(700, 170, [s.p(x + 13, 160, 80) for x in xs])


def shared_allinone(s: Scene) -> None:
    _site(s, 506, 332)
    s.path([(-14, 26, 0), (24, 26, 0)], ORANGE, sw=4)
    s.transformer(24, 6)
    s.switchboard(100, 14)
    xs = [110, 230, 350]
    for x in xs:
        s.path([(140, 30, 0), (x + 13, 30, 0), (x + 13, 150, 0)], "#ffffff", sw=2.6, dash="7 6")
    s.bays(90, 450, 180, 318, 120)
    for x in xs:
        s.station(x, 150)
    _cars(s, xs, {0, 1, 2})
    s.cloud(700, 170, [s.p(x + 13, 160, 80) for x in xs])


def local_controller(s: Scene) -> None:
    _site(s, 506, 332)
    s.path([(-14, 26, 0), (24, 26, 0)], ORANGE, sw=4)
    s.transformer(24, 6)
    s.local_controller(330, 40)
    xs = [110, 230, 350]
    for x in xs:
        s.path([(76, 30, 0), (x + 13, 30, 0), (x + 13, 150, 0)], "#ffffff", sw=2.6, dash="7 6")
        s.path([(344, 58, 0), (x + 13, 120, 0)], LINK, sw=1.6, dash="1 6")
    s.bays(90, 450, 180, 318, 120)
    for x in xs:
        s.station(x, 150)
    _cars(s, xs, {1, 2})
    s.cloud(700, 170, [s.p(344, 50, 60)])


def power_cabinet(s: Scene) -> None:
    _site(s, 506, 332)
    s.path([(-14, 26, 0), (24, 26, 0)], ORANGE, sw=4)
    s.path([(140, 30, 0), (176, 30, 0)], "#ffffff", sw=3, dash="7 6")
    xs = [96 + i * 76 for i in range(5)]
    for i, x in enumerate(xs):
        yy = 112 - abs(i - 2) * 7
        s.path([(196 + i * 12, 44, 0), (196 + i * 12, yy, 0), (x + 7, yy, 0), (x + 7, 150, 0)], ORANGE, sw=2.4,
               dash="7 6")
    s.bays(76, 476, 180, 318, 76)
    s.transformer(24, 6)
    s.switchboard(100, 14)
    s.cabinet(176, 8)
    for x in xs:
        s.dispenser(x, 150)
    s.kiosk(472, 112)
    _cars(s, xs, {0, 1, 3})
    s.cloud(700, 170, [s.p(224, 26, 72)])


def ems_pv_storage(s: Scene) -> None:
    _site(s, 506, 332)
    s.path([(-14, 26, 0), (24, 26, 0)], ORANGE, sw=4)
    s.transformer(24, 6)
    s.switchboard(100, 14)
    s.ems(160, 20)
    s.storage(210, 8)
    s.pv(320, 4)
    xs = [110, 230, 350]
    for x in xs:
        s.path([(140, 30, 0), (x + 13, 30, 0), (x + 13, 150, 0)], "#ffffff", sw=2.6, dash="7 6")
        s.path([(172, 40, 0), (x + 13, 130, 0)], LINK, sw=1.6, dash="1 6")
    s.bays(90, 450, 180, 318, 120)
    for x in xs:
        s.station(x, 150)
    _cars(s, xs, {0, 2})
    s.person(470, 300)
    s.cloud(700, 170, [s.p(x + 13, 160, 80) for x in xs])


VARIANTS: dict[str, Variant] = {v.id: v for v in (
    Variant("individual-supply", "Individual supply per charger",
            "Each station has its own feed and talks to the CSMS directly.", "direct-to-csms", individual_supply),
    Variant("shared-allinone", "Shared supply with all-in-one chargers",
            "One grid connection feeds several stations; each station has its EVSEs inside.", "multi-evse-station",
            shared_allinone),
    Variant("local-controller", "Local controller with several stations",
            "A local controller sits between the stations and the CSMS and shares the site limit.", "local-controller",
            local_controller),
    Variant("power-cabinet", "Power cabinet with dispensers",
            "Illustrative: no registered source describes a power cabinet or a dispenser (S4).", "shared-power-station",
            power_cabinet),
    Variant("ems-pv-storage", "Site with EMS, PV and storage",
            "An EMS sets limits from the grid connection, other loads and local generation (OCPP 2.1 K23, K27).",
            "ems-local-generation", ems_pv_storage),
)}


def scene(variant_id: str) -> Scene:
    s = Scene(360, 200, k=0.92)
    VARIANTS[variant_id].build(s)
    return s


def render(variant_id: str, W: int = 1040, H: int = 700, framed: bool = True, style: str = "line") -> str:
    """The picture as SVG. framed=False leaves out the title, subtitle and footer (the page around it shows them).
    style "line" (default, the site's look since UX v4): white faces with blue ink outlines on no background, the
    page gives the stage colour; "fill": the earlier warm grey picture with the orange accent."""
    v = VARIANTS[variant_id]
    body, bg, ink, muted, faint = _styled(scene(variant_id).render(), style)
    if not framed:
        return (f"<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 96 {W} 580' role='img' "
                f"aria-label='{_esc(v.title)}' data-variant='{v.id}' data-site='{v.site}'>"
                + (f"<rect y='96' width='{W}' height='580' fill='{bg}'/>" if bg else "") + f"{body}</svg>")
    return (f"<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 {W} {H}' width='{W}' height='{H}' "
            f"data-variant='{v.id}' data-site='{v.site}'>"
            f"<rect width='{W}' height='{H}' fill='{bg or '#ffffff'}'/>"
            f"<text x='40' y='52' font-size='24' font-weight='700' fill='{ink}' {FONT}>{_esc(v.title)}</text>"
            f"<text x='40' y='78' font-size='13' fill='{muted}' {FONT}>{_esc(v.subtitle)}</text>"
            + body +
            f"<text x='40' y='{H - 20}' font-size='11' fill='{faint}' {FONT}>Schematic illustration, not to scale. "
            f"Objects marked {ILLUSTRATIVE} have no equipment entry. The set of objects is an example, not a "
            f"requirement of any standard.</text></svg>")


def _styled(body: str, style: str) -> tuple[str, str | None, str, str, str]:
    """(body, background or None, title ink, muted text, faint text) for a drawing style."""
    if style == "fill":
        return body, BG, TEXT, MUTED, "#a59e95"
    if style == "line":
        return line_art(body), None, LINE_INK, LINE_MUTED, LINE_FAINT
    raise ValueError(f"unknown style {style!r}: use 'line' or 'fill'")


def variant_for_site(site_id: str) -> str | None:
    return next((v.id for v in VARIANTS.values() if v.site == site_id), None)


def kinds_in(variant_id: str) -> list[str]:
    """Kit objects drawn in a variant, in drawing order, each once."""
    return list(dict.fromkeys(k for k, _ in scene(variant_id).objects))


def anchors(variant_id: str) -> dict[str, tuple[float, float]]:
    """Screen point (SVG units) of the first drawing of each kit object, for numbered markers over the picture."""
    return dict(scene(variant_id).anchors)


# ---------- the Explore hero: a whole charging pool as line art (UX v3.2 follow-up) ----------
# An illustration only: it links nothing and states no facts. Kit objects as in the site configurations.
LINE_INK, LINE_BLUE, LINE_GLASS = "#2a4a6b", "#0a4f9e", "#c9d6e6"
LINE_MUTED, LINE_FAINT = "#5b7290", "#9fb3c8"
LINE_CARS = [("#dce8f7", "#b7cbe4", "#c9d9ee"), ("#eef3fa", "#c3d1e2", "#dbe5f1"), ("#dce8f7", "#b7cbe4", "#c9d9ee")]
EXPLORE_VIEWBOX = "100 120 1000 630"


def explore_pool(s: Scene, cars=None) -> None:
    """A charging pool: grid connection, power cabinet with dispensers, all-in-one stations, a payment kiosk, EMS,
    storage, a local controller and PV; four vehicles plugged in."""
    cars = cars or CAR
    W, D = 800, 360
    s.plinth(-14, -14, W + 28, D + 28)
    s.area(0, 0, W, 132, PAVING)
    s.area(0, 150, W, D - 150, PARKING)
    s.path([(-14, 26, 0), (24, 26, 0)], ORANGE, sw=4)
    s.path([(140, 30, 0), (176, 30, 0)], "#ffffff", sw=3, dash="7 6")
    dx, sx = [96, 172, 248], [380, 500, 620]
    for i, x in enumerate(dx):
        s.path([(208 + i * 14, 44, 0), (208 + i * 14, 112 - i * 6, 0), (x + 7, 112 - i * 6, 0), (x + 7, 150, 0)],
               ORANGE, sw=2.4, dash="7 6")
    for x in sx:
        s.path([(300, 30, 0), (x + 13, 30, 0), (x + 13, 150, 0)], "#ffffff", sw=2.6, dash="7 6")
        s.path([(312, 40, 0), (x + 13, 130, 0)], LINK, sw=1.6, dash="1 6")
    s.bays(76, 324, 180, 330, 76)
    s.bays(360, 720, 180, 330, 120)
    s.transformer(24, 6)
    s.switchboard(100, 14)
    s.cabinet(176, 8)
    s.ems(300, 20)
    s.storage(350, 8)
    s.local_controller(440, 40)
    s.pv(560, 4, rows=2, cols=5)
    for x in dx:
        s.dispenser(x, 150)
    for x in sx:
        s.station(x, 150)
    s.kiosk(744, 160)
    for i, x in enumerate(dx + sx):
        if i in (0, 2, 3, 5):
            inlet = s.vehicle(x - 62 if x > 300 else x - 46, 198, cars[i % len(cars)])
            s.cable((x + 2 if x > 300 else x, 164, 34), inlet)
    s.person(770, 214)
    s.person(470, 330)


def line_art(body: str) -> str:
    """Turns a filled scene into line art: white faces with ink outlines, the orange accent in blue, no shadows."""
    tints = {c for m in LINE_CARS for c in m}
    keep = "|".join(c.lstrip("#") for c in (LINE_BLUE, LINE_INK, LINE_GLASS, LINE_MUTED, *tints))
    outline = f"stroke='{LINE_INK}' stroke-width='1.1' stroke-linejoin='round'"
    out = re.sub(r"<polygon points='[^']*' fill='rgba\([^)]*\)'/>", "", body)
    # text stays solid ink (titles) or blue-grey (notes and the "illustrative" labels), never outlined
    out = re.sub(r"(<text[^>]*?fill=')([^']*)'",
                 lambda m: m.group(1) + (LINE_INK if m.group(2) == TEXT else LINE_MUTED) + "'", out)
    out = out.replace(f"stroke='{LINK}' stroke-width='1.6'", f"stroke='{LINE_FAINT}' stroke-width='1.4'")
    out = out.replace(f"fill='{ORANGE}'", f"fill='{LINE_BLUE}' stroke='{LINE_BLUE}' stroke-width='1.1'")
    out = out.replace(f"stroke='{ORANGE}'", f"stroke='{LINE_BLUE}'")
    out = out.replace(f"stroke='{SCREEN}' stroke-width='3.2'", f"stroke='{LINE_INK}' stroke-width='2'")
    out = out.replace(f"fill='{SCREEN}'", f"fill='{LINE_GLASS}' stroke='{LINE_INK}' stroke-width='1.1'")
    out = out.replace(f"fill='{HOLSTER}'", f"fill='{LINE_INK}'")
    out = re.sub(rf"fill='#(?!{keep})[0-9a-fA-F]{{6}}'(?! stroke)", f"fill='#ffffff' {outline}", out)
    for c in tints:
        out = out.replace(f"fill='{c}'", f"fill='{c}' {outline}")
    return re.sub(r"stroke='#(?!0a4f9e|2a4a6b)[0-9a-fA-F]{6}' stroke-width='([0-9.]+)'(?= stroke-linecap)",
                  lambda m: f"stroke='{LINE_FAINT}' stroke-width='{min(float(m.group(1)), 1.4)}'", out)


def render_explore_hero() -> str:
    """The Explore hero drawing as one SVG that fills and crops its box."""
    s = Scene(420, 170, k=0.92)
    explore_pool(s, LINE_CARS)
    body = line_art(re.sub(r"<g class='illustrative-label'.*?</g>", "", s.render()))
    return (f"<svg xmlns='http://www.w3.org/2000/svg' viewBox='{EXPLORE_VIEWBOX}' width='100%' height='100%' "
            f"preserveAspectRatio='xMidYMid slice' aria-hidden='true' focusable='false'>{body}</svg>")


def _yaml(path: Path) -> dict:
    import yaml
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


def page_data(root: Path = ROOT) -> dict:
    """What the interactive page shows: the pictures, the site configurations and the equipment entries."""
    eq_keys = ("id", "title", "ocpp_component", "category", "protocols", "description", "device_model_variables",
               "sources", "unavailable", "not_specified", "confidence", "last_verified")
    site_keys = ("id", "title", "summary", "sources", "unavailable", "not_specified")
    equipment = {}
    for e in sorted({e for e in KIT.values() if e}):
        d = _yaml(root / "knowledge" / "equipment" / f"{e}.yaml")
        equipment[e] = {k: (str(d[k]) if k == "last_verified" else d[k]) for k in eq_keys if k in d}
    variants = []
    for v in VARIANTS.values():
        site = _yaml(root / "knowledge" / "site-configurations" / f"{v.site}.yaml")
        variants.append({"id": v.id, "title": v.title, "subtitle": v.subtitle, "svg": render(v.id),
                         "site": {k: site[k] for k in site_keys if k in site}})
    kit = {k: {"equipment": e, "name": equipment[e]["title"] if e else ILLUSTRATIVE_NAMES[k][0],
               "note": None if e else ILLUSTRATIVE_NAMES[k][1]} for k, e in KIT.items()}
    return {"variants": variants, "equipment": equipment, "kit": kit}


def render_html(root: Path = ROOT) -> str:
    data = json.dumps(page_data(root), ensure_ascii=False).replace("</", "<\\/")
    return HTML_TEMPLATE.replace("/*DATA*/", data)


HTML_TEMPLATE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Charging site configurations</title>
<style>
:root{--bg:#FBFCFE;--ink:#0F172A;--muted:#475569;--line:#E3E8EF;--card:#ffffff;--accent:#2563EB}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:14px/1.5 Inter,Segoe UI,Helvetica,Arial,sans-serif}
header{display:flex;gap:8px;flex-wrap:wrap;align-items:center;padding:14px 20px;border-bottom:1px solid var(--line)}
header h1{font-size:16px;margin:0 16px 0 0}
.tab{border:1px solid var(--line);background:var(--card);color:var(--ink);border-radius:999px;padding:6px 14px;cursor:pointer;font:inherit}
.tab[aria-selected=true]{background:var(--ink);color:#fff;border-color:var(--ink)}
main{display:grid;grid-template-columns:minmax(0,1fr) 380px;min-height:calc(100vh - 60px)}
#stage{position:relative;overflow:hidden}#stage svg{width:100%;height:auto;display:block}
.kit{cursor:pointer;transition:opacity .15s,filter .15s}
svg.focus .kit:not(.hot){opacity:.35}svg.focus .illustrative-label:not(.hot){opacity:.25}
.kit.hot{filter:drop-shadow(0 0 5px rgba(37,99,235,.7))}
.kit.sel{filter:drop-shadow(0 0 3px #2563EB) drop-shadow(0 0 9px rgba(37,99,235,.6))}
#tip{position:absolute;pointer-events:none;background:var(--ink);color:#fff;padding:5px 10px;border-radius:8px;font-size:12px;
 white-space:nowrap;transform:translate(-50%,-130%);opacity:0;transition:opacity .1s}
#tip.on{opacity:1}#tip small{color:#CBD5E1;margin-left:6px}
aside{border-left:1px solid var(--line);background:var(--card);padding:18px 20px;overflow:auto;max-height:calc(100vh - 60px)}
aside h2{font-size:18px;margin:0 0 4px}aside h3{font-size:12px;text-transform:uppercase;letter-spacing:.06em;color:var(--muted);margin:18px 0 6px}
.objs{list-style:none;margin:0;padding:0}.objs li{display:flex;justify-content:space-between;gap:8px;padding:6px 8px;border-radius:8px;cursor:pointer}
.objs li:hover,.objs li.hot{background:#F1F5F9}.objs li.sel{background:#EEF4FF}
.badge{font-size:11px;border-radius:999px;padding:1px 8px;background:#F1F5F9;color:var(--muted);white-space:nowrap}
.badge.link{background:#EEF4FF;color:#1D4ED8}
.chips{display:flex;flex-wrap:wrap;gap:4px}.chip{font:12px ui-monospace,Menlo,monospace;background:#F1F5F9;border-radius:6px;padding:1px 6px}
.note{background:#fff5d6;border-left:3px solid #e6b800;padding:6px 10px;border-radius:4px;margin:6px 0}
.muted{color:var(--muted)}button.back{border:0;background:none;color:var(--accent);cursor:pointer;padding:0;font:inherit;margin-bottom:8px}
@media (max-width:900px){main{grid-template-columns:1fr}aside{border-left:0;border-top:1px solid var(--line);max-height:none}}
</style></head><body>
<header><h1>Charging site configurations</h1><nav id="tabs" role="tablist"></nav></header>
<main><div id="stage"><div id="pic"></div><div id="tip"></div></div><aside id="panel" aria-live="polite"></aside></main>
<script>
const D=/*DATA*/;
const $=s=>document.querySelector(s), esc=t=>String(t??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
let cur=null, sel=null;
const tabs=$('#tabs');
D.variants.forEach((v,i)=>{const b=document.createElement('button');b.className='tab';b.role='tab';b.textContent=v.title;
 b.onclick=()=>show(i);tabs.appendChild(b)});
function svg(){return $('#pic svg')}
function kinds(){const seen=[];svg().querySelectorAll('[data-kit]').forEach(g=>{const k=g.dataset.kit;if(!seen.includes(k)&&D.kit[k])seen.push(k)});return seen}
function hot(k,on){const s=svg();s.classList.toggle('focus',!!on);s.querySelectorAll('[data-kit]').forEach(g=>g.classList.toggle('hot',on&&g.dataset.kit===k));
 document.querySelectorAll('.objs li').forEach(li=>li.classList.toggle('hot',on&&li.dataset.kit===k))}
function mark(k){svg().querySelectorAll('.kit').forEach(g=>g.classList.toggle('sel',g.dataset.kit===k))}
function list(items){return items&&items.length?'<ul>'+items.map(x=>'<li>'+esc(x)+'</li>').join('')+'</ul>':''}
function chips(items){return items&&items.length?'<div class="chips">'+items.map(x=>'<span class="chip">'+esc(x)+'</span>').join('')+'</div>':''}
function sitePanel(){const v=D.variants[cur], s=v.site;
 let h='<h2>'+esc(v.title)+'</h2><p class="muted">'+esc(v.subtitle)+'</p><h3>Objects in the picture</h3><ul class="objs">';
 kinds().forEach(k=>{const o=D.kit[k];h+='<li data-kit="'+k+'"><span>'+esc(o.name)+'</span><span class="badge'+(o.equipment?' link':'')+'">'+
  (o.equipment?'entry':'illustrative')+'</span></li>'});
 h+='</ul><h3>Site configuration: '+esc(s.id)+'</h3><p><b>'+esc(s.title)+'</b></p><p>'+esc(s.summary)+'</p>';
 if(s.unavailable&&s.unavailable.length)h+='<h3>Unavailable standards</h3>'+chips(s.unavailable);
 if(s.not_specified&&s.not_specified.length)h+='<h3>Not specified by the sources</h3>'+s.not_specified.map(n=>'<div class="note">'+esc(n)+'</div>').join('');
 h+='<h3>Sources</h3>'+chips(s.sources);
 $('#panel').innerHTML=h;
 document.querySelectorAll('.objs li').forEach(li=>{const k=li.dataset.kit;li.onmouseenter=()=>hot(k,true);li.onmouseleave=()=>hot(k,false);li.onclick=()=>pick(k)})}
function pick(k){sel=k;mark(k);const o=D.kit[k];let h='<button class="back">&larr; '+esc(D.variants[cur].title)+'</button>';
 if(o.equipment){const e=D.equipment[o.equipment];
  h+='<h2>'+esc(e.title)+'</h2><p class="muted">OCPP component <span class="chip">'+esc(e.ocpp_component)+'</span> · '+esc(e.category)+'</p><p>'+esc(e.description)+'</p>';
  h+='<h3>Device model variables</h3>'+chips(e.device_model_variables);
  if(e.unavailable&&e.unavailable.length)h+='<h3>Unavailable standards</h3>'+chips(e.unavailable);
  if(e.not_specified&&e.not_specified.length)h+='<h3>Not specified by the sources</h3>'+e.not_specified.map(n=>'<div class="note">'+esc(n)+'</div>').join('');
  h+='<h3>Sources</h3>'+chips(e.sources)+'<p class="muted">Entry knowledge/equipment/'+esc(e.id)+'.yaml · '+esc(e.confidence)+' · '+esc(e.last_verified)+'</p>';
 }else{h+='<h2>'+esc(o.name)+'</h2><p><span class="badge">illustrative</span></p><div class="note">'+esc(o.note)+'</div>'}
 $('#panel').innerHTML=h;$('#panel .back').onclick=()=>{sel=null;mark(null);sitePanel()}}
function show(i){cur=i;sel=null;const v=D.variants[i];$('#pic').innerHTML=v.svg;
 [...tabs.children].forEach((b,j)=>b.setAttribute('aria-selected',j===i));
 const s=svg(), tip=$('#tip'), stage=$('#stage');
 s.querySelectorAll('[data-kit]').forEach(g=>{const k=g.dataset.kit;if(!D.kit[k])return;
  g.addEventListener('mouseenter',()=>{hot(k,true);const o=D.kit[k];tip.innerHTML=esc(o.name)+'<small>'+(o.equipment?'click for the entry':'illustrative')+'</small>';tip.classList.add('on')});
  g.addEventListener('mousemove',ev=>{const r=stage.getBoundingClientRect();tip.style.left=(ev.clientX-r.left)+'px';tip.style.top=(ev.clientY-r.top)+'px'});
  g.addEventListener('mouseleave',()=>{hot(k,false);tip.classList.remove('on')});
  g.addEventListener('click',ev=>{ev.stopPropagation();pick(k)})});
 s.addEventListener('click',()=>{if(sel){sel=null;mark(null);sitePanel()}});
 sitePanel();history.replaceState(null,'','#'+v.id)}
const start=D.variants.findIndex(v=>'#'+v.id===location.hash);show(start<0?0:start);
</script></body></html>
"""


# ---------- process presentation: one object per process role (actor) ----------
# The roles are the actor ids used in knowledge/processes/*.yaml. The picture only places them; what each role does
# comes from the process steps.
PROCESS_ACTORS = ("driver", "ev", "evse", "csms", "cpo", "emsp", "payment-provider", "hub", "aggregator", "dso")
ACTOR_LABELS = {"driver": "Driver", "ev": "Vehicle", "evse": "Charging station", "csms": "CSMS", "cpo": "CPO",
                "emsp": "eMSP", "payment-provider": "Payment provider", "hub": "Hub", "aggregator": "Aggregator",
                "dso": "DSO"}


class ActorScene(Scene):
    """A scene whose objects are grouped by process role (data-actor) instead of by equipment."""

    actor: str | None = None

    def add(self, kind, b, svg, label_at=None, shadow=True) -> None:
        x, y, z, w, d, h = b
        if shadow:
            s = h * 0.55
            self.shadows.append(self.poly([(x, y, z), (x + w, y, z), (x + w + s, y + s * 0.35, z),
                                           (x + w + s, y + d + s * 0.35, z), (x + s, y + d + s * 0.35, z),
                                           (x, y + d, z)], SHADOW))
        tag = f" data-actor='{self.actor}'" if self.actor else ""
        self.items.append((x + w + y + d, f"<g{tag}>{svg}</g>"))

    def cable(self, a, b) -> None:
        (ax, ay), (bx, by) = self.p(*a), self.p(*b)
        my = max(ay, by) + 22
        self.over.append(f"<path d='M{ax:.1f},{ay:.1f} C{ax:.1f},{my:.1f} {bx:.1f},{my:.1f} {bx:.1f},{by:.1f}' "
                         f"fill='none' stroke='{SCREEN}' stroke-width='3.2' stroke-linecap='round'/>")

    def server(self, x, y, h, m) -> None:
        b = (x, y, 0, 50, 46, h)
        svg, rows = self.box(*b, m), int(h // 12)
        for k in range(rows):
            v = 6 + k * (h - 10) / rows
            svg += self.front(b, 4, v, 46, v + (h - 10) / rows - 3, "rgba(255,255,255,0.10)")
            svg += self.front(b, 41, v + 2, 44, v + 5, ORANGE)
            svg += self.side(b, 4, v, 42, v + 2, "rgba(0,0,0,0.12)")
        self.add("server", b, svg)

    def pylon(self, x, y) -> None:
        svg = "".join(self.box(x + dx, y + dy, 0, 3, 3, 100, DARK) for dx, dy in ((0, 0), (14, 0), (0, 14), (14, 14)))
        svg += self.box(x - 14, y + 6, 88, 46, 3, 3, DARK) + self.box(x - 6, y + 6, 72, 30, 3, 3, DARK)
        self.add("pylon", (x, y, 0, 17, 17, 100), svg)


def process_scene() -> tuple[str, dict[str, tuple[float, float]]]:
    """The process presentation picture: SVG body with data-actor groups and name pills, and an anchor per actor
    (the point a flow arrow starts or ends at)."""
    s = ActorScene(370, 190, k=0.92)
    anchors: dict[str, tuple[float, float]] = {}

    def anchor(a, x, y, z):
        anchors[a] = s.p(x, y, z)

    # grid side
    s.plinth(-170, 30, 120, 110, h=18)
    s.area(-160, 40, 100, 90, PAVING)
    s.actor = "dso"
    s.pylon(-150, 52)
    s.cabinet_box("dso", -110, 70, 42, 34, 44, DARK, doors=2, vents=True, sign=True)
    anchor("dso", -100, 80, 110)
    s.actor = None
    s.path([(-68, 87, 0), (-50, 87, 0)], ORANGE, sw=4)
    # charging site
    s.plinth(-40, 60, 400, 300)
    s.area(-30, 70, 380, 70, PAVING)
    s.area(-30, 160, 380, 190, PARKING)
    s.path([(-40, 87, 0), (-12, 87, 0)], ORANGE, sw=4)
    s.cabinet_box("site", -12, 74, 46, 32, 48, DARK, doors=2, vents=True)
    xs = [70, 170, 270]
    for x in xs:
        s.path([(34, 90, 0), (x + 13, 90, 0), (x + 13, 160, 0)], "#ffffff", sw=2.6, dash="7 6")
    for e in [x - 6 for x in [-30] + xs]:
        s.path([(e, 186, 0), (e, 340, 0)], BAY, sw=2.4, opacity=0.9)
    s.actor = "evse"
    for x in xs:
        s.station(x, 160)
    anchor("evse", 183, 169, 92)
    s.actor = "ev"
    inlets = [s.vehicle(x - 66, 204, m) for x, m in zip(xs, CAR)]
    anchor("ev", 126, 250, 44)
    s.actor = None
    for x, inlet in zip(xs, inlets):
        s.cable((x + 4, 178, 40), inlet)
    s.actor = "driver"
    s.person(186, 318)
    anchor("driver", 189, 321, 50)
    # back office
    s.actor = None
    s.plinth(230, -300, 320, 330, h=22)
    s.area(240, -290, 300, 310, PAVING)
    pos = {"csms": (250, -40, 64, STEEL), "cpo": (360, -40, 52, STEEL), "payment-provider": (470, -40, 42, WHITE),
           "emsp": (250, -200, 52, STEEL), "hub": (360, -200, 40, DARK), "aggregator": (470, -200, 46, BATTERY)}
    for a, (x, y, h, m) in pos.items():
        s.actor = a
        s.server(x, y, h, m)
        anchor(a, x + 25, y + 23, h + 20)
    s.actor = None
    s.path([(275, 6, 0), (275, 30, 0)], LINK, sw=2, dash="1 6")
    pills = []
    for a in PROCESS_ACTORS:
        x, y = anchors[a]
        name = ACTOR_LABELS[a]
        w = 14 + 7.1 * len(name)
        pills.append(f"<g class='pill' data-actor='{a}' transform='translate({x:.1f},{y:.1f})'>"
                     f"<rect x='{-w / 2:.1f}' y='-13' width='{w:.1f}' height='24' rx='12'/>"
                     f"<text y='4' text-anchor='middle' {FONT}>{_esc(name)}</text></g>")
    return s.render() + "".join(pills), anchors


def render_process_scene(style: str = "line") -> str:
    """The process presentation picture; style as in render()."""
    body, bg, *_ = _styled(process_scene()[0], style)
    return (f"<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 1040 560' role='img' "
            f"aria-label='Process roles: driver, vehicle, charging station and back-office systems'>"
            + (f"<rect width='1040' height='560' fill='{bg}'/>" if bg else "") + f"{body}<g class='pr-flow'></g></svg>")


def check(root: Path = ROOT) -> list[str]:
    """Problems: unknown equipment or site ids, illustrative objects without their label, invalid SVG."""
    problems, eq, sites = [], equipment_ids(root), site_ids(root)
    for kind, e in KIT.items():
        if e is not None and e not in eq:
            problems.append(f"kit {kind!r}: no file knowledge/equipment/{e}.yaml")
    for vid, v in VARIANTS.items():
        if v.site not in sites:
            problems.append(f"variant {vid!r}: no file knowledge/site-configurations/{v.site}.yaml")
        svg = render(vid)
        try:
            ElementTree.fromstring(svg)
        except ElementTree.ParseError as exc:
            problems.append(f"variant {vid!r}: invalid SVG ({exc})")
            continue
        for e in set(re.findall(r"data-equipment='([^']+)'", svg)) - eq:
            problems.append(f"variant {vid!r}: data-equipment {e!r} has no entry")
        drawn = set(re.findall(r"data-kit='([^']+)' data-illustrative='true'", svg))
        labelled = set(re.findall(r"class='illustrative-label' data-kit='([^']+)'", svg))
        for k in sorted(drawn - labelled - {"person"}):
            problems.append(f"variant {vid!r}: illustrative {k!r} has no label")
    return problems


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list", help="variants and the site configuration each one illustrates")
    r = sub.add_parser("render", help="write SVG files")
    r.add_argument("variant", help="variant id or 'all'")
    r.add_argument("--out", default=".", help="output directory (default: current directory)")
    r.add_argument("--style", choices=("line", "fill"), default="line",
                   help="line: blue line art as on the site (default); fill: the earlier warm grey picture")
    h = sub.add_parser("html", help="write the interactive page (all variants, hover and click)")
    h.add_argument("--out", default="site-configurations.html", help="output file")
    sub.add_parser("check", help="check the links to equipment and site configurations")
    a = ap.parse_args(argv)
    if a.cmd == "list":
        for v in VARIANTS.values():
            print(f"{v.id:20} {v.site:24} {v.title}")
        return 0
    if a.cmd == "render":
        ids = list(VARIANTS) if a.variant == "all" else [a.variant]
        unknown = [i for i in ids if i not in VARIANTS]
        if unknown:
            print(f"Unknown variant: {', '.join(unknown)}. Known: {', '.join(VARIANTS)}", file=sys.stderr)
            return 2
        out = Path(a.out)
        out.mkdir(parents=True, exist_ok=True)
        for i in ids:
            (out / f"{i}.svg").write_text(render(i, style=a.style), encoding="utf-8")
            print(out / f"{i}.svg")
        return 0
    if a.cmd == "html":
        out = Path(a.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(render_html(), encoding="utf-8")
        print(out)
        return 0
    problems = check()
    for p in problems:
        print(f"✗ {p}")
    print("Verdict: OK" if not problems else f"Verdict: ERRORS ({len(problems)})")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
