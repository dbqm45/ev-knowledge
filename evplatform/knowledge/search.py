"""Full-text search of the knowledge records in the derived index (MVP-1; plan F4-03, F4-05, F4-06).

Reads `knowledge.entities` of the current build (PostgreSQL full-text search, configuration `simple`) and returns
records with their protocol version and source tags. It never returns document text: the index is built from our own
records and paraphrases (decision D-03).

Version guard (F4-05): OCPP 1.6, 2.0.1 and 2.1 and OCPI 2.2.1 and 2.3.0 are not compatible. A search can be limited
with `protocol` and `version`; without them, a result that mixes versions of one protocol carries a warning and every
hit names its version. Records without a version (skills) are listed as unversioned and dropped when a version is asked.

Edition and errata (SP-23, F5-01): the base holds one edition per version (tools/ev_kb.py PROTOCOL_BY_DOC); asking for
another edition returns no hits and says which edition the base holds. `errata` is `applied` (default) or `ignored`. The
records are paraphrases that already include the errata they cite; the base keeps no wording from before an errata, so
`ignored` cannot remove them: it marks the hits that an errata changed. The result says what was applied (`applied`).
"""
from __future__ import annotations

import re
from typing import Any

from evplatform.db import importer

import ev_kb  # noqa: E402  (tools/ is on the path once the importer is loaded)

MAX_TERMS = 12
CANDIDATES = 100
NAME_CANDIDATES = 2000        # keys containing a query word; filtered in Python by the full name match
STOP = {"the", "and", "for", "with", "what", "how", "does", "are", "is", "of", "to", "in", "a", "an", "on", "do", "can"}
# Authority order of the result (F4-06): official requirements and messages first, then processes, then our skills.
KIND_RANK = {"requirement": 0, "message": 1, "data_type": 2, "variable": 3, "action": 4, "process": 5,
             "site_configuration": 6, "equipment": 7, "skill_reference": 8, "skill": 9}


PROTOCOL_WORDS = {"ocpp", "ocpi", "oicp", "ocmf", "ocpp-j"}
NAME_BOOST = 0.6              # per word of the name of a record the query names (all words of its name are in the query)
RANK_NORM = 8                 # ts_rank_cd normalisation: 8 divides by the number of unique words of the record
SAT = 0.01                    # saturation of the rank of one term: rank / (rank + SAT)
VERSION_BOOST = 1.2           # a record of the version the query names
# a small preference by authority (F4-06): official requirements and messages a little before our skills
KIND_WEIGHT = {"requirement": 1.1, "message": 1.1, "data_type": 1.05, "variable": 1.1, "action": 1.0, "process": 1.0,
               "skill_reference": 0.9, "skill": 0.8, "site_configuration": 0.8, "equipment": 0.8}
# Site configurations and equipment describe how a site is built; a question about protocol behaviour should reach the
# requirement or message first, so they weigh like skills (with weight 1.0 the held-out natural questions lost MRR).
PREFIX = re.compile(r"[^\W\d_]{5,}")     # words long enough to match by their beginning (Polish inflection, plurals)


def query_terms(query: str) -> list[tuple[str, float]]:
    """Weighted words of the query: its own words (without question words) and the words of the query glossary
    (tools/search_glossary.yaml), the same as the file search."""
    return ev_kb.query_terms(query)[:2 * MAX_TERMS]


def tsquery_of(term: str) -> tuple[str, str]:
    """SQL and parameter of one term: a prefix query (`stem:*`) for a plain word of five letters or more, so that
    "ładowania" finds "ładowanie" and "disconnects" finds "disconnect"; the plain query otherwise."""
    if PREFIX.fullmatch(term):
        return "to_tsquery('simple', %s)", ev_kb._stem(term) + ":*"
    return "plainto_tsquery('simple', %s)", term


def ranked_candidates(conn: Any, weighted: list[tuple[str, float]]) -> tuple[list, dict]:
    """Candidate records and their relevance: for each term its weight times its rarity in the index (idf) times the
    length-normalised text rank of that term, summed over the terms (2026-12-10). Returns the rows in the shape the
    search reads and {entity id: relevance}."""
    import math
    parts = [tsquery_of(t) for t, _ in weighted]
    params = [p for _, p in parts]
    cur = ("FROM knowledge.entities e JOIN knowledge.index_builds b ON b.id = e.build_id AND b.status = 'current'")
    counts = conn.execute(
        "SELECT count(*), " + ", ".join(f"count(*) FILTER (WHERE e.search_vector @@ {sql})" for sql, _ in parts) + " " + cur,
        params).fetchone()
    total = counts[0] or 1
    idf = [math.log(1 + total / (1 + df)) for df in counts[1:]]
    ranks = ", ".join(f"ts_rank_cd(e.search_vector, {sql}, {RANK_NORM})" for sql, _ in parts)
    anyq = " || ".join(sql for sql, _ in parts)
    rows = conn.execute(
        "SELECT e.id, e.kind, e.key, e.protocol, e.version, e.title, e.path, e.confidence, " + ranks + " " + cur +
        f" WHERE e.search_vector @@ ({anyq})", params + params).fetchall()
    relevance: dict[Any, float] = {}
    for r in rows:
        score = 0.0
        for (t, w), f, rank in zip(weighted, idf, r[8:]):
            rank = float(rank)
            if rank > 0:
                score += w * f * rank / (rank + SAT)
        relevance[r[0]] = score
    rows = sorted(rows, key=lambda r: -relevance[r[0]])[:CANDIDATES]
    return [(*r[:8], relevance[r[0]]) for r in rows], relevance
HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")


def sections(content: str) -> list[dict]:
    """Markdown sections of a skill file by its headings (F4-01): line of the heading (1-based), heading path and text.
    Text before the first heading (front matter, title) is not a section."""
    out: list[dict] = []
    path: list[str] = []
    lines = content.splitlines()
    fence = False
    for n, line in enumerate(lines, 1):
        if line.lstrip().startswith("```"):
            fence = not fence
        m = None if fence else HEADING.match(line)
        if m:
            level = len(m.group(1))
            path = path[:level - 1] + [""] * max(0, level - 1 - len(path)) + [m.group(2).strip()]
            out.append({"line": n, "heading": " > ".join(x for x in path if x), "lines": []})
        elif out:
            out[-1]["lines"].append(line)
    return out


def best_section(content: str, toks: list[str]) -> dict | None:
    """The section of `content` whose heading and text match most query terms; ties go to the earlier section."""
    best, best_score = None, 0
    for sec in sections(content):
        sc = ev_kb.score(toks, sec["heading"] + "\n" + "\n".join(sec["lines"]))
        if sc > best_score:
            best, best_score = sec, sc
    return {"heading": best["heading"], "line": best["line"]} if best else None


PER_FILE = 2                  # hits of one file (e.g. requirements of one topic) before a penalty applies
FILE_PENALTY = 0.75           # the third and later hits of the same file are worth this much less


def diversify(hits: list[dict]) -> list[dict]:
    """Lowers the place of the third and later hits of one file (score times FILE_PENALTY) and sorts
    again, so that one topic with many matching requirements does not fill the top of the result. The scores shown
    stay the relevance scores."""
    seen: dict[str, int] = {}
    keyed = []
    for i, h in enumerate(hits):
        n = seen.get(h["file"], 0)
        seen[h["file"]] = n + 1
        keyed.append((h["score"] * (FILE_PENALTY if n >= PER_FILE else 1.0), -i, h))
    return [h for _, _, h in sorted(keyed, key=lambda x: (-x[0], -x[1]))]


def best_step(steps: list, weighted: list[tuple[str, float]]) -> dict | None:
    """The step of a process whose text holds the most query words (by weight); ties go to the earlier step."""
    best, best_score = None, 0.0
    for st in steps if isinstance(steps, list) else []:
        if not isinstance(st, dict):
            continue
        low = " ".join(str(st.get(k) or "") for k in ("id", "name", "description", "messages", "variables")).lower()
        sc = sum(w for t, w in weighted if t in low or (ev_kb._stem(t) != t and ev_kb._stem(t) in low))
        if sc > best_score:
            best, best_score = st, sc
    return {"id": best.get("id"), "name": best.get("name")} if best else None


def name_tokens(kind: str, key: str) -> list[str]:
    """Words of the name of a record (F4-06): the topic of a requirement ("cold-boot.01" -> cold, boot), the message or
    variable name split at camel case ("ocpp-2.0.1/BootNotification" -> boot, notification; for a variable the part after
    the component), the key otherwise."""
    name = key.rsplit("/", 1)[-1]
    if kind == "requirement":
        name = name.rsplit(".", 1)[0]
    elif kind == "variable":                           # "OCPPCommCtrlr.HeartbeatInterval": the variable, not the component
        name = name.rsplit(".", 1)[-1]
    words = re.findall(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|\d+", name)
    return [w.lower() for w in words]          # short words too: "dc-charging" is not named by "charging"


def names_the_record(toks: list[str], kind: str, key: str) -> bool:
    """True when every word of the record name is in the query, either as a word or joined in one token
    ("bootnotification" names BootNotification)."""
    words = name_tokens(kind, key)
    if not words:
        return False
    q = set(toks)
    joined = "".join(words)
    return joined in q or all(w in q for w in words)


def terms(query: str) -> list[str]:
    seen: list[str] = []
    for t in re.findall(r"[\w][\w.\-]*", query.lower()):
        t = t.strip(".-")
        if len(t) >= 3 and t not in STOP and t not in seen:
            seen.append(t)
    return seen[:MAX_TERMS]


def version_of(protocol: str | None, version: str | None, docs: list[str]) -> tuple[str, str] | None:
    """(protocol, version) of a record, from its own fields or from the documents it cites; None when unversioned."""
    if protocol:
        m = re.match(r"^(ocpp|ocpi)[-\s]?(\d[\w.]*)$", protocol.strip().lower())
        if m:
            return m.group(1).upper(), m.group(2)
        if version:
            return protocol.upper(), str(version)
    pv = importer.protocol_version_of([f"{d} §0" for d in docs])
    if pv[1] != "unversioned":
        return pv[0], pv[1]
    return None


ERRATA_MODES = ("applied", "ignored")


def edition_of(protocol: str | None, version: str | None) -> str | None:
    """The edition of a protocol version held by this base (OCPP 2.0.1 Edition 4 …); None when it has no edition."""
    for _, (p, v, e) in ev_kb.PROTOCOL_BY_DOC:
        if protocol and version and p.lower() == protocol.lower() and v == version:
            return e
    return None


def errata_of(protocol: str, version: str) -> list[str]:
    """Errata sheets of the registry for one protocol version (by the document id prefix of PROTOCOL_BY_DOC)."""
    out = []
    for doc in ev_kb.ERRATA_DOCS:
        p, v, _ = ev_kb.protocol_version_of([f"[{doc} §0]"])
        if p.lower() == protocol.lower() and v == version:
            out.append(doc)
    return out


def search(conn: Any, query: str, limit: int = 5, protocol: str | None = None, version: str | None = None,
           edition: str | None = None, errata: str = "applied") -> dict:
    limit = max(1, min(int(limit), 30))
    errata = (errata or "applied").lower()
    if errata not in ERRATA_MODES:
        return {"error": f"invalid errata {errata!r}; use applied or ignored"}
    if edition:
        if not (protocol and version):
            return {"error": "edition needs protocol and version (for example OCPP, 2.0.1, Edition 4)"}
        held = edition_of(protocol, version)
        if (held or "").lower() != edition.strip().lower():
            return {"hits": [], "backend": "database",
                    "applied": {"protocol": protocol, "version": version, "edition": edition, "errata": errata},
                    "note": (f"This base holds {protocol.upper()} {version} {held} only, not {edition}. Do not answer "
                             f"about {edition} from memory." if held else
                             f"This base holds no edition information for {protocol.upper()} {version}.")}
    toks = terms(query)
    if not toks:
        return {"hits": [], "note": "The query has no searchable terms."}
    weighted = query_terms(query)
    rows, relevance = ranked_candidates(conn, weighted)
    # records whose key contains a query word join the candidates even when the text rank leaves them out (F4-06)
    # protocol names and versions match almost every key, so they do not pick candidates
    words = [t for t in toks if len(t) >= 4 and re.fullmatch(r"[a-z][\w\-]*", t) and t not in PROTOCOL_WORDS]
    if words:
        seen = {r[0] for r in rows}
        like = " OR ".join("lower(e.key) LIKE %s" for _ in words)
        extra = conn.execute(
            "SELECT e.id, e.kind, e.key, e.protocol, e.version, e.title, e.path, e.confidence, 0.0 AS rank "
            "FROM knowledge.entities e JOIN knowledge.index_builds b ON b.id = e.build_id AND b.status = 'current' "
            f"WHERE e.search_vector <> ''::tsvector AND ({like}) ORDER BY e.kind, e.key LIMIT %s",
            (*["%" + w.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%" for w in words],
             NAME_CANDIDATES)).fetchall()
        named_rows = [r for r in extra if r[0] not in seen and names_the_record(toks, r[1], r[2])]
        floor = max(relevance.values(), default=1.0) * 0.5       # a record named by the query but not by its text
        for r in named_rows:
            relevance[r[0]] = floor
        rows = list(rows) + named_rows
    ids = [r[0] for r in rows]
    tags: dict[Any, list[str]] = {}
    docs: dict[Any, list[str]] = {}
    if ids:
        for eid, doc, tag in conn.execute("SELECT entity_id, doc_key, tag FROM knowledge.entity_sources "
                                          "WHERE entity_id = ANY(%s) AND unavailable_id IS NULL ORDER BY tag", (ids,)).fetchall():
            tags.setdefault(eid, []).append(tag)
            docs.setdefault(eid, []).append(doc)
    contents: dict[Any, str] = {}
    steps: dict[Any, list] = {}
    process_ids = [r[0] for r in rows if r[1] == "process"]
    if process_ids:
        steps = {eid: st or [] for eid, st in conn.execute(
            "SELECT id, body->'steps' FROM knowledge.entities WHERE id = ANY(%s)", (process_ids,)).fetchall()}
    skill_ids = [r[0] for r in rows if r[1] in ("skill", "skill_reference")]
    if skill_ids:
        contents = {eid: c or "" for eid, c in conn.execute(
            "SELECT id, body->>'content' FROM knowledge.entities WHERE id = ANY(%s)", (skill_ids,)).fetchall()}
    hits, dropped = [], 0
    for eid, kind, key, proto, ver, title, path, conf, rank in rows:
        pv = version_of(proto, ver, docs.get(eid, []))
        if protocol and (pv is None or pv[0].lower() != protocol.lower()):
            dropped += 1
            continue
        if version and (pv is None or pv[1] != version):
            dropped += 1
            continue
        hit = {"kind": kind, "key": key, "title": title, "protocol": pv[0] if pv else None,
               "version": pv[1] if pv else None, "file": path, "confidence": conf,
               "score": round(relevance.get(eid, 0.0), 4), "tags": tags.get(eid, [])[:8]}
        if pv and edition_of(*pv):
            hit["edition"] = edition_of(*pv)
        if eid in steps:
            st = best_step(steps[eid], weighted)
            if st:
                hit["step"] = st                       # the step of the process that matches the query best
        if eid in contents:
            sec = best_section(contents[eid], toks)
            if sec:
                hit["section"] = sec                   # where in the file to read, by its headings
        # errata of the hit's own version only: a skill file that also cites the errata of another version (OCPP-J 1.6
        # in a 2.0.1 text) is not changed by them
        own = set(errata_of(*pv)) if pv else set(ev_kb.ERRATA_DOCS)
        amended = [t for t in tags.get(eid, []) if ev_kb.split_tag(t.strip("[]"))[0] in own]
        if amended:
            hit["errata"] = amended
        hits.append(hit)
    # relevance first (2026-12-10): the text score, raised for a record the query names (F4-06), for the version the
    # query names ("OCPP 2.1") and slightly by the authority of the kind; none of them is a hard tier any more
    named = {t for t in toks if re.fullmatch(r"\d+(?:\.\d+)+", t)}
    all_words = toks + [t for t, _ in weighted if t not in toks]
    for h in hits:
        h["names_match"] = names_the_record(all_words, h["kind"], h["key"])
        boost = 1 + NAME_BOOST * len(name_tokens(h["kind"], h["key"])) if h["names_match"] else 1.0
        if named and h["version"] in named:
            boost *= VERSION_BOOST
        boost *= KIND_WEIGHT.get(h["kind"], 1.0)
        h["score"] = round(h["score"] * boost, 4)
    hits.sort(key=lambda h: (-h["score"], KIND_RANK.get(h["kind"], 9), h["key"]))
    hits = diversify(hits)
    for h in hits:
        if not h.pop("names_match"):
            continue
        h["name_match"] = True
    hits = hits[:limit]
    result: dict[str, Any] = {"hits": hits, "backend": "database",
                              "note": "" if hits else "No hits: the base does not cover this. Do not fill the gap from memory."}
    warnings = []
    families: dict[str, set] = {}
    for h in hits:
        if h["protocol"]:
            families.setdefault(h["protocol"], set()).add(h["version"])
    for fam, vs in families.items():
        if len(vs) > 1 and not version:
            warnings.append(f"The hits mix versions of {fam} ({', '.join(sorted(vs))}); they are not compatible. "
                            "Name the version in the answer or repeat the search with `version`.")
    if dropped:
        warnings.append(f"{dropped} candidate(s) dropped by the protocol or version filter (unversioned records are dropped too).")
    versions = sorted({(h["protocol"], h["version"]) for h in hits if h["protocol"]})
    result["applied"] = {"protocol": protocol, "version": version, "edition": edition, "errata": errata,
                         "editions": {f"{p} {v}": edition_of(p, v) for p, v in versions if edition_of(p, v)},
                         "errata_documents": sorted({d for p, v in versions for d in errata_of(p, v)})}
    changed = [h["key"] for h in hits if h.get("errata")]
    if errata == "ignored" and changed:
        warnings.append("errata=ignored cannot remove errata: these records already include the errata they cite and the "
                        f"base keeps no earlier wording: {', '.join(changed)}. Say so in the answer.")
    if warnings:
        result["warnings"] = warnings
    return result
