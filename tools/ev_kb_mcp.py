#!/usr/bin/env python3
"""Serwer MCP „ev-intelligence”: wiedza EV z kontrolą źródeł dla dowolnego klienta Claude.

Cienka nakładka na tools/ev_kb.py (te same funkcje, te same wyniki). Protokół obsługuje oficjalny Python SDK MCP
(pakiet `mcp`, wersja 2.x, klasa MCPServer).

Transporty:
  stdio            klient uruchamia serwer jako proces (Claude Code, Claude Desktop):
                   python3 tools/ev_kb_mcp.py
  streamable-http  serwer pod adresem URL (dla klientów, które łączą się przez sieć):
                   python3 tools/ev_kb_mcp.py --transport http [--host 127.0.0.1] [--port 8765]
                   Domyślnie tylko localhost. Inny adres wymaga EV_KB_TOKEN (≥ 32 znaki): każde żądanie musi mieć
                   nagłówek `Authorization: Bearer <token>` albo adres `/<token>/mcp`.
                   Szczegóły i licencje: docs/EV-KB-MCP.md.

Zmienne: EV_KB_TOKEN (token HTTP), EV_KB_ALLOWED_HOSTS / EV_KB_ALLOWED_ORIGINS (domena za proxy), PORT, EV_KB_RATE_LIMIT (żądań na minutę na adres klienta, domyślnie 120, 0 wyłącza; po przekroczeniu HTTP 429), EV_KB_MAX_RESPONSE (największa odpowiedź narzędzia w bajtach, domyślnie 200000), EV_KB_BACKEND (files albo db) i EV_DB_URL (baza platformy), EV_KB_VERSION (wersja wiedzy w obrazie), EV_KB_ROOT (katalog repozytorium z wiedzą; domyślnie to repozytorium), EV_KB_DOCS (kopie dokumentów), EV_KB_POUFNE (teksty źródeł poufnych; tylko werdykt).
"""
from __future__ import annotations

import argparse
import functools
import hmac
import os
import sys
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(1, str(Path(__file__).resolve().parent.parent))      # evplatform/ (the database tools)
import ev_answer  # noqa: E402
import ev_envelope  # noqa: E402
import ev_kb  # noqa: E402
import ev_limits  # noqa: E402
import ev_policy  # noqa: E402
import ev_servers  # noqa: E402
import ev_kb_model  # noqa: E402
import ev_kb_poufne  # noqa: E402
import ev_process_check
import ev_process_fsm  # noqa: E402
import ev_process_tests as ev_process_test_gen  # noqa: E402
import ev_test_links  # noqa: E402
import ev_trace as ev_trace_questions  # noqa: E402
import ev_profile  # noqa: E402

try:
    from mcp.server.mcpserver import MCPServer
    from mcp.server.mcpserver.prompts.base import Prompt
    from mcp.server.transport_security import TransportSecuritySettings
    from mcp.types import ToolAnnotations
except ImportError:  # pragma: no cover
    sys.stderr.write("Brak pakietu `mcp` w wersji 2.x (pip install 'mcp>=2,<3').\n")
    raise

ROOT = Path(os.environ.get("EV_KB_ROOT") or ev_kb.ROOT).resolve()
LOCAL_TOOLS = False   # włącza tylko transport stdio (main); narzędzia czytające pliki projektu nie działają przez HTTP
READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False)
# Tools that read project or confidential files on the user's machine: published only over stdio, never over HTTP (F5-06).
LOCAL_ONLY_TOOLS = ("ev_compare", "ev_confidential_check")
# Writes are split by target (SP-21, F5-06a). Platform state (audits, reviewer decisions) may be written by future tools
# listed here, annotated read_only_hint=False, destructive_hint=False, idempotent_hint=True, with an idempotency key.
# Writes to a CPMS are not allowed at all: no tool, setting or client for a CPMS exists in this server.
PLATFORM_WRITE_TOOLS: frozenset[str] = frozenset()

RULES = """Zasady: (1) nic z pamięci — fakty o protokołach, normach i regulacjach bierz z tych narzędzi i podawaj ze
znacznikiem [ID §sekcja] oraz nazwą dokumentu słowami; (2) kolejność: ev_route → ev_skill (procedura, pułapki,
references) → ev_search / ev_cite → ev_check gotowego tekstu (answer=true: reguły odpowiedzi); dane strukturalne: ev_process (przepływ i warianty),
ev_action, ev_message (pola i statusy), ev_type (enumeracje i typy pól), ev_equipment i ev_site_configuration (urządzenia i konfiguracje stacji), ev_requirements (do przeglądów kodu, story i projektów), ev_variable; stan źródeł: ev_sources, ev_unavailable; pokrycie i kontrola procesu: ev_process_coverage, ev_process_validate; (3) rekomendacje oznaczaj „Wniosek”; (4) czego baza nie
obejmuje, mów wprost; (5) gdy odpowiedź zależy od normy płatnej lub dokumentu niedostępnego (pole `unavailable`
w wynikach, status UNAVAILABLE), napisz to w pierwszym zdaniu odpowiedzi: której normy nie da się sprawdzić i dlaczego;
(6) źródła poufne (np. eMIP): tylko ev_confidential_check — podajesz werdykt, informację o poufności i link do wydawcy,
nigdy treści dokumentu ani własnych przypuszczeń o niej."""

INSTRUCTIONS_LIMIT = 4096   # Claude Code ucina dłuższe instrukcje serwera (code.claude.com/docs/en/mcp.md, tool search)


def release_version(root: Path = ROOT) -> str:
    """Wersja wydania z pliku VERSION (SemVer, docs/RELEASING.md); pusty napis, gdy pliku nie ma."""
    try:
        return (root / "VERSION").read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def knowledge_version(root: Path = ROOT) -> str:
    """Wersja wydania i commit repozytorium wiedzy, np. „0.1.0 (1dcf72b0a1b2)”."""
    rel, commit = release_version(root), commit_version(root)
    return f"{rel} ({commit})" if rel else commit


def commit_version(root: Path = ROOT) -> str:
    """Commit repozytorium wiedzy (gdy jest git) — żeby odpowiedź dało się przypisać do wersji bazy."""
    if os.environ.get("EV_KB_VERSION"):                  # obraz kontenera nie ma .git; wersję podaje build
        return os.environ["EV_KB_VERSION"][:12]
    head = root / ".git" / "HEAD"
    try:
        ref = head.read_text(encoding="utf-8").strip()
        if ref.startswith("ref: "):
            path = root / ".git" / ref[5:]
            if path.is_file():
                return path.read_text(encoding="utf-8").strip()[:12]
            packed = root / ".git" / "packed-refs"
            for line in packed.read_text(encoding="utf-8").splitlines():
                if line.endswith(" " + ref[5:]):
                    return line.split()[0][:12]
        return ref[:12]
    except OSError:
        return "nieznana"


def build_instructions(root: Path = ROOT) -> str:
    """Instrukcje serwera = katalog skilli (odpowiednik opisów zainstalowanych skilli) + zasady źródeł."""
    head = ("EV Intelligence: wiedza o ładowaniu pojazdów elektrycznych z cytatami ze źródeł oficjalnych (OCA, "
            "EVRoaming Foundation, EUR-Lex). Używaj przy każdym zadaniu z elektromobilności: CPMS/CSMS, OCPP, OCPI i "
            "roaming, ładowarki, operacje NOC, taryfy i rozliczenia, AFIR. Skille (treść: ev_skill):\n")
    lines = [f"- {s['skill']}: {s['description']}" for s in ev_kb.list_skills(root)]
    text = head + "\n".join(lines) + "\n" + RULES + f"\nWersja wiedzy: {knowledge_version(root)}."
    if len(text) > INSTRUCTIONS_LIMIT:                    # zapas: skracamy katalog do nazw, zasady zostają
        text = head + ", ".join(s["skill"] for s in ev_kb.list_skills(root)) + "\n" + RULES
    return text


INSTRUCTIONS = build_instructions()

def server_description() -> str:
    return "Wiedza EV (OCPP, OCPI, CPMS, AFIR, taryfy) z kontrolą źródeł oficjalnych"


server = MCPServer(
    name="ev-intelligence",
    title="EV Intelligence",
    description=server_description(),
    instructions=INSTRUCTIONS,
    version="0.2.0",
)


def _register_skill_prompts(root: Path = ROOT) -> None:
    """Każdy skill jako prompt MCP (w Claude Code komenda /ev-intelligence:<skill>) z treścią SKILL.md."""
    def make(name: str):
        def render(task: str = "") -> str:
            skill = ev_kb.read_skill(name, None, root)
            refs = ", ".join(skill["references"]) or "brak"
            return (skill["content"] + f"\n\nPliki references (czytaj przez ev_skill): {refs}."
                    + (f"\n\nZadanie: {task}" if task else ""))
        return render

    for meta in ev_kb.list_skills(root):
        server.add_prompt(Prompt.from_function(make(meta["skill"]), name=meta["skill"], title=meta["skill"],
                                               description=meta["description"]))

_register_skill_prompts()

def _docs() -> Path:
    return ev_kb.docs_dir(None, ROOT)


def _clip(text: str | None, limit: int = 200) -> str | None:
    return None if text is None else text.strip()[:limit]


def _clip_list(items: list[str] | None, limit: int = 200, count: int = 60) -> list[str] | None:
    return None if items is None else [str(x).strip()[:limit] for x in items[:count]]


@functools.lru_cache(maxsize=1)
def _file_sources() -> dict:
    """Source registry from the files, loaded once per process (it only changes with a new release of the knowledge base)."""
    return ev_kb.load_sources(ROOT)


def _registry_sources() -> dict:
    """Source registry of the active backend: the current index build with EV_KB_BACKEND=db, else the files."""
    if ev_kb_model.using_registers_provider():
        return ev_kb_model.registered_sources(ROOT)
    return _file_sources()


BREAKER = ev_limits.CircuitBreaker()


def _use_database_backend() -> bool:
    return os.environ.get("EV_KB_BACKEND", "files").lower() == "db"


def _model_unavailable():
    """Exception class of the database model loader (a class that is never raised when the backend is the files)."""
    try:
        from evplatform.knowledge.model import ModelUnavailable
        return ModelUnavailable
    except ImportError:
        return type("ModelUnavailable", (Exception,), {})


def enable_database_backend(url: str | None = None) -> None:
    """Makes ev_process, ev_action, ev_message, ev_requirements, ev_variable, the process checks and the registers
    (ev_sources, ev_unavailable, ev_skill, ev_route, the registry of ev_cite and ev_check) answer from the platform
    database (EV_DB_URL). Called at start when EV_KB_BACKEND=db. Server instructions and skill prompts are built from
    the files at start (they are server metadata, not tool answers)."""
    from evplatform.knowledge import model as dbmodel
    url = url or os.environ.get("EV_DB_URL")
    if not url:
        raise SystemExit("EV_KB_BACKEND=db needs EV_DB_URL")
    ev_kb_model.set_model_provider(dbmodel.provider(url))
    ev_kb_model.set_registers_provider(dbmodel.registers_provider(url))


if _use_database_backend() and os.environ.get("EV_DB_URL"):
    enable_database_backend()


try:
    POLICY = ev_policy.load()                                     # F5-08; no file: every tool allowed (local stdio)
except (ev_policy.PolicyError, OSError, ValueError) as _exc:
    raise SystemExit(f"invalid tool policy (EV_KB_POLICY): {_exc}")


def _enveloped(fn):
    """Adds the response envelope (tools/ev_envelope.py) to a tool result without removing existing fields. Every call
    passes the tool policy first (tools/ev_policy.py); a refused call never reaches the tool."""
    @functools.wraps(fn)
    def inner(*args, **kwargs):
        decision = POLICY.check(fn.__name__)
        if not decision.allowed:
            return ev_envelope.build(fn.__name__, POLICY.refuse(fn.__name__, decision), {}, knowledge_version(ROOT),
                                     local_tools=LOCAL_TOOLS)
        db = _use_database_backend()
        try:
            if db:
                BREAKER.check()
            result = fn(*args, **kwargs)
            if db:
                BREAKER.success()
        except ev_limits.CircuitOpen as exc:                     # the database failed repeatedly; do not hammer it
            result = {"error": str(exc), "code": "TEMPORARILY_UNAVAILABLE"}
        except _model_unavailable() as exc:                      # the database backend cannot be reached
            if db:
                BREAKER.failure()
            result = {"error": f"the knowledge database is unavailable: {exc}", "code": "NOT_CONFIGURED"}
        result = ev_limits.cap_response(result, int(os.environ.get("EV_KB_MAX_RESPONSE", ev_limits.MAX_RESPONSE_BYTES)))
        try:
            sources = _registry_sources()
        except _model_unavailable():                             # the result already says the database is unavailable
            sources = {}
        return ev_envelope.build(fn.__name__, result, sources, knowledge_version(ROOT), local_tools=LOCAL_TOOLS)
    return inner

@server.tool(title="Dobór skilli i domen", annotations=READ_ONLY)
@_enveloped
def ev_route(task: str, limit: int = 5) -> dict[str, Any]:
    """Które skille EV Intelligence i które poddomeny taksonomii dotyczą zadania. Zwraca też skille zaplanowane,
    ale jeszcze nieopracowane (wtedy baza tej wiedzy nie ma). Wywołaj na początku zadania z branży EV."""
    return ev_kb_model.cmd_route(task, max(1, min(limit, 20)), ROOT)


@server.tool(title="Treść skilla", annotations=READ_ONLY)
@_enveloped
def ev_skill(name: str | None = None, file: str | None = None) -> dict[str, Any]:
    """Bez argumentów: lista skilli z opisami i plikami references. Z `name`: treść SKILL.md (procedura, przykład,
    pułapki). Z `name` i `file`: plik z references/ (np. "taryfy-ocpi.md")."""
    return ev_kb_model.cmd_skill(name, file, ROOT)


@server.tool(title="Szukaj w wiedzy", annotations=READ_ONLY)
@_enveloped
def ev_search(query: str, limit: int = 5, protocol: str | None = None, version: str | None = None,
              edition: str | None = None, errata: str = "applied") -> dict[str, Any]:
    """Fragmenty skilli i knowledge/ pasujące do pytania, każdy z plikiem, linią i znacznikami źródeł.
    Pusta lista oznacza, że baza tego nie obejmuje. Z `EV_KB_BACKEND=db` szuka w bazie platformy (PostgreSQL FTS): trafienia
    mają protokół i wersję, a `protocol` ("OCPP", "OCPI") i `version` ("1.6", "2.0.1", "2.1", "2.2.1", "2.3.0") zawężają
    wynik; bez nich wynik mieszający wersje jednego protokołu dostaje ostrzeżenie.

    `edition` (with protocol and version, e.g. "Edition 4") and `errata` ("applied", default, or "ignored") follow SP-23:
    the base holds one edition per version and its records already include the errata they cite; `applied` in the
    result says what was applied. The file backend has no version filters and says so in `warnings`.
    With the database the result is cached until the index build or a source version changes (`cache` says hit or miss)."""
    if os.environ.get("EV_KB_BACKEND", "files").lower() == "db":
        from evplatform.knowledge import cache as dbcache, search as dbsearch
        q = _clip(query, 200) or ""

        def run(c):
            if not dbcache.enabled():
                return dbsearch.search(c, q, limit, protocol, version, edition, errata)
            args = {"terms": dbsearch.terms(q), "limit": limit, "protocol": protocol, "version": version,
                    "edition": edition, "errata": errata}
            return dbcache.SEARCH_CACHE.get_or_compute(
                c, "ev_search", args, lambda: dbsearch.search(c, q, limit, protocol, version, edition, errata))
        res = _with_db(run)
    else:
        sources = ev_kb.load_sources(ROOT)
        hits = ev_kb.cmd_search(query, max(1, min(limit, 20)), sources, ROOT)
        res = {"hits": hits, "note": "" if hits else "Brak trafień: baza tego nie obejmuje. Nie uzupełniaj z pamięci."}
        if protocol or version or edition or errata != "applied":
            res["warnings"] = ["The file backend does not filter by protocol, version, edition or errata; every hit names "
                               "its tags. Check the version of each hit in the answer, or use EV_KB_BACKEND=db."]
    missing = ev_kb_model.unavailable_matches(query, ROOT)
    if missing:
        res["unavailable"] = missing
        res["notice"] = ev_kb.unavailable_notice(missing)
    return res

@server.tool(title="Proces ładowania", annotations=READ_ONLY)
@_enveloped
def ev_process(id: str | None = None, query: str | None = None, variant: str | None = None) -> dict[str, Any]:
    """Procesy z kroków, granic komunikacji (ev-evse, evse-csms, cpo-emsp, payment…) i wariantów kolejności. Bez
    argumentów: lista procesów z wariantami. Z `id`: cały proces (kroki z komunikatami, zmiennymi i źródłami). Z `id` i
    `variant`: kroki tego wariantu w kolejności. Z `query`: które procesy, warianty i kroki pasują do pytania. Kroki zależne
    od normy płatnej mają `unavailable` ze znacznikiem płatności, informacją, że zakup nie jest planowany, i linkami."""
    return ev_kb_model.cmd_process(id, _clip(query, 300), variant, ROOT)


@server.tool(title="Akcja z katalogu", annotations=READ_ONLY)
@_enveloped
def ev_action(name: str | None = None, protocol: str | None = None, version: str | None = None,
              category: str | None = None) -> dict[str, Any]:
    """Akcje (Reset, remote-start, reservation…): wyzwalacz, warunki wstępne, zachowanie stacji, wpływ na sesję, scenariusze
    błędów, zależności, źródła; osobny wariant na protokół i wersję (np. protocol="ocpp-2.0.1"). Bez `name`: lista akcji
    (z opcjonalną `category`, np. "remote-control"). Pusty wariant oznacza, że baza go nie opracowała."""
    return ev_kb_model.cmd_action(name, protocol, version, category, ROOT)


@server.tool(title="Komunikat protokołu", annotations=READ_ONLY)
@_enveloped
def ev_message(name: str | None = None, protocol: str | None = None, version: str | None = None) -> dict[str, Any]:
    """Komunikat OCPP albo OCPI: kierunek, pola z wymagalnością, statusy odpowiedzi i oczekiwana odpowiedź (zwracana
    razem z komunikatem). Np. name="Reset", protocol="ocpp-2.0.1". Bez `name`: lista komunikatów protokołu. Pola OCPP
    są zgodne z oficjalnymi schematami JSON (kontrola `tools/schema_check.py`)."""
    return ev_kb_model.cmd_message(protocol, name, version, ROOT)


@server.tool(title="Wymagania do przeglądu", annotations=READ_ONLY)
@_enveloped
def ev_requirements(topic: str | None = None, artifact: str | None = None, kind: str | None = None,
                    query: str | None = None) -> dict[str, Any]:
    """Sprawdzalne wymagania z oficjalnych dokumentów jako parafrazy (nie cytaty), każde z siłą (`kind`: must, should,
    may, undefined), rodzajem artefaktu (`artifact`: code, story, design), wskazówką sprawdzenia i znacznikami źródeł.
    Bez argumentów: lista tematów. Użyj przy przeglądzie kodu, story albo ekranu: zestaw wymagania z artefaktem."""
    return ev_kb_model.cmd_requirements(topic, artifact, kind, _clip(query, 300), ROOT)


@server.tool(title="Zmienna konfiguracji", annotations=READ_ONLY)
@_enveloped
def ev_variable(id: str | None = None, query: str | None = None) -> dict[str, Any]:
    """Zmienna konfiguracji z modelu urządzenia (np. id="TxCtrlr.TxStartPoint"; rozpoznaje też nazwy z nagłówków, np.
    "AuthEnabled"): typ, zmienność, wartości, opis i źródła. Klucze konfiguracji OCPP 1.6 mają komponent OCPP16 (np.\n    id="OCPP16.HeartbeatInterval"). Bez argumentów: lista zmiennych."""
    return ev_kb_model.cmd_variable(id, _clip(query, 300), ROOT)


@server.tool(title="Data type of message fields", annotations=READ_ONLY)
@_enveloped
def ev_type(name: str | None = None, protocol: str | None = None, query: str | None = None) -> dict[str, Any]:
    """A data type used in message fields (e.g. name="ReasonEnumType", protocol="ocpp-2.0.1"): an enumeration with every
    value and its meaning, or a class with its fields, plus the messages and types that use it. OCPP 2.0.1 and 2.1 are
    separate files; pass `protocol` to get one of them. `query` searches names, titles, values and fields. Without
    arguments: the list of described types. A type that is not listed is not described here: do not fill it in."""
    return ev_kb_model.cmd_type(_clip(name, 200), _clip(protocol, 40), _clip(query, 300), ROOT)


@server.tool(title="Charging site equipment", annotations=READ_ONLY)
@_enveloped
def ev_equipment(id: str | None = None, query: str | None = None, category: str | None = None) -> dict[str, Any]:
    """A device or part of a charging site (e.g. id="ac-dc-converter" or the OCPP component name "AcDcConverter"):
    what it is, its OCPP Device Model component and typical variables, and the site configurations that use it. `query`
    searches names, descriptions and variables; `category` filters the editorial grouping (station, evse-connector, power,
    metering, protection, user-interface, cooling-environment, tamper, site-parking, general). Without arguments: the
    catalogue. Equipment that is not listed is not described here: do not fill it in."""
    return ev_kb_model.cmd_equipment(_clip(id, 200), _clip(query, 300), _clip(category, 40), ROOT)


@server.tool(title="Charging site configuration", annotations=READ_ONLY)
@_enveloped
def ev_site_configuration(id: str | None = None, query: str | None = None) -> dict[str, Any]:
    """A charging site configuration (e.g. id="local-controller", "multi-evse-station", "integrated-payment-terminal"):
    the topology from OCPP Part 1 or a payment setup from OCPP 2.1, with its equipment, actors, other elements outside
    the catalogue and related processes. `query` searches titles and summaries. Without arguments: the list."""
    return ev_kb_model.cmd_site_configuration(_clip(id, 200), _clip(query, 300), ROOT)


@server.tool(title="Registered sources", annotations=READ_ONLY)
@_enveloped
def ev_sources(source: str | None = None, registry: str | None = None, query: str | None = None,
               limit: int = 50, offset: int = 0) -> dict[str, Any]:
    """Which official sources the base is built on. No arguments: summary per registry file (documents, oldest and newest
    date, manual deliveries). With `registry` (for example "oca-ocpp") or `query`: a page of matching sources with
    date, age in days and delivery. With `source` (for example "201-P2"): one source with registry file, URL, SHA-256,
    licence and package members. Never returns document text."""
    return ev_kb_model.cmd_sources(source, registry, _clip(query, 200), limit, offset, ROOT)


@server.tool(title="Unavailable standards and documents", annotations=READ_ONLY)
@_enveloped
def ev_unavailable(query: str | None = None, access: str | None = None) -> dict[str, Any]:
    """Register of standards and documents this base does not have, with the reason (`access`: paid, unregistered,
    blocked, confidential_license), who refers to them, publisher links and the purchase decision. Entries have no id
    and cannot be cited. Use it to explain that an answer depends on a missing standard. `query` filters by number or
    name (for example "15118")."""
    return ev_kb_model.cmd_unavailable(_clip(query, 200), access, ROOT)

@server.tool(title="Requirement coverage of a process", annotations=READ_ONLY)
@_enveloped
def ev_process_coverage(process: str, variant: str | None = None, topics: list[str] | None = None,
                        requirement_ids: list[str] | None = None) -> dict[str, Any]:
    """How well a reference process documents the requirements, by shared source tags: covered (a step cites the
    requirement's own locator), partial (a step cites only its section or use case), missing (no step cites it). By
    default only requirements that the process cites at least at section level are listed; with `topics` (as in
    ev_requirements) or `requirement_ids` the matrix covers exactly those, so missing ones show up. `variant` limits the
    steps to one variant. This is not a statement about an implementation. Steps that depend on unavailable documents are
    listed separately."""
    return ev_process_check.cmd_process_coverage(process, variant, topics, requirement_ids, ROOT)


@server.tool(title="Process automaton and trace simulation", annotations=READ_ONLY)
@_enveloped
def ev_process_automaton(process: str, trace: list[str] | None = None, version: int | None = None) -> dict[str, Any]:
    """Finite automaton of a reference process (F6-03), derived only from its variants: states (a step has happened),
    transitions labelled with variants, branch points with the variant conditions quoted from the file, accepting
    states, and a Mermaid stateDiagram. The assumptions are listed in the result. With `trace` (step ids in order) it
    also simulates the trace against every variant: complete, incomplete (a prefix of some variant) or
    no_variant_matches, with the first deviation per variant. Describes the reference model, not an implementation.

    A company process of the library (needs EV_DB_URL) is read when `process` is its key: its stored graph as the
    automaton, a Mermaid diagram, and with `trace` a walk along its transitions (complete, incomplete or deviates with
    the allowed steps). `version` picks a stored version; default the newest."""
    if version is None:
        result = ev_process_fsm.cmd_process_automaton(process, trace, ROOT)
        if "error" not in result or not os.environ.get("EV_DB_URL"):
            return result
    from evplatform.process import automaton as pauto
    return _with_db(lambda c: pauto.for_version(c, process, version, trace), "company processes")


@server.tool(title="Draft of a new process from the knowledge base", annotations=READ_ONLY)
@_enveloped
def ev_process_design(protocol: str | list[str], messages: list[str], key: str | None = None,
                      name: str | None = None) -> dict[str, Any]:
    """Draft of a new process (F6-05) from records already in the base: `protocol` is one version (e.g. ocpp-2.0.1) or
    several protocols, one version each (["ocpp-2.0.1", "ocpi-2.3.0"]), and `messages` the messages in order
    (Authorize or ocpp-2.0.1/Authorize; a name found in two protocols must carry its protocol). Handoffs list the points
    where the pair of parties changes (station and CSMS, then CPO and eMSP) with reference processes that use both
    messages. Returns one step per request with its
    expected response, sender, receiver and source tags; a YAML definition ready to import into the company library as
    a draft; a Mermaid diagram; the validation checks of the draft; reference processes using the same messages with
    their variants, quoted conditions and not_specified notes (the branches and exceptions to consider); requirements
    related by shared source tags; actions; steps carrying metering, cost or tariff fields (billing and CDR); and the
    documents this base cannot check (those parts are UNAVAILABLE). Unknown messages and messages of another protocol
    are listed, not guessed. A proposal: nothing is stored or approved."""
    from evplatform.process import design as pdesign
    return pdesign.design(ev_kb_model.load_model(ROOT), protocol, messages, key=key, name=name)


@server.tool(title="Test cases generated from a process", annotations=READ_ONLY)
@_enveloped
def ev_process_test_cases(process: str, variant: str | None = None) -> dict[str, Any]:
    """Test cases of a reference process (F6-06), one per variant: precondition (the variant condition quoted from the
    file), steps with messages and sources, expected end state, related OCA test cases found through the requirement ids
    the steps cite, and dependencies on unavailable documents. It also lists keyword candidates for the scenarios of the
    plan (offline charger, hub unavailable, duplicate event, delayed CDR, invalid token, missing final meter value,
    restart during a transaction); no_candidate_found means no variant matched, and nothing is invented for it."""
    return ev_process_test_gen.cmd_process_test_cases(process, variant, ROOT)


@server.tool(title="Deterministic check of an OCPP message trace", annotations=READ_ONLY)
@_enveloped
def ev_check_trace(frames: list, protocol: str, process: str | None = None,
                   retry: dict | None = None, clock: dict | None = None,
                   meter: dict | None = None) -> dict[str, Any]:
    """Audit rules (F8-02) over a recorded OCPP-J trace: `frames` is a list of frames ([2, id, action, payload],
    [3, id, payload], [4, id, code, description, details]) or of objects {"frame": …, "direction": "to_csms" |
    "to_station", "station": …}; `protocol` is ocpp-1.6, ocpp-2.0.1 or ocpp-2.1; with `process` (e.g. cold-boot) the
    order of messages is checked against the variants of the reference process. Rules: frame, unknown_action,
    required, type, schema (official schemas when cached locally), direction, unanswered, orphan_response, sequence,
    and the transaction rules tx_* (2.0.1 and 2.1: event type, transactionId reuse, seqNo; 1.6: StopTransaction id).
    With `retry` {"attempts": MessageAttemptsTransactionEvent, "interval": MessageAttemptIntervalTransactionEvent in
    seconds, "message_timeout"?} and a time `ts` on the frames, the E13 retry rules (2.0.1 and 2.1) check resends of a
    failed TransactionEvent: tx_retry_interval, tx_retry_attempts, tx_retry_missing; without it they are reported as
    not checked. Connection events in the trace ({"event": "disconnected" | "connected", "ts"}) enable tx_offline_flag
    (a TransactionEvent of an offline window without offline true) and tx_offline_drop (queued Updated messages
    missing from the start or the end of the offline queue, E12.FR.05); `clock` {"time_source": TimeSource list,
    "tolerance": seconds} enables clock_sync against the BootNotificationResponse currentTime; `meter`
    {"updated_interval": SampledDataTxUpdatedInterval in seconds, "ended_measurands": SampledDataTxEndedMeasurands,
    "tolerance"?: seconds} enables meter_ended_missing (E06.FR.11), meter_periodic_gap (J02.FR.11) and
    meter_value_window (J02.FR.10); meter_register_decrease (J02.FR.16, 1.6: §7.31) needs no input. Registration (boot_*; B01, B02, B03, 1.6: §4.2), remote start and stop
    (remote_*; F01, F03), reservations and availability (reserve_*, availability_*; H01, G03, G04), reset,
    trigger and deauthorisation (reset_*, trigger_*, deauth_stop; B12, F06, E05), device model and firmware
    (variables_*, report_*, firmware_*, config_*; B05 to B07, L01; 1.6: §5.2, §5.3, §5.8, §5.11 to §5.14, §5.17) and for OCPP 1.6 the chronological order of transaction-related messages (tx16_order, §3.7) and,
    with `retry` (TransactionMessageAttempts, TransactionMessageRetryInterval), tx16_retry_* (§3.7.1). Returns
    findings with classification and evidence (frame index, SHA-256, source tag); payload values are not returned. Nothing is written and no model is used."""
    from evplatform.audit import rules
    return rules.as_dict(rules.audit_trace(frames, protocol, process, "trace", ROOT, retry=retry,
                                                   clock=clock, meter=meter))


@server.tool(title="OCPI module matrix and partner profile check", annotations=READ_ONLY)
@_enveloped
def ev_ocpi_partner(version: str = "2.3.0", versions: list | None = None, details: dict | None = None,
                    roles: list[str] | None = None, custom_agreed: list[str] | None = None,
                    compare_with: str | None = None) -> dict[str, Any]:
    """OCPI roaming (F7-11). Without `versions` and `details`: the module matrix of OCPI `version` (2.2.1 or 2.3.0):
    module id, type, data owner, Sender and Receiver interfaces with the roles that typically implement them, each
    with a source tag, and known discrepancies between the module list and the chapters. With `compare_with` (the
    other version) also the modules added, removed and changed. With a partner's answers, `versions` (the Version
    list of its Versions endpoint) and `details` (its version details object), findings: missing or deprecated
    versions, endpoint fields, roles other than SENDER and RECEIVER, modules not of this version without
    `custom_agreed`, duplicate endpoints, a missing credentials endpoint. `roles` (e.g. ["CPO"]) lists the interfaces
    such a role typically implements and whether the partner offers them; a missing one is not a finding.
    Nothing is written and no model is used."""
    from evplatform.roaming import ocpi
    if versions is None and details is None:
        out = ocpi.matrix(version)
        if compare_with and "error" not in out:
            out["comparison"] = ocpi.compare_matrix(*sorted([version, compare_with]))
        return out
    return ocpi.check_partner(version, versions, details, roles, custom_agreed)


@server.tool(title="Recorded OCPI exchange checked", annotations=READ_ONLY)
@_enveloped
def ev_check_ocpi_exchange(records: list, endpoints: list | None = None, version: str = "2.3.0") -> dict[str, Any]:
    """Deterministic rules over a recorded OCPI 2.3.0 or 2.2.1 exchange (`version`, F7-11). `records`: HTTP requests and responses,
    each {"method", "url", "request"?, "status"?, "response"?, "headers"?}; `endpoints`: the Endpoint objects of the
    version details of both parties, which map a URL to a module and interface role. Findings: a method the
    interface table gives as n/a, Content-Type of a request with a body, the response envelope (status_code,
    timestamp), unknown or custom-range status codes, HTTP errors for requests that reached the OCPI layer, PATCH
    without last_updated, and required fields of pushed Tokens, Sessions, Tariffs and CDRs, of commands, their
    CommandResponse and CommandResult, of credentials and authorization answers. Each finding has a source tag
    and a confidence; payload values are not returned. Nothing is written and no model is used."""
    from evplatform.roaming import exchange
    return exchange.audit_exchange(records, endpoints, version=version)


@server.tool(title="OCPI CDRs checked and reconciled with OCPP transactions", annotations=READ_ONLY)
@_enveloped
def ev_reconcile_cdr(records: list, endpoints: list | None = None, frames: list | None = None,
                     protocol: str = "ocpp-2.0.1", links: list | None = None,
                     energy_tolerance_wh: float | None = None, time_tolerance_s: float | None = None,
                     version: str = "2.3.0") -> dict[str, Any]:
    """CDRs of a recorded OCPI 2.3.0 or 2.2.1 (`version`) exchange (`records`, `endpoints` as in ev_check_ocpi_exchange): dimensions
    that SHALL only be used in Sessions and ids longer than 36 characters of non-credit CDRs. With an OCPP trace
    (`frames`, `protocol`) and `links` ([{"transaction_id", "cdr_id"}], given by the caller: no standard links them)
    the CDR is reconciled with the transaction: total_energy against the register difference and against the
    ENERGY dimensions (with `energy_tolerance_wh`), start and end against the transaction times (with
    `time_tolerance_s`). The source states no such equality, so these findings are derived (Wniosek) with
    confidence 0.5. Nothing is written and no model is used."""
    from evplatform.roaming import reconcile
    return reconcile.reconcile(records, endpoints, frames, protocol, links, energy_tolerance_wh, time_tolerance_s,
                               version)


@server.tool(title="Company process compared with a reference process", annotations=READ_ONLY)
@_enveloped
def ev_process_compare(process: str, definition: str, format: str = "mermaid") -> dict[str, Any]:
    """Compares a company process with the reference process `process` (e.g. cold-boot) step by step (F6-03).
    `definition` is the company process as Mermaid stateDiagram-v2 (format "mermaid") or as YAML in the shape of the
    reference processes (format "yaml"). Steps match by id, then name, then the same messages. Returns matched, missing
    and extra steps and transitions, order conflicts, unreachable steps and steps with no way to an end; reference steps
    carry their source tags. A proposal for review, never a verdict on the company process. Nothing is stored."""
    from evplatform.process import compare as pcompare
    from evplatform.process import definition as pdef
    ref = ev_kb_model.load_model(ROOT)["processes"].get(process)
    if ref is None:
        return {"error": f"unknown reference process {process!r}", "status": "not_found",
                "known": sorted(ev_kb_model.load_model(ROOT)["processes"])}
    try:
        company = pdef.parse(definition, format)
    except pdef.DefinitionError as exc:
        return {"error": str(exc), "status": "error"}
    return pcompare.compare(company, pdef.of_reference(ref))


@server.tool(title="Validation of a process definition", annotations=READ_ONLY)
@_enveloped
def ev_process_validate(process: str, version: int | None = None) -> dict[str, Any]:
    """Deterministic checks of a reference process against the knowledge model: messages exist, message protocols are
    declared by the step, a variant does not mix incompatible versions of OCPP or OCPI, steps have sources, and steps whose
    direction differs from their messages or that depend on unavailable documents are reported as unknown. Each check is
    pass, fail or unknown with evidence. It never approves anything.

    A company process of the library (F6-01, needs EV_DB_URL) is checked when `process` is its key: messages exist, one
    protocol version per path, requests without a named response, unavailable sources, steps without messages,
    unreachable steps and steps with no end (F6-04). `version` picks a stored version; default the newest."""
    if version is None:
        result = ev_process_check.cmd_process_validate(process, ROOT)
        if "error" not in result or not os.environ.get("EV_DB_URL"):
            return result
    from evplatform.process import validate as pval
    return _with_db(lambda c: pval.validate_version(c, process, version, ROOT), "company processes")

@server.tool(title="OCA test cases", annotations=READ_ONLY)
@_enveloped
def ev_tests(test_id: str | None = None, requirement: str | None = None, use_case: str | None = None,
             profile: str | None = None, system_under_test: str | None = None, query: str | None = None,
             limit: int = 50, offset: int = 0) -> dict[str, Any]:
    """OCA test cases of OCPP 2.0.1 (index generated from the test case headers of 201-P6 and the certification profile
    tables of 201-P5). `test_id` (e.g. TC_B_01_CS) returns one test case. The filters `requirement` (X00.FR.NN),
    `use_case` (X00), `profile` (Core, Advanced Security, Smart Charging, ISO 15118 Support), `system_under_test`
    (evse or csms) and `query` (id or name) return a page of test cases. Without arguments: a summary. Test cases
    removed by an errata are marked `removed`."""
    return ev_test_links.cmd_tests(test_id, requirement, use_case, profile, system_under_test, query, limit, offset, ROOT)


@server.tool(title="Requirements and OCA test cases", annotations=READ_ONLY)
@_enveloped
def ev_requirement_tests(topics: list[str] | None = None, requirement_ids: list[str] | None = None) -> dict[str, Any]:
    """Links requirements of this base to OCA test cases by shared requirement ids: the requirement cites
    [201-P2 X00.FR.NN] and OCA lists X00.FR.NN in the test case header. Status per requirement: tested, use_case_only,
    no_test, not_applicable. Links are inferred, not confirmed. A missing test case is missing evidence, not a finding
    against an implementation."""
    return ev_test_links.cmd_requirement_tests(topics, requirement_ids, ROOT)

@server.tool(title="Traceability questions", annotations=READ_ONLY)
@_enveloped
def ev_trace(question: str | None = None, protocol: str | None = None, topic: str | None = None,
             limit: int = 100) -> dict[str, Any]:
    """Ready traceability questions over the requirements (F6-07), each with its result and the missing evidence per
    requirement: requirements_without_tests, requirements_without_process, must_without_evidence,
    requirements_with_errata, requirements_depending_on_unavailable. Without `question` lists them. `protocol` is for
    example "ocpp-2.0.1", "ocpp-1.6" or "ocpi-2.3.0" (the first document the requirement cites); `topic` as in
    ev_requirements. Links are inferred from shared source tags; missing evidence is not a finding against an
    implementation."""
    return ev_trace_questions.cmd_trace(question, protocol, topic, limit, ROOT)


def _with_db(fn, what: str = "document versions"):
    """Runs `fn(conn)` against the platform database (EV_DB_URL). Without a database the tool says so; it never falls back
    to guessing. The connection is read-only for the session."""
    url = os.environ.get("EV_DB_URL")
    if not url:
        return {"error": f"the platform database is not configured (EV_DB_URL); {what} are stored there",
                "code": "NOT_CONFIGURED"}
    try:
        import psycopg
        from evplatform.ingest import queries  # noqa: F401
    except ImportError:
        return {"error": "psycopg is not installed (pip install -r evplatform/requirements.txt)", "code": "NOT_CONFIGURED"}
    try:
        conn = psycopg.connect(url, autocommit=True, connect_timeout=5)
    except psycopg.OperationalError as exc:
        raise _model_unavailable()(str(exc).strip().splitlines()[0] if str(exc).strip() else type(exc).__name__) from exc
    with conn:
        conn.execute("SET default_transaction_read_only = on")
        return fn(conn)


@server.tool(title="Compare two versions of a document", annotations=READ_ONLY)
@_enveloped
def ev_compare_versions(document: str, old_version: str | None = None, new_version: str | None = None) -> dict[str, Any]:
    """Sections added, removed, changed and renumbered between two ingested versions of a document (for example
    "201-P2"), and the records of this base that cite them and need a re-check. Default: the newest version against the
    current one. Machine-generated from locators and hashes; returns no document text."""
    from evplatform.ingest import queries
    return _with_db(lambda c: queries.compare_versions(c, document, old_version, new_version))


@server.tool(title="Catalog of company system repositories", annotations=READ_ONLY)
@_enveloped
def ev_system_catalog(repository: str | None = None, commit: str | None = None) -> dict[str, Any]:
    """The catalog of imported repository snapshots (F7-05). Without `repository`: the repositories and their snapshot
    counts. With it: the components of the newest ready snapshot, or of `commit` (a unique prefix is enough), with
    language, build markers, endpoint and table counts, configuration files and warnings. Read from the database only;
    configuration values are redacted at import."""
    from evplatform.system import queries as sysq
    return _with_db(lambda c: sysq.overview(c, repository, commit), "catalog snapshots")


@server.tool(title="Stored OCPI roaming partner profiles", annotations=READ_ONLY)
@_enveloped
def ev_roaming_partner(partner: str | None = None) -> dict[str, Any]:
    """OCPI roaming partner profiles stored in the database (F7-11). Without `partner`: the partners with the OCPI
    version, date and finding count of their newest profile. With it: the newest profile (version, claimed roles,
    agreed custom modules, findings of the Versions and version details check, endpoints per module and role, typical
    interfaces of the roles that the partner does not offer), the changes against the profile before (endpoints added
    and removed, findings new and gone) and the history. Profiles are imported from the command line
    (python -m evplatform.roaming.partners import); this tool only reads. Findings are potential issues, not verdicts."""
    from evplatform.roaming import partners as rp
    if partner:
        return _with_db(lambda c: rp.profile(c, partner), "roaming partner profiles")
    return _with_db(lambda c: {"partners": rp.partners(c)}, "roaming partner profiles")


@server.tool(title="API endpoints of a company repository", annotations=READ_ONLY)
@_enveloped
def ev_system_endpoints(repository: str, query: str | None = None, commit: str | None = None) -> dict[str, Any]:
    """API endpoints from the OpenAPI and Swagger files of a catalog snapshot (F7-05): method, path, operationId,
    parameters, request body, response codes, whether security applies, the file. `query` filters by path or
    operationId. Newest ready snapshot unless `commit` is given."""
    from evplatform.system import queries as sysq
    return _with_db(lambda c: sysq.endpoints(c, repository, query, commit), "catalog snapshots")


@server.tool(title="Database tables of a company repository", annotations=READ_ONLY)
@_enveloped
def ev_system_entities(repository: str, query: str | None = None, commit: str | None = None) -> dict[str, Any]:
    """Tables built from the SQL migrations of a catalog snapshot (F7-05): columns with type, nullability, default and
    references, keys and indexes. Structure only, never record values. `query` filters by table or column name."""
    from evplatform.system import queries as sysq
    return _with_db(lambda c: sysq.entities(c, repository, query, commit), "catalog snapshots")


@server.tool(title="Two snapshots of a company repository compared", annotations=READ_ONLY)
@_enveloped
def ev_system_compare(repository: str, old_commit: str, new_commit: str | None = None) -> dict[str, Any]:
    """Components, endpoints, tables and columns added, removed and changed between two catalog snapshots of a
    repository (F7-05, basis of F7-09); `new_commit` defaults to the newest ready snapshot. Machine-generated."""
    from evplatform.system import queries as sysq
    return _with_db(lambda c: sysq.compare(c, repository, old_commit, new_commit), "catalog snapshots")


@server.tool(title="Component map of a company repository", annotations=READ_ONLY)
@_enveloped
def ev_system_map(repository: str, commit: str | None = None) -> dict[str, Any]:
    """Components of a catalog snapshot and the dependencies between them (F7-09): API calls found in configuration,
    foreign keys to another component's tables, tables defined twice, packages declared in build manifests. Every
    dependency has its evidence and the status `inferred`: a proposal, not a confirmed fact."""
    from evplatform.system import queries as sysq
    return _with_db(lambda c: sysq.component_map(c, repository, commit), "catalog snapshots")


@server.tool(title="Profile of a component", annotations=READ_ONLY)
@_enveloped
def ev_system_component(repository: str, component: str, commit: str | None = None) -> dict[str, Any]:
    """One component of a catalog snapshot (F7-09): build markers, endpoints, tables, configuration keys (no values),
    what it depends on and what depends on it, with evidence."""
    from evplatform.system import queries as sysq
    return _with_db(lambda c: sysq.component_profile(c, repository, component, commit), "catalog snapshots")


@server.tool(title="Impact of a change in a company repository", annotations=READ_ONLY)
@_enveloped
def ev_system_impact(repository: str, component: str | None = None, endpoint: str | None = None,
                     table: str | None = None, commit: str | None = None, depth: int = 3) -> dict[str, Any]:
    """Components a change may affect (F7-09); give one of `component`, `endpoint` ("GET /cdrs/{id}" or a path) or
    `table`. Lists the owners, the components linked to the changed element directly (with how sure the link is) and
    those that depend on them up to `depth` steps. Machine-generated from inferred dependencies; a reviewer decides."""
    from evplatform.system import queries as sysq
    return _with_db(lambda c: sysq.change_impact(c, repository, component, endpoint, table, commit, depth),
                    "catalog snapshots")


@server.tool(title="State of an audit run", annotations=READ_ONLY)
@_enveloped
def ev_audit_status(audit_run_id: str) -> dict[str, Any]:
    """State of an audit run (F5-07a): run status, scope (protocol, process, input name and SHA-256), the job and its
    last checkpoint, findings by review status and the next step. Runs are created and processed by the audit worker
    (`python -m evplatform.audit.worker`), never by this tool; completing a run is a reviewer's decision."""
    from evplatform.audit import worker
    return _with_db(lambda c: worker.status(c, audit_run_id), "audit runs")


@server.tool(title="Recent changes of a document", annotations=READ_ONLY)
@_enveloped
def ev_document_changes(document: str, limit: int = 10) -> dict[str, Any]:
    """Ingest runs of a document, newest first: version status, counts of added, removed, changed and renumbered
    sections, and how many records need a re-check. Use `ev_compare_versions` for the details."""
    from evplatform.ingest import queries
    return _with_db(lambda c: queries.document_changes(c, document, limit))


@server.tool(title="Records related to a section", annotations=READ_ONLY)
@_enveloped
def ev_related_requirements(document: str, locator: str, kind: str | None = "requirement") -> dict[str, Any]:
    """Records of this base that cite a section of a document, its parent or its child (relation: exact, cites_a_parent,
    cites_a_child). `locator` is for example "§1.48" or "B11.FR.06"; `kind` is requirement (default), process, action,
    message, variable, skill, or empty for all."""
    from evplatform.ingest import queries
    return _with_db(lambda c: queries.related_requirements(c, document, locator, kind or None))


@server.tool(title="Impact of a change of a standard", annotations=READ_ONLY)
@_enveloped
def ev_impact(document: str, locators: list[str] | None = None, job_id: str | None = None,
              depth: int = 2) -> dict[str, Any]:
    """What to re-check after a change of a document (F9-01): the records that cite the changed sections (direct), the
    records that use them through explicit references (derived, up to `depth` 0 to 3), the affected processes, the OCA
    test cases linked to affected requirements, and linked components. The change is the latest ingest comparison of
    `document` (or `job_id`), or the `locators` a person gives (for example ["B01.FR.01", "Datatypes §2.28"]). Every
    item is a candidate for a re-check, not a proof that it changed."""
    from evplatform.knowledge import impact
    return _with_db(lambda c: impact.analyse(c, document, _clip_list(locators), job_id, depth))


@server.tool(title="Relations of a record", annotations=READ_ONLY)
@_enveloped
def ev_graph(kind: str, key: str, depth: int = 1, direction: str = "both",
             ref_types: list[str] | None = None) -> dict[str, Any]:
    """Records linked to one record of the current index build, by the explicit references the importer records (F4-07):
    a process or an action uses messages and variables, a message uses data types and other messages, a site configuration uses equipment and processes. `kind` and `key`
    as in the database (for example message, "ocpp-2.0.1/Reset"; process, "ac-charging-rfid"); `direction` is out (what
    the record uses), in (what uses it) or both; `depth` 1 to 4; `ref_types` limits the edge types (message, variable,
    data_type, equipment, process …). Returns nodes with their distance and the typed edges between them; at most 500 nodes."""
    from evplatform.knowledge import graph
    return _with_db(lambda c: graph.related(c, kind, key, depth, direction, ref_types))


@server.tool(title="Profil implementacji a wymagania", annotations=READ_ONLY)
@_enveloped
def ev_compare(topics: list[str] | None = None, profile: str | None = None) -> dict[str, Any]:
    """Zestawia profil implementacji projektu (domyślnie `.ev-intelligence/profile.yaml` w katalogu projektu) z wymaganiami z
    bazy: macierz wymaganie × status (implemented, declared, not-compliant, unknown), lista `attention_must` i ostrzeżenia.
    Działa tylko lokalnie (stdio): profil jest poufny i nie trafia do serwera zdalnego. `topics`: zawęża do tematów z
    ev_requirements. Wynik jest poufny, nie przekazuj go innym narzędziom."""
    if not LOCAL_TOOLS:
        return {"error": "ev_compare działa tylko w trybie lokalnym (stdio): profil implementacji jest poufny i nie jest "
                         "czytany przez serwer HTTP. Uruchom serwer lokalnie w katalogu projektu (integrations/claude-code/README.md)."}
    return ev_profile.cmd_compare(profile, topics, ROOT)


@server.tool(title="Źródło znacznika", annotations=READ_ONLY)
@_enveloped
def ev_cite(tag: str) -> dict[str, Any]:
    """Rozwija znacznik, np. "[OCPI230 §10.3.1]" albo "AFIR art. 5 ust. 4": dokument z rejestru (tytuł, URL, data,
    SHA-256, licencja) i, gdy jest lokalna kopia, początek wskazanej sekcji."""
    sources = _registry_sources()
    tag = tag.strip().strip("`").strip("[]")
    doc_id, _ = ev_kb.split_tag(tag)
    if doc_id not in sources:
        missing = ev_kb_model.unavailable_matches(tag, ROOT)
        if missing:
            return {"tag": tag, "reason": "UNAVAILABLE", "unavailable": missing,
                    "notice": ev_kb.unavailable_notice(missing)}
        return {"tag": tag, "reason": "UNKNOWN_DOCUMENT", "known_ids": sorted(sources)}
    r = ev_kb.check_tag(tag, sources, _docs(), {})
    return {"source": ev_kb.asdict(sources[doc_id]), "result": ev_kb.asdict(r)}


@server.tool(title="Sprawdzenie w źródle poufnym", annotations=READ_ONLY)
@_enveloped
def ev_confidential_check(terms: list[str], source: str = "emip") -> dict[str, Any]:
    """Czy nazwy komunikatów, pól lub wartości występują w dokumencie poufnym wewnętrznie (np. source="emip").
    Zwraca tylko werdykt PRESENT / ABSENT dla każdego terminu (do 10 terminów, limit na minutę), bez treści,
    fragmentów i numerów sekcji, oraz `notice` z linkiem do wydawcy, które trzeba przekazać w odpowiedzi."""
    if not LOCAL_TOOLS:
        return {"error": "ev_confidential_check works only locally (stdio): the confidential texts stay on the user's "
                         "machine and are not read by the HTTP server."}
    return ev_kb_poufne.verify(terms, source, ROOT)


@server.tool(title="Kontrola znaczników", annotations=READ_ONLY)
@_enveloped
def ev_check(text: str, require_text: bool = False, answer: bool = False) -> dict[str, Any]:
    """Sprawdza wszystkie znaczniki `[ID §…]` w tekście (np. opis PR, odpowiedź, dokument): czy dokument jest w
    rejestrze i czy sekcja istnieje w jego tekście. ok=false przy nieznanym dokumencie, nieznalezionej sekcji albo
    numerze sekcji, który w części 2 OCPP 2.x powtarza się w kilku działach (AMBIGUOUS_SECTION: dodaj Messages, Datatypes,
    Enumerations albo Variables przed §).

    answer=true also applies the answer rules (tools/ev_answer.py): every normative sentence carries a tag
    (UNTAGGED_CLAIM; a sentence marked Wniosek is a recommendation), an answer that depends on an unavailable document
    names it in the first sentence (UNAVAILABLE_NOT_FIRST), a conflict between documents shows both citations
    (CONFLICT_ONE_SIDE), each with the authority level of its registry. Run it on a draft answer before sending it."""
    sources = _registry_sources()
    texts: dict = {}
    results = []
    for line, tag in ev_kb.extract_tags(text, sources):
        r = ev_kb.check_tag(tag, sources, _docs(), texts)
        results.append(dict(ev_kb.asdict(r), line=line))
    failing = {"UNKNOWN_DOCUMENT", "SECTION_NOT_FOUND", "AMBIGUOUS_SECTION", "UNAVAILABLE"} | ({"NO_TEXT"} if require_text else set())
    res: dict[str, Any] = {"ok": not any(r["status"] in failing for r in results), "count": len(results),
                           "results": results}
    missing = ev_kb_model.unavailable_matches(text, ROOT)
    if missing:   # tekst powołuje się na normy niedostępne: odpowiedź musi to powiedzieć wprost
        res["unavailable"] = missing
        res["notice"] = ev_kb.unavailable_notice(missing)
    if answer:

        def authority(tag: str) -> str | None:
            src = sources.get(ev_kb.split_tag(tag)[0])
            return ev_kb.authority_of(src.registry) if src and src.registry else None
        rules = ev_answer.check_answer(text, [r["tag"] for r in results], missing, lambda t: ev_kb_model.unavailable_matches(t, ROOT),
                                       authority)
        res["answer"] = rules
        res["ok"] = res["ok"] and rules["ok"]
    return res


async def _plain(send, status: int, text: str, extra: list | None = None) -> None:
    await send({"type": "http.response.start", "status": status,
                "headers": [(b"content-type", b"text/plain; charset=utf-8")] + (extra or [])})
    await send({"type": "http.response.body", "body": text.encode()})


class Health:
    """ASGI: `/healthz` bez uwierzytelnienia (kontrola stanu kontenera), reszta do aplikacji."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope.get("path") == "/healthz":
            await _plain(send, 200, "ok\n")
            return
        await self.app(scope, receive, send)


class BearerAuth:
    """ASGI: `/healthz` zawsze; pozostałe żądania przechodzą, gdy mają nagłówek `Authorization: Bearer <token>` albo ścieżkę `/<token>/mcp`.

    Druga forma jest dla konektorów bez obsługi nagłówków (claude.ai: „No sign-in”). Porównanie stałoczasowe.
    """

    def __init__(self, app, token: str):
        self.app, self.token = app, token.encode()
        self.expected = b"Bearer " + self.token

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope.get("path") == "/healthz":
            await _plain(send, 200, "ok\n")
            return
        if scope["type"] == "http":
            got = dict(scope.get("headers") or []).get(b"authorization", b"")
            path = scope.get("path", "")
            parts = path.split("/", 2)                    # ["", "<token>", "mcp…"]
            if hmac.compare_digest(got, self.expected):
                pass
            elif len(parts) == 3 and hmac.compare_digest(parts[1].encode(), self.token):
                scope = dict(scope, path="/" + parts[2], raw_path=("/" + parts[2]).encode())
            else:
                await _plain(send, 401, "Brak lub zły token.\n", [(b"www-authenticate", b"Bearer")])
                return
        await self.app(scope, receive, send)


class RateLimit:
    """ASGI: a token bucket per client address (EV_KB_RATE_LIMIT requests a minute, default 120, 0 turns it off).
    `/healthz` is never limited. Over the limit: 429 with Retry-After."""

    def __init__(self, app, limiter: "ev_limits.RateLimiter"):
        self.app, self.limiter = app, limiter

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope.get("path") != "/healthz":
            ok, wait = self.limiter.allow((scope.get("client") or ("-",))[0])
            if not ok:
                await _plain(send, 429, "Too many requests.\n", [(b"retry-after", str(int(wait) + 1).encode())])
                return
        await self.app(scope, receive, send)


def _csv_env(name: str) -> list[str]:
    return [x.strip() for x in os.environ.get(name, "").split(",") if x.strip()]


def transport_security(bind_host: str) -> "TransportSecuritySettings | None":
    """Ochrona przed DNS rebinding (walidacja Host i Origin w SDK).

    Localhost: domyślne ustawienia SDK. Adres publiczny: hosty z EV_KB_ALLOWED_HOSTS (np. domena za reverse proxy),
    originy z EV_KB_ALLOWED_ORIGINS (domyślnie https://<host>). Żądanie bez nagłówka Origin SDK przepuszcza.
    """
    if bind_host in ("127.0.0.1", "localhost", "::1"):
        return None
    hosts = _csv_env("EV_KB_ALLOWED_HOSTS")
    if not hosts:
        sys.stderr.write("Uwaga: brak EV_KB_ALLOWED_HOSTS — walidacja nagłówka Host wyłączona.\n")
        return TransportSecuritySettings(enable_dns_rebinding_protection=False)
    origins = _csv_env("EV_KB_ALLOWED_ORIGINS") or [f"https://{h}" for h in hosts]
    return TransportSecuritySettings(enable_dns_rebinding_protection=True, allowed_hosts=hosts, allowed_origins=origins)


def server_for(group: str = "all", *, remote: bool = False) -> "MCPServer":
    """The server of one tool group (F5-00, tools/ev_servers.py) or of all tools. `remote=True` leaves out
    LOCAL_ONLY_TOOLS (F5-06), so a remote client cannot even list them. With a tool policy (F5-08) the list holds only
    the tools the role may call in the environment; each call is still checked. Skill prompts belong to ev-knowledge."""
    every = server._tool_manager.list_tools()
    names = set(ev_servers.select([t.name for t in every], group))
    tools = [t for t in every if t.name in names and not (remote and t.name in LOCAL_ONLY_TOOLS)
             and POLICY.check(t.name).allowed]
    if group == "all" and not remote and len(tools) == len(every):
        return server
    knowledge = group in ("all", ev_servers.DEFAULT_GROUP)
    out = MCPServer(name="ev-intelligence" if group == "all" else group, title="EV Intelligence",
                    description=server_description(), instructions=INSTRUCTIONS if knowledge else ev_servers.INSTRUCTIONS[group],
                    version="0.2.0", tools=tools)
    if knowledge:
        for prompt in server._prompt_manager.list_prompts():
            out.add_prompt(prompt)
    return out


def remote_server(group: str | None = None) -> "MCPServer":
    """The server published over HTTP: the tools of the chosen group (EV_KB_SERVER, default all) without
    LOCAL_ONLY_TOOLS. A separate object, because the stdio server keeps every tool."""
    return server_for(group or os.environ.get("EV_KB_SERVER", "all"), remote=True)


def http_app(token: str | None, bind_host: str = "127.0.0.1"):
    """Aplikacja Streamable HTTP (bezstanowa, odpowiedzi JSON) z opcjonalnym tokenem."""
    app = remote_server().streamable_http_app(stateless_http=True, json_response=True, host=bind_host,
                                     transport_security=transport_security(bind_host))
    inner = BearerAuth(app, token) if token else Health(app)
    inner = RateLimit(inner, ev_limits.RateLimiter(int(os.environ.get("EV_KB_RATE_LIMIT", "120"))))
    if os.environ.get("EV_KB_WEB", "1") == "0":
        return inner
    import ev_web                                          # strona wiedzy pod `/`, MCP pod `/mcp` (jeden adres)
    return ev_web.WebSite(inner, token, ev_web.SiteCache(ROOT), public=os.environ.get("EV_KB_SITE_PUBLIC") == "1")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Serwer MCP ev-intelligence")
    ap.add_argument("--transport", choices=["stdio", "http"], default="stdio")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8765")))
    ap.add_argument("--server", choices=ev_servers.SERVERS, default=os.environ.get("EV_KB_SERVER", "all"),
                    help="tool group to publish (F5-00); default all")
    a = ap.parse_args(argv)
    if a.server not in ev_servers.SERVERS:
        ap.error(f"EV_KB_SERVER must be one of {', '.join(ev_servers.SERVERS)}")
    os.environ["EV_KB_SERVER"] = a.server
    if a.transport == "stdio":
        global LOCAL_TOOLS
        LOCAL_TOOLS = True
        server_for(a.server).run("stdio")
        return 0
    token = os.environ.get("EV_KB_TOKEN") or None
    local = a.host in ("127.0.0.1", "localhost", "::1")
    if not local and (not token or len(token) < 32):
        sys.stderr.write("Odmowa: adres inny niż localhost wymaga EV_KB_TOKEN (co najmniej 32 znaki).\n")
        return 2
    import uvicorn
    # access_log=False: przy tokenie w ścieżce adres zawiera sekret
    uvicorn.run(http_app(token, a.host), host=a.host, port=a.port, log_level="info", access_log=not token)
    return 0


if __name__ == "__main__":
    sys.exit(main())
