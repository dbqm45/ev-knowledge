# Przegląd kodu i opisu PR (scenariusz A)

Przegląd statyczny kodu w repozytorium projektu, w którym działa sesja. Kod czytasz zwykłymi narzędziami sesji (Grep,
Read); serwer wiedzy dostaje tylko terminy. Kodu nie uruchamiasz i nie zmieniasz bez prośby.

## Kroki
1. **Zakres.** Z prośby (katalog, moduł, plik, diff PR) ustal, które komunikaty i akcje kod obsługuje. Wersję protokołu
   odczytaj z kodu (podprotokół WebSocket, nazwy komunikatów, `ocpi/<wersja>` w adresach); brak wersji to założenie do
   zapisania w raporcie.
2. **Punkty wejścia.** Nazwy komunikatów weź z `ev_message` (pole `name`, w 1.6 nazwy żądań to np. `Reset`, a
   odpowiedzi `ResetConf` w bazie, `Reset.conf` w źródle) i wyszukaj je w kodzie: handlery, serializacja, klasy
   modelu, stałe statusów, kolejki, konfiguracja.
3. **Twierdzenia o kodzie.** Dla każdego punktu ustal: jakie pola czyta i wysyła, które statusy odpowiedzi obsługuje,
   co robi przy braku odpowiedzi, błędzie lub odrzuceniu, czy kolejkuje i ponawia, jakie literały porównuje. Każde
   ustalenie zapisz jako twierdzenie z `plik:linia`.
4. **Wiedza.** `ev_message` (pola, wymagalność, `statuses`), `ev_action` (zachowanie w danym protokole i wersji),
   `ev_process` (warianty i przypadki brzegowe), `ev_requirements` z `artifact` równym `code` dla tematu, np. `reset`,
   `remote-start`, `transaction-start-stop`, `offline-transactions`, `message-retry`, `ocpi-cdr`.
5. **Zestawienie** według `references/raport.md`.

## Co sprawdzać najpierw
- **Wszystkie statusy odpowiedzi.** Kod, który obsługuje tylko część statusów, jest typowym źródłem niezgodności.
  Przykład: odpowiedź na Reset ma w OCPP 2.0.1 trzy statusy `[201-P2 §3.75]`, a w 1.6 dwa `[16 §7.41]`.
- **Literały.** Stałe i enumeracje porównaj z wartościami z `ev_message` i z procesu; nazwy w tekście wymagań
  bywają inne niż w enumeracji (przykład: `[201-P2 F02.FR.07]` i `[201-P2 §3.82]`).
- **Kolejkowanie offline.** Czy komunikaty transakcji są kolejkowane przy braku łączności i wysyłane z flagą offline po
  jej odzyskaniu `[201-P2 E12.FR.01]` `[201-P2 E12.FR.02]`.
- **Ponawianie.** Czy odstęp rośnie z liczbą prób i czy po ostatniej nieudanej próbie komunikat jest odrzucany
  `[201-P2 E13.FR.03]` `[201-P2 E13.FR.04]`.
- **Rekordy rozliczeniowe.** Czy kod nie nadpisuje wysłanego CDR i ma ścieżkę korekty (Credit CDR)
  `[OCPI230 §10.1]` `[OCPI230 §10.1.1]`.
- **Wersje.** Czy kod nie miesza pól i statusów 1.6 z 2.0.1 albo OCPI 2.2.1 z 2.3.0 (typ `Price`, pola taryfu).

## Wynik
Wiersze tabeli z miejscem `plik:linia`. Dla luk podaj plik, w którym obsługa powinna się znaleźć, jeśli da się to
ustalić, albo „brak w repozytorium”. Rekomendacje zmian oznacz **Wniosek**; zmian w kodzie nie wprowadzasz.