# Jak dostosować aplikację do `concept.md`

Stan: propozycja do decyzji, nic nie zostało zmienione w kodzie. Stan repozytorium sprawdzony 2026-12-02.

## 1. Punkt wyjścia

Co już mamy (`docs/EV-KB.md`, `docs/EV-KB-MCP.md`, `integrations/claude-code/README.md`, `tools/render_site.py`):

| Element | Stan |
|---|---|
| Wiedza | 13 skilli `ev-*` z plikami `references/*.md`; fakty ze znacznikami `[ID §sekcja]`. Katalog `knowledge/` jest prawie pusty (szablon `vendor-quirks`) |
| Rejestr źródeł | `sources/*.yaml` (URL, SHA-256, licencja) i `sources/niedostepne.yaml` (m.in. ISO 15118, IEC 61851, IEC 62196) |
| Bramki | `tools/ev_kb.py check` sprawdza, czy dokument jest w rejestrze i czy sekcja istnieje w tekście |
| MCP | `ev-intelligence`: `ev_route`, `ev_skill`, `ev_search`, `ev_cite`, `ev_check`, `ev_confidential_check`; skille jako prompty `/ev-intelligence:<skill>` |
| Strona | `site/ev-intelligence.html`, jeden plik offline, **tylko do czytania**: mapa pokrycia taksonomii, skill, plik, źródło, normy niedostępne, wyszukiwanie. Ma już renderer diagramów sekwencji (blok `diagram-sekwencji`) |
| Taksonomia | `taxonomy/taxonomy.yaml` z fasetami `actor`, `lifecycle`, `layer`, `knowledge_type`, `source_class`, `confidence` |

Co jest w koncepcji, a czego nie ma:

| Z koncepcji | Luka |
|---|---|
| Charging Process Explorer (§2) | Nie ma procesów jako danych. Przepływy są prozą w skillach, a pięć diagramów sekwencji jest rozsianych po plikach |
| Action & Use Case Explorer (§3) | Nie ma katalogu akcji (Reset, RemoteStart…). Informacja jest w tabelach w `references/` (np. `dzialania-zdalne.md`), bez wspólnej struktury |
| Perspektywy EV/EVSE/CPO/eMSP… (§1) | Faseta `actor` istnieje w taksonomii, ale nie służy do filtrowania widoków |
| Granice protokołów (§2, „ważne”) | Nie są modelowane |
| Compliance & Implementation Explorer (§1.6, kat. 06–07) | Brak warstwy „co implementuje nasz system”. Baza zawiera tylko normę |
| Asystent AI (§1.5) | Jest przez MCP w Claude Code. Własnego asystenta w stronie nie ma |

**Wniosek:** nie przebudowujemy aplikacji. Dodajemy **jedną warstwę ustrukturyzowanych danych** (procesy, akcje,
komunikaty, wymagania) między skillami a widokami. Ta sama warstwa zasila trzy kanały: stronę, MCP/skille i przeglądy
(kod, Jira, Figma). Dzięki temu strona i MCP nie rozjeżdżają się, bo czytają te same pliki.

## 2. Warstwa danych

Nowe pliki w `knowledge/` (dziś prawie pusty), po jednym na proces i na akcję. Każde pole z faktem ma znacznik
`[ID §…]` i podlega tej samej bramce `ev_kb check`. Kształt wzorowany na `ChargingUseCase` z koncepcji (§7), ale z
dwoma dodatkami, których koncepcja nie ma: `boundary` i `unavailable`.

```yaml
# knowledge/processes/dc-rfid.yaml (szkic)
id: dc-charging-rfid
title: DC charging z autoryzacją RFID
actors: [ev, evse, csms, cpo, emsp]
steps:
  - id: authorize
    name: Authorization
    boundary: evse-csms            # ev-evse | evse-local | evse-csms | csms-hub | cpo-emsp | payment | regulatory
    protocols: [ocpp-1.6, ocpp-2.0.1]
    messages: [ocpp-201/Authorize, ocpp-201/TransactionEvent]
    sources: ["[201-P2 §…]"]       # numer sekcji sprawdza się w tekście, nie z pamięci
    unavailable: []                # np. [iso-15118] gdy krok zależy od normy z niedostepne.yaml
  - id: ev-evse-handshake
    boundary: ev-evse
    unavailable: [iso-15118, iec-61851]
```

```yaml
# knowledge/actions/reset.yaml (szkic)
id: reset
category: device-management
variants:
  - protocol: ocpp-2.0.1
    request: Reset
    response_statuses: [Accepted, Rejected, Scheduled]   # sprawdzone w [201-P2 §3.75]
    preconditions / impact_on_session / failure_scenarios: ...   # pola z koncepcji, każde ze znacznikiem
```

Zasady:
- **Granica (`boundary`)** realizuje wymóg z koncepcji: platforma pokazuje, że krok EV↔EVSE to nie komunikat CPMS.
- **`unavailable`** realizuje zasadę źródeł z `CLAUDE.md`: kroki zależne od ISO 15118 i IEC 61851 pokazują status
  `NIEDOSTĘPNE` zamiast treści z pamięci.
- Pola nieznane źródłu zapisujemy wprost („źródło tego nie określa”), a nie zostawiamy puste.
- Pola z koncepcji o **implementacji** (np. „która usługa CPMS obsługuje żądanie”) nie trafiają do tego repozytorium.
  Patrz sekcja 6.
- Tekst skilli zostaje. Dane strukturalne mają odsyłać do plików `references/`, a nie je powielać.
- Nowa bramka w `skill_check.py`: schemat plików, znaczniki w polach, brak martwych odwołań do komunikatów i akcji.
  Zmiana `taxonomy.yaml` (nowe fasety) wymaga potem `render_taxonomy.py`.

## 3. Strona: nowe widoki, zachowany tryb techniczny

Obecny widok techniczny (skill, plik, źródło, mapa pokrycia) zostaje, ale wchodzi pod przełącznik trybu. Domyślny
staje się widok z koncepcji.

| Tryb | Co pokazuje | Czym jest dziś |
|---|---|---|
| **Explore** (domyślny) | strona główna jak w koncepcji §5: wyszukiwarka, kafle domen, popularne procesy | nowy |
| **Processes** | diagram kroków, kliknięcie otwiera panel kroku | nowy; renderer sekwencji już istnieje |
| **Actions** | katalog 14 kategorii z koncepcji §3, karta akcji | nowy |
| **Actors** | mapa uczestników i relacji (faseta `actor`), przełącznik perspektywy filtruje kroki i komunikaty | nowy |
| **Technical** | dotychczasowa przeglądarka: skille, pliki, rejestr źródeł, mapa pokrycia, normy niedostępne | obecny, bez zmian |

Panel kroku ma zakładki zamiast jednej długiej kolumny: **Biznes · Przepływ · Komunikaty · Szczegóły techniczne ·
Źródła**. „Szczegóły techniczne” to to, co dziś jest w plikach `references/` (pola, statusy, timeouty), w tym
dosłowne znaczniki jako linki do widoku źródła. Dzięki temu techniczny podgląd zostaje, ale w kontekście kroku, a nie
jako osobny katalog plików. Widok „Technical” zostaje jako wejście dla autora treści.

Ograniczenia, które zostają:
- strona nadal generowana statycznie (`render_site.py`), bez backendu i bez edycji;
- teksty dokumentów źródłowych **nie** trafiają do HTML (CC BY-ND, eMIP poufny). Cytat w panelu to znacznik i link,
  a nie przeklejona sekcja;
- „Compliance & Implementation Explorer” nie wchodzi do wspólnej strony (powód w sekcji 6).

## 4. MCP i skille: nowe narzędzia

Rozszerzamy `ev-intelligence` o narzędzia tylko do odczytu, zgodne z istniejącym stylem (`readOnlyHint`, wynik JSON).

| Narzędzie | Zwraca |
|---|---|
| `ev_process(id?, query?)` | proces: kroki, granice, komunikaty, znaczniki, pola `unavailable` |
| `ev_action(name, protocol?, version?)` | kartę akcji: żądanie, odpowiedzi, warunki wstępne, wpływ na sesję, scenariusze błędów |
| `ev_message(protocol, name, version?)` | komunikat: kierunek, pola, statusy, oczekiwana odpowiedź (to, co dziś trzeba wyciągać z `references/`) |
| `ev_requirements(topic, artifact)` | lista **sprawdzalnych wymagań** dla danego tematu i rodzaju artefaktu (`code`, `story`, `design`): identyfikator, krótka parafraza, znacznik, rodzaj (MUST/SHOULD/niezdefiniowane) |

`ev_requirements` jest kluczowy dla przeglądów: zamienia wiedzę w checklistę, którą model zestawia z artefaktem.
Zwraca parafrazy i znaczniki, a nie dosłowne fragmenty norm, więc nie narusza licencji CC BY-ND.

Plus **jeden nowy skill orkiestrujący**, `ev-design-review` (taksonomia: `ev-product-designer` już obsługuje story i
ekrany, ale nie umie wejść w Jira ani Figmę). Skill nie zawiera faktów. Zawiera **procedurę**:

1. rozpoznaj rodzaj artefaktu i wyciągnij z niego twierdzenia: przepływy, komunikaty, statusy, ceny, role;
2. dla każdego twierdzenia znajdź akcję/proces (`ev_route`, `ev_action`, `ev_process`) i wymagania (`ev_requirements`);
3. zestaw: zgodne / niezgodne / niedookreślone / **baza tego nie obejmuje** / **NIEDOSTĘPNE** (norma płatna);
4. wynik w stałym formacie (sekcja 5), z `[ID §…]` przy każdej niezgodności i słowem **Wniosek** przy rekomendacji;
5. na końcu `ev_check` na własnej odpowiedzi, żeby nie wypuścić znacznika bez pokrycia.

Wymaga to oczywiście nowych scenariuszy w `evals/` (np. „story z błędnym statusem OCPI”, „ekran bez ceny za kWh”).
Przebiegi ewaluacji na modelu są płatne, więc tylko za Twoją zgodą (`CLAUDE.md`, najpierw `--dry-run`).

## 5. Trzy scenariusze, o które pytasz

Wspólna zasada: **`ev-intelligence` dostarcza wiedzę i checklisty, a artefakty (kod, Jira, Figma) pobiera sesja
Claude innymi serwerami MCP.** Nie dodajemy do naszego serwera integracji z Jira ani Figmą. Serwer zostaje tylko do
odczytu, bez cudzych poświadczeń i bez ruchu wychodzącego. Serwery Atlassian i Figma są już dostępne w Twojej
konfiguracji Claude Code.

### A. Zgodność funkcjonalności z dokumentacją (kod)

```
Sprawdź obsługę zdalnego startu w src/ocpp/ pod kątem zgodności z OCPP 2.0.1 i naszą bazą wiedzy
```
1. Claude czyta kod w projekcie (zwykłe narzędzia), a `ev_route` wskazuje `ev-ocpp-expert`.
2. `ev_action("RequestStartTransaction", "ocpp-2.0.1")` i `ev_requirements("remote-start", "code")` dają checklistę.
3. Raport: wymaganie → miejsce w kodzie (`plik:linia`) → status → znacznik. Przykład wiersza: „brak obsługi odpowiedzi
   `Rejected` w `RemoteStartHandler.java:88`, wymaganie `[201-P2 …]`”.

To już dziś częściowo działa (`docs/UZYCIE.md`, „Przegląd kodu”). Zmiana polega na tym, że checklista jest
ustrukturyzowana, a nie wyciągana ze skilli przez model za każdym razem.

### B. Epik/story z Jiry: czy projekt jest poprawny

```
Przejrzyj epik EVNM-1234 pod kątem zgodności z protokołami i AFIR
```
1. Atlassian MCP (`getJiraIssue`, `searchJiraIssuesUsingJql` dla dzieci epika) pobiera epik, story, kryteria
   akceptacji i komentarze.
2. `ev-design-review` wyciąga twierdzenia: „stacja odrzuca token → pokazujemy komunikat X”, „cena liczona po
   zakończeniu sesji”, „płatność kartą bez rejestracji”.
3. Każde twierdzenie jest zestawiane z wymaganiami. Wynik per story: niezgodności, luki (czego nie opisano: timeouty,
   brak łączności z CSMS, korekta CDR), pytania do autora.
4. Opcjonalnie, **za Twoją zgodą**, komentarz w Jirze (`addOrEditJiraIssueComment`). Domyślnie raport zostaje w sesji,
   bo komentarz publikuje treść w zewnętrznym systemie.

### C. Weryfikacja projektu w Figmie

```
Sprawdź ekran ładowania w Figmie <URL> pod kątem AFIR i statusów OCPI
```
1. Figma MCP (`get_design_context`, `get_metadata`, `get_screenshot`) daje strukturę i teksty ekranów, w tym stany.
2. `ev-design-review` wyciąga: wyświetlane ceny i jednostki, nazwy statusów złączy, komunikaty błędów, metody płatności,
   obecność stanów brzegowych (brak łączności, odrzucona autoryzacja, przerwana sesja).
3. Zestawienie z `ev_requirements(…, "design")`: czy jest cena za kWh i opłaty dodatkowe przed startem, czy statusy
   mapują się na enum protokołu (np. OCPI), czy każdy błąd z katalogu ma ekran.
4. **Ograniczenie:** Figma pokazuje to, co zaprojektowano, a nie zachowanie. Reguły zależne od logiki (np. kiedy
   pokazać cenę) skill zgłasza jako „niedookreślone w projekcie”, a nie jako niezgodność.

Format wyniku wspólny dla A, B i C:

| ID | Artefakt (miejsce) | Twierdzenie | Status | Wymaganie `[ID §…]` | Wniosek |
|---|---|---|---|---|---|
| 1 | story EVNM-1235 / AC 3 | „Stacja odrzuca token → ekran X” | niezgodne | `[…]` | … |
| 2 | ekran „Sesja” | brak stanu offline | luka | — | … |
| 3 | story EVNM-1236 | zależy od ISO 15118 | NIEDOSTĘPNE | norma płatna | zgłosić człowiekowi |

## 6. Compliance & Implementation: porównanie ze „swoim” systemem

Koncepcja chce porównywać standard, dokumentację producenta CPMS i implementację naszego systemu. Ta wiedza jest
**poufna i należy do projektu klienta**, a repozytorium `ev-intelligence` jest bazą neutralną (decyzja z `docs/PLAN.md`:
wiedza produktowa nigdy nie miesza się z normą).

**Wniosek:** warstwa implementacji żyje w repozytorium konsumenta, a nie w tym.
- Plik profilu `.ev-intelligence/profile.yaml` w projekcie: jakie protokoły i wersje wspieramy, jakie funkcje
  deklarujemy (np. Security Profile 2, Smart Charging), znane odstępstwa i odniesienia do kodu.
- Nowe narzędzie `ev_compare(profile)` albo wariant skilla porównuje profil z `ev_requirements` i zwraca macierz:
  wymaganie × (deklarowane / zaimplementowane / niezgodne / nieznane).
- Dokumentacja producenta CPMS (kategoria 06) trafia do prywatnego repozytorium klienta z własnym rejestrem w tym samym
  formacie `sources/*.yaml`. Serwer MCP potrafi już obsługiwać drugi katalog (wzorzec `sources/poufne/`).
- Wyniki „AI Analysis & Knowledge Gaps” (kat. 09) to raporty generowane w tym samym projekcie, a nie część bazy
  publicznej.

## 7. Poufność przy przeglądach

Treść Jiry, Figmy i kodu klienta jest poufna. Dwa kanały MCP mają różne ryzyko:

- **stdio (lokalnie):** treść artefaktu nie opuszcza komputera, bo serwer jest procesem lokalnym i działa tylko na
  bazie wiedzy. To zalecany tryb dla przeglądów.
- **serwer zdalny (HTTPS):** `ev_check(text)` i `ev_requirements` przyjmują tekst od klienta. Przy przeglądach nie
  wolno wysyłać tam treści stories, kodu ani zrzutów z Figmy. Skill ma przekazywać do serwera **same terminy**
  (nazwy komunikatów, statusów, tematy), a porównanie robić po stronie modelu w sesji. Przy serwerze zdalnym trzeba
  to wpisać do skilla i do `docs/DEPLOY.md`.

`ev_confidential_check` (eMIP) zostaje bez zmian. Otwarte pytanie o ryzyko licencyjne jest już w
`docs/DO-ZROBIENIA.md`.

## 8. Co poprawić w samej koncepcji (zgodnie z zasadą „nic z pamięci”)

Znalezione przy zestawieniu `concept.md` z bazą:

1. **Reset (§3):** koncepcja podaje odpowiedzi `Accepted`, `Rejected` lub `Reboot`. Nasza baza ma dla OCPP 2.0.1
   `Accepted`, `Rejected`, `Scheduled` `[201-P2 §3.75]` (`dzialania-zdalne.md`, linia 90). `Reboot` to nie status odpowiedzi.
   Przed przeniesieniem przykładu trzeba sprawdzić w tekście specyfikacji.
2. **ISO 15118, IEC 61851 (§2, §3, §6):** koncepcja traktuje je jak źródła, z których platforma pokaże kroki EV↔EVSE.
   Obie normy są w `sources/niedostepne.yaml` (płatne). Kroki „Charging preparation” i granica EV–EVSE mogą pokazać
   tylko to, co przywołują dokumenty z rejestru (AFIR, OCPP 2.0.1 blok K), z oznaczeniem `NIEDOSTĘPNE`.
3. **Źródło „OCPP 2.0.1 – Functional Blocks” (§6)** wskazuje na stronę iTeh (IEC 63584). To źródło wtórne. Oficjalne
   są dokumenty OCA z `sources/oca-ocpp.yaml`. Do rejestru trafia dokument właściciela standardu, a nie ten link.
4. **Metadane (§4):** `status: verified` i `last_verified` w koncepcji nakładają się na pola, które mamy
   (`confidence`, `source_class`, rejestr z datą pobrania i SHA-256). Zostajemy przy własnym schemacie, żeby nie
   mieć dwóch systemów prawdy.
5. **AI Assistant (§1.5, §5) jako część strony:** własny czat w przeglądarce wymaga modelu po stronie serwera (klucz
   API, koszt, zasady poufności). Dziś asystentem jest Claude podłączony przez MCP. Patrz decyzje poniżej.
6. **MVP z koncepcji (DC + RFID):** zależy najmocniej od norm niedostępnych (IEC 61851-23, ISO 15118). Rozsądniejszy
   pierwszy proces: **AC + RFID** albo DC z jawnie oznaczoną luką po stronie EV–EVSE. Koncepcja sama wspomina oba warianty.

## 9. Etapy

Kolejność dopasowana do etapów 1–7 z koncepcji (§8), ale zaczynamy od danych i MCP, bo to one dają wartość w
przeglądach, a strona jest widokiem tych samych danych.

| # | Zakres | Rezultat |
|---|---|---|
| 1 | Schemat `process`, `action`, `message`, bramka w `skill_check.py`, rozszerzenie `taxonomy.yaml` o `boundary` | pusty szkielet, który przechodzi `skill_check` |
| 2 | Jeden proces (AC + RFID) i 3 akcje (Reset, RemoteStart, RemoteStop) ze znacznikami z rejestru | pierwsza wertykalna próbka; test, czy model danych wystarcza |
| 3 | Narzędzia MCP `ev_process`, `ev_action`, `ev_message`, `ev_requirements` + testy w `tests/test_ev_kb_mcp.py` | dostęp do danych w Claude Code |
| 4 | Skill `ev-design-review` + scenariusze w `evals/` (kod, Jira, Figma) | przeglądy A, B, C; ewaluacja za zgodą |
| 5 | Strona: tryb Explore/Processes/Actions/Actors, zakładki panelu kroku; „Technical” bez zmian | nowy `render_site.py` |
| 6 | Profil implementacji i `ev_compare` (w repozytorium konsumenta) | Compliance Explorer |
| 7 | Rozszerzanie katalogu akcji (14 kategorii), kolejne procesy (DC, Plug & Charge, rozliczenia) | pokrycie |

Krok 4 można przesunąć przed 3, jeśli chcesz najszybciej sprawdzić scenariusze Jira i Figma. Wtedy skill korzysta
z tego, co jest dziś (`ev_search`, `ev_skill`), a `ev_requirements` wchodzi później jako ulepszenie.

## 10. Decyzje do podjęcia

1. **Kolejność:** najpierw dane i MCP (zalecane) czy najpierw strona?
2. **Pierwszy proces:** AC + RFID (zalecane, mniej zależny od norm płatnych) czy DC + RFID z luką EV–EVSE?
3. **Asystent AI w stronie:** zostajemy przy Claude przez MCP (zalecane, zero kosztu serwera), czy budujemy własny
   czat (klucz API, koszt, hosting, poufność)?
4. **Gdzie żyje profil implementacji i dokumentacja producenta CPMS:** w repozytorium konsumenta (zalecane) czy w
   osobnym prywatnym repozytorium bazy?
5. **Komentowanie w Jirze z poziomu przeglądu:** domyślnie wyłączone (zalecane) czy włączone po potwierdzeniu?
6. **Tryb przeglądów poufnych:** wymusić stdio dla przeglądów, a serwer zdalny zostawić do pytań ogólnych (zalecane)?
7. **Ewaluacje nowego skilla na modelu:** zgoda na płatne przebiegi dopiero po `--dry-run` i po kroku 4.
