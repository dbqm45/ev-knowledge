# Model wiedzy ustrukturyzowanej: procesy, akcje, komunikaty, wymagania

Obok skilli (`skills/*/references/*.md`, proza z procedurami) baza ma kilka rodzajów plików YAML w `knowledge/`.
Zasilają widoki strony, narzędzia MCP i przeglądy (kod, Jira, Figma). Plan wdrożenia: `todo/plan.md`, uzasadnienie:
`todo/concept-extended.md`. Zasada źródeł z `CLAUDE.md` obowiązuje bez zmian: **nic z pamięci modelu**.

Bramki: `python3 tools/knowledge_check.py` (kształt i odwołania; uruchamia go `tools/skill_check.py`) oraz
`python3 tools/ev_kb.py check knowledge` (czy dokument jest w rejestrze i czy sekcja istnieje w jego tekście; obejmuje
pliki `.yaml`). Puste katalogi są poprawne. Pliki zaczynające się od `_` (szablony) są pomijane.

Gdzie każde pole trafia w bazie platformy (indeks pochodny z Git): `docs/KNOWLEDGE-DB-MAPPING.md`.

## Układ katalogów

| Plik | Co opisuje | Identyfikator |
|---|---|---|
| `knowledge/processes/<id>.yaml` | proces end-to-end: kroki, granice, warianty kolejności | `id` = nazwa pliku |
| `knowledge/actions/<id>.yaml` | akcja z katalogu (np. Reset), osobny wariant na protokół i wersję | `id` = nazwa pliku |
| `knowledge/messages/<protokół>/<Nazwa>.yaml` | komunikat protokołu | `<protokół>/<Nazwa>`, np. `ocpp-2.0.1/Reset` |
| `knowledge/requirements/<temat>.yaml` | sprawdzalne wymagania dla przeglądów | `<temat>.NN`, np. `authorization.01` |
| `knowledge/variables/<Komponent>/<Zmienna>.yaml` | zmienna konfiguracji z modelu urządzenia (np. `TxCtrlr.TxStartPoint`) | `<Komponent>.<Zmienna>` |
| `knowledge/tests/<protokół>.yaml` | indeks przypadków testowych OCA (generowany, G-021) | `id` przypadku, np. `TC_B_01_CS` |
| `knowledge/types/<protokół>/<Nazwa>.yaml` | typ danych pól komunikatów: enumeracja albo klasa (np. `ReasonEnumType`) | `<protokół>/<Nazwa>`, np. `ocpp-2.1/ReasonEnumType` |
| `knowledge/equipment/<id>.yaml` | urządzenie albo część stanowiska ładowania, powiązane z komponentem modelu urządzenia OCPP (G-059) | `id` = nazwa pliku |
| `knowledge/site-configurations/<id>.yaml` | konfiguracja stanowiska: topologia, urządzenia, uczestnicy, procesy (G-059) | `id` = nazwa pliku |

Odwołania między plikami (`messages` w kroku i w akcji, `expected_response`) wskazują identyfikator komunikatu, a `variables`
(w kroku, wariancie procesu i wariancie akcji) identyfikator zmiennej. Nieistniejący komunikat albo zmienna to błąd bramki.

## Reguła źródeł (dotyczy kroku, wariantu procesu, wariantu akcji, komunikatu i wymagania)

Każdy taki element ma co najmniej jedno z pól:
- `sources`: lista znaczników `"[ID §sekcja]"` z rejestru `sources/*.yaml`. Numer sekcji sprawdza `ev_kb check`
  w tekście dokumentu, a bramka sprawdza, że dokument jest w rejestrze (także gdy `ev_kb` nie widzi znacznika);
- `unavailable`: nazwy norm z `sources/niedostepne.yaml` (np. `"ISO 15118"`), gdy element zależy od normy,
  której treści nie mamy. Wpis musi pasować do tego pliku. To oznacza status `NIEDOSTĘPNE` w narzędziach i na stronie.
  Dla norm płatnych (`dostep: platna`) narzędzia i strona pokazują dodatkowo znacznik „norma płatna”, informację, że
  zakup nie jest planowany (decyzja właściciela z 2026-12-03, pole `decyzja_platne` w `sources/niedostepne.yaml`), oraz
  linki: do strony normy (`linki`) i do wydawcy (`wydawcy`). Link, którego nie udało się sprawdzić z naszej sieci
  (`sprawdzony: false`, np. iso.org odrzuca zapytania automatyczne), jest oznaczony jako niesprawdzony.

Opcjonalne `not_specified`: lista rzeczy, których źródło **nie określa**. Piszemy to wprost, zamiast zostawiać lukę.
Rekomendacje wyprowadzone z faktów nie wchodzą do tych plików. Trafiają do raportów z przeglądu jako **Wniosek**.

Rozbieżność między dokumentami (np. tekst wymagania a schemat JSON) opisujemy w polu tekstowym z obydwoma
znacznikami i rozstrzygnięciem (errata, enum w schemacie), a nie wybieramy po cichu jednego.

Dla schematów JSON w paczkach OCA (`201-P3` itp.) rejestr nie ma lokalizatora sekcji. Cytuj znacznik bez lokalizatora i
podaj plik w `schema_file` (np. `ResetResponse.json`).

## Pola wspólne

| Pole | Wartości |
|---|---|
| `title` | tekst |
| `confidence` | `official`, `verified`, `observed`, `hypothesis` (jak w taksonomii) |
| `last_verified` | data `RRRR-MM-DD` ostatniego sprawdzenia ze źródłem |

Nieznane pola są błędem (literówka nie przechodzi po cichu).

## Proces (`processes/`)

```yaml
id: ac-charging-rfid
title: ...
confidence: verified
last_verified: 2026-12-03
actors: [ev, evse, csms, driver]       # fasety actor z taxonomy.yaml + ev, evse, csms
steps:
  - id: authorize                      # kebab-case, unikalny w procesie
    name: Authorization
    boundary: evse-csms                # faseta boundary z taxonomy.yaml
    from: evse                         # opcjonalnie, do diagramu sekwencji
    to: csms
    protocols: [ocpp-2.0.1]            # opcjonalnie
    messages: [ocpp-2.0.1/Authorize]   # opcjonalnie; muszą istnieć
    description: ...                   # opcjonalnie
    sources: ["[201-P2 C01]"]          # albo unavailable
variants:                              # pierwszy jest domyślny
  - id: cable-first
    title: ...
    condition: "TxStartPoint: EVConnected"    # od czego zależy ta kolejność
    sequence: [plug-in, authorize]            # kolejność kroków w tym wariancie
    sources: ["[201-P2 E02]"]
```

**Uczestnicy.** Lista pochodzi z fasety `actor` w `taxonomy.yaml` plus `ev`, `evse` i `csms`. `evse` oznacza stację ładowania po stronie OCPP (Charging Station / Charge Point), `csms` oznacza CSMS (w OCPP 1.6 Central System).

**Warianty zamiast jednej sekwencji.** OCPP 2.0.1 opisuje dwie kolejności startu (kabel najpierw `[201-P2 E02]`,
token najpierw `[201-P2 E03]`), zależne od konfiguracji. Kolejność jest faktem, więc wariant też ma źródło. Każdy krok
musi wystąpić w co najmniej jednym wariancie.

**Granica (`boundary`)** pokazuje, czyja to komunikacja. Wartości w `taxonomy/taxonomy.yaml` (faseta `boundary`):
`user-backend` (kierowca prosi aplikację albo backend, np. o rezerwację), `ev-evse` (pojazd–stacja), `evse-local` (elektronika stacji), `evse-csms`, `csms-hub`, `cpo-emsp`, `payment`,
`regulatory`. Dzięki temu platforma nie przedstawia wszystkiego jako komunikacji CSMS.

## Akcja (`actions/`)

Pola: `id`, `title`, `category`, `confidence`, `last_verified`, `summary` (opcjonalne), `variants[]`.
`category` to jedna z 14 kategorii katalogu: `charging`, `authorization`, `remote-control`, `device-management`,
`availability`, `reservation`, `payments-tariffs`, `metering`, `smart-charging`, `firmware`,
`certificates-security`, `connectivity`, `roaming`, `error-handling`.

Wariant (jeden na protokół i wersję): `protocol` (np. `ocpp-2.0.1`), `version` (opcjonalnie), `messages[]`,
`trigger`, `preconditions[]`, `expected_behaviour`, `impact_on_session`, `failure_scenarios[]`, `dependencies[]`
oraz `sources` / `unavailable` / `not_specified`. Statusy odpowiedzi leżą w komunikacie, nie w akcji (jedno miejsce).

## Komunikat (`messages/<protokół>/<Nazwa>.yaml`)

`name` = nazwa pliku, `protocol` = nazwa katalogu, `role` (`request`, `response`, `notification`), `sender`,
`receiver` (uczestnicy), `expected_response` (identyfikator komunikatu), `statuses[]`, `fields[]` (`name`,
`required`, opcjonalnie `type`, `note`), `schema_file`, plus pola wspólne i reguła źródeł.

## Wymagania (`requirements/<temat>.yaml`)

`topic` = nazwa pliku, `requirements[]` z polami: `id` (`<temat>.NN`, unikalny w całej bazie), `text`, `kind`
(`must`, `should`, `may`, `undefined`), `artifacts` (`code`, `story`, `design`), `check_hint` (opcjonalnie: jak to
sprawdzić w artefakcie) i reguła źródeł.

**`text` jest parafrazą, nie cytatem.** Limit 400 znaków pilnuje tego mechanicznie. Dokumenty OCA i EVRF mają
licencję CC BY-ND, a narzędzie `ev_requirements` ma zwracać parafrazy i znaczniki, a nie fragmenty norm.
`kind` opisuje siłę wymagania w źródle (SHALL, SHOULD, MAY). `undefined` znaczy, że źródło siły nie określa.

## Zmienna konfiguracji (`variables/<Komponent>/<Zmienna>.yaml`)

`component` = nazwa katalogu, `name` = nazwa pliku (to `variableName` z modelu urządzenia), `required` (czy źródło
wymaga zmiennej; boolean), `mutability` (`readonly`, `readwrite`, `writeonly` albo `either`, gdy źródło zostawia wybór
implementacji), `datatype`, opcjonalnie `unit`, `values` (dla MemberList i OptionList), `aliases` (inne nazwy, pod którymi
zmienna występuje w źródle), `description` (parafraza) oraz reguła źródeł. Zmienne dodane errata mają w
`sources` znacznik errata (`[201-E §…]`).
Sekcję definicji zmiennej OCPP 2.x podajesz z kwalifikatorem obszaru: `[201-P2 Variables §2.7.4]` (rozdziały obszaru
komponentów i zmiennych liczą się od nowa, więc goły numer jest niejednoznaczny; `docs/EV-KB.md`). Tak samo typy:
`[201-P2 Enumerations §3.3]`, `[201-P2 Datatypes §2.10]`, a komunikaty `[201-P2 Messages §1.6]`.

Zmienna wyjaśnia, dlaczego proces ma warianty: kolejność komunikatów zależy od konfiguracji (np. `TxStartPoint`,
`TxStopPoint`), więc wariant procesu wskazuje w `variables` zmienne, od których zależy.

**Klucze konfiguracji OCPP 1.6.** OCPP 1.6 nie ma komponentów, tylko płaskie klucze (rozdział 9 specyfikacji, plus klucze dodane errata). Mają pseudo-komponent `OCPP16`, więc plik `knowledge/variables/OCPP16/<Klucz>.yaml` i identyfikator `OCPP16.<Klucz>`, a pola `protocol: ocpp-1.6` i `profile` (Core, LocalAuthListManagement, Reservation, SmartCharging) wskazują pochodzenie. `mutability: either` oznacza „R lub RW, wybór należy do implementacji”. Zmiany z errata (np. klucz nieobowiązkowy) są już w polach, a ich znaczniki w `sources`; klucze istniejące tylko dzięki errata mają wyłącznie znaczniki `16E`. Opis jest parafrazą (test pilnuje, że nie powtarza 8 kolejnych słów ze źródła).


## Typ danych (`types/<protokół>/<Nazwa>.yaml`)

`name` = nazwa pliku (nazwa typu ze specyfikacji i definicji w schemacie JSON), `protocol` = nazwa katalogu, `kind`
(`enum` albo `class`), `title`, opcjonalnie `description`, plus pola wspólne i reguła źródeł (sekcja rozdziału 2 albo 3
części 2 oraz schematy `201-P3` / `21-P3`). Enumeracja ma `values[]` z polami `value` i `note` (parafraza znaczenia
wartości), klasa ma `fields[]` w tym samym kształcie co komunikat (`name`, `required`, `type`, `note`). Wersje protokołu
są osobnymi plikami (np. `ocpp-2.0.1/ReasonEnumType` i `ocpp-2.1/ReasonEnumType`); różnice opisuje `description`.

Typ nie wymienia komunikatów, które go używają: narzędzia wyliczają to z pól. Pole `type` komunikatu albo klasy wskazuje
typ po nazwie (pierwsze słowo, np. `MeterValueType (0..*)` → `MeterValueType`) w tym samym protokole. `ev_type` zwraca
typ z listą `used_by` (komunikaty i klasy), a `ev_message` pole `types` z opisanymi typami swoich pól. W bazie rekord ma
rodzaj `data_type`, a odwołania z pól mają `ref_type = 'data_type'` (migracja 0011). `tools/schema_check.py` porównuje
wartości enumeracji, pola i pola wymagane z definicją o tej samej nazwie w lokalnych schematach. Typ, którego nie ma w
`knowledge/types/`, nie jest opisany: narzędzia mówią to wprost, zamiast uzupełniać z pamięci.

## Urządzenie stacji (`equipment/<id>.yaml`)

Katalog urządzeń i części stanowiska ładowania (G-059, `todo/plan-site-equipment.md` S1). `id` = nazwa pliku (kebab-case),
`title`, `ocpp_component` (fizyczny komponent modelu urządzenia OCPP z `[201-APP §3.2]` i `[21-APP §3.2]`, każdy opisany
najwyżej raz), `category` (grupowanie redakcyjne bazy: `station`, `evse-connector`, `power`, `metering`, `protection`,
`user-interface`, `cooling-environment`, `tamper`, `site-parking`, `general`; OCPP komponentów nie grupuje),
`protocols`, `description` (parafraza opisu z dodatku), `device_model_variables` (nazwy typowych zmiennych z tabeli
komponentu, bez typów atrybutów w nawiasach, z kluczem instancji w `[]`, gdy dodatek go podaje), opcjonalnie `variables`
(odwołania `Komponent.Zmienna` do opisanych plików `variables/` tego samego komponentu), plus pola wspólne i reguła
źródeł. Wszystkie zmienne komponentów są w OCPP opcjonalne, a lista komponentów nie jest zamknięta. `ev_equipment` zwraca
urządzenie z listą konfiguracji, które go używają; w bazie rekord ma rodzaj `equipment` (migracja 0019).

## Konfiguracja stanowiska (`site-configurations/<id>.yaml`)

Konfiguracje stanowiska ładowania (G-059, S2): topologie z `[201-P1 §8]`, numeracja EVSE i złączy z `[201-P1 §7]`,
terminal płatniczy z OCPP 2.1 (`[21-P2 C18]`, `[21-P2 C24]`). Pola: `id` (= nazwa pliku), `title`, `summary` (parafraza),
`topology` (etykieta kebab-case), `protocols`, `actors` (uczestnicy z taksonomii albo `ev`, `evse`, `csms`), `equipment`
(identyfikatory z `equipment/`), opcjonalnie `other_elements` (elementy spoza katalogu, np. lokalne proxy, EMS, terminal
płatniczy, opisane tekstem) i `processes` (identyfikatory z `processes/`), plus pola wspólne i reguła źródeł.
`ev_site_configuration` zwraca konfigurację z tytułami urządzeń i procesów; w bazie rekord `site_configuration` z
odwołaniami `equipment` i `process` (migracja 0019).

## Przypadki testowe OCA (`tests/<protokół>.yaml`)

Plik generuje `python3 tools/oca_tests.py build` z lokalnych kopii `201-P6` (nagłówki przypadków testowych), `201-P5`
(tabele profili certyfikacji, rozdział 4) i `201-E` (spis treści erraty); ręcznie się go nie edytuje, a
`python3 tools/oca_tests.py check` sprawdza, czy zgadza się z tekstami. Bez tekstów w `.cache/ev-kb` polecenie kończy się
`NO_TEXT` i kodem 0. Każdy przypadek ma `id` (`TC_<blok>_<NN>_CS` albo `_CSMS`), `name`, `system_under_test` (`evse`
albo `csms`, zgodny z przyrostkiem), `use_cases` i `requirements` (identyfikatory `X00.FR.NN` dokładnie tak, jak wymienia
je OCA, po scaleniu tokenów rozbitych przez PDF), opcjonalnie `requirements_note` (nagłówek bez identyfikatorów albo z
alternatywami `OR`), `profiles`, `errata` (znaczniki `[201-E §…]`) i `removed` (tylko z erratą). Kroki scenariuszy nie
są kopiowane. Nie jest wyciągane, czy przypadek jest w profilu obowiązkowy, czy warunkowy (układ kolumn w PDF jest
niejednoznaczny). Znacznik `[201-P6 TC_B_01_CS]` lokalizuje nagłówek przypadku w tekście.

Powiązanie wymaganie ↔ test (`ev_requirement_tests`, `ev_kb.py requirement-tests`) jest **wywnioskowane** (`inferred`):
wymaganie cytuje `[201-P2 X00.FR.NN]`, a OCA wymienia ten sam identyfikator w nagłówku przypadku. Status wymagania:
`tested`, `use_case_only` (są testy przypadku użycia, ale żaden nie wymienia jego identyfikatorów), `no_test` albo
`not_applicable` (wymaganie nie cytuje części 2 wersji z indeksem). Przypadki usunięte erratą nie są wiązane. Brak testu
to brak dowodu testowego, a nie zarzut wobec implementacji. W bazie przypadek ma rodzaj `test_case` (migracja 0012), a
import zapisuje powiązania do `process.requirement_test_links` ze statusem `inferred`; powiązań sprawdzonych przez
człowieka (`confirmed`, `rejected`) import nie zmienia. Narzędzia `ev_tests` i `ev_requirement_tests` czytają pliki.

## Profil implementacji (`ev_compare`, `tools/ev_profile.py`)
Profil opisuje system konsumenta i **nie należy do tej bazy**: leży w repozytorium projektu jako
`.ev-intelligence/profile.yaml` (szablon: `integrations/claude-code/profile.example.yaml`). Pola: `profile_version: 1`,
`system`, `protocols`, `topics` (temat → domyślny status), `requirements` (id → `status`, `evidence` jako lista
`plik:linia` lub numer zadania, `note`) i `deviations` (`requirement`, `reason`, `ticket`). Statusy: `implemented`,
`declared`, `not-compliant`, `unknown`. Pierwszeństwo: odstępstwo, wpis wymagania, domyślny status tematu, `unknown`.
`unknown` znaczy brak informacji, nie niezgodność. Nieznany klucz, temat, wymaganie albo status to błąd. Wynik to macierz
wymaganie × status według siły (`must`, `should`, `may`), lista `attention_must` i ostrzeżenia (np. `implemented` bez
`evidence`). Wymagania z `unavailable` niosą `notice` jak w pozostałych narzędziach.

**Poufność:** profil czyta wyłącznie lokalny serwer (stdio) z katalogu projektu (`EV_KB_PROJECT` zmienia katalog bazowy).
Serwer HTTP nie udostępnia `ev_compare`, ścieżka poza katalogiem projektu jest odrzucana, a plik ma do 200 KB.

## Kontrola ze schematami JSON (`tools/schema_check.py`)

Schematy JSON OCPP są poza repozytorium (CC BY-ND, rozmiar). Żeby je dodać lokalnie, pobierz paczkę z adresu w
`sources/oca-ocpp.yaml` (np. całą paczkę OCPP 2.0.1 albo 1.6) i wykonaj:

```bash
python3 tools/schema_check.py extract OCPP-2.0.1_all_files.zip     # SHA-256 pliku musi być w rejestrze źródeł
python3 tools/schema_check.py check
```

`extract` odmawia pliku, którego SHA-256 nie ma w `sources/*.yaml`, i zapisuje tylko pliki `.json` (także z archiwów
zagnieżdżonych) do `.cache/schemas/<sha>/`. `check` porównuje każdy plik `knowledge/messages/ocpp-1.6/` i
`knowledge/messages/ocpp-2.0.1/` ze schematem: zbiór pól, pola wymagane i lista `statuses` (musi być równa jednej z
enumeracji schematu). Sprawdza też, czy wartości `triggerReason`, `stoppedReason`, `chargingState` i `eventType`
użyte w tekstach `knowledge/` istnieją w enumeracjach (wyjątek: cytowane literówki ze źródła, lista
`QUOTED_SOURCE_TYPOS` w skrypcie). Komunikaty OCPI nie mają schematów JSON w rejestrze i są pomijane. Bez lokalnych
schematów kontrola jest pomijana, a `skill_check.py` uruchamia ją w każdym przebiegu.

## Czego bramki nie sprawdzają

- Czy zdanie w polu tekstowym wiernie oddaje sekcję. To nadal sprawdza autor, czytając fragment z `ev_kb cite`.
- Czy `kind` zgadza się z użytym w źródle słowem (SHALL/SHOULD). To też przegląd autora.
- Poprawności sekcji, gdy brak lokalnej kopii dokumentu (`NO_TEXT`). Kopie: `docs/EV-KB.md`, „Pliki źródłowe”.
