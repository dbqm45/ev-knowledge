# Plan wdrożenia: EV Intelligence jako platforma (Knowledge + Process Intelligence + CPMS Auditor)

Stan na 2026-12-04. Dokument jest checklistą: odhaczamy `[x]` w kolejności wykonania.
Legenda: `[ ]` do zrobienia, `[x]` zrobione, `[~]` zrobione częściowo (opis w nawiasie), `[!]` blokada wymaga człowieka.
Rozmiar: **S** (do 1 dnia), **M** (kilka dni), **L** (tygodnie). Rozmiary są moją oceną, nie wynikiem pomiaru.

## 0. Skąd ten plan i jak go czytać

Podstawa:
- `todo/concept-extended-2.md` (koncepcja rozszerzona: platforma, MCP, audytor, MVP 12 tygodni),
- `todo/specs/01…03_*.docx` (specyfikacje v0.9 z 2026-12-03: architektura AWS, baza PostgreSQL, MCP i agent). Katalog
  zawiera tylko te trzy pliki; w plikach nie ma obrazów, komentarzy ani ukrytej treści (sprawdzone w archiwum `.docx`),
  więc przeczytany tekst jest całością. Przegląd krytyczny: sekcja 2.3, mapa pokrycia: sekcja 9,
- repozytorium infrastruktury `circlek-global/evnm-infrastructure` (Terraform, workflowy; sekcja 2.5), które rozstrzyga D-05 i część D-07 i D-11,
- `todo/plan-gaps.md` (rejestr luk G-001…G-057) oraz `todo/tf-pack-ev/analiza/luki-*.md` (≈504 luki pack-ev; stan w `STATUS.md`).
  Użyte jako uzupełnienie (faza 1), bo to one opisują, czego brakuje w treści bazy,
- `todo/plan.md` (zamknięty plan bazy wiedzy: etapy 0 do 7), `docs/DO-ZROBIENIA.md`.

**To jest propozycja.** Tam, gdzie widzę lepsze rozwiązanie niż w koncepcji lub specyfikacjach, piszę to wprost
(sekcje 2.3 i 2.4) i oznaczam jako **Propozycja** do Twojej decyzji.

Zasady (`CLAUDE.md`) obowiązują w całości: nic z pamięci modelu, każdy fakt ze znacznikiem `[id §sekcja]`, brak
dostępu do źródła zgłaszamy człowiekowi, **Wniosek** dla rekomendacji, bramka `python3 tools/skill_check.py`, Conventional Commits.

**Wniosek ogólny:** to, co istnieje (baza w Git, `ev_*` MCP tylko do odczytu, strona, bramki), jest warstwą wiedzy
„Knowledge Engine” z koncepcji, i to warstwą wiarygodniejszą niż proponowany RAG, bo każdy fakt ma sprawdzoną sekcję.
Rozszerzenie dobudowuje do niej: automatyczne pobieranie, indeks wektorowy, stan runtime w bazie, orkiestrator,
integrację z CPMS i audytora. Nie zastępuje jej.

## 0a. Zasada zachowania dorobku (decyzja właściciela, 2026-12-04)

**Nic z istniejącego dorobku nie jest usuwane, zastępowane ani przemianowywane.** Nowe elementy rozbudowują aplikację
(nowe funkcje, nowy charakter), ale stoją na tym, co jest, i ma to zostać widoczne w danych, narzędziach i na stronie.

| Element | Gdzie jest dziś | Co zostaje bez zmian | Jak nowe elementy go wykorzystują |
|---|---|---|---|
| **Taksonomia i kategorie** | `taxonomy/taxonomy.yaml` (źródło prawdy), `TAXONOMY.md`, `TAXONOMY-TREE.md`; fasety `actor`, `lifecycle`, `layer`, `knowledge_type`, `source_class`, `confidence`, `boundary`, `region`, `segment`; domeny i poddomeny (np. D00.01, D07.04, D12.06) | klucze domen i poddomen, wartości faset, wersja taksonomii (G-033), 14 kategorii katalogu akcji | filtry wyszukiwania (`domain`, `facet`), podział pokrycia, uprawnienia i klasyfikacja danych, routing intencji (`ev_route`) |
| **Skille** | `skills/ev-*` (14: m.in. `ev-ocpp-expert`, `ev-ocpi-roaming-expert`, `ev-compliance-expert`, `ev-design-review`), `references/`, `scripts/`, `evals/` | nazwy, `description`, `metadata.slowa`, bramka `skill_check.py`, scenariusze dev i holdout | skille pozostają procedurami dla Claude'a; narzędzia platformy je wywołują i cytują, nie zastępują |
| **Źródła i ich opis** | `sources/*.yaml` (19 plików, m.in. `oca-ocpp`, `evrf-ocpi`, `hubject-oicp`, `eu-afir`, `eclearing-ochp`, `modbus`, `sunspec`, `safe-ocmf`): `id` dokumentu (np. `201-P2`, `16E`, `J16`, `S16`), tytuł, data, SHA-256, licencja, `dostarczenie` | identyfikatory `id`, format znacznika `[id §sekcja]`, hashe, opisy i licencje, reguła „nic z pamięci” | `id` jest naturalnym kluczem w bazie (`source_key`); lokalizator = ta sama składnia znacznika; rejestr w bazie jest generowany z tych plików |
| **Normy i dokumenty niedostępne** | `sources/niedostepne.yaml` (bez pola `id`, pola `dostep`, `przywolana_przez`, `przywolana_w`, `klucze`, `decyzja_platne`, linki do wydawców) | brak `id` (nie wolno cytować), status NIEDOSTĘPNE, znacznik „norma płatna”, „zakup: nie-planowany”, linki | stan pokrycia `source_unavailable` (SP-15), pierwsze zdanie odpowiedzi o braku normy, `unavailable` w kopercie MCP, wiersze w audycie i na stronie |
| **Źródła poufne** | `sources/poufne/*.yaml` (eMIP, Gireve), `tools/ev_kb_poufne.py`, `ev_confidential_check` | tekst tylko lokalnie, werdykt zamiast treści, brak treści w repozytorium i PR | w bazie tylko metadane i klasyfikacja `confidential`; nigdy w indeksie, embeddingach ani w modelu |
| **Procesy** | `knowledge/processes/*.yaml` (7: m.in. `ac-charging-rfid`, `reservation`, `smart-charging-central`, `firmware-update`, `roaming-registration`, `cdr-settlement`, `locations-sync`), kroki, `boundary`, warianty | `id` procesów i kroków, granice, warianty, `unavailable` w krokach | wzorce odniesienia dla procesów firmy, walidacji, symulacji i audytu |
| **Akcje, komunikaty, zmienne, wymagania** | `knowledge/actions`, `messages`, `variables`, `requirements` | identyfikatory, schemat z `docs/KNOWLEDGE-MODEL.md`, znaczniki źródeł, `not_specified`, `confidence`, `last_verified` | podstawa reguł audytu, pokrycia wymagań i śladu (traceability) |
| **Narzędzia i bramki** | `tools/ev_*.py`, `skill_check.py`, `knowledge_check.py`, `schema_check.py`, 12 narzędzi MCP `ev_*` | nazwy i zachowanie narzędzi, stdio i HTTP, zasada „tylko odczyt” | nowe narzędzia dochodzą obok, obecne nie zmieniają kontraktu (F2-04, F2-05) |
| **Strona** | widoki Explore, Processes, Actions, Actors, Technical | wszystkie widoki i ich funkcje, motywy, brak zasobów zewnętrznych | nowe widoki dochodzą (aktualizacje źródeł, raporty audytu, rejestr urządzeń) |
| **Historia z fabryki tf** | `todo/tf-pack-ev/` | do czasu rozliczenia pozycji (`STATUS.md`) | to jedyne miejsce, gdzie plan przewiduje usunięcie (po scaleniu, osobny PR, jak ustalono 2026-11-15); nie dotyczy żadnego z elementów powyżej |

Reguły wynikające z tej zasady (obowiązują wszystkie fazy):
- Zmiany w tych elementach są **tylko addytywne**: nowe pola, wartości, wpisy. Przemianowanie lub usunięcie klucza, `id`, domeny, skilla, procesu, wpisu rejestru wymaga Twojej decyzji.
- Obecne reguły cyklu życia zostają: wpis w `niedostepne.yaml` znika dopiero po zdobyciu dokumentu i zarejestrowaniu go w `sources/` (reguła z nagłówka tego pliku); to nie jest usunięcie dorobku, tylko jego zamknięcie.
- Baza i API są **widokiem** na te pliki (S1): każdy rekord ma `git_commit` i `path` pliku źródłowego; edycja następuje w Git.
- Bramki (`skill_check.py`, `ev_kb check`) pozostają obowiązkowe i obejmują także nowe elementy.
- Platforma musi umieć **odtworzyć** wszystkie powyższe elementy z bazy bez straty (test w F2-10).

## 1. Stan wyjściowy (sprawdzone w repozytorium)

| Obszar z koncepcji | Co jest dziś | Czego brakuje |
|---|---|---|
| Knowledge Base | `knowledge/` (166 plików: 83 komunikaty, 34 zmienne, 26 wymagań, 15 akcji, 7 procesów), 14 skilli, 19 rejestrów `sources/` | luki z `plan-gaps.md`, pack-ev |
| Source Registry | `sources/*.yaml` z SHA-256, licencją, `niedostepne.yaml`, `poufne/` | rejestr w bazie, harmonogram, statusy synchronizacji |
| Pobieranie i change detection | ręczne: `ev_kb.py index`, hash w rejestrze | crawlery, ETag/Last-Modified, diff wersji, kolejka zatwierdzeń |
| Cytowanie, wersje | `[id §sekcja]`, `ev_kb check`, `ev_cite`, edycje (2.0.1 Ed. 4, 2.1 Ed. 2, errata 2026-09) | cytowanie w odpowiedzi agenta (automatycznie) |
| Wyszukiwanie | `ev_search`, `ev_route` (słowa kluczowe, bez wektorów) | FTS w bazie, pgvector, hybryda, benchmark PL/EN |
| MCP | 12 narzędzi `ev_*`, tylko odczyt, stdio i HTTP z tokenem, Docker + Caddy | serwery `process`, `code`, `cpms`, `observability`, `device`, `audit`, `roaming`, `architecture` |
| Procesy | 7 procesów YAML z granicami, wariantami, `unavailable` | walidacja procesu, symulacja, generowanie test cases, BPMN |
| Traceability | `ev_requirements`, `ev_compare` (profil implementacji, lokalnie) | relacje wymaganie–proces–komponent–test w bazie |
| Audyt kodu | skill `ev-design-review` (kod, Jira, Figma), ręcznie | silnik audytu, findings z dowodami, snapshot repo |
| Strona | 5 widoków (Explore, Processes, Actions, Actors, Technical), tylko EN | chat, Audit Workspace, Process Designer |
| Ewaluacja | `evals/` dev i holdout, `skill_eval.py` (płatne, za zgodą) | benchmark retrieval, regresja modeli i embeddingów |
| Wdrożenie | Docker + Caddy, token, adres wewnętrzny planowany | AWS, IaC, SSO, KMS, sieć do CPMS |

## 2. Weryfikacja koncepcji i specyfikacji

Sprawdzone w rejestrze źródeł, w lokalnych kopiach dokumentów (`.cache/ev-kb/`) i w oficjalnych stronach.
Status: **POTWIERDZONE**, **SPRZECZNE** (z naszą bazą lub wewnętrznie), **NIEZWERYFIKOWANE** (brak źródła w sesji).

### 2.1. Fakty zewnętrzne

| # | Twierdzenie | Status | Podstawa |
|---|---|---|---|
| F1 | OCPP 2.0.1 Edition 4 i OCPP 2.1 Edition 2 są aktualnymi wydaniami | POTWIERDZONE | `sources/oca-ocpp.yaml` (`201-P*`, `21-P*`, daty 2025-12-03) |
| F2 | OCPP 2.0.1 nie jest zgodny wstecz z 1.6 | POTWIERDZONE | `[201-P0]` (tekst: „not backward compatible with OCPP 1.6”); numer sekcji do wpisania przy cytowaniu (`ev_kb.py cite`) |
| F3 | `TransactionEvent` ma typy zdarzeń Started, Updated, Ended | POTWIERDZONE | `knowledge/messages/ocpp-2.0.1/TransactionEvent.yaml` (sprawdzone ze schematem JSON). W przykładzie koncepcji kierunek „ChargePoint → CSMS”: w 2.x to Charging Station |
| F4 | IEC 63584 to oddzielna norma obok OCPP (lista „ISO/IEC/EN”) | SPRZECZNE | OCA: OCPP 2.1 został opublikowany przez IEC jako IEC 63584-210 (`OCA-N1`, `OCA-N2` w `oca-ocpp.yaml`). To OCPP 2.1, nie osobny standard. Koncepcja z iTeh już skorygowana (`plan.md`, etap 0) |
| F5 | ISO 15118, IEC 61851 i inne normy da się indeksować „w zakresie licencji” | SPRZECZNE z założeniem automatu | Normy płatne; decyzja właściciela 2026-12-03: bez zakupu. Zostaje status NIEDOSTĘPNE (`niedostepne.yaml`). ISO 27001 to norma bezpieczeństwa informacji, nie norma EV |
| F6 | Dokumentacja OCA wolno indeksować i serwować fragmentami | WYMAGA DECYZJI | Licencja CC BY-ND 4.0 (`oca-ocpp.yaml`). Dziś nie publikujemy treści źródeł (strona, `ev_requirements` bez cytatów). Specyfikacja 03 zwraca `content` fragmentu i sekcje dokumentu, a 02 trzyma `document_chunks.content`. Patrz D-03 |
| F7 | MCP: stdio i Streamable HTTP | POTWIERDZONE | `modelcontextprotocol.io/specification/…/basic/transports` (wersja specyfikacji 2026-07-28). Uwaga: ta wersja opiera się na metadanych w każdym żądaniu, bez sesji i handshake `initialize`, a serwer nie wysyła własnych żądań. Projekt serwerów ma być bezstanowy; sprawdzić zgodność z `mcp==2.3.0` z `deploy/requirements.lock` |
| F8 | RFC 9457 Problem Details dla błędów API | POTWIERDZONE | rfc-editor.org/rfc/rfc9457 (lipiec 2023, unieważnia RFC 7807) |
| F9 | pgvector: HNSW i IVFFlat, `vector(1536)` | POTWIERDZONE | github.com/pgvector/pgvector: indeksowanie `vector` do 2000 wymiarów, `halfvec` do 4000. Wymiar 1536 mieści się; większe modele wymagają `halfvec` |
| F10 | LangGraph: checkpointy w Postgresie i przerwania do zatwierdzenia przez człowieka | POTWIERDZONE | docs.langchain.com (persistence): `PostgresSaver`, `AsyncPostgresSaver`. Nazwę paczki pip sprawdzić przy instalacji |
| F11 | `uuidv7()` jako klucz główny | POTWIERDZONE warunkowo | `uuidv7()` jest w dokumentacji PostgreSQL (current). Od której wersji i czy RDS ją oferuje, nie sprawdzono. Do ADR: generować UUIDv7 w aplikacji, jeśli RDS jej nie ma |
| F12 | AFIR, rozporządzenie 2025/655 (NAP, płatności ad hoc, ceny) | NIEZWERYFIKOWANE | EUR-Lex odpowiada HTTP 202 z wyzwaniem zapory (G-004). Człowiek musi dostarczyć plik. Wzmianka o eIDAS i GDPR na liście „Prawo UE” nie ma oparcia w tekście, którego nie mamy |
| F13 | Usługi AWS (Fargate, RDS Multi-AZ, Bedrock w `eu-central-1`, PrivateLink) | NIEZWERYFIKOWANE | Poza zasadą źródeł dla wiedzy EV, ale to decyzje kosztowe i prawne. Specyfikacja 01 sama oznacza je jako ADR do potwierdzenia |
| F14 | Czasy (3–4, 3–5, 4–6, 4–8 tygodni; MVP 12 tygodni; zespół 3–4 osoby) | NIEZWERYFIKOWANE | Koncepcja zastrzega, że to orientacyjne. Nie przenoszę ich do planu jako terminów |

### 2.2. Sprzeczności wewnętrzne i z istniejącą bazą

| # | Sprzeczność | Rozstrzygnięcie proponowane (Wniosek) |
|---|---|---|
| S1 | Spec 02: „PostgreSQL jest systemem rekordowym” dla wiedzy. Nasza zasada (`docs/PLAN.md`, `plan.md`): Git jest jedynym źródłem prawdy, indeks jest generowany | **Git zostaje źródłem prawdy dla `knowledge/`, `skills/`, `sources/`.** Baza jest indeksem pochodnym (przebudowywalnym) i jedynym zapisem dla danych, których w Git nie ma: ingestion, snapshoty, rozmowy, audyty, evidence |
| S2 | Koncepcja i spec 03: własny czat, LangGraph, LLM Gateway. `plan.md`: „Claude przez MCP, bez własnego czatu” | Decyzja właściciela D-02. Do czasu decyzji budujemy to, co działa w obu wariantach (MCP, ingestion, baza) |
| S3 | Nazwy narzędzi: spec 03 (`search_knowledge`, `get_requirement`, `compare_spec_versions`…) a istniejące `ev_search`, `ev_requirements`, `ev_cite`… | Nie łamiemy klientów. Zostają `ev_*` jako publiczny kontrakt; nowe narzędzia też z prefiksem `ev_`. Tabela mapowania w F2-04 |
| S4 | Spec 03 §2: tylko Streamable HTTP przez prywatny ALB, mTLS lub OIDC. Dziś: token Bearer, Caddy, stdio dla poufnych | Przejście etapami (D-05). Poufne (eMIP, profil implementacji) zostają na stdio, nigdy na serwerze zdalnym |
| S5 | Koncepcja: Temporal; spec 01: SQS + EventBridge + Step Functions „lub Temporal”; koncepcja: Kafka lub RabbitMQ, Kong, LiteLLM, Redis, OpenSearch, Neo4j | Baza odniesienia = spec 01 (SQS, EventBridge, ECS, PostgreSQL FTS + pgvector, graf w PostgreSQL). Pozostałe tylko po ADR z pomiarem |
| S6 | Koncepcja §2 (D.): wszystkie źródła automatycznie; zasada źródeł: tylko oficjalne dokumenty właściciela standardu, regulatora, UE | Producenci EVSE (ABB, Alpitronic…) to źródło deklaracji o własnym urządzeniu, nie standard. Wymaga D-04. Rozróżnienie normatywne / projektowe / zaobserwowane jest zgodne z naszą klasą D i `confidence` |
| S7 | Spec 02: wymagania importowane lub „candidate” z ekstrakcji; zasada: numer sekcji sprawdzany w tekście, nie z pamięci modelu | Ekstrakcja LLM daje wyłącznie `candidate`. Publikacja po `ev_kb check` i przeglądzie eksperta. Rekomendacja z wymagania to Wniosek |
| S8 | Spec 02 `requirements.normative_level` i koncepcja „mandatory”; nasz model: MUST / SHOULD / niezdefiniowane, `artifact` (code, story, design) | Mapowanie 1:1 w migracji (F2-02). Atomowość wymagań już spełniona w `knowledge/requirements/` |
| S9 | Spec 03: `confidence` 0..1 dla findings. Model wiedzy: `confidence` = official/verified/observed/hypothesis | Dwa różne pojęcia. W bazie osobne kolumny (`evidence_level` z naszej enumeracji, `confidence` liczbowa tylko dla findings) |
| S10 | Spec 01/03: „rezydencja danych w UE, provider LLM do wyboru”. Dane poufne (kod, logi, token RFID) | `plan.md`: na serwer zdalny trafiają tylko terminy. W platformie to samo rozstrzyga D-06 (które dane wolno wysyłać do modelu) |
| S11 | Koncepcja: roadmapa 5 etapów (~19–30 tygodni) a „MVP 12 tygodni” | Etap 1 koncepcji (baza, cytowanie, wersje, RAG) jest w większości zrobiony ręcznie. Plan poniżej liczy od faktycznego stanu |
| S12 | Koncepcja używa CPMS, OCPP 2.x używa CSMS | Konwencja już w repozytorium: CPMS w dokumentach produktowych, CSMS w cytowanych źródłach OCPP |

### 2.3. Przegląd specyfikacji `todo/specs` (v0.9): błędy i braki

Sprawdzone zdanie po zdaniu względem naszego modelu (`docs/KNOWLEDGE-MODEL.md`), rejestru źródeł i własnych konwencji
specyfikacji. Nazwy w nawiasie to dokument i sekcja (01 = architektura, 02 = baza, 03 = MCP i agent).
Wszystkie pozycje trafiają do rewizji specyfikacji v1.0 (zadanie F2-03).

**Baza danych (02)**

| # | Problem | Skutek | Poprawka |
|---|---|---|---|
| SP-01 | `source_versions UNIQUE(source_id, checksum_sha256)` zakłada, że ten sam dokument ma ten sam hash (02 §5.1). Nasz rejestr zapisuje, że strony OCA generowane dynamicznie dają **inny SHA-256 przy każdym pobraniu** (`OCA-OSCP`, `OCA-DL-OSCP` w `oca-ocpp.yaml`) | każde sprawdzenie strony tworzy „nową wersję”, fałszywe powiadomienia | dla stron dynamicznych porównywać znormalizowany ekstrakt (lista pozycji i wersji), a nie bajty; kolumny `hash_kind` (`bytes` / `normalized`) i `version_label` |
| SP-02 | Brak tabeli sekcji dokumentu. Są tylko `document_chunks.section_path` i `locator jsonb` | nie da się sprawdzić `[id §sekcja]` w bazie, a diff wersji (01 §5.1) nie ma jednostki porównania | dodać `source.document_sections` (dokument, numer, tytuł, rodzic); lokalizator we wszystkich tabelach = ten sam format co znacznik `ev_kb` |
| SP-03 | Errata nie ma miejsca. `protocol_versions(edition)` nie wyraża, że `201-E` zmienia wymagania z `201-P2` (np. B12.FR.11-14, G-010) | audyt oceniłby według wymagania sprzed errata | relacja `source.source_relations(type: amends / supersedes / references)` i `knowledge.requirement_amendments`; stan „errata zastosowana” jest parametrem wyszukiwania |
| SP-04 | Brak typów, które mamy w `knowledge/`: komunikaty, pola, zmienne konfiguracji, akcje i ich warianty, kroki `unavailable`. Model wymagań ma `description NOT NULL`, a nasza zasada to parafraza, bez dosłownego cytatu | trzeba by przemodelować cały `knowledge/`, a pole `description` zachęca do wklejania treści normy (licencja) | **Propozycja:** tabela ogólna `knowledge.entity(kind, key, protocol, version, body jsonb, git_commit, path)` plus `knowledge.entity_ref` (krawędzie z odwołań w YAML). Jedna tabela generowana z Git, zamiast ręcznie modelować każdy rodzaj. Typowane tabele tylko dla tego, co trzeba filtrować w SQL (wymagania, procesy). Kolumna `description` → `paraphrase` + `source_tag` + `kind` + `artifact` + `not_specified` |
| SP-05 | ERD wymienia `process_steps`, `process_transitions`, DDL ich nie ma; jest tylko `definition jsonb`. Nasz model procesu ma `variants` i kolejność kroków, nie przejścia | niespójna specyfikacja; `simulate_process_scenario` (03) nie ma formalnego modelu stanów | zdecydować: proces = JSONB zgodny ze schematem z `knowledge/processes/`, a symulacja liczy się na automacie skończonym wyprowadzonym z wariantów (zadanie F6-03) |
| SP-06 | Kolumny tablicowe `repository_snapshot_ids uuid[]`, `protocol_version_ids uuid[]` w `audit_runs` | brak kluczy obcych, brak integralności, trudne zapytania | tabele łączące `audit_run_snapshots`, `audit_run_protocol_versions` |
| SP-07 | Własna konwencja (02 §4): statusy jako `CHECK` lub enum. W DDL brak `CHECK` dla: `protocol_versions.status`, `repository_snapshots.status`, `audit_runs.status`, `audit_findings.severity`, `.classification`, `.status`, `coverage_status` | ta sama klasa błędów, której konwencja miała unikać | dopisać `CHECK` z wartościami z 03 §7 (klasyfikacja, severity) |
| SP-08 | `requirements`: `UNIQUE(protocol_version_id, requirement_code)` przy `protocol_version_id` dopuszczającym NULL | w PostgreSQL NULL-e nie kolidują, więc wymagania firmowe (bez wersji protokołu) mogą się dublować | osobna kolumna `scope` (`standard` / `internal`) i `NOT NULL` dla standardowych, unikalność częściowa (`WHERE`) dla firmowych |
| SP-09 | Embedding w tej samej tabeli co fragment (`embedding vector(1536)`, `embedding_model`), a notatka pod DDL mówi, że przy zmianie modelu trzeba osobnej tabeli | sprzeczność wewnętrzna; zmiana modelu = migracja całej tabeli | od początku `knowledge.chunk_embeddings(chunk_id, model, dims, embedding)` z indeksem częściowym per model; dla większych wymiarów `halfvec` (F9) |
| SP-10 | Koncepcja miała `data_access_policies`, `knowledge_lineage`, tabele ewaluacji; w 02 ich nie ma, a 03 §9 wymaga regresji | brak miejsca na klasyfikację danych i wyniki ewaluacji | kolumna `classification` (`public` / `internal` / `confidential` / `client-restricted`, jak pole `confidentiality` z `docs/PLAN.md`) w `sources` i `documents`; schemat `eval` (przypadki, przebiegi, wyniki, wersje modelu i promptu) |
| SP-11 | UUIDv7 jako klucz (02 §4) | zależne od wersji PostgreSQL w RDS (F11) | generować w aplikacji; nie uzależniać migracji od funkcji bazy |
| SP-12 | Wielodostępność: pytanie otwarte (02 §11), a `iam` jej nie obsługuje | późna zmiana jest kosztowna | jeśli D-08 = wielu klientów: `tenant_id` we wszystkich tabelach i Row Level Security od pierwszej migracji; jeśli jedna firma: zapisać wprost, że nie ma |

**Architektura (01)**

| # | Problem | Poprawka |
|---|---|---|
| SP-13 | Rejestr źródeł ma `license_policy`, ale pipeline (01 §5.1) go nie egzekwuje. Przechowywanie i zwracanie treści zależy od D-03 | tryb przechowywania per źródło: `metadata_only` / `locator_only` / `paraphrase` / `full_text_internal`; parser i publisher odmawiają zapisu treści ponad tryb. Źródła `poufne` i `niedostepne` wchodzą tylko jako metadane |
| SP-14 | Zakłada, że wszystko da się pobrać automatycznie. W naszej sieci część hostów odrzuca pobranie (EUR-Lex HTTP 202 z wyzwaniem, `modbus.org` i `sunspec.org` 403, `www.iea.org` 403; `docs/DO-ZROBIENIA.md`), a część dokumentów dostarczono ręcznie (`dostarczenie: reczne`) | druga ścieżka wejścia: **ręczne wgranie** pliku z hashem i metadanymi (endpoint administratora), status źródła `wymaga człowieka` zamiast ponawiania w nieskończoność |
| SP-15 | Normy płatne i poufne nie występują w modelu. Spec 03 mówi, że „nieznane nie jest niezgodnością”, ale nie ma statusu „źródło niedostępne” | osobny stan pokrycia `source_unavailable` (NIEDOSTĘPNE) odróżniony od `unknown`; wymaganie z normy płatnej nie jest ani zgodne, ani niezgodne |
| SP-16 | Kontrakt API (01 §6) nie ma zasobów: zatwierdzenia (wersje źródeł, wymagania, findings), wymagania, impact, ewaluacje, przyjęcie webhooka Git | dopisać `/v1/approvals`, `/v1/requirements`, `/v1/impact`, `/v1/evals`, `/v1/webhooks/git` |
| SP-17 | RDS Multi-AZ i dostępność 99,5% od MVP dla systemu tylko do odczytu, z jedną firmą jako użytkownikiem | **Propozycja:** dev i staging jednostrefowo, prod Multi-AZ dopiero po zmierzeniu użycia; PITR i test odtworzenia od początku (RPO 15 min jest wykonalne bez Multi-AZ) |
| SP-18 | EventBridge + SQS + ECS dla kilkunastu źródeł | **Propozycja:** na start zaplanowane zadanie ECS (EventBridge Scheduler → RunTask) z tabelą jobów w bazie; kolejka i DLQ, gdy pojawi się drugi typ pracownika lub kolejka zadań > jednego procesu |
| SP-19 | Brak budżetu kosztów i kosztu na użytkownika, brak środowiska ewaluacyjnego | model kosztów (AWS + LLM + embeddingi) w ADR; środowisko `eval` z odtwarzalną kopią bazy |
| SP-20 | CI platformy nie ma odpowiednika naszej bramki `skill_check.py` | bramka platformy: testy kontraktów MCP i API, testy migracji, test odtworzenia indeksu z Git, kontrola licencji i sekretów |

**MCP i agent (03)**

| # | Problem | Poprawka |
|---|---|---|
| SP-21 | Wewnętrzna sprzeczność: „nie udostępniać tooli mutujących w MVP” (§8), a `create_audit` i `verify_finding` zapisują dane | rozdzielić: **zapisy w stanie platformy** (audyt, decyzja recenzenta; dozwolone, z rolą i kluczem idempotencji) oraz **zapisy do CPMS** (zakazane). Oznaczyć w adnotacjach MCP (`readOnlyHint`, `destructiveHint`, `idempotentHint`) |
| SP-22 | Koperta (§3) ma `status: ok | partial | not_found | denied | error`, bez wartości dla naszych wymogów (`CLAUDE.md`: pole `unavailable`, status NIEDOSTĘPNE) | dodać `unavailable` oraz `usage_policy` w `provenance` (czy wolno cytować, czy tylko parafrazować) |
| SP-23 | `search_knowledge` filtruje po `versions[]`, bez wydania i stanu errata (SP-03) | parametry `edition` i `errata: applied | ignored`; domyślnie najnowsze wydanie z zastosowanymi errata, a w odpowiedzi jawnie podane, co zastosowano |
| SP-24 | `get_document_section` i `get_document` zwracają treść | zależne od D-03; do czasu decyzji zwraca lokalizator, parafrazę z naszej bazy i link do źródła |
| SP-25 | Dziewięć serwerów i ≈55 narzędzi. Duża liczba narzędzi pogarsza wybór narzędzia przez model, a nasz serwer ma limit 4096 znaków instrukcji (`plan.md`, etap 3) | **Propozycja:** podział według granic uprawnień, nie domen: `ev-knowledge` (wiedza + procesy + urządzenia + roaming, tylko jawne dane), `ev-system` (kod, CPMS, architektura, obserwowalność; wymaga uprawnień do CPMS), `ev-audit` (zapisy w stanie platformy). Domeny jako przestrzenie nazw (`ev_roaming_*`). Rozdzielać serwer, gdy różni się tożsamość lub sieć |
| SP-26 | LLM klasyfikuje intencję w każdym przebiegu (§6.2), a mamy już deterministyczny `ev_route` oparty o taksonomię | `ev_route` jako pierwszy etap, LLM tylko przy niskiej pewności: taniej i powtarzalnie |
| SP-27 | Maskowanie logów („zredagowane”) może zniszczyć korelację (`transactionId`, token RFID) | pseudonimizacja stabilna (HMAC z kluczem środowiska): ta sama wartość → ten sam znacznik; odwrócenie tylko w roli audytora i z rejestrem |
| SP-28 | Brak wersjonowania kontraktów narzędzi i testów kontraktowych | semver per serwer, pliki wzorcowe (golden) dla wejścia i wyjścia, deprecjacja z okresem przejściowym |
| SP-29 | Stan grafu `EVState` nie zawiera zakresu źródeł (wersje, errata, `unavailable`, polityka licencji); równoległe węzły `retrieve_*` zapisują do wspólnych pól | dodać pola; scalanie wyników równoległych przez reduktory (sprawdzić w dokumentacji LangGraph przed implementacją) |
| SP-30 | Tożsamość: „service identity” orkiestratora i MCP | przekazywać tożsamość użytkownika do serwera MCP (wymiana tokenu on-behalf-of), inaczej serwer MCP widzi tylko usługę, a RBAC użytkownika przestaje działać (confused deputy, który sama specyfikacja wymienia w 01 §8) |
| SP-31 | Brak `annotations` i `outputSchema` dla narzędzi, brak limitów rozmiaru wyniku per narzędzie w tabelach | uzupełnić w v1.0; testy sprawdzają, że każde narzędzie ma schemat i adnotację |

### 2.4. Propozycje usprawnień całości (do Twojej decyzji)

**P-A. Strangler zamiast budowy od zera.** Nie zastępować obecnej bazy platformą, tylko dobudowywać warstwy w kolejności
wartości, a każda wartościowa bez następnej:
1. **Krok 0:** obecny serwer (`/` i `/mcp`) w sieci wewnętrznej (zadanie z `docs/DO-ZROBIENIA.md`, bez nowej bazy).
2. **Krok 1:** automatyczne pobieranie, diff i impact po znacznikach (faza 3). Daje wartość, której dziś nie ma, i **nie wymaga ani LLM, ani wektorów**.
3. **Krok 2:** baza jako indeks pochodny i kolejne serwery MCP.
4. **Krok 3:** audytor jako zadanie wsadowe z checkpointami.

**P-B. Wektory dopiero po pomiarze.** Nasza wiedza jest ustrukturyzowana (identyfikatory komunikatów, wymagań, zmiennych,
znaczniki `[id §…]`). Wyszukiwanie po identyfikatorze, słowie kluczowym i taksonomii może wystarczyć na większość pytań.
Benchmark (F4-04) ma więc **trzy ramiona:** obecny `ev_search`, PostgreSQL FTS, FTS + pgvector. Decyzja o pgvector zapada na wyniku, a nie z góry.

**P-C. Trzy warianty produktu (D-01/D-02).**

| Wariant | Co | Za | Przeciw |
|---|---|---|---|
| A | Tylko serwery MCP i ingestion; pytania zadaje Claude (Claude Code, Desktop, claude.ai) | najmniej kodu, zgodne z decyzją `plan.md`, brak własnego agenta do utrzymania | brak własnego interfejsu czatu; audyty długie trudniej uruchamiać |
| B (**rekomendacja**) | A + silnik audytu jako zadania asynchroniczne (checkpointy, zatwierdzenie człowieka) i strona z raportami; bez własnego czatu | audyt (największa wartość z koncepcji) bez kosztu czatu i LLM Gateway | wymaga bazy i workerów |
| C | pełna platforma: własny czat, LangGraph, LLM Gateway, Process Designer | pełna kontrola doświadczenia | najwyższy koszt i ryzyko; powiela to, co dają klienci MCP |

**P-D. Audytor najpierw deterministyczny.** Reguły generowane z naszych `knowledge/requirements` (rodzaj MUST), z
`schema_check` i z przypadków testowych OCA (`201-P6`). LLM wskazuje miejsca w kodzie i pisze opis, ale nie stwierdza zgodności.
To zgodne z zasadą specyfikacji 03 §6.4, a tańsze i powtarzalne.

**P-E. Jeden pierwszy komponent, jeden pierwszy przepływ.** Nie „audyt CPMS”, tylko: Transaction Service × cykl życia
transakcji OCPP 2.0.1 (proces `ac-charging-rfid` już mamy). Wymaga F7-02 do F7-05 tylko dla jednego repozytorium.

**P-F. Własny konwencjonalny kontrakt jakości.** Przenieść do platformy to, co sprawdza obecna bramka (znacznik źródła
w każdym fakcie, brak treści źródeł, `unavailable` dla norm), jako **testy kontraktowe odpowiedzi** agenta (F5-09), a nie
jako zalecenie w prompcie.

### 2.5. Dopasowanie do istniejącej infrastruktury (`evnm-infrastructure`)

Źródło: prywatne repozytorium `circlek-global/evnm-infrastructure` (opis „EVNM Application infrastructure repository”, ostatnia zmiana 2026-11-06), czytane 2026-12-04. Poniżej same fakty z kodu Terraform i workflowów, bez identyfikatorów kont i sekretów. Pozycje oznaczone „wniosek” są moją interpretacją.

| Obszar | Co jest w infrastrukturze | Ślad w repozytorium |
|---|---|---|
| Środowiska i konta | Osobne konto AWS na środowisko: test, qa, perf, prod. Region `eu-central-1`. VPC `euc1-<env>` jest importowane (podsieci prywatne i prywatne izolowane). Domeny wewnętrzne `evnm-test` i `evnm-prod` | `tfvars/<env>/variables.tfvars`, `data.tf` |
| Obliczenia | Klaster ECS Fargate `evnm-<env>` z Container Insights. Usługa `charger-infrastructure`: 2 zadania, port 8080, autoskalowanie. Definicję zadania w Terraform zastępuje atrapa, a wdrożenie obrazu robi pipeline aplikacji (`ignore_changes` na definicji zadania) | `ecs-cluster.tf`, `service-charger-infrastructure-ecs.tf` |
| Ruch | Wewnętrzny ALB (`internal = true`), HTTPS 443 z certyfikatem ACM, rekordy Route53. Do RDS mają dostęp reguły dla VPN FortiClient | `alb-private.tf`, `service-*-route53.tf`, `rds.tf` |
| Baza danych | Jedna instancja RDS PostgreSQL 18.3, Multi-AZ, szyfrowanie KMS, retencja kopii 30 dni na prod, uwierzytelnianie IAM, ochrona przed usunięciem. Osobna baza i rola na usługę z listy `service_databases` (nazwa, rola, schematy, **rozszerzenia**); tworzy je Terraform i funkcja Lambda | `rds.tf`, `terraform/databases-alpaque-<env>` |
| pgvector | Dla PostgreSQL 18.3 na RDS jest dostępny pgvector 0.8.1 (dokumentacja AWS: wydania rozszerzeń PostgreSQL). Listę rozszerzeń per baza podaje się w `service_databases` | AWS docs; `tfvars` baz danych |
| Sekrety | HashiCorp Vault (dostęp z workflowów przez JWT z OIDC GitHuba) oraz SSM Parameter Store. Nie Secrets Manager | `providers.tf`, `rds.tf`, `ssm.tf` |
| Komunikaty | SNS (także FIFO) i SQS z kolejkami DLQ dla zdarzeń domenowych (m.in. evse, site, charger, ocpp, cpms_hub, refund) | `service-charger-infrastructure-sns.tf`, `-sqs.tf` |
| Magazyn | S3 z szyfrowaniem, blokadą publicznego dostępu i cyklem życia (raporty, dokumenty stacji) | `service-charger-infrastructure-s3.tf` |
| Kopie zapasowe | AWS Backup: skarbce dla EFS, EC2 i RDS, kopia do osobnego konta, alarm przy błędzie zadania | `backup.tf` |
| Obserwowalność | Kolektor OpenTelemetry wysyła metryki do Prometheusa w koncie Watch. Logi ALB trafiają do S3, stamtąd Logstash na ECS wysyła je do OpenSearch w koncie Watch. Jest też Fluent Bit | `service-otel-collector.tf`, `logstash/`, `fluent-bit/` |
| CI i CD | GitHub Actions: wspólny workflow `arp-global-workflow-run-terraform`, runner CodeBuild, role z OIDC, środowiska GitHuba `<env>-plan` i `<env>-apply`, cotygodniowy raport dryfu. Terraform ≥ 1.14, dostawca AWS ~> 6.30. Kontrole checkov, tflint, pre-commit | `.github/workflows/`, `.checkov.yaml`, `.pre-commit-config.yaml` |
| Tożsamość | AWS IAM Identity Center z Okta (wniosek: użytkownicy przez Okta) | `lambda.tf` w `databases-alpaque-*` |
| Aplikacja CPMS | Metryki z `/actuator/prometheus` (wniosek: Java ze Spring Boot) | `service-otel-collector.tf` |
| Git | GitHub, organizacja `circlek-global`; istnieje aplikacja GitHub „reader” tylko do odczytu | workflowy |

**Wnioski dla planu (Wniosek):**
1. **Nie budujemy własnej infrastruktury.** Platforma jest jeszcze jedną usługą w istniejącym klastrze: obraz w ECR, usługa Fargate, reguła ALB, nowa baza na współdzielonej instancji RDS z rozszerzeniem `vector`, bucket S3 i klucz KMS. Obniża to koszt i skraca fazę 2.
2. **Specyfikacja 01 wymaga poprawek** (do rewizji F2-03): Secrets Manager → Vault i SSM; Cognito → Okta przez IAM Identity Center; CloudWatch i X-Ray → OpenTelemetry i konta Watch; CodePipeline → GitHub Actions z wspólnym workflow; osobny Multi-AZ RDS → nowa baza na istniejącej instancji; Step Functions i Temporal → zaplanowane zadania ECS i kolejki SQS z istniejącego wzorca; połączenie VPN lub Direct Connect do CPMS → ta sama VPC i grupy bezpieczeństwa.
3. **Faza 7 jest tańsza.** Logi i metryki CPMS już są w kontach Watch, więc `ev-observability` czyta je tylko do odczytu zamiast budować własny strumień. Repozytoria są w GitHubie, a CPMS w tym samym koncie.
4. **Wdrożenie obecnego serwera (krok 0)** zmienia się z Docker + Caddy na usługę ECS za wewnętrznym ALB. Dostęp „tylko z sieci firmowej” jest wtedy spełniony z założenia (wewnętrzny ALB, VPN).
5. **Środowiska:** test → qa → prod (perf pomijamy). Zgodne z wymaganiem dev, staging, prod ze specyfikacji 01.
6. **Bramki jakości infrastruktury** (checkov, tflint) obowiązują także nasze pliki Terraform, jeśli trafią do tego repozytorium (D-13).

**Pytania do zespołu infrastruktury (Q-INF), blokują fazę 2 tylko w części wskazanej:**
- **Q-INF-1 Wyjście do internetu (częściowo wyjaśnione):** usługa `charger-infrastructure` działa w podsieciach z tagiem `Tier=private`, bez publicznych adresów, z grupą bezpieczeństwa dopuszczającą cały ruch wychodzący, i korzysta z zewnętrznych integracji (m.in. EIPA w SSM). Wniosek: podsieci `private` mają wyjście na zewnątrz, a `private-isolated` (używane tylko przez Lambdę baz) nie. Sama trasa (NAT) nie jest w repozytorium, bo VPC jest importowane, więc wymaga potwierdzenia. Nasza usługa używa `Tier=private`. Blokuje fazę 3 do potwierdzenia.
- **Q-INF-2 Rozszerzenia bazy (mechanizm istnieje):** `service_databases` ma pole `extensions`, a Terraform tworzy rozszerzenia zasobem `postgresql_extension`. Dla istniejącej usługi lista jest pusta, więc nie ma przykładu użycia. Do potwierdzenia na środowisku test, że `vector` da się utworzyć (pgvector jest dostępny dla PostgreSQL 18.3 na RDS), oraz czy współdzielona instancja (dysk 40 GB, limit 50 GB) ma zapas na naszą bazę.
- **Q-INF-3 SSO:** w repozytorium nie ma uwierzytelniania OIDC na ALB (ani Cognito, ani Okta). Dziś dostęp do aplikacji chroni sieć wewnętrzna (wewnętrzny ALB, VPN). Na start wystarczy to samo plus token MCP; SSO na ALB to osobna prośba do zespołu infrastruktury (D-07).
- **Q-INF-4 Model dla czatu: brama Claude apps gateway (wyjaśnione z Confluence i dokumentacji Anthropic, 2026-12-04):** to brama dla klientów Claude Code i Claude Desktop. Użytkownik loguje się przez Okta (przepływ urządzenia w przeglądarce) i dostaje krótko żyjący token (domyślnie 1 godzina); brama trzyma poświadczenie dostawcy modelu (Bedrock lub inny), a grupy Okta wyznaczają dozwolone modele i limity. Dostęp tylko z VPN Fortinet albo sieci biura w Warszawie; osobne bramy test i prod, dostęp przez grupę Okta i wniosek w ServiceNow. Dokumentacja nie opisuje drogi dla aplikacji serwerowej z własną tożsamością: sesje nieinteraktywne (`claude -p`, Agent SDK) używają sesji zalogowanego programisty. Q-AIGW-1 do Q-AIGW-4 (pytania do właściciela produktu AIGW) są w `todo/infra-request-ev-intelligence.md`. Czat jest opcjonalny, więc to nie blokuje serwerów MCP ani ingestion (D-14).
- **Q-INF-5 Pipeline aplikacji (otwarte):** w `evnm-infrastructure` nie ma workflowu wdrażającego obrazy (usługa ma atrapę definicji zadania, a `task_definition` jest w `ignore_changes`). Wdrożenie obrazu robi pipeline w repozytorium aplikacji. Trzeba ustalić wzorzec (workflow budujący obraz, wypychający do ECR i aktualizujący usługę ECS) oraz nazwę projektu CodeBuild dla naszego repozytorium (`{repo}-{account_type}-gha` wg konwencji nazw).
- **Q-INF-6 Zmiany w `evnm-infrastructure` (wyjaśnione):** CODEOWNERS wymaga przeglądu zespołów `evnm-infrastructure-admins` i `global-infrastructure-admins` dla całego repozytorium. Szablon PR wymaga historyjki Jira (`ARP-XXXX`), przeglądu planu Terraform, sprawdzenia numerów kont, zgodności nazw z konwencją (Confluence „Naming convention preposition based on Harvard standard”) i dokumentacji. Gałęzie: `feature/{JiraTicket}-opis`. Konwencję nazw dla naszych zasobów opisuje szkic `todo/infra-request-ev-intelligence.md`.
### 2.6. Kolejność: najpierw lokalnie, infrastruktura na końcu (decyzja właściciela, 2026-12-04)

Aplikacja ma dać się uruchomić i dopracować lokalnie, bez czekania na odpowiedzi infrastruktury. Konkretna konfiguracja AWS (Terraform, sieć, SSO, brama modelu, role do kont Watch) idzie do fazy 10 na końcu. Do tego czasu każda zależność od środowiska siedzi za **szwem** (interfejsem z implementacją lokalną i z placeholderem), więc docelowe rozwiązanie podmienia się konfiguracją, a nie przeróbką kodu.

| Zależność od środowiska | Szew (interfejs) | Implementacja lokalna teraz | Docelowo (faza 10) |
|---|---|---|---|
| Baza danych | adres z `EV_DB_URL`, migracje Alembic | brak bazy: tryb plikowy (jak dziś); z bazą: dowolny PostgreSQL z pgvector, który wskaże `EV_DB_URL` | baza `ev_intelligence` na współdzielonej instancji RDS |
| Pobieranie źródeł | `Fetcher` z listą dozwolonych hostów | pliki lokalne i wzorce (`file://`), pobieranie sieciowe wyłączone, ręczne wgranie (drop) | pobieranie z podsieci `Tier=private` (Q-INF-1) |
| Model dla czatu | adapter dostawcy (F5-17) | dostawca „mock” i adapter protokołu zgodnego z OpenAI do lokalnego testu | brama Claude apps gateway albo Bedrock (D-14, Q-AIGW) |
| Tożsamość | token (jest) z interfejsem pod OIDC | token z zmiennej środowiskowej | Okta przez ALB (Q-INF-3) |
| Kod i logi CPMS | konektory z interfejsem tylko do odczytu | repozytoria lokalne (`file://`), próbki logów i dane syntetyczne | GitHub App, OpenSearch i Prometheus w kontach Watch |
| Kolejka i zadania | tabela zadań w bazie, uruchamianie z linii poleceń | `python tools/...` | zadanie ECS z harmonogramem |
| Sekrety | zmienne środowiskowe | plik `.env` poza repozytorium | Vault i SSM |

**Testowanie bazy bez lokalnego PostgreSQL.** Ta maszyna nie ma Dockera ani PostgreSQL, a pakiet `pgserver` (PostgreSQL w pip) nie ma kół dla Pythona 3.13 i nie był wydawany od 2024. Dlatego: testy bazy czytają `EV_DB_URL` i są pomijane, gdy go nie ma (jak `schema_check`), a w CI działają na kontenerze usługi `pgvector/pgvector` (workflow `checks`). Jeśli lokalnie jest Docker albo PostgreSQL z pgvector, te same testy da się uruchomić u siebie. To weryfikuje ręcznie napisane DDL ze specyfikacji 02 bez infrastruktury.

**Co się zmienia w planie:** faza 2 (F2-00, F2-08) i pytania Q-INF przechodzą do fazy 10; fazy 3 do 9 buduje się lokalnie na szwach z tabeli; F2-09 (migracje) i F2-10 (importer) startują od razu.
## 3. Decyzje właściciela (blokują kolejne fazy)

Nie rozstrzygam ich z własnej inicjatywy. Pozycje z `docs/DO-ZROBIENIA.md` są powtórzone tylko tam, gdzie wpływają na ten plan.

- [x] **D-01 Zakres produktu.** Decyzja 2026-12-04: wariant B (serwery MCP, ingestion, asynchroniczny audyt). **Zmiana 2026-12-04: wariant B+**: dodatkowo opcjonalny panel czatu na stronie (pytania „jak coś działa”, tylko zakres bazy wiedzy). Czat jest wygodą nad tymi samymi narzędziami, nie jedyną drogą dostępu. Zadania czatu (F5-07, F5-12 do F5-14) są znów aktywne w okrojonej postaci (F5-17 i F5-18).
- [x] **D-02 Brak zależności od dostawcy modelu.** Decyzja 2026-12-04 (zmieniona tego samego dnia): MCP jest dodatkiem, który pozwala używać narzędzi z dowolnego klienta (konsola, IDE; Claude, Gemini CLI, Codex i inne), z dowolnym modelem. Czat na stronie używa adaptera dostawcy modelu, więc model wybiera się konfiguracją. Dostęp do wiedzy nigdy nie wymaga modelu. Sprawdzone w dokumentacji: Gemini CLI obsługuje serwery MCP przez stdio i Streamable HTTP (`httpUrl`, `headers`), Codex CLI przez stdio i Streamable HTTP (`url`, `bearer_token_env_var`), a Gemini API ma punkt zgodny z OpenAI z wywoływaniem narzędzi (beta).
- [x] **D-03 Licencje a indeksowanie treści.** **Decyzja 2026-12-04: tylko lokalizatory i parafrazy.** Baza trzyma metadane, lokalizatory `[id §sekcja]` i nasze parafrazy, bez dosłownej treści źródeł (zasada obecnej bazy). Skutki: wszystkie źródła mają tryb `locator_only` albo `paraphrase` (F3-02a), indeks wyszukiwania powstaje z `knowledge/` i skilli, a nie z pełnego tekstu dokumentów OCA i EVRF, `get_document_section` zwraca lokalizator, parafrazę i link do źródła. Pełny tekst wymagałby osobnej decyzji i zgody OCA i EVRF.
- [ ] **D-04 Dokumentacja producentów EVSE.** (S6) Czy i jak wchodzi do rejestru (klasa B, deklarowane możliwości), czy tylko jako obserwacje klasy D z modelem i firmware.
- [x] **D-05 Hosting.** Rozstrzygnięte przez istniejącą infrastrukturę (sekcja 2.5, repozytorium `evnm-infrastructure`): AWS, region `eu-central-1`, osobne konto na środowisko (test, qa, perf, prod), ECS Fargate, wewnętrzny ALB, współdzielone RDS PostgreSQL. Do potwierdzenia przez zespół infrastruktury: wyjście do internetu z podsieci (pobieranie źródeł OCA i EVRF), polityka rozszerzeń bazy, SSO na ALB (pytania Q-INF w sekcji 2.5).
- [ ] **D-06 Dane CPMS i model.** Które repozytoria, logi i schematy baz może czytać platforma. Jak maskujemy PII, tokeny RFID, dane płatnicze. Czy cokolwiek z tego może trafić do modelu zewnętrznego.
- [ ] **D-07 Tożsamość.** Infrastruktura używa AWS IAM Identity Center z Okta (sekcja 2.5), a nie Cognito. Do potwierdzenia: logowanie do aplikacji przez Okta (OIDC na ALB albo w aplikacji). Lista ekspertów zatwierdzających wymagania i findings nadal do ustalenia.
- [ ] **D-08 Wielodostępność.** Jedna firma czy wielu klientów (spec 02, pyt. otwarte). Wpływa na schemat `iam` i izolację.
- [ ] **D-09 Normy płatne.** Bez zmian (bez zakupu). Potwierdzić, że audytor ma oznaczać wymagania ISO 15118 i IEC 61851 jako NIEDOSTĘPNE, a nie pomijać.
- [ ] **D-10 Płatne ewaluacje i embeddingi.** Zgoda na koszt benchmarku embeddingów i ewaluacji modelu (zawsze najpierw `--dry-run`, `CLAUDE.md`).
- [ ] **D-11 Pytania otwarte ze specyfikacji 01 i 02.** Część rozstrzygnięta przez infrastrukturę (sekcja 2.5): Git provider = GitHub (organizacja `circlek-global`), CPMS w tym samym koncie AWS co platforma, stack obserwowalności = konta Watch (OpenSearch i Prometheus). Zostają: języki CPMS (z metryk `/actuator/prometheus` wynika Java z Spring Boot, do potwierdzenia), wolumeny (repozytoria, logi na dobę, użytkownicy), retencja, RPO i RTO.
- [x] **D-13 Gdzie leży Terraform platformy.** **Decyzja 2026-12-04: w `evnm-infrastructure`**, według konwencji repozytorium (pliki `service-ev-intelligence-*.tf` w katalogach środowisk, workflowy plan i apply, checkov i tflint), przez PR do repozytorium zespołu infrastruktury (Q-INF-6: kto zatwierdza). Wpływa na F2-08.
- [ ] **D-14 Dostawca modelu dla czatu na stronie.** Stan 2026-12-04: Claude jest dostępny przez Claude apps gateway, który obsługuje klientów (Claude Code, Desktop) z logowaniem Okta, a nie aplikacje serwerowe. Drogi dla panelu czatu: (A) czat używa tokenu zalogowanej osoby (Okta) i woła bramę w jej imieniu: wymaga potwierdzenia, że brama przyjmie żądania od klienta spoza Claude; (B) tożsamość usługi w bramie (poświadczenia klienta), jeśli AIGW ją oferuje; (C) bezpośrednio Bedrock z roli zadania ECS: wymaga Bedrock w koncie `evnm` i omija kontrolę grup i limitów bramy, więc wymaga zgody właściciela AIGW i bezpieczeństwa; (D) bez czatu w pierwszej wersji. **Rekomendacja:** zacząć od (D): ludzie z dostępem do bramy już dziś mogą pytać o wiedzę przez Claude Code i Desktop z naszym serwerem MCP (Desktop: lokalny serwer stdio, bo Connectors nie działają przy logowaniu przez bramę), a panel czatu dodać po odpowiedzi AIGW (A lub B), z (C) jako ostatecznością. Adapter dostawcy (F5-17) zostaje wymienny.
- [ ] **D-12 USA, słownik, nowe skille, nazwa CPMS/CSMS.** Decyzje 2 do 5 z `luki-podsumowanie.md` (częściowo podjęte 2026-11-15: USA w zakresie, praktyka P tylko jako Wniosek).

## 3a. MVP (decyzja właściciela, 2026-12-04)

**Cel MVP:** wiedza z bazy PostgreSQL dostępna przez MCP z dowolnego klienta, razem z obsługą zmian dokumentów. Działa lokalnie
(zasada local-first, sekcja 2.6). Poza MVP: CPMS (faza 7), CPMS Auditor (8), ciągła zgodność (9), czat na stronie
(F5-17..F5-20, wymaga D-14) i wdrożenie na AWS (faza 10). Zakres może wrócić do rozmowy, gdy MVP będzie gotowe.

- [x] MVP-1 **MCP z bazy zamiast z plików** (F5-00, F4-01, F4-03, F4-05, F4-06): `ev-knowledge` czyta z derived index, wyszukiwanie pełnotekstowe (wektory opcjonalnie, po benchmarku F4-04), blokada mieszania wersji protokołu. Pliki YAML zostają jako tryb zapasowy i źródło prawdy. **Częściowo (ten PR):** `ev_search` z `EV_KB_BACKEND=db` (FTS, `protocol` i `version`, ostrzeżenie o mieszaniu wersji); `ev_process`, `ev_action`, `ev_message`, `ev_requirements`, `ev_variable` i sprawdzenia procesów czytają model z bazy (PR `feat/mvp-db-model`, test zgodności z plikami); zostają `ev_sources`, `ev_unavailable`, skille i `ev_route` (rejestry z plików). **Domknięte 2026-12-06:** rejestry są rekordami importu (migracja 0010: `source_document`, `unavailable_document`, `taxonomy`); `ev_sources`, `ev_unavailable`, `ev_skill`, `ev_route`, rejestr w `ev_cite` i `ev_check`, wpisy norm niedostępnych i koperta czytają bieżący import (`registers_provider`), test porównuje odpowiedzi obu trybów. Z plików zostają instrukcje serwera i prompty skilli (metadane przy starcie).
- [x] MVP-2 **Narzędzia zmian dokumentów** (F5-01): `ev_compare_versions`, `ev_document_changes`, `ev_related_requirements` na danych z `ops.jobs` i `source.*`. **Zrobione (ten PR):** `evplatform/ingest/queries.py`, narzędzia w `ev_kb_mcp.py`.
- [x] MVP-3 **Ręczne wgrywanie i zatwierdzanie wersji** (F3-02b, F3-06): polecenie CLI dla administratora (plik → kandydat → zatwierdzenie), bez S3 (szew `keep`). **Zrobione (ten PR):** `python -m evplatform.ingest.cli`.
- [~] MVP-4 **Testy akceptacyjne MVP:** test pomyłki wersji i „nie zmyślaj parametrów” (F4-09), benchmark F4-04 na pytaniach PL i EN, limity i adnotacje (F5-04, F5-05), brak regresji `skill_check`. **Częściowo (ten PR):** `tests/test_mvp_acceptance.py` (pomyłka wersji, "nie zmyślaj", powierzchnia narzędzi, oba backendy), `evals/retrieval/questions.yaml` (26 pytań PL i EN, wersja robocza do zatwierdzenia przez eksperta) i `python -m evplatform.knowledge.benchmark`; wynik z CI: ramię plikowe recall@5 0,577, MRR 0,421; ramię bazodanowe (FTS) recall@5 0,692, MRR 0,622. F5-04 zrobione (`tools/ev_limits.py`: rate limit HTTP, circuit breaker bazy, limit rozmiaru odpowiedzi). Zostają: ramię pgvector i zatwierdzenie pytań przez eksperta.

**Uruchomienie lokalne:** docs/LOCAL-RUN.md i deploy/local/compose.yaml (kontener PostgreSQL; nie sprawdzone lokalnie przez agenta, bo na jego maszynie nie ma Dockera, sprawdza je właściciel).

**Kryterium wyjścia:** klient MCP (stdio i Streamable HTTP, uruchomiony lokalnie) odpowiada na pytania o OCPP 1.6/2.0.1/2.1 i OCPI
z bazy, zwraca kopertę z `provenance`, a nowa wersja dokumentu wgrana ręcznie daje raport „do ponownego sprawdzenia”.
## 4. Fazy

Kolejność: najpierw luki bazy i źródła (nie wymagają decyzji D-01 do D-08), równolegle kontrakty i szkielet platformy,
potem ingestion i wyszukiwanie, na końcu orkiestrator, integracja z CPMS i audytor. Fazy 1 i 2 mogą iść równolegle.

### Faza 1. Domknięcie luk w bazie wiedzy (bez nowych decyzji)

Cel: platforma ma na czym stać. Audytor jest tak wiarygodny, jak wymagania, które sprawdza.

**1A. Źródła do dostarczenia i rejestracji** (część wymaga człowieka)
- [!] G-004 AFIR i rozporządzenie 2025/655: człowiek dostarcza plik HTML (`CELEX:02023R1804-20260108`); potem `ev_kb.py index`, SHA-256 do rejestru (M po dostarczeniu)
- [ ] Sprawdzić w EUR-Lex (po dostarczeniu pliku lub innym dopuszczonym kanale) istnienie zmiany MID 2026/706; jeśli jest, poprawić `ev-compliance-expert/references/metrologia.md`
- [ ] Zarejestrować akty UE (RED III art. 20a, EPBD art. 14 i 16, NIS2, CRA, Data Act 2023/2854, RED DA 2022/30 i 2026/339, dyrektywa 2000/84/WE), SHA-256, licencja (S)
- [ ] Zarejestrować OCMF (`safe-ocmf.yaml` jest; sprawdzić kompletność), RFC 6455, repozytorium `ocpi/ocpi` (tagi, przykłady JSON), strony certyfikacji OCA i OCTT (S)
- [ ] G-005 zdecydować, które dokumenty `SPOZA_REJESTRU` dopisać do `oca-ocpp.yaml` (OCPP 1.6 Security `ocpp-s`, 2.1 części 1, 5, 6) (S)
- [ ] G-048 pobrać rozszerzenia OCPI 2.3.0 (booking 1.1, e-accessibility 1.0.0), dopisać do `evrf-ocpi.yaml` (S)
- [ ] Wpisy do `niedostepne.yaml`: SAE J1772, SAE J3400, IEC 62955; poprawić niespójność PSD2 (`niedostepne.yaml` a `eu-inne.yaml`) (S)
- [ ] Zakres USA (23 CFR 680, NIST HB44): zarejestrować po D-12 (S)

**1B. Luki w treści, kolejność wg wagi dla audytu transakcji**
- [x] G-018 i G-050 OCPP 2.1: warianty `ocpp-2.1` dla Reset, RemoteStart, RemoteStop, Authorize, TransactionEvent; `schema_check.py` rozpoznaje zestaw 2.1; errata `21-E` (L) (2026-12-06)
- [x] G-016, G-052, G-053 OCPP 1.6: proces start/stop, klucze konfiguracji, lista lokalna i cache (L) (2026-12-07: proces i wymagania `local-authorization-16`, wartości specjalne wersji listy)
- [x] G-019 B01 BootNotification jako proces (zimny start); G-022 komunikaty `BootNotification`, `MeterValues`, `TriggerMessage`, `NotifyEvent` (M) (2026-12-07: TriggerMessage 1.6 i wymagania `trigger-message-16`)
- [x] G-015 typy i enumeracje użyte w polach (TriggerReason, ChargingProfile, IdTokenInfo…) z części 2 i schematów (M) (2026-12-07: `knowledge/types/`, `ev_type`, migracja 0011; reszta typów w G-058, zamknięta 2026-12-07: 26 kolejnych typów 2.0.1 i 2.1 oraz kody reasonCode)
- [x] G-042 pozostałe zmienne konfiguracji (SampledDataCtrlr, AlignedDataCtrlr, TxCtrlr…) (M)
- [x] G-036 poprawki errata do przypadków testowych E (TC_E_39, 41, 42, 50, 51) (S) (2026-12-07)
- [x] G-055 smart charging K03, K04, K11 do K14; K15 do K17 jako NIEDOSTĘPNE tam, gdzie zależą od ISO 15118 (M) (2026-12-07: procesy `smart-charging-local-external` i `smart-charging-iso15118`, 28 wymagań, 8 komunikatów, 2 typy, 3 zmienne)
- [x] G-056 firmware L03, L04, GetLog, LogStatusNotification, 1.6 UpdateFirmware (M) (2026-12-07: procesy `firmware-publish-local`, `log-upload`, `firmware-update-16`, 25 wymagań, 14 komunikatów, 6 typów)
- [x] G-057 i G-023 kategorie akcji bez kart: `charging`, `availability`, `metering`, `certificates-security`, `connectivity`, `error-handling` (L) (2026-12-07: 9 kart, wszystkie 14 kategorii pokryte)
- [x] G-046, G-049 OCPI: ChargingProfiles, HubClientInfo, model Location/EVSE/Connector, Payments, porównanie Types z 2.2.1 (L)
- [x] G-047 dokończyć porównanie OCPI 2.2.1 z 2.3.0 (pozostałe moduły) (M) (2026-12-07: Versions, Credentials, Locations; wymagania `ocpi-credentials.15`, `ocpi-locations.16` do `.19`)
- [x] G-024 procesy: DC (z luką ISO 15118 / IEC 61851), Plug & Charge (NIEDOSTĘPNE), rozliczenia, roaming end-to-end (L) (2026-12-07: `plug-and-charge`, `dc-charging`, `ocpi-token-sync`)
- [~] G-054 wymagania `design` i `story` (OCPI Tariffs i Payments, OCPP DisplayMessage; AFIR po G-004) (M) (2026-12-07: `display-message`, `tariff-cost-display`, `ocpi-tariff-display`; zostaje AFIR po G-004)
- [x] G-021 przypadki testowe i profile certyfikacji (`201-P5`, `201-P6`): wyciągnąć wymagania sprawdzalne w kodzie. Wejście do audytora i do `requirement_test_links` (L) (2026-12-07: `knowledge/tests/`, `tools/oca_tests.py`, `ev_tests`, `ev_requirement_tests`, migracja 0012)
- [x] G-030 pole odesłań do `skills/*/references/` w modelu, jeśli narzędzia MCP tego potrzebują (S) (2026-12-07: not needed: `ev_skill` lists and serves the reference files, `ev_search` indexes them, `ev_route` routes to the skill, the database keeps them with the skill (F2-10d); a link from a record can be derived from shared source tags. Reopen if a tool needs it)

**1C. Scalanie pack-ev (fale 2 do 4 z `luki-podsumowanie.md`)**
- [x] Pilot OCPP i fala 1 (OCPI, OICP, rozliczenia, kalkulator taryf), 2026-11-15
- [x] Fala 2 skrypty: `composite_schedule` (po przebudowie na reguły OCA K06.FR.02), `uptime_kpi` bez NEVI; unittest zamiast własnego `main()` (M) (2026-12-07: oba skrypty były już przebudowane, testy w `unittest`; `uptime_kpi` ma tryb NEVI oparty na zarejestrowanym `US-23CFR680`, wszystkie 8 znaczników potwierdzone w tekście eCFR o zgodnym SHA-256; w `composite_schedule` 8 niejednoznacznych znaczników `[201-P2 §2.x]` dostało prefiks bloku `Datatypes` albo `General`)
- [ ] Fala 3: treść zależna od aktów UE z 1A, `ocmf_check` (M)
- [ ] Fala 4: tematy bez skilla (identyfikatory i role rynku → `ev-domain-expert`, platforma eMSP → `ev-product-designer`, bateria i floty), po D-12 (M)
- [x] Poprawki skryptów: `charge_sim.py`, `ocpp_ws.py` (`Charging` przed `StartTransaction`, handshake bez podprotokołu wg `[J16 §3.2]`) (S) (2026-12-07: obie poprawki są już w `skills/ev-integration-architect/scripts/` z testami `test_charge_order_and_statuses` i `omit_subprotocol`; błędy zostały tylko w kopii `todo/tf-pack-ev`)
- [ ] Na końcu: usunięcie `todo/tf-pack-ev` z fabryki tf (osobny PR, nota migracyjna) (S)

**1D. Jakość i narzędzia**
- [ ] G-032 przegląd wyrywkowy treści względem źródła przy każdym PR z `knowledge/` (proces, nie kod) (S)
- [x] G-034 `.gitattributes` i odciski w `evals/skill-gate.json` na Windows (S) (2026-12-07)
- [x] G-035 ujednolicić kontrolę znaczników w nawiasach kwadratowych (S) (2026-12-07: goły znacznik z lokalizatorem sprawdzany jak w apostrofach, nieznany dokument = `UNKNOWN_DOCUMENT`)
- [x] G-033 podniesienie wersji taksonomii przy następnej zmianie skilla (S) (2026-12-07: 1.5.0)
- [ ] Bramka `skill_check.py` i testy zielone po każdej paczce; commity `feat(knowledge): …` (ciągle)

### Faza 2. Kontrakty i fundament platformy (po D-01, D-05)

Cel: zatwierdzone kontrakty, zanim powstanie kod. Specyfikacje v0.9 to punkt wyjścia, nie finał.

- [x] F2-01 Zamknąć ADR z `01 §10` i `03 §13` oraz decyzje D-02 do D-08; zapis w `docs/adr/` (S) (2026-12-07: `docs/adr/` z indeksem; ADR 0001 do 0009 przyjęte (S1, D-01, D-02, D-03, D-05, D-13, migracje SQL, miejsce kodu, zadania), 0010 i 0011 proponowane (podział serwerów MCP, pgvector po benchmarku), 0012 zbiera otwarte D-04, D-06, D-07, D-08, D-10, D-14 bez rozstrzygania; test indeksu w `tests/test_spec_tool_catalog.py`)
- [x] F2-02 Mapowanie modelu YAML → schematy bazy (`source`, `knowledge`, `process`, …): komunikat, zmienna, wymaganie, proces, krok, wariant; reguła „Git źródłem prawdy, baza pochodną” (S1) (M) (2026-12-07: `docs/KNOWLEDGE-DB-MAPPING.md`, pole po polu dla każdego rodzaju rekordu, test `tests/test_knowledge_db_mapping.py`; import sprawdzony na lokalnym PostgreSQL 16, `--verify` bez ubytków; luki 1 do 5 w F2-02a)
- [~] F2-02a Luki mapowania z `docs/KNOWLEDGE-DB-MAPPING.md` (decyzje do F2-03): (1) procesy referencyjne poza schematem `process` (`domain NOT NULL`, proces nie ma domeny; propozycja: pole `domain` w pliku procesu); (2) typy referencji `boundary`, `actor`, `requirement`, `process_step`, `action`, `skill` dozwolone, ale nigdy niezapisywane; (3) powiązania proces–wymaganie tylko obliczane (`process-coverage`), po (1) jako `inferred`; (4) pola pliku `knowledge/tests/*.yaml` (`title`, `note`, `generated_by`) nie trafiają do bazy; (5) errata i relacje wymagań bez źródła w modelu (faza 3) (M) (2026-12-07: migration 0016: (2) `boundary` and `actor` removed from the allowed reference types (facet values, not records; the migration fails rather than drop a row), the other four stay until the model names their targets; (4) closed: one `test_index` record per `knowledge/tests/<protocol>.yaml` with the file-level fields; `docs/KNOWLEDGE-DB-MAPPING.md`. Open, owner decision on the model: (1) an optional `domain` field (taxonomy key) in process files, then (3) inferred process–requirement links; (5) relations without a source)
- [x] F2-03 **Rewizja specyfikacji do v1.0** wg sekcji 2.3 (SP-01 do SP-31): sekcje dokumentów, errata, tabela ogólna `knowledge.entity`, tabele łączące zamiast tablic, `CHECK` na statusach, osobna tabela embeddingów per model, klasyfikacja danych, schemat `eval`, tryby przechowywania treści, ręczne wgrywanie źródeł, status `source_unavailable`, rozdział zapisów platformy i CPMS, przestrzenie nazw MCP, adnotacje i `outputSchema`. Rewizja jako nowe pliki w `docs/specs/` (Markdown, wersjonowane w Git); `.docx` zostają jako wersja 0.9 (M) (2026-12-07: `docs/specs/01` do `03` w wersji 1.0 (szkic do przeglądu z 2026-12-04); sprawdzone SP-01 do SP-31: SP-13, SP-14, SP-17, SP-18 były opisane bez numeru, dopisane odwołania; SP-19 i SP-20 jako otwarte w spec 01 §10 (F2-13b, F2-13a); tryb `full_text_internal` odpadł decyzją D-03)
- [x] F2-04 Tabela mapowania narzędzi: spec 03 → `ev_*` (S3), z zachowaniem obecnych nazw i adnotacji `readOnlyHint`; podział serwerów wg uprawnień (SP-25) (S) (2026-12-07: katalog w spec 03 §5 zgodny z `tools/ev_kb_mcp.py`; dopisane `ev_type`, `ev_tests`, `ev_requirement_tests`, `ev_compare`, `ev_confidential_check`; `ev_compare_versions`, `ev_document_changes`, `ev_related_requirements` z faktycznymi wejściami jako „now (needs the database)”; test `tests/test_spec_tool_catalog.py` (wszystkie narzędzia `READ_ONLY`, narzędzia tylko stdio zgodne z `LOCAL_ONLY_TOOLS`))
- [x] F2-05 (zrobione 2026-12-04: `tools/ev_envelope.py`, testy `tests/test_ev_envelope.py`; semver i pliki wzorcowe kontraktów zostają do F2-04/F5) Koperta odpowiedzi MCP (`status` z wartością `unavailable`, `data`, `provenance` z `usage_policy`, `warnings`, `trace_id`, kody błędów) wprowadzona także do obecnych narzędzi bez łamania ich pól; semver i pliki wzorcowe kontraktów (SP-22, SP-28) (M)
- [x] F2-06 Kontrakt API platformy w OpenAPI (`/v1/chat` opcjonalny, za flagą (wariant B+), `/v1/knowledge/search`, `/v1/sources`, `/v1/audits`, `/v1/approvals`, `/v1/requirements`, `/v1/impact`, `/v1/evals`, `/v1/webhooks/git`), RFC 9457, paginacja kursorem, klucze idempotencji (M) (2026-12-07: `docs/api/openapi.yaml`, OpenAPI 3.1, szkic 1.0.0 do przeglądu: 20 operacji z fazą `x-phase` i rolami `x-roles` z `iam.roles`, koperta jak w MCP, błędy RFC 9457 z kodami koperty, paginacja kursorem, `Idempotency-Key` przy zapisach, nowy zasób `/v1/jobs/{id}`; test `tests/test_openapi_contract.py`: odwołania, endpointy ze spec 01 §6, klucze idempotencji, wartości stanów równe `CHECK` w migracjach)
- [x] F2-07 Szkielet repozytorium platformy (układ z koncepcji §12 dostosowany do tego, co jest: osobny katalog `platform/` albo osobne repozytorium) i decyzja, gdzie leży kod (S) (2026-12-07: kod platformy w tym repozytorium, `evplatform/`; spec 01 §3 i ADR 0008)
- [ ] (przeniesione do fazy 10, F10-03) F2-00 **Krok 0 (P-A):** obecny serwer (`/` i `/mcp`) jako usługa ECS Fargate w środowisku test za wewnętrznym ALB, według wzorca z `evnm-infrastructure` (ECR, usługa z atrapą definicji zadania, grupa docelowa, reguła nasłuchu, rekord Route53). Caddy i własny certyfikat odpadają (TLS na ALB). Token zostaje do czasu SSO (D-07). Zastępuje wdrożenie Docker + Caddy z `docs/DEPLOY.md` (M)
- [ ] (przeniesione do fazy 10, F10-02) F2-08 IaC (Terraform) według konwencji `evnm-infrastructure` (sekcja 2.5, decyzja D-13): pliki `service-ev-intelligence-*.tf` (ECR, ECS, ALB, IAM, SSM i Vault, S3, KMS) per środowisko, nowa baza w istniejącej instancji RDS przez `service_databases` (rozszerzenie `vector`, pgvector 0.8.1 jest dostępne dla PostgreSQL 18.3 na RDS), checkov i tflint bez wyjątków, workflow plan i apply przez wspólny workflow `arp-global-workflow-run-terraform` (L)
- [~] F2-09 (zrobione 2026-12-04 jako zwykłe migracje SQL z małym uruchamiaczem, `evplatform/db`, `docs/PLATFORM-DB.md`; testy na prawdziwej bazie w CI, zadanie `database`; zostaje test na instancji w środowisku test) Migracje (Alembic), test migracji na pustej bazie, seed (protokoły, statusy, uprawnienia) (M)
- [~] F2-10 (zrobione 2026-12-04: `evplatform/db/importer.py`, bramka „bez ubytków” w `--verify`; sekcje dokumentów dojdą z ingestion; F2-10a do F2-10e: źródła, niedostępne, taksonomia i bramka są w importerze; 2026-12-06: testy F2-10a do F2-10d i bramka F2-10e) Importer `knowledge/`, `sources/`, `skills/`, `taxonomy/` do bazy (indeks pochodny); test: odtworzenie bazy z Git daje ten sam wynik (M)
- [x] F2-10a (2026-12-06: `tests/test_db_importer.py`, znaczniki z plików = znaczniki indeksu, dokument znany bazie dokładnie wtedy, gdy zna go `ev_kb check`; tekstu sekcji baza nie ma, D-03) **Źródła:** `source_key` = `id` z `sources/*.yaml` (np. `201-P2`), z tytułem, datą, SHA-256, licencją, `dostarczenie`; składnia lokalizatora identyczna ze znacznikiem `[id §sekcja]`; test: każdy znacznik w `knowledge/` i `skills/` rozwiązuje się w bazie tak samo jak w `ev_kb check` (M)
- [x] F2-10b (2026-12-06: test, że wpisy niedostępne i dokumenty poufne nie są dokumentami rejestru, linki do nich nie mają lokalizatora, a rekordy rejestrów nie są w indeksie wyszukiwania) **Niedostępne i poufne:** `source.unavailable_documents` z `niedostepne.yaml` (bez `id`, z `dostep`, `przywolana_przez`, `przywolana_w`, `decyzja_platne`, linkami) oraz metadane `sources/poufne/`; test: wpisy niedostępne nie mają ścieżki do cytowania ani do indeksu treści (S)
- [x] F2-10c (2026-12-06: test liczby domen i poddomen, wartości faset, par poddomena → skill i rekordu taksonomii względem `taxonomy.yaml`; filtry w API zostają do F2-06) **Taksonomia:** `taxonomy.facet`, `taxonomy.domain` z kluczami (np. D07.04) i powiązaniem poddomena → skille; fasety i `boundary` dostępne jako filtry w bazie, wyszukiwaniu i API; test: liczba domen, poddomen, faset i skilli w bazie = w `taxonomy.yaml` (M)
- [x] F2-10d (2026-12-06: `tests/test_knowledge_model.py`, rejestry i model z bazy równe plikom, w tym treść SKILL.md i references) **Skille i procesy:** rejestr skilli (nazwa, `description`, `metadata.slowa`, odesłania do `references/`, G-030) i procesy z krokami, granicami, wariantami; test okrężny YAML → baza → YAML bez różnic (M)
- [x] F2-10e (2026-12-06: `python -m evplatform.db.inventory --base <rewizja>`, zatwierdzenia w `docs/approved-removals.yaml`, `docs/PLATFORM-DB.md`; zostaje wpięcie w CI repozytorium docelowego, z gałęzią docelową PR jako bazą) **Bramka „bez ubytków”:** w CI porównanie liczby i identyfikatorów (źródła, domeny, skille, procesy, komunikaty, wymagania, wpisy niedostępne) z poprzednim wydaniem; spadek wymaga jawnego zatwierdzenia (S) (2026-12-07: wpięte w CI, krok `No losses against the target branch` w `checks.yml`)
- [ ] F2-11 Tożsamość: Okta przez AWS IAM Identity Center (OIDC), role i uprawnienia (`iam`), allowlista narzędzi per rola; dostęp do platformy tylko z sieci firmowej (wewnętrzny ALB, VPN) (M)
- [ ] F2-12 Observability zgodna z infrastrukturą: metryki przez kolektor OpenTelemetry do Prometheusa w koncie Watch, logi aplikacji przez Fluent Bit i Logstash do OpenSearch w koncie Watch; `trace_id` w każdym wywołaniu, rejestr wywołań MCP z redakcją parametrów. Bez CloudWatch jako głównego systemu (M)
- [x] F2-13 (2026-12-07: `docs/THREAT-MODEL.md`: zagrożenia T1–T6 z kontrolami i testami, luki: tożsamość wywołującego SP-30/D-07, token w ścieżce URL, tenanci D-08, maskowanie F7-08; `tests/test_threat_model.py` sprawdza, że wskazane testy i pliki istnieją) Model zagrożeń (prompt injection, exfiltracja, confused deputy, wyciek poświadczeń, dostęp między tenantami) zapisany i powiązany z testami bezpieczeństwa; przekazywanie tożsamości użytkownika do serwerów MCP (SP-30) (M)
- [~] F2-13a Bramka platformy (SP-20): testy kontraktów MCP i API, testy migracji, test odtworzenia indeksu z Git, kontrola licencji (brak treści źródeł ponad tryb przechowywania) i sekretów; w CI obok `skill_check.py` (M) (2026-12-07: katalogu `.github/` nie było, mimo opisu w `docs/RELEASING.md`; nowe `.github/workflows/checks.yml` (commity od gałęzi docelowej, skaner sekretów `scripts/secret_scan.py`, `skill_check.py`, `inventory` w PR, PostgreSQL 18: migracje na pustej bazie, wszystkie testy, dwa importy i `--verify`) i `pr-title.yml`; test `tests/test_platform_gate.py`; lokalnie sprawdzone w czystym klonie i na PostgreSQL 16; zostaje: testy kontraktu API na działającym kodzie (z F5) oraz workflow `release` po decyzji właściciela o numeracji)
- [ ] F2-13b Model kosztów (AWS, LLM, embeddingi) i budżet na środowisko (SP-19) (S)
- [ ] F2-14 Przegląd architektury przez człowieka; punkt decyzyjny **P2: czy startujemy fazy 3 do 5** (S)

### Faza 3. Automatyczne pobieranie i analiza zmian (Knowledge Ingestion)

Cel z koncepcji §2. Kryterium: źródła OCA i OCPI plus jedno regulacyjne synchronizują się same, wersjonują i raportują błędy.

- [~] F3-01 (2026-12-07, weryfikacja: importer wypełnia `source.sources` z `sources/*.yaml` i `sources/poufne/` (licencja, hash, `sync_status`, `last_checked_at`), `niedostepne` trafia do `source.unavailable_documents`; `sync.select_sources` bierze tylko źródła publiczne, pobierane i włączone (test `test_only_public_fetched_sources_are_selected`). Brakuje częstotliwości: rejestr nie ma takiego pola, `update_frequency` = `unspecified`, a termin sprawdzenia ustala `--due-hours` dla wszystkich źródeł; pole w rejestrze to decyzja właściciela) Rejestr źródeł w bazie wypełniany z `sources/*.yaml` (pola: licencja, częstotliwość, `last_checked_at`, `sync_status`, hash); `niedostepne` i `poufne` nie są pobierane (M)
- [x] F3-02 Polityka pobierania per źródło: respektuje licencję, robots i limity; bez obchodzenia logowania i paywalli; zablokowane hosty (EUR-Lex, `www.iea.org` …) kończą się statusem `wymaga człowieka`, nie ponawianiem (M)
 **Zrobione (PR #63):** `evplatform/ingest/fetcher.py`, polityka z rejestru, `NEEDS_HUMAN` dla zablokowanych hostów.
- [x] F3-02a (2026-12-07: `full_text_internal` odpadł decyzją D-03, CHECK w bazie go odrzuca; `metadata_only` (źródła poufne) nie dostaje indeksu sekcji, potok odmawia; publiczne OCA/EVRF na `locator_only`; testy w `tests/test_ingest_pipeline.py`, `tests/test_db_importer.py`) Tryb przechowywania treści per źródło (`metadata_only` / `locator_only` / `paraphrase` / `full_text_internal`) egzekwowany przez parser i publisher (SP-13); początkowo wszystkie OCA/EVRF na `locator_only` do decyzji D-03 (S)
- [x] F3-02b Ręczne wgrywanie źródeł (SP-14): endpoint administratora, hash i metadane, `dostarczenie: reczne`; status `wymaga człowieka` dla EUR-Lex, Modbus, SunSpec i innych zablokowanych hostów (M)
 **Częściowo (PR #63):** dokumenty `dostarczenie: reczne` dają `NEEDS_HUMAN`; wgrywanie ręczne przez CLI (MVP-3).
- [~] F3-03 Fetcher: ETag, Last-Modified, SHA-256, zapis oryginału w S3 z wersjonowaniem; strony dynamiczne (np. lista pobrań OCA) porównywane po znormalizowanym ekstrakcie (lista pozycji i wersji), nie po hashu bajtów (SP-01) (M)
 **Częściowo (PR #63):** ETag, hash, znormalizowany HTML; zapis do S3 to szew `keep` (faza 10).
- [x] F3-04 Parser PDF/HTML/JSON/ZIP schematów; błędy do kolejki DLQ; test na dokumentach z rejestru (zgodność z `ev_kb.py index`) (L) (2026-12-07: `evplatform/ingest/schema_zip.py`: JSON schema packages in ZIP, nested archives up to two levels, size and count limits, member errors listed with the reason; only names, `$id`, `title`, protocol and SHA-256 kept (D-03); a failed parse is an `ops.jobs` row `ingest.schemas` with the reason, `failed_jobs` lists them until a retry succeeds, `retry` checks the archive SHA-256; test on the schemas of the registered packages. PDF and HTML since 2026-12-07: `evplatform/ingest/documents.py` extracts with `ev_kb.to_text` (the function of `ev_kb.py index`) into `pipeline.ingest`; failures (no pdftotext, damaged PDF, no text layer) are `ingest.extract` jobs with the reason, `failed_jobs` and a checked `retry`; on the four registered OCPP 1.6 documents the text equals the `ev_kb.py index` cache and so do the sections (test runs with `EV_KB_PDF_DIR`, the files are not in Git; CI has no pdftotext, there it tests the failure paths). The SQS dead-letter queue of the infrastructure is F3-09)
 **Częściowo (PR #62):** indeks sekcji z tekstu (`sections.py`); brak parsera PDF/ZIP i DLQ.
- [x] F3-05 Diff wersji dokumentu: sekcje dodane, usunięte, zmienione (wyniki oznaczone „wygenerowane maszynowo”) (L)
 **Zrobione (PR #62):** `sections.diff`, CLI `python -m evplatform.ingest.compare`.
- [x] F3-06 Statusy wersji: `candidate` → `verified` → `current` → `superseded` / `withdrawn`; nowa wersja nigdy nie nadpisuje starej; zatwierdza ekspert przy zmianach o dużym wpływie (M) (2026-12-07: verified: `pipeline.promote` follows TRANSITIONS (no skip from candidate to current, no revival of superseded), a new version is a new row, the old one is kept and superseded; added: a version whose comparison marked records for a new check becomes current only by a user with the role `reviewer`; test `tests/test_ingest_pipeline.py`. Who holds the role is D-07)
 **W toku (ten PR):** `pipeline.ingest` i `pipeline.promote`, testy bazodanowe w CI.
- [x] F3-07 Impact Analysis dokumentów: zmienione sekcje → wymagania, komunikaty, zmienne, procesy w `knowledge/` (po znacznikach `[id §…]`, deterministycznie, bez LLM) → raport „do ponownego sprawdzenia” (M)
 **Zrobione (PR #62, zapis raportu w ten PR):** `sections.impact`, raport w `ops.jobs.result`.
- [~] F3-08 Powiadomienia o zmianach (kanał do ustalenia: issue w Git, Jira, e-mail), raport miesięczny po angielsku (zmiana względem `docs/PLAN.md` etap 2, wg reguły językowej z 2026-12-04) (S) (2026-12-08: monthly report done: `evplatform/ops/monthly.py`, Markdown or JSON, counts and keys only, `--record` stores it as `ops.jobs` `report.monthly`; tests `tests/test_ops_monthly.py`. Open: notifications, the channel is not decided)
- [~] F3-09 Orkiestracja: na start zaplanowane zadanie ECS (EventBridge Scheduler → RunTask) z tabelą jobów w bazie (SP-18); kolejka SQS z DLQ według wzorca infrastruktury (SNS i SQS są już używane) tylko gdy zajdzie potrzeba; Step Functions lub Temporal dopiero po ADR (M) (2026-12-08, local part: `evplatform/ops/runner.py`, one entry point for the scheduler: close interrupted jobs, source sync of due sources, impact analysis of new comparisons, queued audit runs within a budget, report of what waits for a person; steps isolated, advisory lock, `ops.jobs` row `ops.run`; tests `tests/test_ops_runner.py`. Open: EventBridge Scheduler and ECS task in phase 10)
 **Częściowo (2026-12-06):** zadanie `python -m evplatform.ingest.sync` (wiersz `ops.jobs` `source.sync` i `ops.source_sync_runs` na źródło; ustawia `sync_status`, `last_checked_at`, `last_successful_sync_at`; `--due` 24 h). Brak harmonogramu ECS (faza 10).
- [x] F3-12 (2026-12-07: migracja 0013, importer zapisuje `requirement_amendments` dla każdego znacznika errata w wymaganiu (14 wierszy, `change_type = 'unclassified'`, klasyfikuje człowiek, import jej nie nadpisuje) i `source_relations` `amends` w obrębie pakietu (16E→16, 201-E→201-P2, 201-E→201-P5); `ev_requirements` zwraca pole `errata`; `--verify` sprawdza liczbę; testy `tests/test_errata_import.py`. `requirement_relations` dalej puste (luka 5 w `docs/KNOWLEDGE-DB-MAPPING.md`)) Relacje errata → wymaganie (`source_relations`, `requirement_amendments`; SP-03): import z istniejących notatek o errata w `knowledge/` (G-010) (M)
- [x] F3-10 (2026-12-07: nieudany import kończy zadanie jako `failed` z błędem i nie zostawia częściowej wersji; przerwane zadania każdego typu zamyka następny przebieg synchronizacji; `queries.job_metrics` i `python -m evplatform.ingest.cli metrics`: zadania według typu i statusu, zawieszone, zmiany czekające na człowieka; test w `tests/test_ingest_pipeline.py`) Metryki: 100% jobów z terminalnym statusem, brak cichego pominięcia zmiany (kryterium ze spec 01 §9) (S)
 **Częściowo (2026-12-06):** zadanie synchronizacji zamyka przerwane przebiegi jako `failed`, a zmiana dokumentu daje `needs_human` (nie przesuwa `last_successful_sync_at`); brak metryk.
- [x] F3-11 (2026-12-06: `tests/test_mcp_security.py`: fetcher zwraca tylko hashe, indeks sekcji nie trzyma treści, nagłówki oczyszczone i ograniczone, dokument z poleceniami daje tylko wersję `candidate` bez treści w bazie, fragmenty dokumentów w `ev_cite` i `ev_check` oznaczone `untrusted_content`) Test odporności na prompt injection w pobranych dokumentach (treść jako dane, nie instrukcje) (S)

### Faza 4. Knowledge Engine (wyszukiwanie hybrydowe)

Cel z koncepcji §3. Kryterium: odpowiedzi z cytowaniem do źródła, wersji i lokalizatora; odmowa przy braku dowodu.

- [~] F4-01 Chunking po strukturze dokumentu (przypadek użycia, wymaganie FR, komunikat), a nie po liczbie znaków; lokalizator = sekcja zgodna z `ev_kb` (L) (2026-12-07: under D-03 the index holds no document text, so structure applies to our own records: requirements, messages, use cases and test cases are already one record each; skill files stay one record (a new kind would need a migration and would count twice in impact analysis), and a hit in a skill file now carries `section`, the heading path and line of its best matching section (`evplatform/knowledge/search.py`, tests in `tests/test_knowledge_search.py`). Recall does not change (the benchmark ranks records). Chunking document text stays out of scope while D-03 holds)
- [x] F4-02 (2026-12-07: zweryfikowane: tryby `metadata_only` / `locator_only` / `paraphrase`, `full_text_internal` odrzuca CHECK, sekcje trzymają lokalizator i hash; test, że schemat `source` nie ma kolumny na tekst, w `tests/test_mcp_security.py`) (D-03 rozstrzygnięte: tylko lokalizatory i parafrazy) Zakres przechowywanej treści zgodny z D-03 (pełny tekst, parafraza albo tylko lokalizator) (S)
- [~] F4-03 FTS w PostgreSQL (konfiguracja `simple` nie robi stemmingu: sprawdzić wpływ na PL i EN) oraz, jeśli benchmark F4-04 to uzasadni, pgvector (HNSW); parametry i `EXPLAIN ANALYZE` na danych testowych (M) (2026-12-07: measured in `evals/retrieval/RESULTS.md` with `python -m evplatform.knowledge.benchmark --configs`: on 26 questions `simple` recall@5 0.462, `english` 0.385, both 0.385; PostgreSQL has no Polish configuration; EXPLAIN ANALYZE about 0.7 ms per query over 1767 records, sequential scan. Wniosek: keep `simple`; misses come from matching record names, not stemming. pgvector waits for D-10)
- [~] F4-04 Benchmark na pytaniach PL i EN (nazwy pól i komunikatów) z **trzema ramionami** (P-B): obecny `ev_search`, PostgreSQL FTS, FTS + pgvector (modele embeddingowe do wyboru). Decyzja o pgvector na wyniku; wymaga D-10 dla części płatnej (M)
- [x] F4-05 (2026-12-07: filtr protokołu i wersji z ostrzeżeniem o mieszaniu (MVP-1), wydanie: baza trzyma jedno wydanie na wersję, inne wydanie daje pusty wynik z informacją; trafienia zmienione przez errata mają pole `errata`; testy w `tests/test_knowledge_search.py`) Wyszukiwanie strukturalne po wersji protokołu, wydaniu i errata, z blokadą mieszania niezgodnych wersji (1.6 / 2.0.1 / 2.1) (M)
- [~] F4-06 Retrieval łączony: wymagania, komunikaty, procesy, zmienne i skille; kolejność źródeł według klasy autorytetu (M) (2026-12-07: records the question names come first (topic, message or variable name, key), keys containing a question word join the candidates, a version named in the question is preferred without filtering, then the authority order; recall@5 on 26 draft questions 0.462 → 0.808, MRR 0.417 → 0.788, English only; `evals/retrieval/RESULTS.md`. Tuned on draft questions: to be confirmed with F4-08. Polish questions unchanged)
- [x] F4-07 (2026-12-07: `evplatform/knowledge/graph.py`, zapytanie rekurencyjne po `knowledge.entity_refs` bieżącego buildu, kierunek out/in/both, głębokość 1–4, filtr typów krawędzi, najwyżej 500 węzłów; narzędzie `ev_graph`; testy `tests/test_knowledge_graph.py`. Głębokość 4 od TransactionEvent: 274 węzły w ok. 0,02 s, więc Neo4j niepotrzebny. Wymagania nie mają jeszcze krawędzi do komunikatów (łączą się przez sekcje źródeł)) Graf relacji w PostgreSQL (rekurencyjne zapytania) z jawnymi typami relacji; Neo4j dopiero przy zmierzonej potrzebie (M)
- [~] F4-08 Zestaw 100 do 200 pytań referencyjnych zatwierdzonych przez eksperta (start: 104 pytania z pack-ev po weryfikacji faktów i `evals/`) z metrykami: poprawność, wersja, cytowanie, recall@k, MRR, nDCG (L) (2026-12-07: nDCG@5 added to `evplatform/knowledge/benchmark.py`; held-out draft set `evals/retrieval/questions-heldout.yaml` (24 questions written after the F4-06 tuning): database recall@5 0.708, MRR 0.660 against 0.500 and 0.431 without name ranking; `evals/retrieval/RESULTS.md`. Open: 100 to 200 questions approved by an expert, correctness, version and citation metrics on answers (need a model, D-10))
- [x] F4-09 Test pomyłki wersji (OCPP 1.6 / 2.0.1 / 2.1) i test „nie zmyślaj parametrów” (S) (2026-12-07: `tests/test_mvp_acceptance.py` on both backends adds: a data type asked in a version without it is `not_found` with no suggestion from that version; the TriggerReason values the base says 2.1 adds are in the 2.1 enum and absent from the 2.0.1 enum; an unknown type or variable gives nothing; in a trace a 2.1-only value is reported under 2.0.1 and accepted under 2.1, an invented value is reported in both (rule `type` without local schemas, `schema` with them))
- [x] F4-10 Cache zapytań z unieważnianiem po zmianie wersji źródła (S) (2026-12-07: `evplatform/knowledge/cache.py`, used by `ev_search` on the database: key = fingerprint of the current index build and of every source version with its status, plus the search arguments; any change gives a miss; `EV_SEARCH_CACHE=0` turns it off; tests `tests/test_query_cache.py`)

### Faza 5. Serwery MCP, orkiestrator, API i interfejs (po D-01, D-02)

Cel z koncepcji §4, §5, spec 03. Wszystko do odczytu.

**5A. Serwery MCP** (niezależne od D-02)
- [x] F5-00 Podział serwerów według uprawnień (SP-25): `ev-knowledge` (wiedza, procesy, urządzenia, roaming), `ev-system` (kod, CPMS, architektura, obserwowalność), `ev-audit` (zapisy w stanie platformy); domeny jako przestrzenie nazw narzędzi; lista narzędzi zależna od roli (S) (2026-12-08: `tools/ev_servers.py`: groups `ev-knowledge`, `ev-system` (`ev_system_*`), `ev-audit` (`ev_audit_*`); `--server` or `EV_KB_SERVER` publishes one group, default `all` as before; skill prompts only in `ev-knowledge`; with a tool policy (F5-08) the tool list holds only the allowed tools; spec 03 section 5 is checked against the groups; tests `tests/test_mcp_servers.py`. Separate deployments per group come with phase 10)
- [x] F5-01 (zrobione 2026-12-04 z plików, bez bazy: `ev_sources` i `ev_unavailable`; potem `ev_compare_versions`, `ev_document_changes`, `ev_related_requirements`; 2026-12-07: `ev_search` z `edition` i `errata` (applied / ignored) według SP-23, wynik podaje w `applied`, co zastosowano; tryb plikowy mówi, że nie filtruje wersji) Narzędzia wiedzy oparte na bazie: obecne `ev_search`, `ev_cite`, `ev_requirements` + nowe `ev_compare_spec_versions`, `ev_document_changes`, `ev_related_requirements`; parametry `edition` i `errata` (SP-23) (M)
- [~] F5-02 (zrobione 2026-12-04 dla procesów referencyjnych, z plików: `ev_process_coverage` i `ev_process_validate`; 2026-12-07: symulacja śladu na automacie z wariantów i diagram Mermaid `stateDiagram-v2` w `ev_process_automaton` (składnia sprawdzana testem struktury, nie parserem Mermaid; BPMN zostaje); zostają symulacja i diagramy oraz procesy firmy po schemacie z bazy; 2026-12-08: company processes from the database: `evplatform/process/automaton.py` gives the automaton, the Mermaid diagram and the trace simulation of a stored version, MCP `ev_process_automaton(process, trace?, version?)`, tests `tests/test_process_automaton.py`; open: BPMN) Narzędzia procesów: `ev_process` rozszerzony o walidację procesu, macierz pokrycia wymagań, symulację scenariusza na automacie skończonym z wariantów (jawne założenia), diagram Mermaid i BPMN walidowany składniowo (L)
- [ ] F5-03 Streamable HTTP przez prywatny ALB, tożsamość usługowa (mTLS lub OIDC); stdio tylko lokalnie; bezstanowość zgodna z aktualną specyfikacją MCP (F7) (M)
- [x] F5-04 Limity: top_k ≤ 30, rozmiar i tokeny odpowiedzi, timeout, rate limit, circuit breaker (S)
- [x] F5-05 (2026-12-07, weryfikacja: `tests/test_mvp_acceptance.py` (nazwy narzędzi bez sql, shell, http, fetch, write…; `readOnlyHint` na każdym), `tests/test_mcp_security.py` (brak klienta sieci i programów poza lokalnymi w kodzie osiągalnym), lista narzędzi w `tests/test_ev_kb_mcp.py`) Testy: lista narzędzi, adnotacje `readOnlyHint`, brak narzędzi zapisujących, brak `execute_sql`, shell, dowolnego HTTP (S)
- [x] F5-06 (2026-12-06: serwer HTTP budowany z `remote_server()` bez tych narzędzi; poza stdio oba odmawiają z `POLICY_BLOCKED`; testy w `tests/test_mcp_security.py`) Zachować `ev_confidential_check` i `ev_compare` tylko na stdio; testy, że nie są wystawione zdalnie (S)

**5B. Orkiestrator i API** (po D-02)
- [x] F5-06a (2026-12-06: pełne adnotacje na wszystkich narzędziach, `PLATFORM_WRITE_TOOLS` (pusta) jako jedyna dozwolona lista zapisów platformy, sesje bazy tylko do odczytu; test: brak klientów sieciowych, komend innych niż `git` i `pdftotext` oraz ustawień CPMS w kodzie osiągalnym z serwera) Adnotacje MCP (`readOnlyHint`, `destructiveHint`, `idempotentHint`) i rozdział zapisów platformy od zapisów do CPMS (SP-21); test: żadne narzędzie nie ma ścieżki do CPMS (S)
- [ ] F5-07 **Zastąpione przez F5-17:** mała pętla wywołań narzędzi bez frameworka (LangGraph nie jest wymagany; można do niego wrócić, jeśli przepływy się skomplikują). Pierwotnie: graf LangGraph według spec 03 §6 z poprawkami SP-26, SP-29: uwierzytelnienie, `ev_route` jako pierwsza klasyfikacja (LLM przy niskiej pewności), zakres z wersjami i errata, retrieval równoległy (tylko niezależne, tylko odczyt, reduktory), wybór narzędzi, walidacja deterministyczna, synteza, kontrola cytowań, zatwierdzenie człowieka, zapis przebiegu (L)
- [~] F5-07a **Wariant B (wybrany w D-01):** worker audytu jako zadanie asynchroniczne z checkpointami i zatwierdzeniem człowieka, bez czatu; uruchamiany z narzędzia `ev_create_audit` i ze strony raportów (L) (2026-12-08: `evplatform/audit/worker.py`: create, run, status, cancel, complete; queue and checkpoints in `audit.audit_runs` (migration 0017), claim with `SKIP LOCKED`, input by SHA-256, findings in batches, an interrupted run resumes without duplicates, ends in `awaiting_review`, completion only by a reviewer with no open finding; MCP `ev_audit_status` read only; tests `tests/test_audit_worker.py`. Open: `ev_create_audit` over MCP waits for the caller identity (F2-11, D-07), the reports page, audit types other than a message trace)
- [x] F5-08 Węzeł polityk zatwierdza każde wywołanie narzędzia; allowlista per rola i środowisko (M) (2026-12-08: `tools/ev_policy.py`: `EV_KB_POLICY` file with roles (allow, deny) and environments (deny), fnmatch patterns, fail closed for an undefined role or environment, invalid file stops the server; checked in `_enveloped` before every tool; refusal `denied` / `POLICY_BLOCKED`, logged as JSON without arguments; tests `tests/test_ev_policy.py`. Role from the file until F2-11 and D-07; 2026-12-08: the tool list a client sees is filtered by the policy (F5-00))
- [x] F5-09 (2026-12-07: `tools/ev_answer.py`, `ev_check(answer=true)`: zdanie normatywne bez znacznika daje UNTAGGED_CLAIM; zdania z „Wniosek” i „źródło nie określa” są zwolnione; testy `tests/test_ev_answer.py`. Kontrola jest leksykalna: nie ocenia, czy znacznik popiera zdanie) Walidator cytowań i twierdzeń: zdanie normatywne bez znacznika `[id §…]` jest odrzucane (wykorzystać logikę `ev_check`) (M)
- [~] F5-10 (2026-12-07: zdanie o konflikcie lub rozbieżności z mniej niż dwoma znacznikami daje CONFLICT_ONE_SIDE; przy dwóch cytatach wynik podaje poziom autorytetu każdego (`ev_kb.authority_of`, jedna mapa dla importera i narzędzi). Zostaje: kolejność poziomów autorytetu i sama mapa rejestr → poziom czekają na potwierdzenie właściciela; rozstrzygnięcia nie da się sprawdzić leksykalnie) Obsługa konfliktu źródeł: pokazać oba cytaty i hierarchię autorytetu, jak w `CLAUDE.md` (S)
- [~] F5-11 (2026-12-07: pierwsze zdanie musi nazwać dokument niedostępny, od którego zależy odpowiedź (UNAVAILABLE_NOT_FIRST); protokół bez wersji w tekście i w znacznikach daje ostrzeżenie VERSION_NOT_STATED. Zostaje: zakres, dowody i ograniczenia jako struktura odpowiedzi czatu, F5-18) Odpowiedź zawiera zakres, wersje standardów, dowody i ograniczenia; pierwsze zdanie informuje o zależności od normy NIEDOSTĘPNEJ (M)
- [ ] F5-12 (czat opcjonalny, F5-18) API FastAPI zgodne z F2-06, streaming, checkpointy w PostgreSQL (`PostgresSaver`) (L)
- [ ] F5-13 (w okrojonej formie: limity i koszty na użytkownika, bez routingu modeli) Routing modeli (tańszy do klasyfikacji, mocniejszy do syntezy), limity kosztów i koszty per przebieg (M)

**5C. Interfejs**
- [~] F5-14 Rozszerzyć obecną stronę (`tools/render_site.py`) o: Chat, Knowledge Updates (zmiany źródeł), Device Registry (po fazie 7); pozostałe widoki bez zmian (L) (2026-12-06: Knowledge Updates zrobione, widok renderowany przez serwer z bazy (`/site/views/aktualizacje`, `evplatform.ingest.queries.sync_overview` i `recent_changes`); strona z serwera ładuje widoki na żądanie (`/site/views/<id>`), plik statyczny bez zmian. Chat czeka na F5-17 i D-14, Device Registry na fazę 7)
- [~] F5-14a Nowe widoki korzystają z istniejących kategorii i rejestrów: filtr po domenach i fasetach taksonomii, pokrycie per domena, wskaźnik źródeł (`id`, wersja, data sprawdzenia), lista norm NIEDOSTĘPNYCH przy każdym wyniku audytu i procesu, odnośniki do skilli. Istniejące widoki bez zmian funkcjonalnych (S) (2026-12-07: source indicator fixed: the source view showed the document date as "retrieved"; it now shows the document date and the retrieval date of the registry apart (`ev_kb.Source.published`, `retrieved`); the Knowledge updates view already gives id, version and check date. Domain and facet filters, coverage per domain and unavailable norms per result apply to the audit and process views when they are built); 2026-12-08: dynamic views Company systems (components, endpoints, tables, inferred dependencies of the latest snapshot of each repository) and Audit runs (scope, status, findings by review status), rendered per request from the database, structure only; Company processes (versions, status, failed checks of the newest version); 2026-12-08: Company processes has a domain filter, coverage per taxonomy domain with links to the domain and its skills; Audit runs lists per run the documents the base cannot check (from coverage evidence and the reference process) and the skills of the protocol, and the comparison with the previous run
- [x] F5-15 Wskaźnik świeżości wiedzy („Knowledge synced”) liczony z `last_successful_sync_at`, nie atrapa z makiety koncepcji (S) (2026-12-06: `/site/api/status`; `last_successful_sync_at` zapisuje zadanie synchronizacji `python -m evplatform.ingest.sync`)
- [ ] F5-17 Adapter dostawcy modelu dla czatu: jeden wewnętrzny interfejs (czat z wywoływaniem narzędzi i strumieniowaniem); pierwszy adapter dla drogi wybranej w D-14 (brama Claude apps gateway z tokenem użytkownika, tożsamość usługi albo Bedrock; do ustalenia w Q-INF-4), kolejne dodawane osobno (np. protokół zgodny z OpenAI, który oferuje m.in. Gemini API); dostawca, model i klucz jako konfiguracja (SSM i Vault) per środowisko; bez skonfigurowanego dostawcy panel czatu jest ukryty, a reszta działa. Pętla wywołań narzędzi używa tych samych funkcji co serwer MCP (jedna implementacja) (L)
- [ ] F5-18 Panel czatu na stronie: zakres tylko wiedza (bez danych CPMS do czasu D-06), cytowanie źródeł z wyników narzędzi, kontrola twierdzeń normatywnych bez znacznika, informacja o zależności od źródła NIEDOSTĘPNEGO, limity na użytkownika, brak zapisu rozmów domyślnie (opcjonalny schemat `chat` z retencją), odporność na wstrzyknięcia w dokumentach (M)
- [~] F5-19 Przewodnik klientów MCP niezależny od dostawcy (`docs/MCP-CLIENTS.md`, dodany) i test z co najmniej dwoma różnymi klientami i modelami; każde narzędzie działa bez modelu po stronie platformy (S) (2026-12-08: `tests/test_mcp_clients.py`: the official MCP SDK over stdio and plain JSON-RPC over Streamable HTTP see the same tools and get the same results, no model on either side. Open: the part with different models, F5-20 and D-10)
- [ ] F5-20 Ewaluacja narzędzi na więcej niż jednym modelu (zestaw z F4-08 i `evals/`), wyniki zapisane per model; wymaga D-10 dla części płatnej (M)
- [x] F5-16 Makiety koncepcji (liczba dokumentów, kafle) traktować jako ilustrację; wartości w UI tylko z danych (S) (2026-12-07: `tests/test_site_values_from_data.py`: the figures of the start view equal counts from the repository and follow the data when it changes)

### Faza 6. Process Intelligence i Requirement Traceability

Cel z koncepcji §6 i §9.

- [~] F6-01 Biblioteka procesów firmy w modelu procesów (wersje `draft` → `review` → `approved` → `retired`), import z BPMN i Mermaid (L) (2026-12-07: `evplatform/process/library.py` over `process.processes` (`scope = 'company'`) and `process.process_versions`: import from Mermaid `stateDiagram-v2` or YAML in the shape of the reference processes (`definition.py`; composite states, choice, fork and join are refused with the line), the domain checked against `taxonomy.domains`, a new version never overwrites an older one, the same structure is UNCHANGED, `approved` only by the role `reviewer` and the earlier approved version becomes `retired`, `retired` is final; every reference process survives a Mermaid round trip; tests `tests/test_company_process.py`. Open: BPMN (needs the OMG specification in the registry), a UI and who holds `reviewer` (D-07)) (2026-12-08: dynamic site view Company processes: versions, status, owner and the failed checks of the newest version; approval through the UI waits for D-07)
- [x] F6-02 (2026-12-07: tabele z migracji 0005; migracja 0014: każde powiązanie ma `evidence.basis`, powiązanie z `basis = llm` może być tylko `proposed` albo `rejected`, `confirmed` i `rejected` wymagają `reviewed_at`; import zapisuje tylko `inferred`; testy `tests/test_link_and_scope_rules.py`) Tabele relacji: `process_requirement_links`, `process_component_links`, `requirement_component_links`, `requirement_test_links`; każdy link ma status `confirmed` / `inferred` / `proposed` / `rejected` i dowód. Linki wnioskowane przez LLM są tylko `proposed` (M)
- [x] F6-03 (2026-12-07: `tools/ev_process_fsm.py` i narzędzie `ev_process_automaton`: automat skończony z wariantów każdego procesu referencyjnego (stany, przejścia z wariantami, rozgałęzienia z cytowanymi warunkami, stany końcowe, jawne założenia), symulacja śladu kroków i diagram Mermaid; wszystkie 21 procesów dają spójny automat; testy `tests/test_ev_process_fsm.py`. 2026-12-07: comparison of a company process with a reference process step by step, `evplatform/process/compare.py` and MCP `ev_process_compare`: steps matched by id, name or messages; missing and extra steps and transitions, order conflicts, unreachable steps and steps without an end, reference steps with their source tags, a proposal for review) Procesy wzorcowe z `knowledge/processes/` jako punkt odniesienia; porównanie procesu firmy z wzorcem krok po kroku. Formalny automat skończony (stany, przejścia, warunki) wyprowadzony z kroków i wariantów, jako podstawa symulacji i generowania testów (SP-05) (L)
- [x] F6-04 (2026-12-07, weryfikacja: `ev_process_validate` daje pass / fail / unknown z dowodami, rozbieżność kierunku i kroki zależne od dokumentów niedostępnych to `unknown`, nic nie jest zatwierdzane; testy w `tests/test_ev_process_check.py`. Zostaje walidacja procesów firmy po F6-01) `validate_process`: wynik pass / fail / unknown z dowodami, bez automatycznego zatwierdzania; brak informacji w dokumentacji to `unknown`, nigdy dowód błędu (M) (2026-12-08: company processes: `evplatform/process/validate.py` checks a stored version (messages exist, one protocol version per path, requests without a named response, unavailable sources, steps without messages, structure), MCP `ev_process_validate(process, version?)`; tests `tests/test_process_validate.py`)
- [~] F6-05 Projektowanie nowego procesu (§6 koncepcji): wymagane protokoły, stany i przejścia, wyjątki, synchronizacja, skutki dla rozliczeń i CDR, diagram; elementy zależne od norm płatnych oznaczone NIEDOSTĘPNE (L) (2026-12-08: `evplatform/process/design.py`, MCP `ev_process_design(protocol, messages)`: steps with request and response, YAML ready to import as a draft, Mermaid diagram, validation, reference variants as branches and exceptions to consider, requirements by shared source tags, billing and CDR fields, UNAVAILABLE parts; tests `tests/test_process_design.py`. Open: synchronisation between parties and designs across several protocols) (2026-12-08: several protocols in one draft, one version each, ambiguous names listed; `handoffs` where the pair of parties changes, with reference processes linking both steps. Open: how the parties synchronise at a handoff is left to the designer, the base has no mapping between roles such as CSMS and CPO)
- [x] F6-06 Generowanie test cases dla procesu (normal flow, ładowarka offline, hub niedostępny, duplikat zdarzenia, opóźniony CDR, nieprawidłowy token, brak końcowego MeterValue, restart w trakcie transakcji) z odesłaniem do `201-P6` tam, gdzie istnieje przypadek OCA (M)
  — `tools/ev_process_tests.py`, MCP `ev_process_test_cases`: one case per variant, OCA links via cited FR ids. Scenarios are keyword candidates; `no_candidate_found` (e.g. duplicate event, missing final MeterValue, restart during transaction in every process) is reported, never filled in. Modelling those variants needs sources and is open.
- [x] F6-07 (2026-12-07: `tools/ev_trace.py` i narzędzie `ev_trace`: pięć gotowych pytań (wymagania bez testów OCA, bez kroku procesu referencyjnego, MUST bez żadnego z nich, wymagania z errata, wymagania zależne od dokumentu niedostępnego), filtr protokołu i tematu, przy każdym wymaganiu lista brakujących dowodów; powiązania wywnioskowane ze wspólnych znaczników; testy `tests/test_ev_trace.py`. Indeks testów OCA jest tylko dla OCPP 2.0.1) Pytania traceability („które wymagania OCPP 2.0.1 nie mają pokrycia w testach”) jako gotowe zapytania z wynikiem i listą braków dowodu (M)
- [~] F6-08 (2026-12-07: migracja 0014: wymaganie `internal` nie ma wersji protokołu; test, że każde wymaganie w `knowledge/requirements/` cytuje dokument z rejestru; zostaje miejsce na wymagania firmowe w Git, propozycja w `docs/KNOWLEDGE-DB-MAPPING.md`, decyzja z F6-01) Wymagania firmowe i projektowe (klasa „Designed Behavior”) przechowywane osobno od normatywnych, nigdy mieszane (zasada trzech rodzajów wiedzy z koncepcji §5) (S)

### Faza 7. Integracja z CPMS (tylko odczyt; po D-05, D-06, D-11)

Cel z koncepcji §4.3 do 4.5 i spec 01 §5.2, §7.

- [ ] F7-01 Połączenie sieciowe do CPMS: CPMS działa w tym samym koncie AWS i VPC, więc wystarczą reguły grup bezpieczeństwa do wewnętrznego ALB i usług (bez VPN i Direct Connect dla aplikacji; VPN FortiClient jest tylko dla ludzi). Test i rejestr ryzyk (S)
- [ ] F7-02 Konektor Git: GitHub, organizacja `circlek-global`; aplikacja GitHub tylko do odczytu (w organizacji istnieje już wzorzec aplikacji „reader”), webhook z podpisem, indeks po `commit SHA`, wykluczenie sekretów i plików binarnych (M)
- [ ] F7-03 Indeks kodu (Tree-sitter): symbole, definicje, referencje, graf wywołań; snapshot niezmienny i przypięty do SHA (L)
- [x] F7-04 Parsowanie OpenAPI, migracji bazy i konfiguracji do struktur ustandaryzowanych (M) (2026-12-07: `evplatform/system/`: `openapi.py` (OpenAPI 3.x and Swagger 2.0 → endpoints with parameters, request body, responses, security, schema names; only local `$ref`, an external one is a warning, never fetched), `sql_catalog.py` (migrations in order → tables, columns, keys, indexes, enums; INSERT/UPDATE/DELETE/COPY counted and skipped, values never read; an unknown statement is a warning), `config.py` (JSON, YAML, TOML, .env, .properties, INI → flat keys, values through the masker of F7-08 plus secret key suffixes and passwords in URLs and connection strings); synthetic tests, and the catalog of the platform's own migrations equals the database built from them (`tests/test_system_parsers.py`). Wiring to the servers is F7-05)
- [~] F7-05 Serwery `ev-code` i `ev-cpms`: katalog usług, definicje API, schemat bazy (tylko katalog, bez wartości rekordów), konfiguracja po redakcji sekretów; **bez SQL od modelu** (L) (2026-12-08: `evplatform/system/catalog.py` imports a repository at a commit into `architecture.*` (components, endpoints, tables; configuration redacted by the masker into `components.metadata`; secret files never opened; snapshot indexing → ready/failed, same commit UNCHANGED); `queries.py` and MCP `ev_system_catalog`, `ev_system_endpoints`, `ev_system_entities`, `ev_system_compare` read only from the database; tests `tests/test_system_catalog.py`. Open: Git connector F7-02, code symbols (Tree-sitter), a real CPMS repository)
- [~] F7-06 Wspólny model zdarzeń niezależny od formatu logów usług; korelacja: `chargePointId`, `evseId`, `transactionId`, `correlationId`, `messageId`, `sessionId`, CDR id (L) (2026-12-07: `evplatform/events/model.py`: one event for OCPP-J frames, JSON log records and text lines read with a pattern; ids pseudonymized by the F7-08 masker before an event exists; `correlate` joins by transaction, correlation, session and CDR id and a response with its request by station and message id, never by station alone; `reference_row` for `runtime.event_references`; synthetic tests `tests/test_event_model.py`. Writing since 2026-12-07: `evplatform/events/store.py` writes `runtime.log_sources` and `runtime.event_references` (pointers and pseudonyms, no line text, the same event twice is stored once) and `chain` follows a correlation id or transaction reference across rows that carry both. Open: adapters for the real log formats of the CPMS (F7-07, D-06); session and CDR ids have no column in the table)
- [ ] F7-06a Partycjonowanie `event_references` po miesiącu i retencja (02 §10), decyzja po poznaniu wolumenu logów (D-11) (S)
- [ ] F7-07 Serwer `ev-observability`: zapytania tylko do odczytu do OpenSearch w koncie Watch (rola między kontami) i do Prometheusa; własnego strumienia logów nie budujemy. Wyszukiwanie logów z redakcją, sekwencja komunikatów OCPP, wymiana OCPI, porównanie przepływu oczekiwanego z zaobserwowanym; limit zakresu czasu, dłuższe analizy jako job (L)
- [~] F7-08 Maskowanie PII, tokenów RFID, danych płatniczych i sekretów przed indeksowaniem, embeddingiem i wysłaniem do modelu; testy na danych syntetycznych (M) (2026-12-07: `evplatform/privacy/masking.py`: tokens and correlation ids get an HMAC-SHA-256 pseudonym per environment (no default key), secrets, payment data (Luhn, mod 97) and personal data are removed; by field name in structured data and by pattern in every string; the token fields are checked against the fields of type IdToken in `knowledge/`; tests on synthetic data `tests/test_masking.py`. Open: wiring to CPMS inputs (F7-05, F7-07), key in Vault or SSM, reversal for the auditor role (D-06))
- [~] F7-09 Serwer `ev-architecture`: mapa komponentów, profil komponentu, zakres wpływu zmiany, porównanie snapshotów (L) (2026-12-08: `evplatform/system/dependencies.py` infers `calls_api`, `references_table`, `shares_table` and `declares_dependency` at import with evidence, status `inferred`; MCP `ev_system_map`, `ev_system_component`, `ev_system_impact` (owners, direct with confidence, indirect up to 5 steps) and dependency changes in `ev_system_compare`, in the `ev-system` group; tests `tests/test_system_architecture.py`. Open: dependencies from code (F7-03), links to processes, requirements and tests (`ev_impact_scope`), a real CPMS repository)
- [ ] F7-10 Rejestr urządzeń i możliwości (po D-04): producent, model, firmware, capability ze statusem „deklarowane / certyfikowane / zaobserwowane”, każdy wpis ze źródłem (L)
- [ ] F7-11 Serwer `ev-roaming`: profil partnera, macierz endpointów OCPI, analiza wymiany (wersje 2.2.1 i 2.3.0 rozdzielone) (L)
- [ ] F7-12 Repozytorium konsumenta: drugi rejestr źródeł (dokumentacja producenta CPMS) i profil implementacji; próba `ev_compare` na prawdziwym projekcie (z `plan.md`, etap 6, wciąż otwarte) (M)

### Faza 8. CPMS Auditor

Cel z koncepcji §5 i spec 03 §7. Najpierw precyzja, potem pełność.

- [x] F8-01 Model findingu: `classification` (`confirmed_violation`, `potential_issue`, `design_risk`, `missing_evidence`, `improvement_opportunity`), `severity`, `confidence`, dowody (źródło normatywne, kod, API, log, konfiguracja, test) z lokalizatorem i hashem (M) (2026-12-07: `evplatform/audit/findings.py` and migration 0015 with the same rules: located and hashed evidence, a tag for normative evidence, `confirmed_violation` only with supporting evidence from a standard and from the system, status other than `open` only after a review whose latest decision matches; tests `tests/test_audit_findings.py`. The review workflow itself is F8-05)
- [x] F8-02 Reguły deterministyczne najpierw (schematy JSON OCA przez `schema_check`, sekwencje, pola wymagane); LLM tylko do wskazania miejsc i opisu, nigdy do samodzielnego stwierdzenia zgodności (L) (2026-12-07: `evplatform/audit/rules.py`, MCP `ev_check_trace`: frame, unknown action, required, type/enum, direction, unanswered, orphan response, sequence against process variants; official schemas replace required/type where a local copy and jsonschema exist; every finding is potential_issue/informational, a reviewer decides; no LLM in the path; tests `tests/test_audit_rules.py`)
- [~] F8-03 Pierwszy obszar audytu: cykl życia transakcji (idempotencja zdarzeń, duplikaty, retry, trwałość zdarzeń, offline, synchronizacja czasu, uzgadnianie CDR). To klasy ryzyka z koncepcji, nie twierdzenie, że system je ma (L) (2026-12-07: trace rules in `evplatform/audit/rules.py` for OCPP 2.0.1, sections checked in the text of 201-P2: `tx_event_type` [201-P2 Messages §1.60.1], `tx_id_reuse` [201-P2 E01.FR.08], `tx_seqno` completeness [201-P2 E §1.3.2], `tx_seqno_duplicate` [201-P2 E §1.3.2.1]; an identical repeated message is a retry; tests and two synthetic defects. OCPP 1.6 since 2026-12-07: `tx16_stop_id` [16 §6.49], a StopTransaction with a transactionId no StartTransaction.conf gave while one is open; the 1.6 text states no uniqueness of transactionId, so no reuse rule. Open: offline flag and queueing (needs the connection state, which a trace does not hold), retry timing (E13), CDR reconciliation (OCPI, phase 7), time synchronisation. OCPP 2.1 since 2026-12-07: the four 2.0.1 rules with sections checked in the text of 21-P2: [21-P2 Messages §1.84.1], [21-P2 E01.FR.08], [21-P2 E §1.3.2], [21-P2 E §1.3.2.1]; the synthetic evaluation has no 2.1 traces yet, the processes of the base list no 2.1 messages) (2026-12-08: retry timing E13 for 2.0.1 and 2.1, sections checked in both texts: `tx_retry_interval` [201-P2 E13.FR.03], `tx_retry_attempts` [201-P2 E13.FR.04], `tx_retry_missing` [201-P2 E13.FR.02], given the station's MessageAttempts and MessageAttemptInterval for TransactionEvent and frame times; an identical repeat of the last message of a transaction is now a retry and no longer a `tx_event_type` finding; synthetic defect `tx_retry_early`, precision and recall 1.0. Open: offline flag and queueing, CDR reconciliation, time synchronisation) (2026-12-08: offline flag from connection events in the trace, `tx_offline_flag` [201-P2 E04.FR.03] (E12.FR.02 points to it); clock synchronisation after BootNotification, `clock_sync` [201-P2 B01.FR.06], given the TimeSource with Heartbeat first and a tolerance from the caller (the source gives none); the same sections in 21-P2; synthetic defects `tx_offline_unflagged` and `clock_off`, precision and recall 1.0. Open: CDR reconciliation (OCPI, phase 7), queue order and dropping of Updated messages (E12.FR.04, E12.FR.05))
- [x] F8-04 `audit_requirement_coverage`: brak testu lub kodu to `missing_evidence`, a nie niezgodność (M) (2026-12-07: `evplatform/audit/coverage.py`: statuses covered, partial, missing, unknown, source_unavailable from the evidence given; no evidence gives `missing_evidence`, refuting evidence `potential_issue`, never `confirmed_violation`; tests `tests/test_audit_coverage_review.py`. Collecting evidence from code and logs comes with F7)
- [~] F8-05 Weryfikacja findingu przez eksperta (rola `reviewer`), zapis decyzji i uzasadnienia (M) (2026-12-07: `evplatform/audit/review.py`: only a user with the role `reviewer`, a rationale is required, the status follows the decision, migration 0015 enforces the same. CLI only; an MCP tool or a page for it waits for caller identity, D-07 and F2-11)
- [~] F8-06 Raport (JSON, Markdown, PDF) z zakresem, SHA snapshotu, wersjami standardów, dowodami i ograniczeniami; pierwszy audyt jednego komponentu w staging (L) (2026-12-07: `evplatform/audit/report.py`: JSON and Markdown from the database (scope, snapshots with commit SHA, protocol versions, coverage, findings with evidence references, review history, proposed tests, unavailable documents, limitations); read-only; tests `tests/test_audit_report.py`. Open: PDF and the first audit of a component in staging (phase 7)) (2026-12-08: PDF with reportlab, `--format pdf --out FILE`, the same content as Markdown, the same report gives the same bytes; without reportlab the command names the package. Open: the first audit of a component in staging)
- [~] F8-07 Generowanie testów regresyjnych dla findingów i propozycji poprawek jako propozycje; wykonanie zostaje po stronie człowieka i CI/CD (M) (2026-12-07: `evplatform/audit/regression.py`: one `proposed` row in `audit.audit_test_cases` per finding with the assertion, the observed frame (locator and hash), process test cases (F6-06) and linked OCA cases; nothing is run. Fix proposals for code are open: they need the code of the system under audit (phase 7))
- [x] F8-08 Metryki: precision findingów ważniejsza niż recall na starcie; mierzone fałszywe alarmy; zestaw defektów syntetycznych (M) (2026-12-07: `evplatform/audit/synthetic.py`: clean trace per process variant plus ten injected defects (three for transactions since F8-03); OCPP 2.0.1: 90 clean and 606 defective traces, OCPP 1.6: 14 and 89, zero false alarms, precision and recall 1.0; the test requires zero false alarms. The traces come from the base, so this measures rules against the base; real traces are open (phase 7). Reversal inside one step is not counted, the base gives no order there)
- [x] F8-09 Test bezpieczeństwa: brak ścieżki, która pozwala narzędziu zmodyfikować CPMS (M) (2026-12-07: `tests/test_no_write_path.py`: every published tool is called against a real database with ordinary and hostile arguments and the whole database (rows of every table, functions) must be unchanged; a new tool must be added to the call list; the audit code writes only to `audit` and imports no network client or subprocess; the site server is inside the scanned code. With `tests/test_mcp_security.py::TestNoPathToCpms` (annotations, network clients, programs, settings) and `docs/THREAT-MODEL.md` T3. Repeat when a CPMS connector (F7) exists)

### Faza 9. Ciągła zgodność

- [~] F9-01 Automatyczny impact analysis od zmiany standardu do procesów, komponentów i testów (M) (2026-12-07: `evplatform/knowledge/impact.py`, MCP `ev_impact`: from the latest ingest comparison or given locators to records citing the sections, records using them through references, processes, OCA test cases via requirement links; tests `tests/test_impact.py`. Components stay empty until phase 7 (the result says so); running it automatically after each ingest and notifying (F3-08) is open) (2026-12-08: after each ingest the job runner analyses every new comparison (`impact.record_pending`, `ops.jobs` `impact.analysis`) and the Knowledge updates view shows processes, requirements and OCA tests per change; notifications stay with F3-08)
- [~] F9-02 Okresowe audyty zaplanowanych komponentów, analiza regresji, powiadomienia o nowych ryzykach (M) (2026-12-07, local part: `evplatform/audit/compare.py`: two runs compared by finding signature (new, gone, staying, with earlier review decisions) and coverage changes; tests in `tests/test_audit_report.py`. Open: schedule (EventBridge, phase 10), components in scope (phase 7), notifications (F3-08)) (2026-12-08: the job runner compares each finished run with the previous run of the same scope (`evplatform/ops/risks.py`, `ops.jobs` `audit.regression`): new signatures and problems back after a rejection, shown in the Audit runs view and the New risks section of the monthly report; tests `tests/test_ops_risks.py`. Open: schedule, components in scope, notifications)
- [ ] F9-03 Integracja z Jirą i procesem developmentu; komentarze w Jirze tylko za zgodą (domyślnie wyłączone, `plan.md`) (M)
- [x] F9-04 Comiesięczny przegląd źródeł i `last_verified` starszych niż 12 miesięcy (S) (2026-12-07: `tools/freshness_review.py`: `last_verified` in `knowledge/` and `retrieved` of every registered source, stale or missing; Markdown or JSON, `--fail-on-stale`; tests `tests/test_freshness_review.py`. Scheduling it monthly (CI or a reminder) stays open)
- [~] F9-05 Regresja po zmianie modelu, promptu, parsera lub embeddingu (zestaw z F4-08) (S) (2026-12-07: retrieval part: `evals/retrieval/baseline.json` and a CI test on a database built from Git fail when recall@5, MRR or nDCG@5 of the files or database arm falls more than 0.02 below the baseline on the tuning or held-out set, or when a question found before is missed; `--check-baseline`, `--write-baseline`; `evals/retrieval/RESULTS.md`. Open: model, prompt and embedding (no model in retrieval today; answers need D-10))

### Faza 10. Wdrożenie na infrastrukturę EVNM (na końcu, po lokalnym MVP)

Wszystko, co wymaga środowiska AWS. Szkic prośby: `todo/infra-request-ev-intelligence.md`.

- [ ] F10-01 Odpowiedzi infrastruktury Q-INF-1 do Q-INF-6 i właściciela AIGW Q-AIGW-1 do 4
- [ ] F10-02 Jira (ARP) i PR do `evnm-infrastructure`: Terraform dla środowiska test (pliki `service-ev-intelligence-*.tf`, baza w `service_databases` z `vector`), checkov i tflint czyste (dawne F2-08)
- [ ] F10-03 Serwer jako usługa ECS za wewnętrznym ALB, pipeline obrazu do ECR i aktualizacji usługi (dawne F2-00, Q-INF-5)
- [ ] F10-04 Pobieranie źródeł z podsieci prywatnej: dozwolone hosty, test na rzeczywistych adresach (Q-INF-1)
- [ ] F10-05 Droga modelu dla czatu wybrana w D-14 i pierwszy adapter produkcyjny (Q-AIGW)
- [ ] F10-06 Role tylko do odczytu: konta Watch (OpenSearch, Prometheus) i aplikacja GitHub dla repozytoriów w zakresie
- [ ] F10-07 SSO (Okta) na ALB, jeśli zespół infrastruktury je włączy (Q-INF-3)
- [ ] F10-08 Testy dymne w teście, potem qa i prod; przegląd bezpieczeństwa i kopii zapasowych
## 5. Przekrojowe wymagania (sprawdzane w każdej fazie)

- [ ] **Zachowanie dorobku (sekcja 0a):** taksonomia, skille, rejestry źródeł z `id`, `niedostepne.yaml`, `poufne/`, procesy, akcje, komunikaty, zmienne i wymagania pozostają; zmiany tylko addytywne; bramka „bez ubytków” zielona
- [ ] **Źródła:** każdy nowy fakt ze znacznikiem i sprawdzoną sekcją; wpisy do `niedostepne.yaml` dla braków; odpowiedź zależna od takiej normy mówi o tym w pierwszym zdaniu
- [ ] **Licencje:** brak treści źródeł w interfejsie i odpowiedziach do czasu D-03; eMIP i inne źródła poufne tylko lokalnie
- [ ] **Tylko odczyt:** żaden komponent nie zapisuje do CPMS; narzędzia mutujące nie istnieją w tej wersji (zatwierdzenie człowieka dla każdej przyszłej operacji)
- [ ] **Bezpieczeństwo:** treść dokumentów, kodu i logów to dane niezaufane; sekrety nigdy w promptach, wynikach narzędzi i logach
- [ ] **Koszt:** płatne ewaluacje i embeddingi tylko po `--dry-run` i za zgodą
- [ ] **Testy i bramka:** `python3 tools/skill_check.py` i `tests/` zielone przed każdym PR; Conventional Commits po angielsku; `VERSION` i `CHANGELOG.md` liczy CI
- [ ] **Dokumentacja:** `docs/EV-KB.md`, `docs/EV-KB-MCP.md`, `docs/DEPLOY.md`, `docs/UZYCIE.md` zgodne ze stanem
- [ ] **Język (decyzja 2026-12-04, `CLAUDE.md`):** wszystko nowe powstaje po angielsku (UI, treść, komunikaty narzędzi, statusy, dokumentacja, testy, komentarze, commity). Istniejąca polska treść zostaje do etapów E2 do E6 (`todo/plan-english.md`, odłożone na koniec). Ten plan i specyfikacje robocze w `todo/` zostają po polsku jako historia; **nowe dokumenty (rewizja specyfikacji v1.0, ADR, API, schemat bazy) piszemy po angielsku**

## 6. Punkty decyzyjne i kryteria wyjścia

| Punkt | Kiedy | Kryterium |
|---|---|---|
| P1 | po D-01, D-02, D-03 | zakres platformy i licencje rozstrzygnięte |
| P2 | koniec fazy 2 | zatwierdzone kontrakty (API, baza, MCP), ADR zamknięte, IaC działa w dev |
| P3 | koniec fazy 4 | benchmark: poprawność, cytowanie i wersje na poziomie uzgodnionym z ekspertem, brak pomyłek wersji OCPP |
| P4 | koniec fazy 5 | agent odmawia przy braku dowodów; test bezpieczeństwa (prompt injection, obejście polityk) bez krytycznego obejścia |
| P5 | koniec fazy 7 | snapshot repozytorium, OpenAPI i schemat bazy dostępne dla agenta; żadnych ścieżek zapisu |
| P6 | koniec fazy 8 | pierwszy audyt jednego komponentu z dowodami zaakceptowany przez eksperta; mierzone fałszywe alarmy |

## 7. Ryzyka

| Ryzyko | Skutek | Środek |
|---|---|---|
| Licencje (CC BY-ND, eMIP, normy płatne) | spór prawny, wymuszone wycofanie treści | D-03 przed F4-01; bez treści źródeł do czasu decyzji |
| Dwie prawdy (Git i baza) | rozjazd wiedzy | S1: baza pochodna, test odtworzenia z Git (F2-10) |
| Fałszywe alarmy audytu | utrata zaufania | reguły deterministyczne, `unknown` zamiast `confirmed`, precision przed recall |
| Ekstrakcja wymagań przez LLM | zmyślone numery sekcji | status `candidate`, `ev_kb check`, przegląd eksperta |
| Wyciek danych CPMS do modelu | incydent bezpieczeństwa | D-06, maskowanie, brak surowych logów i repozytoriów w kontekście |
| Zbyt szeroki zakres | płytka treść | fazy 1 do 4 przed 7 i 8; MVP audytu jednego komponentu |
| Brak dostępu do źródeł (EUR-Lex, normy) | luki w audycie | NIEDOSTĘPNE, zgłoszenie człowiekowi, nie pamięć modelu |
| Zmiany specyfikacji MCP | niezgodność klientów | testy zgodności z aktualną specyfikacją, przypięte wersje SDK |

## 8. Najbliższe kroki

1. D-01, D-02, D-03 i D-13 rozstrzygnięte 2026-12-04 (wariant B, Claude przez MCP, tylko lokalizatory i parafrazy, Terraform w `evnm-infrastructure`). Następne decyzje: D-06 (dane CPMS i model), D-08 (wielodostępność), D-10 (płatne ewaluacje).
2. Człowiek dostarcza plik AFIR (G-004), odblokowuje fazę 1A.
3. Lokalnie najpierw (sekcja 2.6): migracje i importer bazy (F2-09, F2-10) z testami w CI na kontenerze pgvector, potem ingestion na lokalnych wzorcach (faza 3). Pytania Q-INF i wdrożenie na końcu (faza 10). Równolegle faza 1B (OCPP 2.1 i 1.6) i rewizja specyfikacji (F2-03).
4. Po P2 faza 3 (pobieranie, diff, impact po znacznikach), bo daje wartość bez LLM i wektorów.

## 9. Mapa pokrycia specyfikacji `todo/specs`

Każda sekcja specyfikacji v0.9 ma co najmniej jedną pozycję planu. „Zmiana” oznacza, że pozycja wynika z poprawki z sekcji 2.3.

| Specyfikacja | Sekcja | Pozycje planu |
|---|---|---|
| 01 | §1 cel i zakres, §2 decyzje | D-01, D-02, D-05, F2-01 |
| 01 | §3 architektura logiczna | F2-07, F2-08, F5-00 (zmiana: podział wg uprawnień) |
| 01 | §4 AWS i sieć | F2-08 (zmiana SP-17), F7-01 |
| 01 | §5.1 ingestion | F3-01…F3-12 (zmiany SP-01, SP-13, SP-14, SP-18) |
| 01 | §5.2 Git i architektura CPMS | F7-02…F7-04, F7-09 |
| 01 | §5.3 pytanie i audyt | F5-07, F5-07a, F8-* |
| 01 | §6 kontrakty API | F2-06 (zmiana SP-16) |
| 01 | §7 kontrakty integracyjne | F7-02, F7-05, F7-07, F7-08 |
| 01 | §8 bezpieczeństwo | F2-11, F2-13, F2-13a, F3-11 |
| 01 | §9 SLO | F2-14 (przegląd), F3-10; nowe pomiary w F2-12; RPO i RTO w D-11 |
| 01 | §10 ADR, §12 pytania otwarte | D-02, D-05, D-07, D-11, F2-01 |
| 01 | §11 kryteria akceptacji MVP | P2, P3, P4, P5, P6 |
| 02 | §2 schematy, §3 ERD, §5 DDL | F2-03 (SP-02…SP-12), F2-09, F2-10 |
| 02 | §4 konwencje | F2-03 (SP-07, SP-11) |
| 02 | §6 indeksy | F4-03, F4-04 |
| 02 | §7 wersjonowanie i lineage | F3-06, F3-12, F2-03 (SP-03) |
| 02 | §8 traceability | F6-02, F6-07 |
| 02 | §9 migracje | F2-09 |
| 02 | §10 retencja i prywatność | F7-08, D-06, D-11; partycjonowanie `event_references`: **brak pozycji, dodać po poznaniu wolumenu (D-11)** |
| 02 | §11 decyzje otwarte | D-08, F4-04 |
| 03 | §2 zasady MCP, §3 koperta, §5 walidacja | F2-05, F5-03…F5-06a (zmiany SP-21, SP-22, SP-28, SP-31) |
| 03 | §4.1 Knowledge | F5-01 |
| 03 | §4.2 Process | F5-02, F6-04 |
| 03 | §4.3 Code, §4.4 CPMS | F7-05 |
| 03 | §4.5 Observability | F7-06, F7-07 |
| 03 | §4.6 Device, §4.8 Roaming | F7-10, F7-11 |
| 03 | §4.7 Audit | F8-*, F5-07a |
| 03 | §4.9 Architecture | F7-09 |
| 03 | §6 LangGraph | F5-07 (tylko wariant C), F5-07a (wariant B) |
| 03 | §7 klasyfikacja findings | F8-01 |
| 03 | §8 bezpieczeństwo MCP i agentów | F2-11, F2-13, F5-03, F5-06 |
| 03 | §9 ewaluacja | F4-08, F4-09, F8-08, F9-05; schemat `eval` w F2-03 |
| 03 | §10 observability i koszty AI | F2-12, F2-13b, F5-13 |
| 03 | §11 plan wdrożenia MCP (MVP-A, B, C, P2) | fazy 5, 7, 8 (MVP-A = F5-01, F5-02; MVP-B = F7-02…F7-05; MVP-C = F7-07, F8-*) |
| 03 | §12 przykład kontraktu audytu | F8-03, F5-07a |
| 03 | §13 decyzje do zatwierdzenia | D-02, D-06, D-07, D-11 |