# Jak korzystać z EV Intelligence

Baza odpowiada na pytania o ładowanie pojazdów elektrycznych (OCPP, OCPI, OICP, CPMS/CSMS, taryfy i płatności, smart
charging, ISO 15118, AFIR, przepisy PL) i sprawdza story, projekty i kod pod kątem tych standardów. Każdy fakt ma
znacznik źródła oficjalnego.

## 1. Sposoby dostępu
| Sposób | Dla kogo | Jak |
|---|---|---|
| **Serwer MCP w Claude Code / Claude Desktop** (zalecany) | praca na swoim komputerze, także w repozytorium projektu w firmie | instalacja: [integrations/claude-code/README.md](../integrations/claude-code/README.md) |
| komendy skilli `/ev-intelligence:<skill>` | gdy chcesz wskazać konkretny obszar | dostępne po instalacji serwera MCP |
| wiersz poleceń `tools/ev_kb.py` | szybkie wyszukiwanie bez modelu, sprawdzanie znaczników | [docs/EV-KB.md](EV-KB.md) |
| konektor w claude.ai (przeglądarka, telefon) | dopiero po postawieniu serwera publicznego | [docs/DEPLOY.md](DEPLOY.md), [docs/EV-KB-MCP.md](EV-KB-MCP.md) |

Po instalacji MCP nie musisz nic wywoływać ręcznie: Claude widzi katalog skilli w instrukcjach serwera i sam sięga do
bazy (`ev_route` → `ev_skill` → `ev_search` / `ev_cite`). Fragment [CLAUDE-fragment.md](../integrations/claude-code/CLAUDE-fragment.md)
w `~/.claude/CLAUDE.md` sprawia, że robi to za każdym razem, zamiast odpowiadać z pamięci.

## 2. Tryby pracy

### Pytanie, gdy coś rozważasz
Pytasz zwykłym językiem. Najlepiej podać wersję protokołu, rolę (CPO, eMSP, hub) i kraj, bo od nich zależy odpowiedź.
```
Jak liczona jest cena sesji przy taryfie OCPI 2.3.0 z opłatą za kWh i za postój? Od czego zależy step_size?
Co dzieje się w OCPP 2.0.1, gdy kierowca odłączy kabel od auta w trakcie ładowania?
Jakie wymogi AFIR dotyczą płatności ad hoc na stacji 150 kW uruchomionej w 2025 r.?
Czym różni się autoryzacja przez aplikację od Plug & Charge?
```

### Przegląd story albo wymagań
Wklejasz story albo wskazujesz plik i prosisz o konkretny wynik:
```
/ev-intelligence:ev-product-designer Sprawdź to story pod kątem OCPI 2.3.0 i AFIR. Wypisz osobno:
niezgodności (ze źródłem), pominięte przypadki brzegowe, rzeczy, których źródła nie rozstrzygają.
<story>
```
Claude przechodzi procedurę i sekcję **Pułapki** skilla, czyli typowe przeoczenia ze źródłami.

### Przegląd kodu lub projektu
W repozytorium projektu:
```
/ev-intelligence:ev-ocpp-expert Przejrzyj obsługę TransactionEvent w src/ocpp/. Co jest niezgodne z OCPP 2.0.1,
co może nie działać po utracie łączności albo restarcie stacji, czego brakuje?
```
```
/ev-intelligence:ev-billing-tariff-expert Przejrzyj silnik wyceny w src/billing/ z taryfami OCPI 2.3.0:
pierwszeństwo elementów, step_size, min/max, przerwana sesja.
```
Kod czyta Claude w Twoim repozytorium; z bazy bierze tylko wiedzę o standardach. Treść Twojego kodu trafia do
Claude jak przy każdej pracy w Claude Code, więc stosujesz zasady firmy dotyczące narzędzi AI.

### Projekt nowego rozwiązania
```
/ev-intelligence:ev-cpms-architect Projektuję moduł połączeń OCPP-J dla 5000 stacji. Jakie wymagania
i pułapki muszę uwzględnić (identyfikacja stacji, ponowne łączenie, restart CSMS)?
```

Który skill do czego: tabela w [integrations/claude-code/README.md](../integrations/claude-code/README.md#jak-używać).
Bez komendy Claude wybiera skill sam; komenda przydaje się, gdy pytanie leży na granicy dwóch obszarów.

## 3. Jak czytać odpowiedź
| W odpowiedzi | Znaczy |
|---|---|
| `[OCPI230 §10.3.1]`, `[201-P2 E13]`, `[AFIR art. 5 ust. 4]` | fakt ze źródła: dokument z rejestru `sources/*.yaml` i sekcja, którą sprawdzono w tekście |
| **Wniosek** | rekomendacja wyprowadzona z faktów, nie cytat; decyzja należy do Ciebie |
| pierwsze zdanie: „zależy od normy …, której nie da się sprawdzić” | norma płatna albo niedostępna (np. ISO 15118, IEC 61851); dalsza część opiera się tylko na źródłach dostępnych |
| „baza tego nie obejmuje” / „źródło nie określa” | luka: nie ma tego w bazie albo standard tego nie definiuje (np. reguła biznesowa CPO) |

Sprawdzenie cytatu: poproś „pokaż fragment źródła dla [OCPI230 §10.3.1]” (narzędzie `ev_cite`) albo w terminalu
`python3 tools/ev_kb.py cite "[OCPI230 §10.3.1]"`. Fragment pojawi się tylko, gdy masz lokalną kopię dokumentu;
bez niej dostaniesz adres, wersję i licencję dokumentu.

Znaczniki w tekście, który sam piszesz (opis PR, dokument projektowy), sprawdzisz poleceniem „sprawdź znaczniki w tym
tekście” (`ev_check`) albo `python3 tools/ev_kb.py check plik.md`.

## 4. Dobre praktyki
- Podawaj wersję: OCPP 1.6 i 2.0.1 różnią się w wielu miejscach (np. koniec transakcji, nazwy zmiennych).
- Proś o podział na niezgodności, przypadki brzegowe i luki. Lista bez podziału łatwo miesza fakty z opiniami.
- Przy decyzji o pieniądzach, przepisach albo certyfikacji czytaj źródło ze znacznika, nie tylko odpowiedź.
  Ostatni niezależny pomiar (holdout) dał ok. 84% poprawnych odpowiedzi (`docs/evals/`).
- Gdy odpowiedź nie ma znaczników albo twierdzi coś bez źródła, poproś o źródło. Brak źródła znaczy, że to nie
  pochodzi z bazy.

## 5. Zakres
Obszary i ich skille: `taxonomy/TAXONOMY.md`. Tematy jeszcze bez skilla (RODO, NIS2, wybór lokalizacji, CHAdeMO i inne
złącza, IEC 63110/63119) albo bez źródła (OpenADR, EEBUS, IEEE 2030.5, SunSpec Modbus, M-Bus/DLMS: `sources/niedostepne.yaml`) i nieopracowane płatności (SCA, PCI DSS, polska ustawa o usługach płatniczych):
`docs/DO-ZROBIENIA.md`.

## 6. Aktualizacja
`git -C ~/ev-intelligence pull`, potem restart Claude Code. Wersję wiedzy serwer podaje w instrukcjach (`VERSION` i
commit), a zmiany opisuje `CHANGELOG.md`.

## 7. Przeglądarka wiedzy
Na serwerze zespołu ta sama przeglądarka jest pod głównym adresem aplikacji (MCP pod `/mcp`): opis w `docs/DEPLOY.md`, „Wdrożenie wewnętrzne”. Lokalnie: `site` (`site.cmd`, `site.sh`).

Jeden plik HTML do czytania offline, generowany z repozytorium, w układzie trzech paneli (jak notatki w Obsidianie, bez
instalowania czegokolwiek):

Najprościej, jednym poleceniem (generuje stronę i otwiera ją w przeglądarce): `site` w Windows (`site.cmd`), `./site.sh`
w Linuksie i macOS albo `python3 tools/open_site.py` (`--no-open` tylko generuje). Samo generowanie:

```bash
python3 tools/render_site.py
```

Wynik: `site/ev-intelligence.html` (katalog poza gitem). Otwierasz go w przeglądarce; po `git pull` generujesz od nowa.

- **Tryby (na górze lewego panelu):** **Explore** (domyślny: wyszukiwarka procesów, akcji i komunikatów, kategorie akcji,
  popularne procesy, domeny), **Processes**, **Actions**, **Actors** i **Technical** (dotychczasowa przeglądarka techniczna:
  strona startowa, mapa pokrycia, graf, skille, pliki, źródła, normy niedostępne, bez zmian funkcjonalnych).
- **Procesy** (z `knowledge/processes/`): warianty z diagramem sekwencji, granice komunikacji (pojazd–stacja, wewnątrz
  stacji, stacja–CSMS, CSMS–hub, CPO–eMSP, płatność, regulacje) i kroki z zakładkami Biznes · Przepływ · Komunikaty ·
  Szczegóły techniczne · Źródła. Czego źródło nie określa, jest pokazane w żółtym polu.
- **Akcje** (14 kategorii) z kartą na protokół i wersję, **komunikaty** (pola, statusy, kto wysyła) oraz **Actors**:
  wybór uczestnika pokazuje tylko jego kroki i komunikaty (perspektywa roli).
- **Mapa myśli:** zakładka „Mind map” na stronie procesu rysuje proces jako drzewo: warianty, kroki według granicy,
  komunikaty według protokołu (odpowiedź jest dołączona do żądania), zmienne konfiguracji według kontrolera, cytowane
  sekcje źródeł i normy niedostępne. Każdy węzeł pochodzi z danych procesu, nic nie jest generowane przez model.
  Kliknięcie rozwija węzeł i pokazuje panel z linkami do kroku, karty komunikatu, wariantu albo sekcji źródła.
- **Structurizr:** strona procesu ma przycisk „Download Structurizr DSL”, a `python3 tools/export_structurizr.py` zapisuje pliki
  `.dsl` w `site/structurizr/`. Każdy wariant to widok dynamiczny z numerowanymi krokami; źródła są w komentarzach, a kroki
  z normami niedostępnymi mają dopisek UNAVAILABLE. Plik otwierasz w Structurizr Lite albo on-premises w organizacji; nic
  nie jest wysyłane do usługi zewnętrznej. Kroki wewnątrz jednego uczestnika są komentarzem, nie strzałką.
- **Konfiguracje stacji** (menu „Site configurations”): lista konfiguracji z `knowledge/site-configurations/` i widok
  każdej z nich (opis, procesy, źródła, normy niedostępne). Pięć ma interaktywny rzut izometryczny: najechanie
  podświetla obiekt, kliknięcie obiektu albo wiersza listy w panelu otwiera wpis z katalogu sprzętu; zakładki
  przełączają konfiguracje. Strona procesu linkuje do konfiguracji, które go używają.
- **Procesy krok po kroku** (menu „Processes step by step”, link „Present step by step” na stronie procesu): wybierasz
  proces i scenariusz, a strzałki albo przyciski (Start, Next, Play; spacja to odtwarzanie) prowadzą przez kroki. Na
  schematycznej scenie świeci nadawca i odbiorca kroku, a panel pokazuje opis, komunikaty, zmienne, znaczniki źródeł,
  czego źródło nie określa i normy niedostępne. Kliknięcie roli na scenie pokazuje procesy z jej udziałem. Treść
  pochodzi wyłącznie z `knowledge/processes/`.
- **Ilustracje konfiguracji:** `python3 tools/ev_iso.py render all --out <katalog>` zapisuje izometryczne SVG pięciu
  wariantów w niebieskim stylu kreskowym strony (`--style fill` daje wcześniejszy szaro-pomarańczowy rysunek; `list`
  pokazuje warianty i konfiguracje z `knowledge/site-configurations/`, `check` sprawdza powiązania).
  Obiekt z wpisem w `knowledge/equipment/` ma atrybut `data-equipment`; obiekt bez wpisu (szafa mocy, dystrybutor,
  transformator, PV, EMS) ma etykietę „illustrative”.
  `python3 tools/ev_iso.py html --out <plik>` zapisuje stronę interaktywną (bez sieci): najechanie podświetla obiekt
  i wygasza resztę sceny, kliknięcie otwiera w panelu wpis z katalogu sprzętu (opis, zmienne, źródła, czego źródła nie
  określają) albo wyjaśnienie, dlaczego obiekt jest ilustracyjny; zakładki przełączają konfiguracje, a lista obiektów
  w panelu podświetla je na rysunku.
- **Normy niedostępne w krokach:** krok, akcja albo komunikat z polem `unavailable` ma status **NIEDOSTĘPNE**, znacznik
  „norma płatna”, informację „zakup nie jest planowany” oraz linki do wydawcy i strony normy (adres niesprawdzony ma
  adnotację). Znaczniki `[ID §…]` są linkami do widoku źródła; tekstu dokumentów nie wstawiamy do strony.
- **Lewy panel — kategorie:** domeny i poddomeny z taksonomii (czerwona liczba = poddomeny bez skilla), skille z plikami,
  źródła i normy niedostępne. Na telefonie panel zwija się pod przyciskiem „Kategorie i skille”.
- **Środek — notatka:** domena (opis, poddomeny z tematami, pliki z treścią), poddomena, skill, plik z treścią albo
  dokument źródłowy. Znaczniki `[ID §…]` i odwołania do plików są linkami.
- **Prawy panel — kontekst:** linki zwrotne (które pliki odsyłają do tej notatki), dokumenty źródłowe z liczbą cytowań,
  luki w kategorii.
- **Diagramy sekwencji** w plikach z treścią (np. `sesja-ocpp-ocpi.md` w skillu integracji): kroki z numerami, a przy
  każdej strzałce chipy źródeł prowadzące do dokumentu.
- **Motyw:** w górnym pasku jest przycisk **Ciemny/Jasny** (domyślnie według ustawień systemu); wybór zapamiętuje przeglądarka. Interfejs jest tylko po angielsku
  (decyzja właściciela, `todo/plan-english.md`). Treść plików (SKILL.md, references) i modelu w `knowledge/` jest jeszcze po polsku do czasu etapów E3 do E5 tego planu.
- **Warstwa angielska** (metadane wyświetlane na stronie) leży w `i18n/en/` (`taxonomy.yaml`, `skills.yaml`, `files.yaml`, `registers.yaml`). Pliki polskie
  są źródłem prawdy (bramka, serwer MCP, cytaty), a `i18n/en/` tłumaczy metadane do wyświetlania. Nowa domena, poddomena, skill, plik z treścią albo wpis w
  `sources/niedostepne.yaml` wymaga wpisu po angielsku, bo inaczej nie przejdzie test `tests/test_render_site.py`. Warstwa zniknie po etapie E4.
- **Mapa pokrycia, graf zależności i wyszukiwanie** w treści wszystkich skilli. Strona wymaga JavaScript (decyzja właściciela
  2026-12-06): widoki są w nieaktywnych elementach `<template>` i router wstawia je przy pierwszym wejściu.
- **Widoki z serwera (F5-14, F5-15):** strona serwowana przez serwer (`tools/run_app.py`, `tools/ev_kb_mcp.py --transport
  http`) zawiera tylko pierwszy ekran i wyszukiwarkę (ok. 0,5 MB zamiast 5,4 MB); pozostałe widoki przeglądarka pobiera z
  `/site/views/<id>` przy pierwszym wejściu, teksty plików skilli do wyszukiwania z `/site/api/texts`. Logowanie jest to
  samo co dla strony. Plik statyczny (`site`, `render_site.py`) nadal zawiera wszystkie widoki i działa bez serwera.
- **Knowledge updates** (lewy panel) i wskaźnik **Knowledge synced** w górnym pasku: stan synchronizacji źródeł
  (`source.sources`), ostatnie wczytania dokumentów (`ops.jobs`, `ingest.compare`) z liczbą dodanych, usuniętych,
  zmienionych i przenumerowanych sekcji oraz rekordami do ponownego sprawdzenia. Dane pochodzą z bazy platformy
  (`EV_DB_URL`, tylko odczyt); wskaźnik liczy się z `last_successful_sync_at`, które ustawia zadanie
  `python -m evplatform.ingest.sync` (opis w `docs/PLATFORM-DB.md`), a żółty kolor oznacza źródła z błędem, ze zmianą
  czekającą na człowieka albo bez udanej synchronizacji. Źródła dostarczane ręcznie nie wchodzą do wskaźnika. Bez bazy widok i wskaźnik mówią „no database”, w pliku statycznym wskaźnika nie ma. Tekstu
  dokumentów nie pokazujemy (decyzja D-03). Panel czatu pojawi się dopiero ze skonfigurowanym dostawcą modelu (F5-17,
  D-14), rejestr urządzeń po fazie 7.

Przeglądarka tylko pokazuje treść: niczego nie zapisuje, a zmiany robisz jak dotąd, przez pliki i bramkę. Teksty
dokumentów źródłowych (`.cache/`) do niej nie trafiają ze względu na licencje (m.in. CC BY-ND, eMIP poufny), więc plik
można trzymać lokalnie, ale nie należy go publikować bez sprawdzenia licencji.
