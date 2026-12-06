# Symulator stacji OCPP 1.6J do testów CSMS (`scripts/charge_sim.py`, `scripts/ocpp_ws.py`)

Źródła: OCPP 1.6 edycja 2 `[16]`, errata OCPP 1.6 2025-04 `[16E]`, OCPP-J 1.6 `[J16]`, errata OCPP-J 1.6 2025-04
`[J16E]`, biała księga bezpieczeństwa 1.6-J wyd. 4 `[SWP4]`. Warstwa WebSocket (handshake, ramki, maskowanie,
ping/pong) opiera się na RFC 6455, którego **nie ma w rejestrze źródeł**. OCPP-J tylko go przywołuje („SHOULD use the
protocol described in [RFC6455]”) `[J16 §2]`. Szczegóły RFC 6455 nie są tu opisywane jako fakty. Zdania **Wniosek** to
rekomendacje wyprowadzone z cytowanych faktów. Zdania „zachowanie narzędzia” opisują wybór skryptu tam, gdzie
specyfikacja czegoś nie określa.

## Spis treści
1. Do czego służy
2. Uruchomienie
3. Scenariusze
4. Wyjście i kody wyjścia
5. Reguły OCPP-J (transport)
6. Reguły OCPP 1.6 po stronie stacji
7. Co narzędzie sprawdza u CSMS
8. Bezpieczeństwo: Basic Auth i TLS
9. Czego narzędzie nie symuluje
10. Rozbieżności w dokumentach
11. Użycie w testach wdrożenia

## 1. Do czego służy
- Gra rolę stacji (Charge Point) OCPP 1.6J. Łączy się z CSMS (Central System), odtwarza scenariusz i loguje każdą
  ramkę. Odpowiedzi CSMS porównuje z regułami 1.6, które implementuje, i raportuje odchylenia ze znacznikiem reguły.
- Stacja jest klientem WebSocket, a Central System serwerem `[J16 §3]`.
- Tylko biblioteka standardowa Pythona (`socket`, `ssl`, `base64`, `hashlib`, `json`). Sieć: wyłącznie podany adres.
- `ocpp_ws.py` to transport: klient WebSocket, warstwa RPC OCPP-J i mały serwer do testów jednostkowych.
  `charge_sim.py` to model stacji, scenariusze i kontrola odpowiedzi.
- Poprawki względem prototypu z `todo/tf-pack-ev`: `Charging` zgłaszany dopiero po `StartTransaction.conf` (pkt 6.3);
  handshake z regułami podprotokołu `[J16 §3.2]` (pkt 5); URL z identyfikatorem kodowanym procentowo `[J16 §3.1.1]`;
  doszły scenariusze Pending/Rejected, zdalny start i stop, kolejka offline z ponowieniami i `transactionId = -1`.

## 2. Uruchomienie
```bash
python3 skills/ev-integration-architect/scripts/charge_sim.py <ws[s]://endpoint-OCPP-J> --id <identyfikator> \
    [--scenario boot|heartbeat|charge|remote|offline|lost-start] [--connectors 1] [--id-tag SIMTAG01] \
    [--meter-samples 3] [--meter-interval 60] [--energy-step-wh 500] [--heartbeats 2] [--boot-attempts 3] \
    [--remote-wait 120] [--offline-at before-start|during-charging] [--authorize-remote] [--timeout 30] \
    [--max-wait S] [--linger S] [--connect-retries N] [--auth-key-env ZMIENNA [--auth-key-hex]] [--cafile ca.pem] \
    [--log ramki.jsonl] [--json] [--quiet]
```
- Adres podajesz **bez** identyfikatora. Skrypt dokleja `/` i identyfikator kodowany procentowo, np. `RDAM 123` →
  `…/ocppj/RDAM%20123` `[J16 §3.1.1]`. Zachowanie narzędzia: końcowy `/` adresu jest usuwany, żeby nie powstało `//`.
- `--timeout`: czas na odpowiedź. OCPP-J zostawia go implementacji `[J16 §4.1.1]`, a errata dodaje opcjonalny klucz
  `MessageTimeout` `[16E §3.83]`. Domyślne 30 s to wartość narzędzia.
- `--max-wait`: skraca każde oczekiwanie (interwał z `BootNotification.conf`, `HeartbeatInterval`,
  `TransactionMessageRetryInterval`). Przy szybkich testach pomaga, ale łamie zasadę `[16 §4.2]` (SHOULD NOT wysyłać
  `BootNotification` wcześniej). Każde skrócenie trafia do uwag w podsumowaniu. Nie skraca `--remote-wait` ani `--linger`.
- `--linger`: po scenariuszu stacja jeszcze tyle sekund obsługuje żądania CSMS (np. `GetConfiguration`).
- Testy: `python3 -m unittest tests.test_charge_sim tests.test_ocpp_ws` (CSMS w procesie, tylko 127.0.0.1).

Przykład: CSMS testowy z dwoma rundami ładowania, log dla analizatora:
```bash
python3 skills/ev-integration-architect/scripts/charge_sim.py wss://csms-test.example/ocpp --id SIM-001 \
    --scenario charge --auth-key-env SIM_KEY --log sim.jsonl
python3 skills/ev-evse-diagnostics-expert/scripts/ocpp_log_analyze.py sim.jsonl --ocpp 1.6
```

## 3. Scenariusze
Każdy zaczyna się od `BootNotification`. Po `Accepted` stacja wysyła `StatusNotification` dla `connectorId 0` i każdego
złącza `[16E §3.22]`.

| Scenariusz | Przebieg | Reguły |
|---|---|---|
| `boot` | `BootNotification`; `Pending`: brak własnych żądań, odpowiedzi na żądania CSMS, kolejne `BootNotification` po `interval`; `Rejected`: cisza do upływu `interval`, bez odpowiedzi na żądania CSMS | `[16 §4.2]` |
| `heartbeat` | `boot`, potem `--heartbeats` razy `Heartbeat` co `interval` z `Accepted` | `[16 §4.2]` `[16 §4.6]` |
| `charge` | `Preparing` → `Authorize` → `StartTransaction` → `Charging` → `MeterValues` × N → `StopTransaction` (`Local`) → `Finishing` → `Available` | `[16 §4.9]` `[16 §3.4]` |
| `remote` | czeka na `RemoteStartTransaction`, ładuje, wysyła `MeterValues` do `RemoteStopTransaction`, kończy z `reason = Remote` | `[16 §5.11]` `[16 §5.12]` |
| `offline` | `--offline-at before-start`: cała transakcja offline; `during-charging`: start online, `MeterValues` i `StopTransaction` offline. Po ponownym połączeniu kolejka w kolejności, bez nowego `BootNotification` | `[16 §3.7]` `[J16 §5.4]` |
| `lost-start` | `StartTransaction.req` „nie dotarł” mimo prób: `MeterValues` i `StopTransaction` z `transactionId = -1` | `[16E §3.18]` |

## 4. Wyjście i kody wyjścia
- Każda ramka na stdout: `>>` wysłana, `<<` odebrana, z czasem UTC. Przejścia statusów z kodem tabeli (np. `B3`).
- `--log`: JSON Lines `{"ts", "cp", "dir": "cp>csms"|"csms>cp", "frame"}`, wejście `ocpp_log_analyze.py` ze skilla
  `ev-evse-diagnostics-expert`.
- Podsumowanie: `Scenariusz: … — ukończony|nieukończony`, lista odchyleń `- [znacznik] opis`, uwagi narzędzia,
  `Werdykt: OK | ODCHYLENIA (n) | NIEUKOŃCZONY | BRAK POŁĄCZENIA`. `--json` daje to samo jako obiekt.
- Kody: 0 scenariusz ukończony bez odchyleń; 1 odchylenia CSMS; 2 błąd wywołania; 3 brak połączenia (TCP, TLS, HTTP
  401/404, brak uzgodnionego podprotokołu); 4 scenariusz nieukończony bez odchyleń (np. brak `Accepted`, `idTag`
  odrzucony, brak `RemoteStartTransaction` w czasie).

## 5. Reguły OCPP-J (transport)
| Reguła | Źródło | W narzędziu |
|---|---|---|
| URL połączenia = endpoint + `/` + identyfikator kodowany procentowo | `[J16 §3.1.1]` | tak |
| wersja w `Sec-WebSocket-Protocol`; dla 1.6 `ocpp1.6` | `[J16 §3.1.2]` | stacja oferuje tylko `ocpp1.6` |
| CSMS, który nie zgadza się na żaden oferowany podprotokół, MUST odpowiedzieć bez `Sec-WebSocket-Protocol` i od razu zamknąć połączenie | `[J16 §3.2]` | brak nagłówka = brak uzgodnienia → kod 3 |
| nieznany identyfikator → CSMS SHOULD odpowiedzieć HTTP 404 | `[J16 §3.2]` | kod 3; `--connect-retries` ponawia z podwajanym odstępem |
| po 404 stacja SHALL ponawiać z back-off | `[J16E §3.4]` | tylko przy `--connect-retries` > 0 (zachowanie narzędzia: start 1 s, ×2) |
| ramki `[2, id, akcja, {}]`, `[3, id, {}]`, `[4, id, kod, opis, {}]`; inne numery typu ignorowane | `[J16 §4.1.3]` `[J16 §4.2.1]` `[J16 §4.2.2]` `[J16 §4.2.3]` | tak; inny typ = odchylenie i pominięcie |
| identyfikator komunikatu: tekst do 36 znaków, inny dla każdego CALL nadawcy na każdym połączeniu z tym samym identyfikatorem stacji; odpowiedź ma id CALL | `[J16 §4.1.4]` `[J16E §3.1]` | UUID4 dla każdego CALL, także przy ponowieniu |
| nie wysyłać CALL, dopóki poprzedni nie dostał odpowiedzi albo nie minął czas; CALL drugiej strony może się z nim minąć | `[J16 §4.1.1]` | jedno oczekujące CALL; CALL od CSMS w tym czasie jest obsługiwany |
| cały komunikat to poprawny JSON w UTF-8 | `[J16 §4.1.2]` | błędny JSON = odchylenie |
| `errorDescription` tekst („” gdy pusty), `errorDetails` obiekt (`{}` gdy pusty), kod z tabeli | `[J16 §4.2.3]` | tak |
| pusty payload: lepiej `{}` niż `null` | `[J16 §4.2.1]` `[J16 §4.2.2]` | `null` = odchylenie (dobra praktyka) |
| „failure to process the message” = CALLERROR | `[J16E §3.3]` | podstawa ponowień (pkt 6.4) |
| kompresja tylko w ramach RFC 6455 | `[J16 §5.1]` | brak kompresji i rozszerzeń |

Kody błędów 1.6 zostają w pisowni `OccurenceConstraintViolation` i `FormationViolation` (errata: „Do not fix”)
`[J16E §5.1]` `[J16E §5.2]`. Symulator odpowiada na żądania CSMS kodami według opisów z tabeli `[J16 §4.2.3]`:
brak wymaganego pola → `ProtocolError` („Payload for Action is incomplete”), zły typ → `TypeConstraintViolation`,
zła wartość → `PropertyConstraintViolation`, akcja 1.6 bez obsługi → `NotSupported`, nieznana akcja → `NotImplemented`.

## 6. Reguły OCPP 1.6 po stronie stacji
### 6.1 Rejestracja `[16 §4.2]`
- Przed `Accepted` albo `Pending` stacja SHALL NOT wysyłać innych żądań. W `Pending` własne żądania tylko na
  `TriggerMessage`. W `Rejected` stacja SHALL NOT wysyłać komunikatów do upływu `interval` i SHALL NOT odpowiadać na
  żądania CSMS. Narzędzie blokuje własne żądania kodem (błąd programu, nie odchylenie CSMS).
- Odpowiedź inna niż `Accepted`: `interval` to minimalny czas do kolejnego `BootNotification`; `0` → stacja wybiera
  odstęp sama. Zachowanie narzędzia: `--boot-retry` (domyślnie 60 s).
- Po `Accepted` `interval` to interwał heartbeat. Zachowanie narzędzia: `interval = 0` przy `Accepted` zostawia
  poprzedni `HeartbeatInterval` (specyfikacja tego przypadku nie opisuje).
- Po ponownym połączeniu (bez restartu) stacja nie wysyła `BootNotification`, jeśli dane się nie zmieniły `[J16 §5.4]`.
- Przy OCPP-J heartbeat nie jest obowiązkowy, zalecany co najmniej raz na 24 h dla synchronizacji czasu `[16 §4.6]`
  `[J16 §5.3]`.

### 6.2 Statusy `[16 §4.9]`
- Tabela przejść i jej cytaty: `ev-ocpp-expert`, `references/komunikaty-16.md` §2. Symulator ma tę tabelę w kodzie
  (`TRANSITIONS`) i przerywa scenariusz, gdy sam chciałby wykonać przejście spoza niej. B6 (`Preparing` → `Finishing`)
  jest dozwolone `[16E §3.20]`.
- Dla `connectorId 0` tylko `Available`, `Unavailable`, `Faulted` `[16 §4.9]`.
- Zmiana stanu → stacja SHALL wysłać `StatusNotification` z uwzględnieniem minimalnego czasu stanu `[16E §3.19]`.
  Narzędzie wysyła każdą zmianę online (bez `MinimumStatusDuration`).
- Po powrocie online: SHOULD wysłać bieżący status, jeśli zmienił się offline; SHOULD NOT wysyłać historycznych zmian
  bez błędów; kolejność zgłoszeń jak zdarzeń `[16 §4.9]`. Narzędzie: najpierw kolejka transakcyjna, potem bieżący
  status złączy, których status różni się od ostatnio zgłoszonego. `StatusNotification` nie jest komunikatem
  transakcyjnym `[16 §3.7]`, więc nie trafia do kolejki.

### 6.3 Kolejność startu transakcji
- Diagram ogólny pokazuje `Authorize` → „Start Charging” → `StartTransaction` → „Charging...” (sekcja informacyjna)
  `[16 §3.4]`. Transakcja zaczyna się, gdy spełnione są wszystkie warunki ładowania (sekcja informacyjna) `[16 §3.6]`.
  Przejście B3 to „All prerequisites for charging are met and charging process starts” `[16 §4.9]`. Stacja SHALL
  dostarczać energię dopiero po autoryzacji `[16 §4.1]`.
- Specyfikacja **nie nakazuje wprost**, czy `StatusNotification(Charging)` ma iść przed, czy po `StartTransaction.req`.
  Opis C5 („transaction is invalidated by the AuthorizationStatus in a StartTransaction.conf”) `[16 §4.9]` pokazuje, że
  `Charging` przed `StartTransaction.conf` też się zdarza.

**Wniosek:** symulator zgłasza `Charging` dopiero po `StartTransaction.conf` z `Accepted`, czyli w kolejności z
`[16 §3.4]`. CSMS powinien jednak przyjmować obie kolejności, bo stacje w terenie mogą zgłaszać `Charging` wcześniej.
Test CSMS na tę drugą kolejność wymaga zmiany scenariusza w kodzie.

### 6.4 Transakcje, kolejka offline, `transactionId = -1`
- Komunikaty transakcyjne to `StartTransaction`, `StopTransaction` i okresowe lub zegarowe `MeterValues`. Offline stacja
  MUST je kolejkować. Nowe komunikaty transakcyjne SHALL czekać na opróżnienie kolejki. Inne komunikaty MAY iść od razu
  `[16 §3.7]`. Narzędzie: `send_tx` kolejkuje, gdy stacja jest offline albo kolejka nie jest pusta.
- Ponowienia przy „failure to process the message”: do `TransactionMessageAttempts` prób, przed każdą odczekanie
  `TransactionMessageRetryInterval` × liczba wcześniejszych transmisji, po ostatniej porażce SHOULD odrzucić komunikat
  i przejść do następnego `[16 §3.7.1]` `[16 §9.1.31]` `[16 §9.1.32]`. Domyślnie 3 próby i 60 s. Zachowanie narzędzia:
  brak odpowiedzi w `--timeout` też liczy się jako nieudana próba.
- Brak `transactionId` (StartTransaction nie dotarł mimo prób albo nie przyszło `.conf`) → stacja SHALL wysyłać
  komunikaty tej transakcji z `transactionId = -1`, a CSMS SHALL odpowiadać tak, jakby identyfikator był poprawny
  `[16E §3.18]`. Ujemne i zerowe `transactionId` są możliwe, ale zalecane są unikalne liczby dodatnie `[16E §3.54]`.
- `StartTransaction.conf` z `idTagInfo.status` innym niż `Accepted` i `StopTransactionOnInvalidId = true`: stacja SHOULD
  zakończyć transakcję z `reason = DeAuthorized` `[16E §3.17]`. Narzędzie: `StopTransaction(DeAuthorized)`,
  `Preparing` → `Finishing` → `Available`, kod 4.
- Koniec transakcji tym samym `idTag`: bez `Authorize.req` `[16 §4.1]`. `StopTransaction.req` zawiera `idTag`, gdy jest
  znany (SHALL) `[16 §6.49]`, `meterStop` w Wh, `transactionData` z próbkami `Transaction.Begin` i `Transaction.End`.
- `MeterValues`: `Energy.Active.Import.Register` w Wh (wartość domyślna jednostki dla energii `[16 §7.43]`),
  `context = Sample.Periodic`.
- Offline narzędzie traktuje `idTag` jako autoryzowany lokalnie (`LocalAuthorizeOffline`) `[16 §9.1.12]`. Zaleca się
  odmawiać ładowania stacji, która nigdy nie była `Accepted` `[16 §4.2.1]`, dlatego scenariusz `offline` zawsze
  zaczyna od rejestracji online.

### 6.5 Żądania CSMS obsługiwane przez symulator
| Żądanie | Odpowiedź symulatora | Źródło |
|---|---|---|
| `RemoteStartTransaction` | `Accepted` tylko w scenariuszu `remote` i przy wolnym złączu; bez `connectorId` stacja wybiera złącze 1; `connectorId` ≤ 0 → CALLERROR i odchylenie; `chargingProfile` ignorowany | `[16 §5.11]` `[16 §6.33]` `[16E §3.32]` |
| `RemoteStopTransaction` | `Accepted`, gdy trwa transakcja o tym `transactionId`, inaczej `Rejected` | `[16 §5.12]` `[16E §3.33]` |
| oba powyższe w `Pending` | `Rejected` i odchylenie („not allowed”) | `[16 §4.2]` |
| `AuthorizeRemoteTxRequests = true` (`--authorize-remote`) | `Authorize.req` przed startem zdalnym | `[16 §5.11]` |
| `GetConfiguration`, `ChangeConfiguration` | kilka kluczy (`HeartbeatInterval`, `TransactionMessageAttempts`, …); nieznany klucz → `NotSupported` | `[16 §6.24]` `[16 §7.22]` |
| `ClearCache` | `Rejected` (brak cache) | `[16E §3.23]` |
| `TriggerMessage` | `StatusNotification`, `Heartbeat` → `Accepted` i wysyłka; `BootNotification` po `Accepted` → `Rejected` i odchylenie; inne → `NotImplemented` | `[16E §3.35]` `[16E §3.40]` `[16 §7.44]` |
| `DataTransfer` | `UnknownVendorId` | `[16 §7.23]` |

## 7. Co narzędzie sprawdza u CSMS
| Kontrola | Źródło |
|---|---|
| wymagane pola: `BootNotification.conf` (`currentTime`, `interval`, `status`), `Authorize.conf` (`idTagInfo`), `StartTransaction.conf` (`idTagInfo`, `transactionId`), `Heartbeat.conf` (`currentTime`); `StatusNotification.conf` i `MeterValues.conf` bez pól | `[16 §6.4]` `[16 §6.2]` `[16 §6.46]` `[16 §6.30]` `[16 §6.48]` `[16 §6.32]` |
| `status` w `RegistrationStatus`, `idTagInfo.status` w `AuthorizationStatus` | `[16 §7.38]` `[16 §7.2]` `[16 §7.27]` |
| `interval` jako liczba całkowita (poprawka schematu) | `[J16E §2.4]` |
| pola spoza definicji komunikatu („not allowed to add extra fields”) | `[J16E §3.2]` |
| czasy w ISO 8601 (z ułamkami sekund i strefą) | `[16E §3.10]` |
| brak odpowiedzi w `--timeout` albo CALLERROR zamiast `.conf` | `[16 §4.2]` `[16 §4.6]` `[16 §4.7]` `[16 §4.8]` `[16 §4.9]` `[16 §4.10]` |
| CALLERROR na komunikat z `transactionId = -1` | `[16E §3.18]` |
| żądania CSMS w `Rejected` (CSMS SHOULD NOT ich inicjować) | `[16 §4.2]` |
| `TriggerMessage(BootNotification)` po `Accepted` (CSMS SHALL NOT) | `[16E §3.40]` |
| ramki i kody błędów | pkt 5 |

Siła reguły jest różna. Brak `StartTransaction.conf` łamie SHOULD („SHOULD respond”) `[16 §4.8]`, a brak
`StatusNotification.conf` łamie SHALL `[16 §4.9]`. Raport podaje znacznik, a siłę sprawdzasz w cytowanej sekcji.
Pełnej walidacji schematów JSON narzędzie nie robi. Do tego służy `ocpp_frame_check.py` (`ev-evse-diagnostics-expert`)
na logu z `--log`.

## 8. Bezpieczeństwo: Basic Auth i TLS
- Profile 1.6-J: 1 Basic Auth bez TLS, 2 TLS z Basic Auth, 3 TLS z certyfikatem klienta `[SWP4 §2.1]`.
- Basic Auth: nazwa użytkownika = identyfikator stacji z URL, hasło z klucza `AuthorizationKey`, nagłówek przy każdym
  żądaniu połączenia `[SWP4 A00.FR.203]` `[SWP4 A00.FR.204]` `[SWP4 A00.FR.205]`. Profil 1 SHOULD tylko w zaufanych
  sieciach `[SWP4 A00.FR.201]`: narzędzie wypisuje wtedy uwagę.
- TLS (profil 2): wersja 1.2 lub wyższa `[SWP4 A00.FR.312]`, weryfikacja certyfikatu CSMS `[SWP4 A00.FR.307]`.
  Narzędzie używa `ssl.create_default_context` (`--cafile` dla własnego CA) i sprawdza nazwę hosta mechanizmem modułu
  `ssl` (SAN), a wymaganie mówi o `commonName` zgodnym z FQDN `[SWP4 A00.FR.308]`. Wyniki mogą się różnić dla
  certyfikatu bez SAN.
- Hasło podajesz przez zmienną środowiskową (`--auth-key-env`), nie w wierszu poleceń.
- **Postać hasła.** Przykład OCPP-J: hasło to 20-bajtowy klucz, a nagłówek koduje surowe bajty
  (`AL1000` i `0001020304050607FFFFFFFFFFFFFFFFFFFFFFFF` → `Basic QUwxMDAwOgABAgMEBQYH////////////////`) `[J16 §6.2.2]`.
  Biała księga: klucz jest „Hexadecimal represented … up to 40 hexadecimal digits”, a przykład nagłówka to
  `Base64 encoded(<ChargePointId>:<AuthorizationKey>)` `[SWP4 §2.3]` `[SWP4 A00.FR.205]`. Z tekstu nie wynika
  jednoznacznie, czy wysyłać bajty, czy tekst szesnastkowy. Narzędzie: domyślnie tekst ze zmiennej, z `--auth-key-hex`
  zdekodowane bajty jak w `[J16 §6.2.2]`. **Wniosek:** sposób kodowania uzgadniasz z dostawcą CSMS i testujesz oba.
- Nie zaimplementowano: profilu 3 (certyfikat klienta), zdarzeń bezpieczeństwa (`InvalidCentralSystemCertificate`,
  `InvalidTLSVersion`), list szyfrów `[SWP4 A00.FR.318]`, komunikatów dodatku bezpieczeństwa, zmiany
  `AuthorizationKey` przez OCPP.

## 9. Czego narzędzie nie symuluje
- Więcej niż jednej transakcji naraz (scenariusze używają złącza 1; `--connectors` zmienia tylko liczbę zgłaszanych
  złączy), rezerwacji, `Reserved`, `SuspendedEV`/`SuspendedEVSE`, `Faulted` i kodów błędów innych niż `NoError`.
- Smart Charging (`chargingProfile` w `RemoteStartTransaction` jest ignorowany, co jest dopuszczalne dla stacji bez
  Smart Charging `[16 §5.11]`), list lokalnych, cache autoryzacji, firmware, diagnostyki, `Reset`, `UnlockConnector`,
  `ChangeAvailability` (odpowiedź `NotSupported`). Core jest wymagany od stacji `[16 §3.3]`, więc symulator **nie jest**
  pełną stacją Core i nie zastępuje testu certyfikacyjnego.
- `MinimumStatusDuration`, `ConnectionTimeOut`, `StopTransactionOnInvalidId = false`, `MeterValuesSampledData`,
  wartości zegarowe (`ClockAlignedDataInterval`), wielu faz i measurandów innych niż energia.
- Restartu stacji i kolejki sprzed restartu (przed `Accepted` stacja nie wysyła także zbuforowanych komunikatów
  `[16 §4.2]`), utraty `.conf` po stronie stacji (scenariusz `lost-start` symuluje niedostarczony `.req`).
- WebSocket ping wysyłany przez stację (`WebSocketPingInterval` `[J16 §7]`): stacja tylko odpowiada pong na ping.
- OCPP 2.0.1 i 2.1, OCPP-S (SOAP).

## 10. Rozbieżności w dokumentach
| Temat | Dokument A | Dokument B | Rozstrzygnięcie |
|---|---|---|---|
| obowiązek `StatusNotification` | tabela: „a Charge Point MAY send” `[16 §4.9]` | errata: „SHALL send … taking into account some minimum status duration” `[16E §3.19]` | errata; narzędzie wysyła każdą zmianę |
| przykład handshake | klucz `x3JJHMbDL1EzLkh9GBhXDw==` w żądaniu `[J16 §3.1.3]` | `Sec-WebSocket-Accept: s3pPLMBiTxaQ9kYGzzhZRbK+xOo=` w odpowiedzi `[J16 §3.2]` | wyliczone algorytmem RFC 6455 (spoza rejestru): dla tego klucza wychodzi `HSmrc0sMlYUkAGmm5OPpG2HaGWk=`, a `s3pPL…` pasuje do innego klucza. Przykładu nie używaj jako wektora testowego |
| numeracja | „detailed in the following two sections 4.1.1 and 4.1.2” `[J16 §3.1]` | treść jest w §3.1.1 i §3.1.2 `[J16 §3.1.1]` `[J16 §3.1.2]` | literówka w numerach sekcji |
| postać hasła Basic Auth | surowe 20 bajtów w przykładzie `[J16 §6.2.2]` | reprezentacja szesnastkowa `[SWP4 A00.FR.205]` | brak jednoznacznego rozstrzygnięcia; pkt 8 |
| `StopTransaction.reason` | opcjonalne w specyfikacji `[16 §6.49]` | pierwotny schemat oznaczał je jako wymagane; errata usuwa wymóg `[J16E §2.6]` | errata; narzędzie zawsze wysyła `reason` |

## 11. Użycie w testach wdrożenia
- Gdzie symulator pasuje w procesie: lista kontrolna migracji (krok „test każdego modelu z nowym CSMS”) w
  `migracja-i-rozszerzenia.md` §11 oraz macierz kompatybilności w §15 tego pliku. Tam też: certyfikat OCA, PICS i
  rejestr odchyleń. Tych treści tu nie powtarzamy.
- **Wniosek:** symulator to test CSMS, nie stacji. Wynik „OK” mówi, że CSMS poprawnie obsłużył zachowania z §6, a nie,
  że konkretny model stacji będzie z nim działał. Test modelu robisz na prawdziwym sprzęcie i firmware.
- **Wniosek:** minimalny zestaw przed uruchomieniem nowego CSMS albo nowej wersji: `boot` (także z identyfikatorem
  nieznanym CSMS: oczekiwane HTTP 404 `[J16 §3.2]`), `charge`, `remote`, `offline` w obu wariantach, `lost-start`.
  Każdy z `--log`, potem `ocpp_log_analyze.py` i `ocpp_frame_check.py` (`ev-evse-diagnostics-expert`) na logu.
- **Wniosek:** w CI uruchamiasz symulator z `--max-wait` i `--json`, a kod wyjścia 1 traktujesz jako błąd testu.
  Uwagi o skróconych czasach w podsumowaniu są oczekiwane i nie są odchyleniami CSMS.
- Przepływ jednej sesji do OCPI (Sessions, CDR) po stronie CSMS: `sesja-ocpp-ocpi.md`.
