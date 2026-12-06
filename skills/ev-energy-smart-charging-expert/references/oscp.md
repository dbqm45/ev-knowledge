# OSCP 2.0: prognoza dostępnej mocy od operatora sieci albo EMS do CSMS (Open Smart Charging Protocol)

Źródła: OSCP 2.0 Specification, FINAL 2020-10-12 `[OSCP20]`, schematy JSON z tego samego pakietu `[OSCP20-S]` (cytowane
nazwą pliku), strona OCA o OSCP `[OCA-OSCP]`, OCPP 2.0.1 część 1 `[201-P1]`, OCPP 2.1 część 2 `[21-P2]`. Zdania
**Wniosek** to rekomendacje wyprowadzone z cytowanych faktów.

## Spis treści
1. Status i wersje
2. Zakres i model domeny
3. Role
4. Prognoza mocy (Capacity Forecast)
5. Połączenie: rejestracja, handshake, heartbeat, offline
6. Komunikaty i punkty końcowe
7. Typy danych
8. Wymagania z przypadków użycia
9. Transport: HTTP, nagłówki, segmentacja
10. OSCP a OCPP
11. Rozbieżności w dokumentach
12. Czego baza nie obejmuje

## 1. Status i wersje
- OCA podaje, że OSCP **nie jest obecnie aktywnie rozwijany ani zarządzany w OCA**; pytania można kierować do OCA
  `[OCA-OSCP]`.
- Dostępne są dwie wersje: OSCP 1.0 (wydany w 2015) i OSCP 2.0 (wydany w 2020). Według OCA w 2.0 zostały te same
  funkcje główne, a zmiany to: ogólniejsze pojęcia (nie tylko ładowanie EV, także PV, magazyny, pompy ciepła), przejście
  na JSON / REST, dodatkowe typy prognoz (generacja, pobór, awaryjne) i komunikat do zgłaszania błędów `[OCA-OSCP]`.
- OSCP 2.0 opiera się na 1.0, ale terminologia i architektura zostały gruntownie zmienione; 1.0 używał pojęć DSO, CSO,
  CSP i EV `[OSCP20 §2.1]`. 1.0 był przeznaczony do smart charging przez operatora sieci dystrybucyjnej `[OSCP20 §1.1]`.
- Licencja 2.0: CC BY-ND 4.0 (nota „Disclaimer” na pierwszej stronie dokumentu) `[OSCP20]`. OSCP 1.0 nie jest źródłem bazy, bo ma inną notę
  („All rights reserved”); szczegóły w `sources/oca-ocpp.yaml` (pakiet `oca-oscp20`).

**Wniosek:** nowe wdrożenie opieraj na 2.0. Brak aktywnego rozwoju oznacza brak errat i nowych wydań, więc rozbieżności z
sekcji 11 rozstrzygasz umową z partnerem, a nie aktualizacją specyfikacji.

## 2. Zakres i model domeny
- Cel: protokół wykorzystania elastycznych zasobów energii na podstawie dostępnej mocy, przede wszystkim do smart
  charging EV `[OSCP20 §1.1]`.
- Zakres: komunikacja między systemem **Capacity Provider** (np. DSO) a systemem oferującym elastyczność, np. CSMS
  operatora stacji, nazywanym **Flexibility Provider** `[OSCP20 §1.2]`.
- Komunikacja Flexibility Provider z jego zasobami (Flexibility Resources) jest **poza zakresem** 2.0. Wersja 1.0 ją
  obejmowała; 2.0 ją pomija, bo jest już publicznie dostępna, np. w OCPP `[OSCP20 §1.2]`. Mechanizm sterowania
  zasobami przez Flexibility Provider nie jest określony w OSCP `[OSCP20 §2.2]`.
- Capacity Provider zarządza obszarem sieci i go mierzy, narzuca granice Flexibility Providerom w tym obszarze i nie
  adresuje pojedynczych zasobów; Flexibility Provider sam rozdziela moc między swoje zasoby `[OSCP20 §2.2]`.
- Wszystkie sekcje są normatywne, chyba że oznaczono je jako informacyjne `[OSCP20 §1.3.1]`. Informacyjne są sekcja
  aktorów `[OSCP20 §1.6]` i cały rozdział 2 (adnotacja pod tytułem rozdziału, tuż przed `[OSCP20 §2.1]`). Słowa MUST/SHALL/SHOULD według RFC 2119, a „valid reasons” wyklucza powody komercyjne
  `[OSCP20 §1.3.2]`.

## 3. Role `[OSCP20 §1.6]`
| Rola | Skrót | Typ | Opis w specyfikacji |
|---|---|---|---|
| Capacity Provider | CP | aktor | dostarcza moc; często firma energetyczna (DSO, TSO, BRP, sprzedawca), może być też EMS |
| Flexibility Provider | FP | aktor | steruje zasobami elastyczności; np. operator EMS, CSO |
| Flexibility Resource (asset) | FR | urządzenie | wytwarza lub zużywa energię: stacja ładowania, PV, magazyn |
| Capacity Optimizer | CO | aktor | analizuje i optymalizuje zużycie energii |

- Capacity Optimizer dodaje do przedziałów czasu wartość **Optimum**; może korzystać z danych spoza OSCP (ceny energii,
  pogoda, prognozy zużycia) `[OSCP20 §2.4]`. Rolę CO może pełnić też sam CP albo FP `[OSCP20 §2.2]`.
- Przykład z przypadku użycia: EMS budynku pełni jednocześnie rolę CP i CO `[OSCP20 §3.2.1]`.

**Wniosek:** w OSCP skrót **CP** oznacza Capacity Provider, nie punkt ładowania z OCPP 1.6. W dokumentacji projektu
pisz nazwy ról w pełnym brzmieniu.

## 4. Prognoza mocy (Capacity Forecast) `[OSCP20 §2.3]`
Prognoza to ciąg przedziałów czasu; w przedziale do pięciu typów mocy:

| Typ (enum `CapacityForecastType`) | Znaczenie | Znak w tekście |
|---|---|---|
| `CONSUMPTION` (CC) | maks. łączny pobór grupy zasobów; FP SHALL nie przekraczać go w sumie | dodatni |
| `GENERATION` (GC) | maks. łączne oddawanie (np. rozładowanie magazynu) | ujemny |
| `FALLBACK_CONSUMPTION` (FCC) | maks. pobór w trybie wyspowym, gdy FP i CP straciły połączenie | dodatni |
| `FALLBACK_GENERATION` (FGC) | maks. oddawanie w tym samym trybie | ujemny |
| `OPTIMUM` (O) | wartość optymalna, nie pasmo; interpretacja wg umowy CP i FP, OSCP jej nie określa | — |

- Nazwy enumeracji i opisy „import/export”: `[OSCP20 §5.3]`.
- Przykład: CC 32, GC −10, FCC 8, FGC −5, O 24 oznacza pobór 0…32, oddawanie −10…0 i zachętę do poboru 24 (jednostka:
  „na przykład prąd albo moc”) `[OSCP20 §2.3]`.
- FP może prosić o więcej albo mniej mocy komunikatem `AdjustGroupCapacityForecast`. Komunikat nie jest dostępny, gdy
  CP jest DSO albo TSO (chyba że wyraźnie to określono), bo nie mogą one rozróżniać Flexibility Providerów
  `[OSCP20 §2.3.1]`. Komunikat służy do incydentalnych korekt na krótki okres `[OSCP20 §4.4.2]`.
- Rozdział mocy między wielu FP powinien być FRAND; jak (umowy, dane historyczne), zależy od regulacji lub umów rynkowych
  `[OSCP20 §3.2.1]`. OSCP nie określa, jak dzielić moc między FP `[OSCP20 §3.2.3.1]`.

**Wniosek:** komunikat prognozy ma jedno pole `type` `[OSCP20 §4.4.1]`, więc pięć typów z tabeli przesyłasz jako osobne
komunikaty `UpdateGroupCapacityForecast` dla tej samej grupy i przechowujesz je w CSMS osobno.

## 5. Połączenie: rejestracja, handshake, heartbeat, offline
- **Rejestracja** (jednorazowa, przed handshake): każda strona tworzy token. FP przekazuje CP token TOKEN_A i swój adres
  bazowy kanałem spoza OSCP (np. e-mail); CP wysyła `Register` z tokenem TOKEN_B i listą wersji z adresami; FP wybiera
  wersję i odsyła `Register` z nowym tokenem TOKEN_C, który unieważnia TOKEN_A `[OSCP20 §2.6.1]` `[OSCP20 §3.1.1.1]`.
  Gdy FP nie obsługuje żadnej z wersji, zwraca HTTP 501 `[OSCP20 §3.1.1.1]` `[OSCP20 §4.1.3.2]`.
- `Register`: POST rozpoczyna rejestrację, PUT przełącza komunikację na inny adres klienta, DELETE wyrejestrowuje (obie
  strony kończą automatyczną komunikację) `[OSCP20 §4.3.1.1]`. Adres `<base>/register` ma być taki sam w każdej wersji
  OSCP `[OSCP20 §4.2]`.
- **Handshake:** każda komunikacja zaczyna się od handshake; MUST przy starcie, można go powtórzyć w dowolnej chwili.
  Potwierdzenie `HandshakeAcknowledge` odpowiedziane HTTP 204 kończy sekwencję i strony są Online. Przed tym inne
  komunikaty SHOULD być odrzucane albo ignorowane `[OSCP20 §2.6.2]` (np. HTTP 403) `[OSCP20 §3.1.2.1]`. Odrzucenie
  preferencji drugiej strony: HTTP 400 `[OSCP20 §3.1.2.1]`.
- **Heartbeat:** pole `offline_mode_at` to chwila w przyszłości, aktualizowana w każdym heartbeacie `[OSCP20 §4.3.4]`;
  brak kolejnego heartbeatu do tej chwili oznacza, że nadawca jest Offline `[OSCP20 §2.6.4]` `[OSCP20 §3.4.2.1]`
  (rozbieżność w opisie pola: sekcja 11). Interwał ustala się w handshake (`heartbeat_interval` w
  sekundach) `[OSCP20 §2.6.4]` `[OSCP20 §5.2]`. Wykrycie offline przez heartbeat jest zalecane; alternatywą jest brak
  nowych prognoz albo pomiarów `[OSCP20 §2.6.3]`.
- **Offline:** FP, który nie dostaje prognoz od CP, SHALL użyć mocy awaryjnych (Fallback) z ostatniego
  `UpdateGroupCapacityForecast` `[OSCP20 §3.2.2.2]`. Po powrocie CP wysyła handshake, a FP wraca do mocy zwykłych
  `[OSCP20 §3.4.3.1]`.

## 6. Komunikaty i punkty końcowe `[OSCP20 §4.2]`
| Komunikat | Ścieżka względem adresu bazowego | Kierunek (wg sekcji komunikatu) | Treść |
|---|---|---|---|
| `Register` | `/register` | CP→FP, CO→FP, FP→CP, FP→CO | `token`, `version_url` 1..* `[OSCP20 §4.3.1.1]` |
| `Handshake` | `/handshake` | CP→FP, FP→CO | `required_behaviour` 0..1 `[OSCP20 §4.3.2]` |
| `HandshakeAcknowledge` | `/handshake_acknowledge` | FP→CP, CO→FP | `required_behaviour` 0..1 `[OSCP20 §4.3.3]` |
| `Heartbeat` | `/heartbeat` | CP→FP, CO→FP, FP→CP, FP→CO | `offline_mode_at` `[OSCP20 §4.3.4]` |
| `UpdateGroupCapacityForecast` | `/update_group_capacity_forecast` | CP→FP, FP→CO | `group_id`, `type`, `forecasted_blocks` 1..* `[OSCP20 §4.4.1]` |
| `AdjustGroupCapacityForecast` | `/adjust_group_capacity_forecast` | FP→CP | jak wyżej `[OSCP20 §4.4.2]` |
| `GroupCapacityComplianceError` | `/group_capacity_compliance_error` | FP→CP | `message` 1..1, `forecasted_blocks` 0..* `[OSCP20 §4.4.3]` |
| `UpdateGroupMeasurements` | `/update_group_measurements` | FP→CP | `group_id`, `measurements` (EnergyMeasurement) `[OSCP20 §4.5.1]` |
| `UpdateAssetMeasurements` | `/update_asset_measurements` | FP→CO | `group_id`, `measurements` (AssetMeasurement) 1..* `[OSCP20 §4.5.2]` |

- `GroupCapacityComplianceError` wskazuje prognozę, której FP nie spełni, nagłówkiem `X-Correlation-ID` `[OSCP20 §4.4.3]`.
- `UpdateAssetMeasurements` SHOULD NOT być wysyłany, gdy FP nie ma pomiarów (np. brak sesji EV) `[OSCP20 §4.5.2]`.
- Pomiary grupy pozwalają CP sprawdzić, czy FP mieścił się w mocach, i dzielić moc między FP `[OSCP20 §2.5.1]`
  `[OSCP20 §4.5.1]`; pomiary zasobów są przeznaczone głównie dla CO `[OSCP20 §2.5.2]`.
- Wersja i adres bazowy: `VersionURL` (`version`, np. „2.0”; `base_url` MUST zaczynać się od protokołu, np. `https://`, i
  MUST NOT kończyć się ukośnikiem) `[OSCP20 §5.1]`.

## 7. Typy danych
- `ForecastedBlock`: `capacity` (decimal), `phase`, `unit`, `start_time`, `end_time`, wszystkie 1..1 `[OSCP20 §5.4]`.
- `ForecastedBlockUnit`: `A` (amper na fazę), `W`, `KW`, `WH`, `KWH` `[OSCP20 §5.4.1]`.
- `PhaseIndicator`: `UNKNOWN`, `ONE`, `TWO`, `THREE`, `ALL` (suma faz) `[OSCP20 §5.5]`.
- `RequiredBehaviour`: `heartbeat_interval` (s, ≥ 1, opcjonalny), `measurement_configuration` 0..*
  (`CONTINUOUS`: licznik narastający bez zerowania; `INTERMITTENT`: zerowany np. na początku sesji); co najmniej jedno
  pole wymagane `[OSCP20 §5.2]` `[OSCP20 §5.2.1]`.
- `AssetMeasurement`: `asset_id`, `asset_category` (`CHARGING` — także dwukierunkowe V2G, `CONSUMPTION`, `GENERATION`,
  `STORAGE`) oraz `energy_measurement` albo `instantaneous_measurement`, nie oba `[OSCP20 §5.6]` `[OSCP20 §5.6.1]`.
- `EnergyMeasurement`: `value`, `phase`, `unit` (`WH`/`KWH`), `direction` (`NET`, `IMPORT`, `EXPORT`; przepływy zawsze
  dodatnie), `measure_time`, opcjonalnie `energy_type` (`FLEXIBLE`, `NONFLEXIBLE`, `TOTAL`; domyślnie `TOTAL`) i
  `initial_measure_time`, który MUST być podany, gdy odbiorca zażądał `INTERMITTENT` `[OSCP20 §5.6.2]`
  `[OSCP20 §5.6.3]` `[OSCP20 §5.6.3.2]`.
- `InstantaneousMeasurement`: jednostki `A`, `W`, `KW`, `WH`, `KWH`; dla magazynu `WH`/`KWH` oznaczają stan
  naładowania `[OSCP20 §5.6.4]` `[OSCP20 §5.6.4.1]`.
- Daty: RFC 3339 z co najwyżej 3 miejscami ułamka sekundy `[OSCP20 §1.3.3]`; każda data MUST mieć strefę (`Z` albo
  przesunięcie), zalecana konwersja do UTC `[OSCP20 §1.9.1]`. `decimal` do 8 miejsc po przecinku `[OSCP20 §1.3.3]`.

## 8. Wymagania z przypadków użycia
- **Wymaganie ogólne FR.01:** odbiorca komunikatu SHALL odpowiedzieć, zanim wyśle do nadawcy inny komunikat
  `[OSCP20 §1.8]`.
- **Dystrybucja mocy (FR.01.01–FR.01.09)** `[OSCP20 §3.2.1.1]`: FP SHALL wysyłać pomiary zagregowane do CP (MAY w tym
  samym interwale co prognozy); gdy CP nie może zagwarantować ważności mocy (np. utracił pomiary), SHALL wysłać nową
  prognozę z wartością bezpieczną; FP SHALL używać mocy awaryjnych offline i mocy z ostatniego komunikatu; CC ≥ 0,
  GC ≤ 0, FCC ≤ CC; Optimum między GC a CC.
- **Z Capacity Optimizer (FR.02.01–FR.02.07)** `[OSCP20 §3.2.2.2]`: CP może zmienić moc bez ograniczeń w dowolnej
  chwili (np. gdy stracił wgląd w sieć); FP bez prognoz od CP SHALL przejść na moce awaryjne.
- **Brak zgodności (FR.04.01–FR.04.04)** `[OSCP20 §3.4.1.2]`: FP MUST jak najszybciej zgłosić
  `GroupCapacityComplianceError`; MUST zgłosić ponownie, jeśli po nowej prognozie nadal nie spełnia; brak zgłoszenia po
  nowej prognozie oznacza, że FP znów spełnia wymagania.
- Przykłady w specyfikacji używają cyklu 15 minut i prognozy 24-godzinnej (DSO mierzy stację transformatorową)
  `[OSCP20 §3.2.1]` `[OSCP20 §3.2.2.1]`; to przykłady, nie wymagania.

## 9. Transport: HTTP, nagłówki, segmentacja
- HTTP z JSON (`application/json`), architektura REST `[OSCP20 §4.1]`. Zabezpieczenie: SSL i token; certyfikat tylko po
  stronie serwera, bez certyfikatów klienta `[OSCP20 §4.1.1]`.
- Nagłówki `[OSCP20 §4.1.2]`: `Authorization: Token …` i `X-Request-ID` (SHALL w każdym komunikacie),
  `X-Correlation-ID` (SHALL w odpowiedziach), `X-Segment-Index` i `X-Segment-Count` (w komunikatach dzielonych).
- Segmentacja: pierwszy segment ma indeks 1; kolejne SHALL wskazywać pierwszy w `X-Correlation-ID`; odbiorca łączy je
  według `X-Segment-Index` `[OSCP20 §4.1.2.1]`.
- Odpowiedź poprawna: HTTP 204 bez treści (MUST); błąd: odpowiedni kod HTTP, opcjonalnie pole `message` (zalecane)
  `[OSCP20 §4.1.3.1]` `[OSCP20 §4.1.3.2]`.

## 10. OSCP a OCPP
- OCPP 2.0.1 opisuje topologię „DSO control signals to CSMS”: DSO wysyła do CSMS sygnał spoza OCPP, np. OpenADR albo
  OSCP, a CSMS ogranicza ładowanie, wysyłając profile ładowania do stacji `[201-P1 §8.5]`. To sterowanie centralne z
  `sterowanie-i-topologie.md` (sekcja 1); OSCP odpowiada odcinkowi DSO–CSMS, OCPP odcinkowi CSMS–stacja.
- OSCP 2.0 przywołuje OCPP 1.6 i 2.0.1 `[OSCP20 §1.7]` i zostawia OCPP komunikację FP–zasoby `[OSCP20 §1.2]`.
- OCPP 2.1 część 2 nie wymienia OSCP `[21-P2]`. Jedyne wystąpienie ciągu „OSCP” to „OSCP response()” w diagramie C07 po
  „OCSP request”, czyli literówka zamiast OCSP `[21-P2 C07]`, powtórzona w diagramie errat `[21-E §2.10.1]`.
- Sterowanie DER w OCPP 2.1 nie narzuca protokołu między operatorem sieci a CSO; tabela porównuje IEEE 1547, IEC 61850 i
  IEEE 2030.5, a CSO działa jako agregator `[21-P2 R §2.1]`. Opis bloku R: `v2x-der-ocpp21.md` (sekcja 12). OSCP nie
  przenosi nastaw DER: ma tylko moce, Optimum i pomiary (sekcje 4, 6, 7).

**Wniosek (mapowanie, którego żadna specyfikacja nie definiuje):**
- Moc grupy (`CONSUMPTION` dla `group_id`) zamieniasz w CSMS na limity stacji albo profile transakcji (rodzaje i stos
  profili: `profile-ocpp.md`, sekcje 2–4). Suma limitów stacji w grupie nie może przekroczyć CC.
- Jednostki: OCPP planuje w A albo W (`profile-ocpp.md`, sekcja 5), a OSCP dopuszcza też `KW`, `WH` i `KWH`
  `[OSCP20 §5.4.1]`. Blok w Wh/kWh przeliczasz na moc średnią w czasie bloku (`end_time` − `start_time`) albo uzgadniasz
  z CP tylko jednostki mocy.
- Dwie warstwy offline: OSCP offline (CP–FP) wymaga przejścia na FCC/FGC `[OSCP20 §3.2.1.1]`; OCPP offline (CSMS–stacja)
  rządzi się regułami profili (`profile-ocpp.md`, sekcja 7). **Wniosek:** profile wysyłane do stacji ustawiaj tak, by
  stacja odcięta od CSMS nie przekroczyła FCC, bo CSMS nie zdąży wtedy zareagować na utratę CP.
- `GENERATION`/`FALLBACK_GENERATION` dotyczą rozładowania; w OCPP to V2X z 2.1 (`v2x-der-ocpp21.md`, sekcje 2–3).

## 11. Rozbieżności w dokumentach
Strona pobrań OSCP ma tylko pakiety „OSCP 2.0 (all files)” i „OSCP 1.0 (all files)”, bez errat `[OCA-DL-OSCP]`, więc
rozstrzygnięcia są wnioskami.

| Temat | Tekst | Schemat albo inne miejsce | Rozstrzygnięcie |
|---|---|---|---|
| Znak mocy generacji | GC i FGC ujemne; GC ≤ 0 (FR.01.06, FR.02.05) `[OSCP20 §2.3]` `[OSCP20 §3.2.1.1]` | `forecasted-block.json`: `capacity` ma `"minimum": 0` `[OSCP20-S]` | **Wniosek:** walidator zgodny ze schematem odrzuci ujemną moc; kierunek wynika z `type` `[OSCP20 §5.3]`. Uzgodnij z CP, czy GC/FGC idą jako wartość bezwzględna. |
| FGC względem GC | FR.01.08: FGC ≤ GC `[OSCP20 §3.2.1.1]` | FR.02.07: FGC ≥ GC `[OSCP20 §3.2.2.2]`; przykład GC −10, FGC −5 `[OSCP20 §2.3]` | **Wniosek:** przyjmij FR.02.07 (zgodny z przykładem: pasmo awaryjne węższe). |
| Jednostka mocy grupy | „Group capacity” w amperach `[OSCP20 §1.4]` | `ForecastedBlockUnit`: A, W, KW, WH, KWH `[OSCP20 §5.4.1]` | Obowiązuje enum; definicja w terminologii jest węższa. |
| Puste pomiary grupy | „measurements field can be empty” `[OSCP20 §4.5.1]` | ta sama sekcja: 1..*; `update-group-measurements.json`: `minItems: 1` `[OSCP20-S]` | **Wniosek:** wysyłaj co najmniej jeden pomiar (np. wartość 0). |
| `RequiredBehaviour` | `heartbeat_interval` integer ≥ 1, `measurement_configuration` 0..*, co najmniej jedno pole `[OSCP20 §5.2]` | `required-behaviour.json`: `heartbeat_interval` typu `number` bez minimum; `measurement_configuration` wymagane `[OSCP20-S]` | **Wniosek:** zawsze wysyłaj `measurement_configuration` (choćby `[]`) i całkowity interwał ≥ 1. |
| Schemat `UpdateAssetMeasurements` | `measurements`: tablica AssetMeasurement 1..* `[OSCP20 §4.5.2]` | `update-asset-measurements.json`: `"type": "array", "$ref": "asset-measurement.json"` bez `items` `[OSCP20-S]` | **Wniosek:** sprawdź zachowanie walidatora przed użyciem schematu wprost; poprawny jest tekst. |
| Segmentacja | nagłówki `X-Segment-Index`, `X-Segment-Count` `[OSCP20 §4.1.2]` | `paginated-request.json`: pola `segment_index`, `segment_count` w treści, nieużywane w tekście `[OSCP20-S]` | Obowiązują nagłówki. |
| Kierunek prognozy od CO | CO wysyła Optimum do FP komunikatem `UpdateGroupCapacityForecast` `[OSCP20 §3.2.2.1]` `[OSCP20 §3.3.1.1]` | punkt `/oscp/fp/2.0/update_group_capacity_forecast` ma tylko kierunek CP→FP `[OSCP20 §4.4.1]`; tabela właścicieli: FP, CO `[OSCP20 §4.2]` | FP przyjmuje ten komunikat także od CO. |
| Odpowiedź na `Register` | serwer „respond with the client's new token” `[OSCP20 §4.3.1.1]` | poprawna odpowiedź to 204 bez treści `[OSCP20 §4.1.3.1]`; nowy token idzie osobnym `Register` `[OSCP20 §3.1.1.1]` | Obowiązuje sekwencja z diagramu. |
| Kto jest offline | brak heartbeatu przed `offline_mode_at`: offline jest nadawca (Party A) `[OSCP20 §2.6.4]` `[OSCP20 §3.4.2.1]` | opis pola: „it can be assumed the receiving party is offline” `[OSCP20 §4.3.4]` | Obowiązuje przypadek użycia i diagram: offline jest nadawca heartbeatu. |
| Pomiar zasobu | energia albo chwilowy, „not both” `[OSCP20 §5.6]` | `asset-measurement.json` nie wymusza wyłączności `[OSCP20-S]` | Walidacja po stronie aplikacji. |

## 12. Czego baza nie obejmuje
- Specyfikacja nie określa: sterowania zasobami przez FP `[OSCP20 §2.2]`, interpretacji Optimum `[OSCP20 §2.3]`, sposobu
  przekazania pierwszego tokenu `[OSCP20 §2.6.1]`, sposobu liczenia mocy przez CP (poza OSCP) `[OSCP20 §3.2.1]`, podziału
  mocy między wielu FP `[OSCP20 §3.2.3.1]`, wersji TLS ani zestawów szyfrów (tylko „SSL and token”) `[OSCP20 §4.1.1]`,
  przydziału `group_id`, testów zgodności i certyfikacji.
- OSCP 1.0 nie jest opracowany: licencja inna niż CC BY-ND (sekcja 1).
- OpenADR, IEEE 2030.5, EEBUS i IEC 61850 nie są w bazie: hosty wydawców są zablokowane z sieci sesji albo normy są płatne
  (`sources/niedostepne.yaml`). Ich treści nie opisujemy; OCPP tylko je przywołuje `[201-P1 §8.5]` `[21-P2 K §2.4]`
  `[21-P2 R §2.1]`.
- Wdrożenia OSCP na rynku (kto go używa, w jakich krajach): brak źródła.
