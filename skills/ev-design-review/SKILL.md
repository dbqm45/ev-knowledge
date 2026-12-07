---
name: ev-design-review
description: Użyj do przeglądu kodu, story, epika z Jiry albo ekranu z Figmy pod kątem zgodności z OCPP, OCPI i bazą wiedzy — wymagania, niezgodności, luki.
metadata:
  przeglad: "2027-03-03"
  katalog: "Użyj, gdy trzeba sprawdzić gotowy artefakt względem bazy wiedzy EV: kod w repozytorium projektu (obsługa komunikatów i statusów OCPP i OCPI), story albo epik z Jiry (numer zadania, kryteria akceptacji), ekran lub makietę z Figmy (cena, statusy złączy, błędy, metody płatności, stany brzegowe), opis PR albo specyfikację funkcji. Skill wyciąga z artefaktu twierdzenia, dobiera wymagania i przepływy z narzędzi ev_requirements, ev_process, ev_action i ev_message, zestawia je i podaje raport ze statusami zgodne, niezgodne, niedookreślone, luka, baza tego nie obejmuje albo NIEDOSTĘPNE; każda niezgodność ma znacznik źródła. Do serwera MCP przekazuje same terminy, nie treść artefaktu. Nie do wyjaśniania protokołu bez artefaktu do przejrzenia (ev-ocpp-expert, ev-ocpi-roaming-expert), projektowania wymagań produktu od zera (ev-product-designer), liczenia cen (ev-billing-tariff-expert), oceny przepisów i kar (ev-compliance-expert), analizy logów stacji (ev-evse-diagnostics-expert) ani architektury integracji (ev-integration-architect)."
  slowa: "przegląd, przeglądu, przejrzyj, sprawdź zgodność, zgodność z OCPP, zgodność z OCPI, review, code review, przegląd kodu, przegląd story, przegląd epika, story, epik, epic, Jira, zadanie Jira, numer zadania, kryteria akceptacji, acceptance criteria, Figma, ekran, makieta, mockup, projekt ekranu, design review, weryfikacja projektu, niezgodność, luki w projekcie, przypadki brzegowe, checklista, lista wymagań, ev_requirements, ev_process, ev_action, ev_message, czy projekt jest dobrze zaprojektowany, sprawdź implementację, pull request, PR, opis PR, handler, obsługa komunikatu, obsługa statusu, brak obsługi, timeout, ponowienie, tryb offline, utrata połączenia, korekta CDR, Credit CDR, zdalny start, reset, rezerwacja, zgodne z dokumentacją, czego brakuje, brakuje, oceń zgodność, oceń, zgodność z normami, normami, w Figmie, z Figmy, luka, czy to luka, względem wymagań, brak stanu"
---

# Design Review — przegląd kodu, story, epików i ekranów względem bazy wiedzy

Skill przegląda **gotowy artefakt** (kod, story lub epik z Jiry, ekran z Figmy, opis PR) i zestawia jego twierdzenia z
wymaganiami i przepływami z bazy. Wynik to raport ze statusami i znacznikami źródeł, a nie wykład o protokole.
Skill zawiera **procedurę, nie fakty**: fakty bierzesz z narzędzi `ev_requirements`, `ev_process`, `ev_action`,
`ev_message`, `ev_variable` i ze skilli tematycznych. Taksonomia: D13 (testy i zgodność), D13.01. Sieć: serwery Atlassian i
Figma po stronie klienta (nie nasz serwer).

**Zasada źródeł.** Każda niezgodność, luka i rekomendacja ma znacznik `[dokument §]` z wyniku narzędzi (pola `sources`),
a numer sekcji pochodzi z tych wyników, nie z pamięci. Wymagania w `ev_requirements` są **parafrazami**, nie cytatami
norm. Siłę wymagania opisuje `kind`: `must` (SHALL), `should`, `may` oraz `undefined` (źródło nie określa). Brak
zachowania opcjonalnego (`may`, `should`) nie jest niezgodnością z `must`. Rekomendacje wyprowadzone z faktów oznaczasz
słowem **Wniosek**. Czego baza nie obejmuje (brak wariantu protokołu, wersji, wymagania), mówisz wprost i nie
uzupełniasz z pamięci.

**Źródła niedostępne.** Gdy wynik narzędzia ma pole `unavailable` albo `notice` (krok lub wymaganie zależy od normy
płatnej, np. ISO 15118 albo IEC 61851-1), piszesz to w **pierwszym zdaniu odpowiedzi**: której normy nie da się
sprawdzić i dlaczego. Podajesz też, że projekt nie przewiduje zakupu normy, i linki z wyniku. Takie twierdzenie
dostaje status `NIEDOSTĘPNE`, nigdy `zgodne`.

**Cytowanie w odpowiedzi.** Przy znaczniku podawaj słowami rodzaj dokumentu, np. „wymaganie OCPP 2.0.1 F02.FR.15
`[201-P2 F02.FR.15]`”, „errata OCPP 2.0.1 2026-06 `[201-E §2.14]`”, „specyfikacja OCPI 2.3.0 §10.1.1 `[OCPI230 §10.1.1]`”.
Sam skrót znacznika nic nie mówi czytelnikowi.

**Poufność artefaktu.** Treść kodu, zadań z Jiry i ekranów z Figmy jest poufna. **Do serwera MCP przekazujesz same
terminy**: nazwy komunikatów, statusów, pól, tematy i identyfikatory z bazy (np. `Reset`, `ocpp-2.0.1`,
`TxCtrlr.TxStartPoint`), a nie fragmenty kodu, tekst story ani opis ekranu. Porównanie z artefaktem robisz po
swojej stronie. Do `ev_check` przekazujesz **wyłącznie listę znaczników z raportu**, bez zdań z artefaktu. Wynik
przeglądu zostaje w sesji; komentarza w Jirze nie dodajesz bez wyraźnej prośby użytkownika.

## Czytaj references, gdy…
| Plik | Kiedy |
|---|---|
| `references/raport.md` | zawsze przy składaniu wyniku: statusy, format tabeli, **Wniosek**, pytania do autora, sprawdzenie znaczników |
| `references/kod.md` | artefakt to kod albo opis PR: jak znaleźć miejsce obsługi komunikatu, jak podawać `plik:linia`, co sprawdzać w pierwszej kolejności |
| `references/jira.md` | artefakt to zadanie, story lub epik z Jiry: pobranie przez Atlassian MCP, dzieci epika, ocena kryteriów akceptacji, typowe luki, komentarz tylko po potwierdzeniu |
| `references/figma.md` | artefakt to ekran z Figmy: sesja i narzędzia Figmy, co wyciągać z ekranu, reguły, których projekt nie rozstrzyga |

## Procedura
1. **Artefakt i zakres.** Ustal rodzaj artefaktu, protokół i jego wersję (OCPP 1.6, 2.0.1, OCPI 2.2.1, 2.3.0), rolę
   (CPO, eMSP, CSMS, stacja) i kraj. Brak wersji protokołu zapisz jako założenie albo zapytaj; wersje różnią się
   komunikatami i polami. Pobierz artefakt (`references/kod.md`, `jira.md` albo `figma.md`).
2. **Twierdzenia.** Wypisz numerowane twierdzenia artefaktu (A1, A2, …): co robi lub obiecuje, z miejscem
   (`plik:linia`, klucz zadania i numer kryterium, nazwa ekranu i węzła). Rozbij zdania złożone.
3. **Wiedza (same terminy).** `ev_route` na tematach zadania; `ev_process` dla przepływu i wariantów (np. start po
   wpięciu kabla, offline, token odrzucony), `ev_action` dla zachowania akcji w danym protokole i wersji,
   `ev_message` dla pól i statusów, `ev_variable` dla konfiguracji, a `ev_requirements` z `artifact` równym `code`,
   `story` albo `design` dla listy wymagań. Pułapki tematu czytasz w skillu z `ev_route` (`ev_skill`).
4. **Zestawienie.** Każde twierdzenie dostaje jeden status z `references/raport.md`; każdemu wymaganiu z wyniku
   przypisujesz twierdzenie albo zapisujesz **lukę** (artefakt milczy o czymś, co wymaganie nakazuje).
5. **Przypadki brzegowe.** Z `ev_process` weź warianty i kroki alternatywne tego procesu i sprawdź, czy artefakt je
   opisuje: brak łączności, odrzucony token, utrata połączenia w trakcie, ponowienia, korekta CDR, wygaśnięcie.
6. **Raport.** Tabela według `references/raport.md`, osobna sekcja **Wniosek**, pytania do autora artefaktu.
   Najpierw rzeczy `niezgodne`, potem `luka`, `niedookreślone`, na końcu `zgodne`.
7. **Kontrola znaczników.** `ev_check` na liście znaczników z raportu. Znacznik bez pokrycia usuń albo napraw.

## Przykład
**Zadanie:** „Przejrzyj story EVNM-1234: «CSMS zawsze wysyła RequestStartTransaction bez evseId, a gdy stacja odrzuci
żądanie, oznaczamy sesję jako nieudaną». Protokół OCPP 2.0.1.”

Twierdzenia: A1 CSMS nie podaje evseId; A2 odrzucenie kończy się błędem sesji. Terminy do serwera: `RequestStartTransaction`,
`ocpp-2.0.1`, `remote-start`.

| Artefakt | Twierdzenie | Status | Wymaganie | Wniosek |
|---|---|---|---|---|
| EVNM-1234, kryterium 1 | A1: żądanie zawsze bez evseId | niezgodne | CSMS musi umieć podać evseId, bo stacja może odrzucić żądanie bez niego: errata OCPP 2.0.1 2026-06 `[201-E §2.14]`, wymaganie F02.FR.15 `[201-P2 F02.FR.15]` | dodać wariant z evseId i ponowienie po odrzuceniu |
| EVNM-1234, kryterium 2 | A2: odrzucenie to błąd sesji | niedookreślone | stacja może odrzucić żądanie bez evseId `[201-P2 F02.FR.15]`, a odpowiedź ma status Accepted albo Rejected `[201-P2 §3.71]` | doprecyzować, czy po Rejected CSMS ponawia z evseId |

Pytanie do autora: czy CSMS zna evseId przed wysłaniem żądania (z lokalizacji wybranej przez kierowcę)?

## Pułapki
- **Parafraza to nie cytat.** Tekst z `ev_requirements` oddaje sens wymagania, ale numer sekcji w znaczniku jest
  źródłem; do dosłownego brzmienia odsyłasz do dokumentu (`ev_cite`).
- **Siła wymagania.** `may` i `should` nie dają statusu `niezgodne`. Typowy błąd to uznanie braku opcji za naruszenie
  `[201-P2 F02.FR.15]` (stacja *może* odrzucić żądanie bez evseId).
- **Wersja protokołu.** Brak wariantu w `ev_action` albo `ev_message` dla danej wersji to luka bazy, a nie zgodność z
  inną wersją. Przykład różnicy: odpowiedź na Reset w 1.6 ma dwa statusy, a w 2.0.1 trzy
  `[16 §7.41]` `[201-P2 §3.75]`.
- **Rozbieżności w źródle.** Gdy wynik ma opis rozbieżności (np. nazwa wartości w tekście wymagania i w enumeracji),
  podaj obie wartości i przyjęte rozstrzygnięcie, np. `EVConnectionTimeout` w wymaganiu `[201-P2 F02.FR.07]` i
  `EVConnectTimeout` w enumeracji `[201-P2 §3.82]`; nie wybieraj po cichu jednej.
- **Figma pokazuje wygląd, nie zachowanie.** Reguły zależne od logiki (kiedy pokazać cenę, kiedy ponowić) nie są
  niezgodnością, tylko `niedookreślone w projekcie`.
- **Wysyłanie treści do serwera.** Nie wklejaj kodu, kryteriów akceptacji ani opisu ekranu do `ev_search`, `ev_check`
  ani innych narzędzi, zwłaszcza na serwerze zdalnym.
- **Norma niedostępna to nie zgodność.** Twierdzenie zależne od ISO 15118 albo IEC 61851-1 ma status `NIEDOSTĘPNE`;
  nie oceniasz go ani na plus, ani na minus.
- **Komentarz w Jirze.** Publikuje treść w zewnętrznym systemie; dodajesz go tylko po wyraźnej prośbie i po pokazaniu
  użytkownikowi gotowego tekstu.

## Źródła
Dane z `knowledge/` (procesy, akcje, komunikaty, wymagania, zmienne; opis modelu w `docs/KNOWLEDGE-MODEL.md`), które
opierają się na dokumentach z `sources/oca-ocpp.yaml` (OCPP 1.6, 2.0.1 z errata, 2.1) i `sources/evrf-ocpi.yaml` (OCPI
2.2.1 i 2.3.0). Normy płatne i dokumenty niedostępne: `sources/niedostepne.yaml`. Pobrane 2026-11-07 i później (daty w
rejestrach).