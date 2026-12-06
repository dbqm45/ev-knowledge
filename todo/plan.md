# Plan wdrożenia: dostosowanie aplikacji do `concept.md`

Podstawa: `todo/concept-extended.md`. Przyjęte są **zalecenia** z sekcji 10 tego dokumentu:

- kolejność: najpierw dane i MCP, potem strona;
- pierwszy proces: AC + RFID;
- asystent AI: Claude przez MCP, bez własnego czatu;
- profil implementacji i dokumentacja producenta CPMS: w repozytorium konsumenta;
- komentowanie w Jirze: domyślnie wyłączone, tylko za zgodą;
- przeglądy poufne: stdio, na serwer zdalny trafiają tylko terminy;
- ewaluacje na modelu: dopiero po `--dry-run` i za zgodą człowieka.

Zasady na cały plan (`CLAUDE.md`):
- Każdy fakt w danych ma źródło z `sources/*.yaml` i znacznik `[ID §…]`, a numer sekcji sprawdzamy w tekście dokumentu.
- Brak dostępu do źródła zgłaszamy człowiekowi, nie zastępujemy pamięcią modelu.
- Bramka przed oddaniem każdego etapu: `python3 tools/skill_check.py`.
- Commity: Conventional Commits po angielsku. `VERSION` i `CHANGELOG.md` nie edytujemy ręcznie.

Luki i rzeczy do uzupełnienia (brakujące źródła, nieopracowane sekcje) zapisujemy na bieżąco w `todo/plan-gaps.md`. Nie uzupełniamy ich z pamięci.

Legenda: `[ ]` do zrobienia, `[x]` zrobione. Etapy są sekwencyjne, o ile nie napisano inaczej.

---

## Etap 0. Korekty koncepcji i przygotowanie

- [x] Sprawdzić statusy odpowiedzi na `Reset` w schemacie `ResetResponse.json` z paczki OCA (SHA-256 paczki zgodny z rejestrem): `Accepted`, `Rejected`, `Scheduled`. Poprawić w `todo/concept.md` odpowiedź `Reboot` i przykład żądania (`type` bez zagnieżdżenia `chargingStation.reset`). Sekcja `[201-P2 §3.75]` (ResetStatusEnumType) potwierdzona w tekście PDF
- [x] Zaindeksowane kopie (2026-12-02, SHA-256 zgodne z rejestrem): OCPP 2.0.1 (8 PDF), OCPP 1.6 (4 PDF + whitepaper ed. 4), OCPP 2.1 (5 PDF), OCPI 2.2.1 i 2.3.0. Nieprzyjęte jako spoza rejestru: ocpp-s 1.6 (2 pliki), 2.1 część 1, 5 i 6. Sprawdzić, czy lokalne kopie dokumentów OCA są zaindeksowane (`.cache/ev-kb/`, `python3 tools/ev_kb.py index …`). Bez nich `ev_kb check` potwierdza tylko rejestr, a nie sekcje
- [x] Zastąpić w koncepcji źródło iTeh (IEC 63584) dokumentami OCA z `sources/oca-ocpp.yaml`
- [x] (wynik: `todo/etap0-zaleznosci-ac-rfid.md`; kluczowe: proces musi mieć warianty kolejności, kabel najpierw `[201-P2 E02]` i token najpierw `[201-P2 E03]`) Spisać, które kroki procesu AC + RFID zależą od norm z `sources/niedostepne.yaml` (ISO 15118, IEC 61851) i co o nich mówią dokumenty z rejestru (AFIR, OCPP 2.0.1 blok K)
- [x] (wszystkie potrzebne normy już są w `niedostepne.yaml`; do decyzji człowieka: czy kupić IEC 61851-1, patrz notatka) Zgłosić człowiekowi brakujące źródła, jeśli któregoś kroku nie da się oprzeć na rejestrze. Dopisać je do `niedostepne.yaml` (co, dlaczego, kto przywołuje, w których skillach)
- [x] Założyć gałąź roboczą `feat/knowledge-data-layer`. Stan wyjściowy `skill_check.py` zielony w `.venv` (Windows: `.\.venv\Scripts\python.exe`, poppler w `%LOCALAPPDATA%\poppler`, `PATH` i `PYTHONUTF8=1`)

## Etap 1. Schemat danych i bramka

Cel: pusty szkielet, który przechodzi `skill_check`.

- [x] Zaprojektować schemat pliku **procesu**: `id`, `title`, `actors`, `steps[]` (`id`, `name`, `boundary`, `protocols`, `messages`, `sources`, `unavailable`)
- [x] Zaprojektować schemat pliku **akcji**: `id`, `category` (14 kategorii z koncepcji §3), `variants[]` (`protocol`, `request`, `response_statuses`, warunki wstępne, wpływ na sesję, scenariusze błędów), każde pole ze znacznikiem
- [x] Zaprojektować schemat **komunikatu**: protokół, wersja, nazwa, kierunek, pola, statusy, oczekiwana odpowiedź
- [x] Zaprojektować schemat **wymagania**: `id`, parafraza (bez dosłownego cytatu), znacznik, rodzaj (MUST / SHOULD / niezdefiniowane), temat, rodzaj artefaktu (`code`, `story`, `design`)
- [x] Zdefiniować wartości `boundary`: `ev-evse`, `evse-local`, `evse-csms`, `csms-hub`, `cpo-emsp`, `payment`, `regulatory`
- [x] Dodać do `taxonomy/taxonomy.yaml` fasetę `boundary` (wersji taksonomii nie podnoszę, bo zmieniłaby skill ev-domain-expert) i wykonać `python3 tools/render_taxonomy.py`
- [x] Ustalić układ katalogów: `knowledge/processes/`, `knowledge/actions/`, `knowledge/messages/`, `knowledge/requirements/`
- [x] Zapisać decyzję o schemacie w `docs/` (nowy plik albo sekcja w `docs/SKILLS-WORKFLOW.md`)
- [x] Dodać do `tools/skill_check.py` kontrolę plików `knowledge/`: zgodność ze schematem, znaczniki w polach (`ev_kb check`), brak martwych odwołań do komunikatów i akcji, każdy `unavailable` wskazuje wpis w `niedostepne.yaml`
- [x] Testy bramki w `tests/` (przypadki poprawne i błędne)
- [x] `python3 tools/skill_check.py` przechodzi
- [x] Commit: `feat(knowledge): add process, action and message schemas`

## Etap 2. Pionowa próbka: AC + RFID

Cel: sprawdzić, czy model danych wystarcza, zanim powstanie reszta.

- [x] Opracować proces **AC Charging – RFID Authorization** ze źródeł z rejestru (kroki z koncepcji §2: podłączenie, autoryzacja, przygotowanie, start, pomiary, stop, rozliczenie)
- [x] Oznaczyć `boundary` przy każdym kroku. Kroki zależne od ISO 15118 i IEC 61851 dostają `unavailable`, bez treści z pamięci
- [x] Opracować karty akcji: `Reset`, `RemoteStart`, `RemoteStop` (OCPP 1.6 i 2.0.1, tam gdzie rejestr to pozwala)
- [x] (18 komunikatów; 1.6 tylko dla trzech akcji, bez procesu 1.6; pola i wymagane/opcjonalne zgodne ze schematami JSON OCA dla wszystkich 12 komunikatów 2.0.1) Opracować komunikaty użyte w procesie: `Authorize`, `TransactionEvent` (2.0.1), odpowiedniki 1.6
- [x] Przy każdym polu: źródło, sekcja sprawdzona w tekście, brak informacji zapisany wprost („źródło tego nie określa”)
- [x] (jedna: Reset 1.6, ogólny akapit vs opis Hard, w `actions/reset.yaml`) Opisać rozbieżności między dokumentami (tekst wymagania vs schemat) z obydwoma cytatami i rozstrzygnięciem
- [ ] (do decyzji: model nie ma pola na odesłania do `references/`; dodać w Etapie 3, jeśli narzędzia tego potrzebują) Odesłać dane do istniejących plików `references/` zamiast powielać ich treść
- [x] Przegląd człowieka (2026-12-03: treść zaakceptowana, braki zapisane w `todo/plan-gaps.md`): czy model oddaje to, co chcemy pokazać w panelu kroku
- [x] `python3 tools/skill_check.py` przechodzi
- [x] Commit: `feat(knowledge): add AC RFID process and Reset, RemoteStart, RemoteStop actions`
- [x] **Punkt decyzyjny:** model danych wystarcza, czy poprawiamy schemat przed kolejnymi etapami (model wystarczył; dodano tylko granicę `user-backend`)

## Etap 3. Narzędzia MCP

Cel: dostęp do nowych danych w Claude Code. Wszystkie narzędzia tylko do odczytu (`readOnlyHint: true`).

- [x] (nowy moduł `tools/ev_kb_model.py`, wywoływany z `tools/ev_kb.py` i z serwera MCP; dodatkowo narzędzie `ev_variable`) Rozszerzyć `tools/ev_kb.py` o ładowanie procesów, akcji, komunikatów i wymagań (rdzeń wspólny dla CLI i MCP)
- [x] `ev_process(id?, query?)`: kroki, granice, komunikaty, znaczniki, pola `unavailable`
- [x] `ev_action(name, protocol?, version?)`: karta akcji
- [x] `ev_message(protocol, name, version?)`: komunikat z polami i statusami
- [x] `ev_requirements(topic, artifact)`: sprawdzalne wymagania (parafrazy i znaczniki, bez dosłownych fragmentów norm)
- [x] Pole `unavailable` i status `NIEDOSTEPNE` w odpowiedziach, jeśli temat zależy od normy płatnej. Pole zawiera też znacznik płatności, `zakup: nie-planowany` i linki do wydawcy oraz strony normy z oznaczeniem, czy adres sprawdzono (dane już są w `sources/niedostepne.yaml`, a `ev_kb.unavailable_matches` je zwraca)
- [x] Zaktualizować instrukcje serwera (katalog narzędzi, limit 4096 znaków) i wersję wiedzy
- [x] Testy w `tests/test_ev_kb_mcp.py` (i `tests/test_ev_kb_model.py`): lista narzędzi, adnotacje, wyniki, ochrona ścieżek, brak narzędzi zapisujących
- [x] Sprawdzić, że `ev_requirements` nie zwraca dosłownych cytatów (licencje CC BY-ND)
- [x] Zaktualizować `docs/EV-KB.md`, `docs/EV-KB-MCP.md`, `integrations/claude-code/README.md`
- [x] `python3 tools/skill_check.py` i testy przechodzą
- [x] Commit: `feat(mcp): add process, action, message and requirements tools`

## Etap 4. Skill `ev-design-review` (kod, Jira, Figma)

Cel: przeglądy z Twoich scenariuszy. Skill zawiera procedurę, nie fakty.

- [x] Wpis w taksonomii i routing (`description`, `metadata.slowa`) tak, żeby `ev_route` kierował zadania „przejrzyj story / epik / ekran / kod” do nowego skilla
- [x] `skills/ev-design-review/SKILL.md`: kroki (rozpoznaj artefakt → wyciągnij twierdzenia → znajdź wymagania → zestaw → raport → `ev_check` na własnej odpowiedzi)
- [x] Statusy wyniku: zgodne, niezgodne, niedookreślone, luka, baza tego nie obejmuje, `NIEDOSTĘPNE`
- [x] Stały format raportu (tabela: artefakt, twierdzenie, status, wymaganie `[ID §…]`, **Wniosek**)
- [x] Referencja scenariusza **A (kod)**: czytanie kodu w projekcie, wynik z `plik:linia`
- [x] Referencja scenariusza **B (Jira)**: pobranie epika i story przez Atlassian MCP, ocena per story, luki (timeouty, brak łączności z CSMS, korekta CDR), pytania do autora. Komentarz w Jirze wyłączony domyślnie, tylko po wyraźnym potwierdzeniu
- [x] Referencja scenariusza **C (Figma)**: dane z Figma MCP, ceny i jednostki, statusy złączy, błędy, metody płatności, stany brzegowe. Reguły zależne od logiki zgłaszane jako „niedookreślone w projekcie”
- [x] Zasada poufności w skillu: do serwera MCP przekazujemy **same terminy** (nazwy komunikatów, statusów, tematy), nie treść stories, kodu ani Figmy
- [x] Wpisać tę zasadę także do `docs/DEPLOY.md` (ryzyko dla serwera zdalnego)
- [~] Scenariusze w `evals/` (dev i holdout): story z błędnym statusem OCPI, ekran bez ceny za kWh, kod bez obsługi `Rejected`, story zależne od ISO 15118. Holdout pisze agent bez dostępu do skilla (dev: gotowe; holdout i próba na prawdziwym epiku lub ekranie: do zrobienia)
- [x] `python3 tools/skill_check.py` przechodzi
- [x] Ręczna próba na prawdziwym epiku w Jirze i ekranie w Figmie (w sesji, bez płatnej ewaluacji)
- [ ] **Zgoda człowieka** na płatną ewaluację, potem `python3 tools/skill_eval.py --dry-run`, a dopiero po akceptacji kosztu właściwy przebieg
- [x] Commit: `feat(skills): add ev-design-review for code, Jira and Figma reviews`

## Etap 5. Strona: nowe widoki

Cel: widok z koncepcji jako domyślny, widok techniczny bez zmian pod przełącznikiem.

- [x] Rozszerzyć `tools/render_site.py` o wczytanie `knowledge/` (procesy, akcje, komunikaty)
- [x] Przełącznik trybów: **Explore** (domyślny), **Processes**, **Actions**, **Actors**, **Technical**
- [x] **Technical**: dotychczasowa przeglądarka (skill, plik, źródło, mapa pokrycia, normy niedostępne, wyszukiwanie) bez zmian funkcjonalnych
- [x] **Explore**: wyszukiwarka, kafle domen, popularne procesy (koncepcja §5)
- [x] **Processes**: diagram kroków (wykorzystać istniejący renderer `diagram-sekwencji`), oznaczenie granic
- [x] Panel kroku z zakładkami: Biznes · Przepływ · Komunikaty · Szczegóły techniczne · Źródła
- [x] **Actions**: katalog 14 kategorii i karta akcji
- [x] **Actors**: mapa uczestników z fasety `actor`, przełącznik perspektywy filtruje kroki i komunikaty
- [x] Kroki z `unavailable` pokazują status `NIEDOSTĘPNE`, znacznik „norma płatna”, informację „zakup nie planowany” i linki do wydawcy oraz strony normy (jak w widoku norm niedostępnych, który to już robi)
- [x] Znaczniki `[ID §…]` jako linki do widoku źródła; **tekstu dokumentów źródłowych nie wstawiamy do HTML** (CC BY-ND, eMIP poufny)
- [x] Zachować wersje językowe (PL/EN, `i18n/en/`): dodać tłumaczenia nowych nagłówków i etykiet
- [x] Zachować motyw jasny i ciemny
- [~] Testy generatora w `tests/`, ręczne sprawdzenie strony w przeglądarce (obie wersje językowe, oba motywy) (ręczne sprawdzenie w przeglądarce: do zrobienia)
- [x] Zaktualizować `docs/UZYCIE.md` (sekcja 7, przeglądarka wiedzy)
- [x] Commit: `feat(site): add process, action and actor views alongside the technical browser`

## Etap 6. Profil implementacji i porównanie (repozytorium konsumenta)

Cel: Compliance & Implementation Explorer bez mieszania poufnej wiedzy z bazą neutralną.

- [x] Zdefiniować format `.ev-intelligence/profile.yaml` w projekcie konsumenta: protokoły i wersje, deklarowane funkcje (np. Security Profile, Smart Charging), znane odstępstwa, odniesienia do kodu
- [x] Narzędzie `ev_compare` albo wariant skilla: zestawienie profilu z `ev_requirements`, macierz wymaganie × (deklarowane / zaimplementowane / niezgodne / nieznane)
- [x] Zasada poufności: profil czytany lokalnie (stdio), do serwera zdalnego nie trafia
- [ ] Format drugiego rejestru źródeł (dokumentacja producenta CPMS) w prywatnym repozytorium, zgodny z `sources/*.yaml`. Wykorzystać wzorzec `sources/poufne/` (poza tym repozytorium: czeka na projekt konsumenta)
- [x] Szablon profilu i opis w `integrations/claude-code/`
- [ ] Próba na jednym prawdziwym projekcie (poza tym repozytorium: czeka na projekt konsumenta)
- [ ] Raporty „AI Analysis & Knowledge Gaps” generowane w projekcie konsumenta, nie w bazie publicznej (poza tym repozytorium: czeka na projekt konsumenta)
- [x] Commit: `feat(mcp): add implementation profile comparison`

## Etap 7. Rozszerzanie katalogu

- [~] Kolejne akcje z 14 kategorii (kategorie z jawnie oznaczonymi lukami tam, gdzie źródła brak) (8 kategorii ma karty; sześć bez kart opisano jako lukę G-057)
- [~] Kolejne procesy (gotowe 2026-12-03: `reservation`, `smart-charging-central`, `firmware-update`, `roaming-registration`, `cdr-settlement`, `locations-sync`): DC z RFID (z luką EV–EVSE po stronie norm płatnych), Plug & Charge, rozliczenia, roaming
- [ ] Powtórzenie ewaluacji po zmianach (za zgodą, najpierw `--dry-run`)
- [x] Przegląd metadanych i dat: `last_verified`, `przeglad`

## Zamknięcie

- [x] Wszystkie bramki zielone: `python3 tools/skill_check.py`, testy w `tests/`
- [x] Dokumentacja zgodna ze stanem: `docs/EV-KB.md`, `docs/EV-KB-MCP.md`, `docs/UZYCIE.md`, `docs/DEPLOY.md`, `integrations/claude-code/README.md`
- [x] Wpisy odłożone (decyzje, hosty, źródła do przejrzenia) przeniesione do `docs/DO-ZROBIENIA.md`
- [x] Wersję i `CHANGELOG.md` liczy CI (`docs/RELEASING.md`), bez ręcznych zmian
