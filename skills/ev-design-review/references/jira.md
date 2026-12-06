# Przegląd story i epików z Jiry (scenariusz B)

Zadania pobierasz serwerem Atlassian po stronie klienta (nie naszym serwerem wiedzy). Treść zadań jest poufna: do serwera
wiedzy przekazujesz tylko terminy.

## Pobranie
1. Jeśli sesja nie zna witryny, wywołaj `getAccessibleAtlassianResources` raz i użyj zwróconego `cloudId`.
2. `getJiraIssue` dla podanego klucza (opis, kryteria akceptacji, typ, powiązania). Pola niestandardowe (np. kryteria)
   pojawiają się tylko przy widoku `evidence` lub `full`.
3. Dla epika pobierz zadania podrzędne: `searchJiraIssuesUsingJql` z `parent = KLUCZ` (w starszych projektach
   `"Epic Link" = KLUCZ`). Ogranicz pola do tych, które potrzebujesz.
4. Komentarze (`listJiraIssueComments`) czytaj, gdy zmieniają zakres; często zawierają ustalenia.

## Twierdzenia
Rozbij każde story na twierdzenia: kto (rola), co się dzieje, kiedy, co widzi użytkownik, jaki komunikat lub status
jest wymieniony, jakie przypadki brzegowe opisano. Miejsce zapisuj jako `KLUCZ, kryterium N` albo `KLUCZ, opis`. Dla
epika oceniaj osobno każde story i dodaj wiersz podsumowujący spójność między storiami (np. dwie różne reguły dla tego
samego statusu).

## Wiedza
- Z treści wybierz **terminy** (nazwy komunikatów, statusów, akcji, protokół i wersja) i użyj `ev_route`, `ev_process`,
  `ev_action`, `ev_message`, `ev_requirements` z `artifact` równym `story`.
- Typowe luki w story do sprawdzenia przez `ev_process` i `ev_requirements`:
  - **timeouty i ponawianie komunikatów** `[201-P2 E13]`: czy story mówi, co dzieje się, gdy CSMS nie odpowiada;
  - **brak łączności z CSMS** `[201-P2 E12]` `[201-P2 E11]`: czy sesja trwa i jak zbiera się zdarzenia offline;
  - **token odrzucony po starcie** `[201-P2 E05]`: czy opisano wstrzymanie energii i komunikat dla kierowcy;
  - **korekta rozliczenia** `[OCPI230 §10.1.1]`: czy story zakłada zmianę wysłanego CDR zamiast Credit CDR;
  - **zdalny start bez evseId** `[201-E §2.14]`;
  - **wariant protokołu**: czy story nie zakłada pola albo statusu z innej wersji.
- Story zależne od normy płatnej (np. Plug & Charge wg ISO 15118) dostaje status `NIEDOSTĘPNE` dla części normy; część
  OCPP przeglądasz normalnie.

## Wynik
Tabela według `references/raport.md` osobno dla każdego story epika, potem lista pytań do autorów (np. „co ma się
stać, gdy stacja odrzuci żądanie?”). Dla epika dodaj listę **luk na poziomie epika**: wymagania, o których nie mówi
żadne story.

## Komentarz w Jirze
**Domyślnie nie dodajesz komentarza.** Publikuje on treść w zewnętrznym systemie, więc robisz to tylko po wyraźnej prośbie
użytkownika: pokaż gotowy tekst komentarza, poczekaj na potwierdzenie i dopiero wtedy użyj `addOrEditJiraIssueComment`.
Komentarz ma zawierać wnioski i znaczniki, a nie surowe wyniki narzędzi wiedzy. Statusów zadań nie zmieniasz.