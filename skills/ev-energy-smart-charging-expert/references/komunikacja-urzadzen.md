# Komunikacja z urządzeniami w obiekcie: liczniki, falowniki, magazyny (SunSpec, Modbus, MQTT; M-Bus/DLMS, CAN)

Źródła: definicje modeli SunSpec z repozytorium SunSpec Alliance `github.com/sunspec/models` (commit `90b4a33`, licencja
Apache 2.0 `[SUNSPEC-LIC]`): schemat modelu `[SUNSPEC-SCHEMA]`, model 1 `[SUNSPEC-M1]`, liczniki 201 i 203
`[SUNSPEC-M201]` `[SUNSPEC-M203]`, DER 701, 702, 704, 713 `[SUNSPEC-M701]` `[SUNSPEC-M702]` `[SUNSPEC-M704]`
`[SUNSPEC-M713]`, bateria 802 `[SUNSPEC-M802]`; SunSpec Information Model Specification, dokument 12041, wersja 1.9
`[SUNSPEC-IM]` (`sources/sunspec.yaml`); Modbus Application Protocol Specification V1.1b3 (2012) `[MODBUS-AP]`, Modbus
over Serial Line V1.02 (2006) `[MODBUS-SL]` i Modbus Messaging on TCP/IP Implementation Guide V1.0b (2006)
`[MODBUS-TCP]` (`sources/modbus.yaml`); MQTT 5.0 (OASIS Standard, 2019) `[MQTT5]` i MQTT 3.1.1 z erratą 01
(OASIS Standard Incorporating Approved Errata 01, 2015) `[MQTT311]` (`sources/oasis-mqtt.yaml`); OCPP 2.0.1 i 2.1
część 2 `[201-P2]` `[21-P2]` w miejscach, gdzie OCPP mówi o protokołach obiektu. Zdania **Wniosek** to rekomendacje.
Dokumenty Modbus i SunSpec IM dostarczył ręcznie właściciel projektu (strony wydawców blokują pobieranie automatyczne).

**Najpierw ograniczenie.** Nie da się sprawdzić specyfikacji „SunSpec Modbus” i dokumentów towarzyszących SunSpec IM
(PICS, Model Data Exchange, pliki SMDX), M-Bus i DLMS/COSEM oraz CAN (ISO 11898): strony wydawców odrzucają pobieranie
automatyczne albo są zablokowane, a część norm jest płatna (sekcja 14). Ten plik opisuje model danych SunSpec (sekcje
2–6 i 11), Modbus: protokół aplikacyjny, linię szeregową RTU/ASCII i Modbus TCP (sekcje 8–10), oraz MQTT (sekcja 7).
Nie opisuje transportu M-Bus/DLMS ani CAN.

Pliki JSON SunSpec nie mają numerów sekcji. Znacznik wskazuje cały plik modelu, a nazwę punktu (np. `TotWhImp`) podaję w
tekście. Sprawdzasz ją w pliku, w polu `name`. SunSpec IM też nie ma numerowanych sekcji: znacznik `[SUNSPEC-IM]`
wskazuje cały dokument, a nagłówek sekcji (np. „Scale Factors”) i stronę podaję w tekście.

## Spis treści
1. Gdzie to się styka z OCPP
2. Budowa modelu SunSpec
3. Model 1: identyfikacja urządzenia
4. Liczniki (201, 203): pomiar przyłącza do równoważenia mocy
5. Falownik i DER (701, 702, 704)
6. Magazyn energii (713, 802)
7. MQTT: transport komunikatów między urządzeniami a EMS
8. Modbus: protokół aplikacyjny (model danych, adresowanie, kody funkcji, wyjątki)
9. Modbus na linii szeregowej: RTU i ASCII
10. Modbus TCP
11. SunSpec na Modbus: mapa rejestrów, typy, współczynniki skali, wartości niezaimplementowane
12. Wnioski dla EMS i równoważenia mocy
13. Rozbieżności i luki w modelach i dokumentach
14. Czego nie da się sprawdzić

## 1. Gdzie to się styka z OCPP
- OCPP nie definiuje komunikacji z licznikiem, falownikiem ani EMS w obiekcie. System zewnętrzny łączy się ze stacją
  „with any protocol that is supported by the Charging Station for this purpose, like Modbus, EEBUS, and even OCPP”.
  Stacja zapisuje taki limit jako profil `ChargingStationExternalConstraints` `[201-P2 K §2.4]`. Co dalej robi stacja
  i CSMS (K11–K13, `NotifyChargingLimitRequest`), opisuje `references/sterowanie-i-topologie.md`, sekcja 3.
- OCPP 2.1 (K27, EMS i lokalna generacja): gdy system zewnętrzny podaje limit protokołem innym niż OCPP („e.g.
  ModBus”), stacja może go odwzorować jako profil `Absolute` wymieniany przy każdej zmianie albo jako profil `Dynamic`
  z jednym okresem i `operationMode = ExternalLimits`. Wybór należy do implementacji stacji `[21-P2 K27]`. Sterowanie
  zewnętrzne przy V2X (Q05, Q06) opisuje `references/v2x-der-ocpp21.md`, sekcja 7.
- OCPP 2.1 przy sterowaniu DER wymienia za IEEE 1547 „IEEE 1815 DNP3 and SunSpec Modbus” jako standardowe interfejsy.
  Nie odwołuje się do nich dalej, ale nie wyklucza ich między operatorem sieci a CSO `[21-P2 R §2.1]`.
  Interfejsem CSO–stacja jest OCPP `[21-P2 R §1]`.
- Jednostki i fazy limitu po stronie OCPP (`W` łącznie, `A` na fazę): `references/profile-ocpp.md`, sekcja 5.

**Wniosek:** odczyt licznika i falownika przez Modbus/SunSpec to sprawa stacji, Local Controllera albo EMS. Do CSMS
trafia już wynik: profil zewnętrzny i zgłoszenie OCPP. Specyfikacje OCPP nie mówią, jak często czytać licznik ani jak
liczyć limit z pomiaru.

## 2. Budowa modelu SunSpec `[SUNSPEC-SCHEMA]`
- Model ma liczbowe `id` (od 1 do 65535) i grupę główną (`group`). Grupa ma typ `group` albo `sync`, liczbę powtórzeń
  `count` (domyślnie 1), listę punktów i podgrup.
- Punkt ma wymagane `name`, `type` i `size` oraz opcjonalne `sf` (współczynnik skali), `units`, `access`, `mandatory`,
  `static`, `symbols` (wartości wyliczeń i bitów) i opisy.
- Typy punktów: `int16`, `int32`, `int64`, `raw16`, `uint16`, `uint32`, `uint64`, `acc16`, `acc32`, `acc64`,
  `bitfield16`, `bitfield32`, `bitfield64`, `enum16`, `enum32`, `float32`, `float64`, `string`, `pad`, `ipaddr`,
  `ipv6addr`, `eui48`, `sunssf`, `count`.
- `access`: `R` albo `RW`, domyślnie `R`. `mandatory`: `M` albo `O`, domyślnie `O`. `static`: `D` albo `S`, domyślnie
  `D`.
- `sf` to liczba od −10 do 10 albo nazwa punktu typu `sunssf`. Tak jest w modelach: `W` ma `sf = W_SF`
  `[SUNSPEC-M203]`.
- **Czego schemat nie określa:** jak przeliczyć wartość ze współczynnikiem skali, co znaczą litery `D`/`S`, w jakich
  jednostkach jest `size` i jak oznacza się punkt niezaimplementowany. Trzy z czterech rozstrzyga SunSpec IM
  (sekcja 11): współczynnik skali przesuwa przecinek dziesiętny, długość modelu liczy się w rejestrach 16-bitowych, a
  każdy typ ma swoją wartość „Not Implemented”. Znaczenia `static` (`D`/`S`) SunSpec IM nie opisuje.
- **Wniosek:** `size` to liczba rejestrów 16-bitowych. SunSpec IM podaje długość modelu (`L`) „in 16-bit registers”, a
  wspólny model ma `L` = 66 z rejestrem wypełnienia albo 65 bez niego (nagłówek „Common Model”) `[SUNSPEC-IM]`. Suma
  `size` punktów modelu 1 bez `ID` i `L` wynosi właśnie 66, a `Md` ma `size = 16` przy opisie „32 chars”
  `[SUNSPEC-M1]`, co zgadza się z zapisem 2 znaków w rejestrze (nagłówek „String Values”) `[SUNSPEC-IM]`.

## 3. Model 1: identyfikacja urządzenia `[SUNSPEC-M1]`
- Opis grupy: „All SunSpec compliant devices must include this as the first model”.
- Punkty obowiązkowe (`M`): `ID` (stała 1), `L` (długość modelu), `Mn` (producent: „Well known value registered with
  SunSpec for compliance”), `Md` (model), `SN` (numer seryjny). `Opt` i `Vr` (wersja) są opcjonalne.
- `DA` (RW) to „Modbus device address”. Według pola `detail` jest obowiązkowy dla urządzeń SunSpec RTU, które muszą
  obsługiwać wartości 1–247.

**Wniosek:** przy uruchomieniu obiektu zapisuj `Mn`, `Md`, `SN` i `Vr` każdego urządzenia w konfiguracji EMS lub stacji.
Wymiana licznika albo falownika zmienia wtedy dane identyfikacyjne, co pozwala wykryć urządzenie, którego model
nie był sprawdzony.

## 4. Liczniki (201, 203): pomiar przyłącza do równoważenia mocy
- Model 201 to licznik jednofazowy („single phase (AN or AB) meter”) `[SUNSPEC-M201]`, a model 203 trójfazowy w
  gwiazdę („wye-connect three phase (abcn) meter”) `[SUNSPEC-M203]`.
- Obowiązkowe w 203: prąd całkowity `A` i prądy faz `AphA`, `AphB`, `AphC`; napięcia `PhV`, `PhVphA`–`PhVphC`, `PPV`,
  `PhVphAB`–`PhVphCA`; `Hz`; moc czynna całkowita `W` (`int16`, W); energia `TotWhExp` i `TotWhImp` (`acc32`, Wh);
  flagi zdarzeń `Evt`. Wspólne współczynniki skali: `A_SF`, `V_SF`, `W_SF`, `TotWh_SF` `[SUNSPEC-M203]`.
- **Opcjonalne w 203** są moce czynne faz `WphA`–`WphC`, moce pozorna i bierna, współczynnik mocy i energie fazowe
  `[SUNSPEC-M203]`. W modelu 201 obowiązkowe są `A`, `AphA`, `Hz`, `W`, `W_SF`, `TotWhExp`, `TotWhImp`, a napięcie
  `PhV` jest opcjonalne `[SUNSPEC-M201]`.
- Flagi `Evt` w 203 obejmują m.in. `M_EVENT_Power_Failure`, `M_EVENT_Under_Voltage`, `M_EVENT_Over_Current`,
  `M_EVENT_Over_Voltage`, `M_EVENT_Missing_Sensor` `[SUNSPEC-M203]`.
- Model 203 **nie określa znaku** `W` (opis: „Total Real Power”) ani kierunku import/eksport względem punktu
  pomiaru. Energię rozdziela na `TotWhImp` („Total Real Energy Imported”) i `TotWhExp` `[SUNSPEC-M203]`.

**Wniosek:**
- do limitu przyłącza w `A` na fazę (OCPP AC) potrzebujesz prądów fazowych, a te są w 203 obowiązkowe. Moc fazowa
  `WphX` jest opcjonalna, więc nie zakładaj jej bez sprawdzenia konkretnego urządzenia;
- znak `W` i strona przyłącza (sieć czy obiekt) ustalasz przy uruchomieniu, np. testem z obciążeniem o znanym
  kierunku, i zapisujesz w konfiguracji. Model tego nie rozstrzyga;
- `M_EVENT_Missing_Sensor` albo `M_EVENT_Power_Failure` to sygnał, że pomiar nie nadaje się do sterowania. Wtedy
  stacja albo EMS przechodzi na bezpieczny limit stały (por. `ChargingStationMaxProfile` w
  `references/profile-ocpp.md`, sekcja 7).

## 5. Falownik i DER (701, 702, 704)
- **701 DER AC Measurement** `[SUNSPEC-M701]`:
  - `W`: „Active power is positive for DER generation and negative for absorption”. Znak współczynnika mocy „should be
    the sign of active power”;
  - energia rozdzielona na `TotWhInj` (oddana, kwadranty 1 i 4) i `TotWhAbs` (pobrana, kwadranty 2 i 3), typ `uint64`;
  - stan: `St` (`OFF`, `ON`), `InvSt` (m.in. `RUNNING`, `THROTTLED`, `FAULT`, `STANDBY`), `ConnSt` (`DISCONNECTED`,
    `CONNECTED`), alarmy `Alrm`;
  - ograniczenie mocy: `ThrotPct` (procent mocy maksymalnej) i `ThrotSrc` (źródło, m.in. `MAX_W`, `FIXED_W`,
    `VOLT_WATT`, `FREQ_WATT`, `SCHEDULED`, `DERATED`);
  - moce i napięcia faz `WL1`–`WL3`, `VL1`–`VL3`. W 701 wszystkie punkty pomiarowe są opcjonalne, a obowiązkowe są
    tylko `ID`, `L` i `ACType`. W 704 obowiązkowe są tylko `ID` i `L`.
- **702 DER Capacity** `[SUNSPEC-M702]`: znamionowe `WMaxRtg`, `WChaRteMaxRtg`, `WDisChaRteMaxRtg` (tylko odczyt) oraz
  nastawy `WMax`, `WChaRteMax`, `WDisChaRteMax` (RW), opisane jako ustawienia korygujące wartości znamionowe.
- **704 DER AC Controls** `[SUNSPEC-M704]` (wszystkie punkty sterujące opcjonalne):
  - limit mocy maksymalnej w procentach: `WMaxLimPctEna`, `WMaxLimPct`;
  - zadana moc czynna: `WSetEna`, `WSetMod` (`W_MAX_PCT` albo `WATTS`), `WSet` (`int32`, W), `WSetPct`. Komentarz w
    modelu: „Set Active Power Level (may be negative for charging)”;
  - każda nastawa ma **powrót po czasie** (reversion): wartość zapasową (`…Rvrt`), czas (`…RvrtTms`, s), pozostały czas
    (`…RvrtRem`) i włącznik (`…EnaRvrt`);
  - rampa `WRmp` (`%Max/Sec`), moc bierna `VarSet…`, współczynnik mocy `PFWInj…`/`PFWAbs…`, `AntiIslEna`.

**Wniosek:**
- falownik i licznik przyłącza mają w SunSpec **różnie opisany znak mocy**: 701 określa `W` jako dodatnie przy
  generacji, a 203 znaku nie określa. W EMS sprowadzaj obie wielkości do jednej konwencji, zanim policzysz moc dostępną
  dla ładowania;
- nastawę falownika ustawianą z EMS ustawiaj z czasem powrotu (`WMaxLimPctRvrtTms` albo `WSetRvrtTms`). Dzięki temu po
  utracie łączności falownik sam wraca do wartości zapasowej. To ten sam wzorzec co `maxOfflineDuration` w OCPP 2.1
  (`references/v2x-der-ocpp21.md`, sekcja 11).

## 6. Magazyn energii (713, 802)
- **713 DER Storage Capacity** `[SUNSPEC-M713]`: `WHRtg` (energia znamionowa), `WHAvail` z definicją „WHAvail = WHRtg *
  SoC * SoH”, `SoC`, `SoH`, `Sta` (`OK`, `WARNING`, `ERROR`). „SOC shall be fixed to 0% for DER without storage
  capabilities”.
- **802 Battery Base Model** `[SUNSPEC-M802]`:
  - obowiązkowe są m.in.: `AHRtg`, `WHRtg`, `WChaRteMax`, `WDisChaRteMax` („Nameplate Max Charge/Discharge Rate”, W DC), `SoC`,
    `LocRemCtl` (`REMOTE` = 0, `LOCAL` = 1; „Maps to DRCC.LocRemCtl in IEC 61850”), `Typ`, `State`, zdarzenia `Evt1`,
    napięcie `V`, prąd `A`, moc `W`, `AlmRst`, `SetOp` (`CONNECT`, `DISCONNECT`) i `SetInvState`;
  - rezerwy SoC ustawiane z zewnątrz (RW, opcjonalne): `SoCRsvMin`, `SocRsvMax`, w procentach `WHRtg`;
  - sygnały życia: `Hb` (bateria) i `CtrlHb` (sterownik, RW), opisane jako „incremented every second with periodic
    resets to zero”;
  - chwilowe limity prądu `AChaMax` i `ADisChaMax` (zawsze bez znaku). Gdy ich brak, bateria musi mieć `VMax` i
    `VMin`, i odwrotnie.

**Wniosek:**
- energię, którą magazyn może oddać na ładowanie, licz z `WHAvail` (713), gdy jest dostępny. W przeciwnym razie z `WHRtg`
  i `SoC` pomniejszonych o rezerwę `SoCRsvMin`, nie z samego `SoC`;
- przed sterowaniem sprawdź `LocRemCtl`. W trybie `LOCAL` sterowanie z EMS nie powinno działać (to wniosek z nazwy i
  odwzorowania na IEC 61850, model nie opisuje zachowania);
- `CtrlHb` daje baterii sposób wykrycia utraty sterownika. Model nie mówi jednak, co bateria ma wtedy zrobić.

## 7. MQTT: transport komunikatów między urządzeniami a EMS
Źródła: MQTT 5.0 `[MQTT5]` i MQTT 3.1.1 z erratą 01 `[MQTT311]`. Gdy nie piszę inaczej, opis dotyczy 5.0, a różnice
3.1.1 podaję osobno. Identyfikatory wymagań w nawiasach, np. (MQTT-3.1.2-4), to oznaczenia z MQTT 5.0. W 3.1.1 te
same reguły mają często inne numery. Znacznik wskazuje sekcję, w której stoi wymaganie. MQTT 3.1.1 jest też normą ISO/IEC 20922:2016 `[MQTT5 §1.8.1]`; tekstu ISO nie
porównywałem.

### 7.1 Role i model publish/subscribe
- **Client** otwiera połączenie sieciowe do serwera, publikuje komunikaty aplikacyjne, subskrybuje komunikaty, które
  chce odbierać, wypisuje się z subskrypcji i zamyka połączenie. **Server** pośredniczy między klientami, które
  publikują, a klientami, które subskrybują: przyjmuje połączenia i komunikaty, obsługuje subskrypcje i przekazuje
  komunikaty pasujące do subskrypcji `[MQTT5 §1.2]`. Oba wydania mówią „Server”. Słowo „broker” w ich tekście nie
  występuje.
- Komunikat aplikacyjny niesie dane (payload), QoS, właściwości i nazwę tematu (Topic Name). Subskrypcja to filtr
  tematów (Topic Filter) i maksymalny QoS, związana z jedną sesją `[MQTT5 §1.2]`.
- Subskrypcje współdzielone (Shared Subscription: komunikat trafia tylko do jednej z sesji) są nowe w 5.0. We
  wcześniejszych wersjach wszystkie subskrypcje są niewspółdzielone `[MQTT5 §1.2]` `[MQTT5 §4.8]`.
- Transport: MQTT wymaga uporządkowanego, bezstratnego strumienia bajtów w obu kierunkach. Komentarz nienormatywny
  wymienia TCP/IP, TLS i WebSocket. Porty TCP 8883 (TLS) i 1883 (bez TLS) są zarejestrowane w IANA. Transport
  bezpołączeniowy, np. UDP, sam w sobie się nie nadaje `[MQTT5 §4.2]` `[MQTT311 §4.2]`.

### 7.2 QoS: gwarancje dostarczenia
- QoS dotyczy jednego odcinka, od nadawcy do odbiorcy. Klient i serwer mogą być jednym i drugim. Serwer dostarcza
  komunikat każdemu subskrybentowi osobno, a QoS na wyjściu może być inny niż na wejściu `[MQTT5 §4.3]`.
- **QoS 0 (at most once):** odbiorca nie odpowiada, nadawca nie ponawia. Komunikat dociera raz albo wcale
  `[MQTT5 §4.3.1]`.
- **QoS 1 (at least once):** PUBLISH ma Packet Identifier i jest potwierdzany pakietem PUBACK. Po wysłaniu PUBACK
  odbiorca traktuje kolejny PUBLISH z tym samym identyfikatorem jako nowy komunikat (MQTT-4.3.2-5) `[MQTT5 §4.3.2]`.
  Duplikaty są więc możliwe.
- **QoS 2 (exactly once):** „for use when neither loss nor duplication of messages are acceptable”, kosztem większego
  narzutu. Potwierdzenie ma dwa kroki: PUBREC, potem PUBREL i PUBCOMP `[MQTT5 §4.3.3]`.
- QoS komunikatu dostarczonego subskrybentowi to minimum z QoS publikacji i maksymalnego QoS przyznanego przez serwer
  (MQTT-3.8.4-8) `[MQTT5 §3.8.4]`.
- Ponowne wysłanie niepotwierdzonych PUBLISH (QoS > 0) i PUBREL jest wymagane tylko po ponownym połączeniu z
  Clean Start = 0 i istniejącą sesją. W innym momencie ponawiać nie wolno (MQTT-4.4.0-1) `[MQTT5 §4.4]`.
- Kolejność: przy subskrypcjach niewspółdzielonych serwer domyślnie traktuje każdy temat jako uporządkowany (Ordered
  Topic). Komunikaty od jednego klienta, w jednym temacie i z tym samym QoS, przekazuje w kolejności otrzymania
  (MQTT-4.6.0-5, MQTT-4.6.0-6) `[MQTT5 §4.6]`.
- Przykład z samego standardu (nienormatywny): system odczytu liczników energii może używać QoS 1, by chronić odczyty
  przed utratą w sieci `[MQTT5 §4.1.2]`.

**Wniosek:**
- cykliczny pomiar przyłącza wysyłaj z QoS 0 albo 1. Kolejny odczyt i tak zastąpi poprzedni, a EMS musi sam ocenić
  świeżość danych, bo QoS nie mówi nic o wieku komunikatu;
- polecenie (limit, nastawa) wysyłaj z QoS 1 i z treścią, której powtórzenie niczego nie psuje, np. wartość
  bezwzględna zamiast „zmniejsz o”. QoS 2 wybierz tylko wtedy, gdy duplikat byłby szkodliwy i obie strony go obsługują.

### 7.3 Komunikaty zachowane (retained)
- Gdy klient wyśle PUBLISH z RETAIN = 1, serwer zastępuje poprzedni zachowany komunikat w tym temacie i przechowuje
  nowy dla przyszłych subskrybentów (MQTT-3.3.1-5). Pusty payload usuwa zachowany komunikat (MQTT-3.3.1-6)
  `[MQTT5 §3.3.1.3]` `[MQTT311 §3.3.1.3]`.
- Zachowany komunikat z QoS 0 serwer SHOULD przechować, ale MAY go w każdej chwili odrzucić. W 5.0 zachowany komunikat
  może też wygasnąć `[MQTT5 §3.3.1.3]`.
- Tylko w 5.0: opcja subskrypcji Retain Handling (0: wysyłaj zachowane, 1: tylko przy nowej subskrypcji, 2: nie
  wysyłaj) i Retain As Published `[MQTT5 §3.3.1.3]`.
- Zachowane komunikaty nie należą do stanu sesji i nie znikają, gdy sesja się kończy `[MQTT5 §4.1]`
  `[MQTT311 §3.1.2.4]`. Komentarz nienormatywny: przydają się, gdy wydawca publikuje stan nieregularnie. Nowy
  subskrybent dostaje wtedy od razu ostatni stan `[MQTT5 §3.3.1.3]`.

**Wniosek:** stan urządzenia (online/offline, tryb pracy, konfigurację) publikuj jako komunikat zachowany. Polecenia
sterujące z flagą RETAIN są ryzykowne: urządzenie po restarcie dostanie ostatni zachowany limit, nawet bardzo stary.
Jeśli już go używasz, w 5.0 ustaw Message Expiry Interval (sekcja 7.4), a w 3.1.1 dodaj znacznik czasu w payloadzie.

### 7.4 Sesja, Clean Start i wygasanie
- Stan sesji po stronie serwera obejmuje: samo istnienie sesji, subskrypcje, niepotwierdzone komunikaty QoS 1 i 2,
  komunikaty QoS 1 i 2 czekające na wysłanie (opcjonalnie także QoS 0) oraz, w 5.0, komunikat Will z opóźnieniem.
  Klient przechowuje swoje niepotwierdzone komunikaty QoS 1 i 2 `[MQTT5 §4.1]`.
- **MQTT 3.1.1, Clean Session:** przy wartości 1 sesja trwa tyle, co połączenie. Przy 0 serwer wznawia sesję
  identyfikowaną przez Client Identifier, a po rozłączeniu przechowuje komunikaty QoS 1 i 2 pasujące do subskrypcji
  (MQTT-3.1.2-5) `[MQTT311 §3.1.2.4]`. Jak długo, standard nie określa. Komentarz nienormatywny mówi tylko o limitach
  pamięci i politykach administracyjnych, np. maksymalnym czasie przechowywania stanu `[MQTT311 §4.1]`.
- **MQTT 5.0, Clean Start i Session Expiry Interval:** Clean Start = 1 odrzuca istniejącą sesję (MQTT-3.1.2-4). Przy 0
  serwer wznawia sesję albo tworzy nową `[MQTT5 §3.1.2.4]`. Session Expiry Interval podaje się w sekundach. Brak
  albo 0 oznacza koniec sesji razem z połączeniem, 0xFFFFFFFF sesję, która nie wygasa. Przy wartości > 0 stan jest
  przechowywany po rozłączeniu (MQTT-3.1.2-23) `[MQTT5 §3.1.2.11.2]`.
- Odpowiedniki według komentarza nienormatywnego w 5.0: Clean Start = 1 z Session Expiry Interval = 0 odpowiada
  CleanSession = 1 z 3.1.1, a Clean Start = 0 bez Session Expiry Interval odpowiada CleanSession = 0. Klient z
  przerywaną łącznością może ustawić krótki Session Expiry Interval. Jeśli nie wróci przed wygaśnięciem, komunikaty
  przepadają `[MQTT5 §3.1.2.11.2]`.
- **Message Expiry Interval (tylko 5.0):** właściwość PUBLISH, czas życia komunikatu w sekundach. Jeśli upłynie, zanim
  serwer zacznie przekazywać komunikat subskrybentowi, serwer usuwa jego kopię dla tego subskrybenta (MQTT-3.3.2-5).
  Bez tej właściwości komunikat nie wygasa `[MQTT5 §3.3.2.3.3]`. W tekście MQTT 3.1.1 z erratą nie ma wygasania
  sesji ani komunikatów: słowo „expiry” w nim nie występuje `[MQTT311]`.
- **Kody przyczyny (tylko 5.0):** CONNACK, PUBACK, PUBREC, PUBREL, PUBCOMP, DISCONNECT i AUTH niosą jednobajtowy
  Reason Code, a SUBACK i UNSUBACK listę takich kodów. Wartości poniżej 0x80 oznaczają sukces, od 0x80 wzwyż błąd
  `[MQTT5 §2.4]`. MQTT 3.1.1 nie ma Reason Code. CONNACK niesie kod odpowiedzi połączenia (Connect Return code)
  `[MQTT311 §3.2.2.3]`, a SUBACK listę kodów odpowiedzi dla filtrów tematów `[MQTT311 §3.9.3]`.

**Wniosek:** urządzenie, które ma odebrać polecenie wysłane podczas jego przerwy w łączności, potrzebuje sesji
trwałej (3.1.1: CleanSession = 0, w 5.0 Session Expiry Interval > 0) i subskrypcji z QoS ≥ 1. Do tego w 5.0 polecenie
z Message Expiry Interval krótszym niż czas, po którym limit traci sens. Pamiętaj, że w sesji czekają komunikaty, nie
tylko ostatni stan.

### 7.5 Keep Alive i Will: wykrywanie utraty urządzenia
- **Keep Alive** to liczba sekund (16 bitów): najdłuższy dopuszczalny odstęp między pakietami wysyłanymi przez
  klienta. Gdy klient nie ma nic do wysłania, wysyła PINGREQ (MQTT-3.1.2-20). Jeśli serwer nie dostanie od klienta
  żadnego pakietu w ciągu 1,5 × Keep Alive, zamyka połączenie tak, jakby padła sieć (MQTT-3.1.2-22). Wartość 0
  wyłącza mechanizm. Maksimum to 18 h 12 min 15 s, a typowa wartość według komentarza nienormatywnego to „a few
  minutes” `[MQTT5 §3.1.2.10]` `[MQTT311 §3.1.2.10]`. Tylko w 5.0 serwer może podać w CONNACK własny Server Keep
  Alive, którego klient musi użyć (MQTT-3.1.2-21) `[MQTT5 §3.1.2.10]`.
- **Will Message** to komunikat, który serwer publikuje po zamknięciu połączenia, gdy nie zostało zamknięte normalnie
  `[MQTT5 §1.2]`. Klient podaje go w CONNECT: Will Flag, Will QoS, Will Retain, Will Topic i treść (w 5.0 pole Will
Payload, w 3.1.1 Will Message). Przykładowe
  sytuacje: błąd wejścia/wyjścia lub sieci, brak komunikacji w czasie Keep Alive, zamknięcie połączenia przez klienta
  bez DISCONNECT (w 5.0: bez DISCONNECT z kodem 0x00), zamknięcie przez serwer (w 3.1.1: z powodu błędu protokołu).
  Po DISCONNECT (w 5.0 z kodem 0x00) serwer usuwa Will bez publikacji `[MQTT5 §3.1.2.5]` `[MQTT311 §3.1.2.5]`.
- Will Retain = 1 każe opublikować Will jako komunikat zachowany (MQTT-3.1.2-15) `[MQTT5 §3.1.2.7]`.
- Serwer SHOULD opublikować Will niezwłocznie. Przy awarii albo wyłączeniu serwera MAY to odłożyć do ponownego
  uruchomienia `[MQTT5 §3.1.2.5]` `[MQTT311 §3.1.2.5]`.
- Tylko w 5.0: **Will Delay Interval** opóźnia publikację Will. Jeśli klient połączy się ponownie przed jego upływem,
  serwer Will nie wysyła (MQTT-3.1.3-9) `[MQTT5 §3.1.3.2.2]`. DISCONNECT z kodem 0x04 (Disconnect with Will Message)
  kończy połączenie z publikacją Will `[MQTT5 §3.1.2.5]`.

**Wniosek:**
- wzorzec stanu łączności: urządzenie po połączeniu publikuje w swoim temacie statusu zachowany komunikat „online”, a
  jako Will z Will Retain = 1 ustawia „offline” w tym samym temacie. EMS subskrybuje te tematy i przy „offline”
  przechodzi na bezpieczny limit stały (sekcje 4 i 12);
- utratę urządzenia wykryjesz najwcześniej po 1,5 × Keep Alive, w 5.0 jeszcze plus Will Delay Interval. Dobierz Keep
  Alive do tego, jak szybko EMS musi zareagować;
- Will nie zastępuje kontroli świeżości pomiaru: przy awarii serwera publikacja może się opóźnić, a urządzenie może
  być połączone i wysyłać stare albo błędne wartości.

### 7.6 Bezpieczeństwo: co jest normatywne, a co nie
- **Normatywne (tylko 5.0):** implementacje klienta i serwera SHOULD oferować uwierzytelnianie, autoryzację i
  bezpieczną komunikację, np. opisane w rozdziale 5. Zastosowania w infrastrukturze krytycznej i z danymi osobowymi
  są „strongly advised” z nich korzystać `[MQTT5 §1.6]`. W 3.1.1 odpowiednika tego zdania nie znalazłem.
- **Rozdział 5 jest nienormatywny w obu wydaniach.** 5.0 ma tytuł „Security (non-normative)” i mówi, że daje ogólne
  wskazówki, by nie ograniczać wyboru. Dobór technologii bezpieczeństwa należy do implementującego `[MQTT5 §5.1]`.
  3.1.1: „provided for guidance only and is Non Normative”. MQTT jako protokół transportowy dotyczy tylko przesyłania
  komunikatów, a zabezpieczenia zapewnia implementujący, „commonly” przez TLS `[MQTT311 §5.1]`.
- TLS w obu wydaniach to odwołanie do RFC 5246. Serwer z TLS powinien używać portu TCP 8883 `[MQTT5 §5.1]`
  `[MQTT311 §5.1]`. Status tego zalecenia w 3.1.1: sekcja 13.
- **Uwierzytelnianie klienta:** CONNECT ma pola User Name i Password, a ich użycie zależy od implementacji (własny
  mechanizm, LDAP, tokeny OAuth). Przesyłanie danych uwierzytelniających jawnym tekstem naraża na ataki
  man-in-the-middle i powtórzenia. Serwer może uwierzytelnić klienta certyfikatem TLS `[MQTT5 §5.4.1]`. 5.0 pozwala
  wysłać hasło bez nazwy użytkownika, czego 3.1.1 nie dopuszczał `[MQTT5 §3.1.2.9]`. Tylko 5.0 ma uwierzytelnianie
  rozszerzone (pakiety AUTH, challenge/response) `[MQTT5 §4.12]`.
- **Autoryzacja:** serwer powinien sprawdzić, czy klient może używać danego Client Identifier, bo identyfikator daje
  dostęp do stanu sesji. Powinien też ograniczać publikację i subskrypcję tematów, zwłaszcza filtrów o szerokim
  zakresie, takich jak `#` `[MQTT5 §5.4.2]`.
- **Uwierzytelnienie serwera:** protokół nie jest symetryczny. Przy podstawowym uwierzytelnianiu klient nie ma jak
  uwierzytelnić serwera. Może to zrobić certyfikatem serwera w TLS (z SNI, gdy kilka nazw dzieli adres IP) albo
  uwierzytelnianiem rozszerzonym 5.0 `[MQTT5 §5.4.3]`.
- **Poufność:** TLS może szyfrować transmisję, ale istnieją zestawy szyfrów z szyfrowaniem NULL, których należy
  unikać. Szyfrowanie samego payloadu nie chroni nazwy tematu `[MQTT5 §5.4.5]` `[MQTT311 §5.4.5]`.
- Implementacje z TLS powinny sprawdzać, czy certyfikat odpowiada nazwie hosta. Mogą sprawdzać CRL i OCSP
  `[MQTT5 §5.4.7]`. Profile bezpieczeństwa (przykład warstw): komunikacja jawna, sieć zabezpieczona (VPN), transport
  zabezpieczony TLS, profile branżowe `[MQTT5 §5.4.12]`.

**Wniosek:** standard nie wymusza TLS ani żadnej metody uwierzytelniania. W specyfikacji projektu albo umowie z
dostawcą zapisz więc wprost: TLS na porcie 8883, weryfikacja certyfikatu serwera przez urządzenie, uwierzytelnienie
urządzenia (certyfikat klienta albo dane w CONNECT, nigdy jawnym tekstem bez TLS) i lista dostępu do tematów dla
każdego Client Identifier. Urządzenie w obiekcie nie powinno móc subskrybować `#`.

### 7.7 Czego MQTT nie określa
- **Treści komunikatu:** „The content and format of the data is application specific” `[MQTT5 §3.3.3]`. 5.0 dodaje
  tylko Payload Format Indicator (nieokreślone bajty albo UTF-8) i Content Type, którego wartość ustalają aplikacja
  wysyłająca i odbierająca `[MQTT5 §3.3.2.3.2]` `[MQTT5 §3.3.2.3.9]`.
- **Struktury tematów:** standard określa tylko składnię. Separator poziomów to `/`, `#` pasuje do dowolnej liczby
  poziomów, `+` do jednego `[MQTT5 §4.7.1.1]` `[MQTT5 §4.7.1.2]` `[MQTT5 §4.7.1.3]`. Wielkość liter ma znaczenie, a
  temat może zdefiniować administrator albo serwer może go utworzyć przy pierwszym użyciu `[MQTT5 §4.7.3]`. Tematy
  zaczynające się od `$` nie pasują do filtrów zaczynających się od wieloznacznika. `$SYS/` to według komentarza
  nienormatywnego przyjęty zwyczajowo prefiks informacji serwera `[MQTT5 §4.7.2]`.
- MQTT nie definiuje więc tematów ani formatu danych dla stacji ładowania, liczników, falowników czy magazynów: nazw,
  jednostek, znaku mocy, znaczników czasu. W źródłach z rejestru takiego profilu nie ma.

**Wniosek:** schemat tematów i payloadu ustalasz w projekcie albo bierzesz z dokumentacji producenta. Zapisz w nim
jednostki, znak mocy (por. sekcje 4 i 5), znacznik czasu pomiaru i wersję schematu. Nazwy punktów SunSpec (sekcje
3–6) mogą posłużyć jako nazwy pól, ale to wybór projektu, a nie reguła SunSpec ani MQTT.

## 8. Modbus: protokół aplikacyjny (model danych, adresowanie, kody funkcji, wyjątki)
Źródło: MODBUS Application Protocol Specification V1.1b3 `[MODBUS-AP]`. Kodowanie kodów funkcji jest tylko tu; przewodnik
TCP do niego odsyła `[MODBUS-TCP §1.1]`.

### 8.1 PDU, ADU i rozmiar
- Modbus to protokół warstwy aplikacji (poziom 7 OSI), typu żądanie–odpowiedź, klient–serwer. Działa na TCP/IP
  (zarezerwowany port 502), na asynchronicznej linii szeregowej (EIA/TIA-232-E, EIA-422, EIA/TIA-485-A, światłowód,
  radio) i w sieci MODBUS PLUS `[MODBUS-AP §1.1]`.
- PDU (kod funkcji + dane) nie zależy od warstwy niższej. Odwzorowanie na konkretną sieć dodaje pola i tworzy ADU
  (np. adres i kontrolę błędów) `[MODBUS-AP §4.1]`.
- Kod funkcji to 1 bajt, poprawne wartości 1–255, przy czym 128–255 są zarezerwowane dla odpowiedzi wyjątkowych. Kod 0
  jest niepoprawny. Odpowiedź normalna powtarza kod funkcji żądania `[MODBUS-AP §4.1]`.
- **Rozmiar:** PDU ma najwyżej 253 bajty (ograniczenie z pierwszej implementacji szeregowej: ADU RS485 = 256 bajtów
  = adres 1 + PDU 253 + CRC 2). ADU Modbus TCP = 253 + nagłówek MBAP 7 = 260 bajtów `[MODBUS-AP §4.1]`.
- Specyfikacja zaleca obsługę limitu czasu po stronie klienta, żeby nie czekać w nieskończoność na odpowiedź
  `[MODBUS-AP §4.1]`.

### 8.2 Kodowanie bajtów
- Adresy i dane są w porządku big-endian: najpierw bajt najbardziej znaczący, np. rejestr 0x1234 to bajty 0x12, 0x34
  `[MODBUS-AP §4.2]`. W odpowiedzi na odczyt rejestrów każdy rejestr to dwa bajty, pierwszy z bitami starszymi
  `[MODBUS-AP §6.3]`.
- **Czego specyfikacja Modbus nie określa:** kolejności rejestrów dla wartości 32- i 64-bitowych ani kodowania liczb
  zmiennoprzecinkowych. Protokół zna tylko bity i rejestry 16-bitowe (sekcja 8.3); znaczenia wartości nie zna (opis
  kodu wyjątku 03, `[MODBUS-AP §7]`). Dla urządzeń SunSpec kolejność określa SunSpec IM (sekcja 11.2).

### 8.3 Model danych i adresowanie
- Cztery tablice podstawowe `[MODBUS-AP §4.3]`:

| Tablica | Obiekt | Dostęp |
|---|---|---|
| Discrete Inputs | 1 bit | tylko odczyt |
| Coils | 1 bit | odczyt i zapis |
| Input Registers | słowo 16-bitowe | tylko odczyt |
| Holding Registers | słowo 16-bitowe | odczyt i zapis |

- Podział na wejścia/wyjścia i bity/słowa nie narzuca zachowania aplikacji. Tablice mogą się na siebie nakładać (te same
  dane dostępne różnymi funkcjami). Każda tablica pozwala adresować 65536 elementów `[MODBUS-AP §4.3]`.
- **Adres w PDU a numer elementu:** w PDU każdy element ma adres 0–65535, a w modelu danych elementy są numerowane od 1
  do n. Element o numerze X ma w PDU adres X−1. Powiązanie modelu danych z pamięcią urządzenia zależy w całości od
  producenta `[MODBUS-AP §4.4]`. Przykład z opisu funkcji 03: rejestry o numerach 1–16 mają adresy 0–15
  `[MODBUS-AP §6.3]`.

**Wniosek:** przy każdej mapie rejestrów z dokumentacji urządzenia ustal, czy podaje numery (od 1) czy adresy PDU (od 0).
Pomyłka daje odczyt rejestru przesuniętego o jeden, często bez żadnego błędu protokołu.

### 8.4 Kody funkcji do odczytu liczników i falowników oraz zapisu nastaw

| Kod | Funkcja | Zakres ilości w jednym żądaniu | Znacznik |
|---|---|---|---|
| 01 (0x01) | Read Coils | 1–2000 cewek | `[MODBUS-AP §6.1]` |
| 02 (0x02) | Read Discrete Inputs | 1–2000 wejść | `[MODBUS-AP §6.2]` |
| 03 (0x03) | Read Holding Registers | 1–125 (0x7D) rejestrów | `[MODBUS-AP §6.3]` |
| 04 (0x04) | Read Input Registers | 1–125 rejestrów | `[MODBUS-AP §6.4]` |
| 05 (0x05) | Write Single Coil | 1 cewka: 0xFF00 = ON, 0x0000 = OFF, inne wartości niedozwolone | `[MODBUS-AP §6.5]` |
| 06 (0x06) | Write Single Register | 1 rejestr | `[MODBUS-AP §6.6]` |
| 15 (0x0F) | Write Multiple Coils | 1–1968 (0x07B0) cewek | `[MODBUS-AP §6.11]` |
| 16 (0x10) | Write Multiple Registers | 1–123 (0x7B) rejestrów | `[MODBUS-AP §6.12]` |
| 23 (0x17) | Read/Write Multiple Registers | odczyt 1–125 (0x7D), zapis 1–121 (0x79) | `[MODBUS-AP §6.17]` |
| 43/14 (0x2B/0x0E) | Read Device Identification | obiekty identyfikacji | `[MODBUS-AP §6.21]` |

- Odpowiedź na 05 i 06 to echo żądania, wysłane po zapisie `[MODBUS-AP §6.5]` `[MODBUS-AP §6.6]`. Odpowiedź na 16 zawiera
  adres początkowy i liczbę zapisanych rejestrów, bez danych `[MODBUS-AP §6.12]`.
- Funkcja 23 łączy w jednej transakcji jeden zapis i jeden odczyt rejestrów holding; **zapis wykonuje się przed
  odczytem** `[MODBUS-AP §6.17]`.
- Funkcja 43 to MEI (Modbus Encapsulated Interface). Specyfikacja udostępnia tylko typy 13 (CANopen) i 14 (Device
  Identification); pozostałe są zarezerwowane `[MODBUS-AP §6.19]`.
- **43/14 Read Device Identification** `[MODBUS-AP §6.21]`:
  - obiekty podstawowe, obowiązkowe: 0x00 `VendorName`, 0x01 `ProductCode`, 0x02 `MajorMinorRevision`; regularne,
    opcjonalne: 0x03 `VendorUrl`, 0x04 `ProductName`, 0x05 `ModelName`, 0x06 `UserApplicationName`; 0x80–0xFF to
    obiekty prywatne producenta (kategoria rozszerzona);
  - kod dostępu (Read Device ID code): 01 podstawowe, 02 regularne, 03 rozszerzone (dostęp strumieniowy), 04 jeden
    obiekt (dostęp indywidualny). Niepoprawny kod daje wyjątek 03, nieznany obiekt przy dostępie 04 wyjątek 02;
  - gdy dane nie mieszczą się w jednej odpowiedzi, serwer ustawia `More Follows` = 0xFF i `Next Object Id`, a klient
    pyta dalej od tego obiektu. Pierwsze żądanie zaczyna od obiektu 0.
- Kody 65–72 i 100–110 to kody definiowane przez użytkownika: ich unikalność nie jest gwarantowana `[MODBUS-AP §5]`.

**Wniosek:** do odczytu pomiarów wystarczą zwykle 03 albo 04 (zależnie od tego, w której tablicy producent umieścił
dane), do nastaw 06 albo 16. Wartość 32-bitową zapisuj jednym żądaniem 16, a nie dwoma 06: między dwoma zapisami
urządzenie może przez chwilę działać na połowie nowej wartości (to wniosek z budowy protokołu, specyfikacja o tym nie
mówi). 43/14 pozwala sprawdzić producenta i wersję oprogramowania niezależnie od mapy rejestrów, o ile urządzenie tę
funkcję obsługuje.

### 8.5 Odpowiedzi wyjątkowe
- Odpowiedź wyjątkowa ma kod funkcji żądania z ustawionym najstarszym bitem (kod + 0x80) i jednobajtowy kod wyjątku
  `[MODBUS-AP §4.1]` `[MODBUS-AP §7]`. Kolejność kontroli po stronie serwera: kod funkcji (wyjątek 1), adres (2),
  wartość (3), wykonanie (4, 5, 6) `[MODBUS-AP §4.5]`.
- Bez odpowiedzi kończą się: żądanie, którego serwer nie odebrał, i żądanie odebrane z błędem transmisji (parzystość,
  LRC, CRC). Klient obsługuje wtedy przekroczenie czasu `[MODBUS-AP §7]`.
- Kody wyjątków `[MODBUS-AP §7]`:

| Kod | Nazwa | Znaczenie (skrót) |
|---|---|---|
| 01 | ILLEGAL FUNCTION | funkcja niedozwolona dla serwera (np. nieobsługiwana albo zły stan serwera) |
| 02 | ILLEGAL DATA ADDRESS | niedozwolony adres albo połączenie adresu początkowego i liczby elementów; przy 100 rejestrach (adresy 0–99) żądanie od 96 na 4 rejestry działa, na 5 rejestrów daje 02 |
| 03 | ILLEGAL DATA VALUE | błąd struktury żądania, np. zła długość. Wprost **nie** oznacza wartości spoza oczekiwań aplikacji, bo protokół nie zna znaczenia rejestrów |
| 04 | SERVER DEVICE FAILURE | nienaprawialny błąd przy wykonaniu |
| 05 | ACKNOWLEDGE | przyjęte, ale wykonanie potrwa długo; zapobiega przekroczeniu czasu po stronie klienta |
| 06 | SERVER DEVICE BUSY | serwer zajęty; klient ma ponowić później |
| 08 | MEMORY PARITY ERROR | błąd spójności przy funkcjach 20 i 21 (rekordy plików) |
| 0A | GATEWAY PATH UNAVAILABLE | bramka nie może zestawić ścieżki (zła konfiguracja albo przeciążenie) |
| 0B | GATEWAY TARGET DEVICE FAILED TO RESPOND | urządzenie za bramką nie odpowiada (zwykle nie ma go w sieci) |

**Wniosek:** w EMS odróżniaj brak odpowiedzi (urządzenie nieosiągalne albo błąd transmisji) od wyjątku 02 (zła mapa
rejestrów, błąd konfiguracji) i od 0A/0B (problem bramki). Tylko pierwszy i ostatni przypadek uzasadniają ponawianie;
02 wymaga poprawy konfiguracji, a nie ponowień.

## 9. Modbus na linii szeregowej: RTU i ASCII
Źródło: MODBUS over Serial Line Specification and Implementation Guide V1.02 `[MODBUS-SL]`.

### 9.1 Master i slave, adresy, broadcast
- Protokół szeregowy to master–slave na poziomie 2 OSI. Rolę klienta pełni master, slave'y są serwerami
  `[MODBUS-SL §1.2]`. Najczęstszy interfejs to dwuprzewodowy RS485; RS232 tylko dla krótkich połączeń punkt–punkt
  `[MODBUS-SL §1.2]`.
- Na magistrali jest **jeden master naraz** i do 247 slave'ów. Komunikację zawsze zaczyna master, slave'y nie nadają
  bez żądania i nie rozmawiają ze sobą. Master prowadzi tylko jedną transakcję naraz `[MODBUS-SL §2.1]`.
- Adresy: 0 = broadcast, 1–247 = adresy slave'ów (unikalne na magistrali), 248–255 zarezerwowane. Master nie ma
  adresu `[MODBUS-SL §2.2]`. Slave wpisuje w odpowiedzi swój adres `[MODBUS-SL §2.3]`.
- **Broadcast:** na żądanie z adresem 0 nikt nie odpowiada. Żądania broadcast są z definicji zapisami, a wszystkie
  urządzenia muszą przyjmować broadcast dla funkcji zapisu `[MODBUS-SL §2.1]`. Po broadcaście master odczekuje
  „turnaround delay”, typowo 100–200 ms `[MODBUS-SL §2.4.1]`.
- Bez repeatera na magistrali RS485 zawsze wolno mieć 32 urządzenia; więcej tylko, gdy producent to dokumentuje
  `[MODBUS-SL §3.4.1]`.

### 9.2 Ramka, tryby RTU i ASCII
- Ramka szeregowa: adres (1 bajt) + PDU + kontrola błędów (CRC w RTU, LRC w ASCII) `[MODBUS-SL §2.3]`.
- Tryb transmisji i parametry portu muszą być takie same dla wszystkich urządzeń na linii. Każde urządzenie musi
  obsługiwać RTU, ASCII jest opcją, domyślny jest RTU `[MODBUS-SL §2.5]`.
- **RTU** `[MODBUS-SL §2.5.1]`: znak ma 11 bitów (start, 8 bitów danych od najmłodszego, parzystość, stop). Parzystość
  even jest wymagana i domyślna; bez parzystości trzeba 2 bitów stopu. Ramka RTU ma najwyżej 256 bajtów (dane 0–252).
- **Odstępy w RTU** `[MODBUS-SL §2.5.1.1]`:
  - ramki rozdziela cisza co najmniej 3,5 czasu znaku (t3,5);
  - przerwa ponad 1,5 czasu znaku (t1,5) między znakami oznacza ramkę niekompletną, którą odbiorca powinien odrzucić;
  - do 19200 b/s oba czasy trzeba dokładnie przestrzegać; powyżej 19200 b/s zaleca się stałe wartości 750 µs (t1,5)
    i 1,750 ms (t3,5).
- **CRC (RTU):** 16 bitów, rejestr startowy 0xFFFF, wielomian 0xA001, liczone tylko z 8 bitów danych każdego znaku.
  W ramce **najpierw bajt młodszy CRC**, potem starszy `[MODBUS-SL §2.5.1.2]` `[MODBUS-SL §6.2.2]`. To odwrotnie niż
  dane, które są big-endian (sekcja 8.2).
- **ASCII** `[MODBUS-SL §2.5.2]` `[MODBUS-SL §2.5.2.1]`: każdy bajt jako dwa znaki ASCII (0–9, A–F), znak 10-bitowy
  (7 bitów danych). Ramka zaczyna się od `:` (0x3A) i kończy CR LF. Między znakami może minąć do 1 s (w sieciach
  rozległych bywa potrzebne 4–5 s). Ramka ma najwyżej 513 znaków.
- **LRC (ASCII):** suma bajtów wiadomości bez przeniesień, potem uzupełnienie do dwóch; bez `:` i CR LF
  `[MODBUS-SL §2.5.2.2]`.

### 9.3 Błędy, czasy i ponowienia
- Slave, który wykryje błąd w ramce (parzystość, CRC/LRC), nie odpowiada `[MODBUS-SL §2.4.2]`. Master czeka do
  upływu „Response time-out”; żądanie do nieistniejącego slave'a też kończy się przekroczeniem czasu `[MODBUS-SL §2.6]`.
- Wartość Response time-out zależy od aplikacji; typowo od 1 s do kilku sekund przy 9600 b/s. Liczba ponowień zależy
  od konfiguracji mastera. Odpowiedź od niewłaściwego slave'a nie zatrzymuje odliczania `[MODBUS-SL §2.4.1]`.
- Prędkości: 9600 i 19200 b/s są wymagane, 19200 jest wymaganym ustawieniem domyślnym; inne opcjonalne. Dokładność
  prędkości: lepiej niż 1% przy nadawaniu, tolerancja 2% przy odbiorze `[MODBUS-SL §3.2]`. Klasy implementacji
  (Basic, Regular) podają inaczej: zob. sekcja 13 `[MODBUS-SL §5]`.

**Wniosek:**
- jedna magistrala RS485 = jeden master. Jeśli licznik przyłącza ma czytać i stacja, i EMS, potrzebny jest jeden
  odpytujący (np. EMS udostępniający wartość dalej) albo osobny port/bramka; dwa mastery na jednej linii to kolizje;
- cykl odczytu policz z czasu ramki, odpowiedzi i Response time-out pomnożonych przez liczbę urządzeń: przy kilku
  urządzeniach i 9600 b/s świeżość pomiaru przyłącza może wynosić sekundy, co trzeba uwzględnić w regulacji mocy;
- nastaw przez broadcast nie da się potwierdzić (brak odpowiedzi). Limit mocy wysyłaj adresowo i sprawdzaj odczytem.

## 10. Modbus TCP
Źródło: MODBUS Messaging on TCP/IP Implementation Guide V1.0b `[MODBUS-TCP]`.

### 10.1 ADU i nagłówek MBAP
- ADU Modbus TCP = nagłówek MBAP + PDU. Pole adresu slave'a z linii szeregowej zastępuje jednobajtowy `Unit
  Identifier` w MBAP. Pole długości w MBAP pozwala odbiorcy znaleźć granice wiadomości, nawet gdy TCP podzielił ją na
  kilka segmentów. ADU nie ma pola kontroli błędów Modbus; przewodnik wskazuje na reguły długości i CRC-32 Ethernetu
  `[MODBUS-TCP §3.1.2]`.
- Pola MBAP (razem 7 bajtów, big-endian) `[MODBUS-TCP §3.1.3]`:

| Pole | Długość | Treść | Klient | Serwer |
|---|---|---|---|---|
| Transaction Identifier | 2 B | parowanie żądania i odpowiedzi | ustawia | kopiuje z żądania |
| Protocol Identifier | 2 B | 0 = Modbus | ustawia | kopiuje z żądania |
| Length | 2 B | liczba następnych bajtów, łącznie z Unit Identifier i danymi | ustawia (żądanie) | ustawia (odpowiedź) |
| Unit Identifier | 1 B | adres urządzenia za bramką (linia szeregowa, MODBUS+) | ustawia | kopiuje z żądania |

- Wszystkie ADU Modbus/TCP idą przez TCP na zarejestrowany port 502 `[MODBUS-TCP §3.1.3]`. Maksymalny ADU: 260 bajtów
  `[MODBUS-AP §4.1]`.

### 10.2 Transakcje i Unit Identifier
- Transaction Identifier musi być w danej chwili unikalny w połączeniu. Na linii szeregowej klient wysyła jedno
  żądanie naraz; w TCP może wysłać kilka bez czekania na odpowiedź, a zgodność obu zachowań zapewnia bramka TCP–RTU.
  Liczba jednoczesnych transakcji klienta (`NumberMaxOfClientTransaction`) to 1–16 zależnie od urządzenia
  `[MODBUS-TCP §4.4.1.2]`.
- **Unit Identifier** `[MODBUS-TCP §4.4.1.2]`:
  - urządzenie za bramką lub mostem: Unit Identifier = adres slave'a (1–247, 0 = broadcast), a adres IP wskazuje
    bramkę;
  - urządzenie podłączone wprost do TCP/IP: Unit Identifier jest zbędny i ma mieć wartość 0xFF (zalecana jako wartość
    nieznacząca: po zmianie adresów IP żądanie trafiające przypadkiem do bramki zostanie odrzucone, a nie wysłane do
    złego urządzenia). Uwaga w tekście: wartość 0 też jest akceptowana (rozbieżność w sekcji 13).
- Klient odrzuca odpowiedź, której Transaction Identifier nie pasuje do żadnej oczekującej transakcji; Protocol
  Identifier musi wynosić 0x0000. Odpowiedź wyjątkowa to dla klienta „positive confirmation”: serwer odebrał żądanie i
  odpowiedział, choć nie wykonał polecenia `[MODBUS-TCP §4.4.1.3]`.
- Serwer odrzuca żądanie z Protocol Identifier różnym od 0. Gdy brak wolnych transakcji (`NumberMaxOfTransaction`),
  odpowiada wyjątkiem 06 (Server Busy) `[MODBUS-TCP §4.4.2.2]`. Kody 0A i 0B generuje bramka `[MODBUS-TCP §4.4.2.5]`.

### 10.3 Połączenia TCP
- Zasady zarządzania połączeniem `[MODBUS-TCP §4.2.1.1]`:
  - połączenie z urządzeniem zalecane jest trzymać otwarte, a nie otwierać i zamykać przy każdej transakcji; klient
    musi jednak przyjąć zamknięcie od serwera;
  - klient powinien otwierać do jednego serwera jak najmniej połączeń (np. jedno na aplikację);
  - w jednym połączeniu może trwać kilka transakcji naraz, rozróżnianych Transaction Identifier;
  - przy komunikacji w obie strony (każda strona jest klientem i serwerem) potrzebne są osobne połączenia;
  - jedna ramka TCP niesie tylko jeden ADU Modbus;
  - przy przekroczeniu liczby połączeń zaleca się zamknąć najdawniej nieużywane; połączenia z adresów „oznaczonych”
    (pula priorytetowa) nie są zamykane z inicjatywy lokalnej.
- Serwer słucha na porcie 502; klient łączy się na zdalny port 502 z portu lokalnego > 1024, innego dla każdego
  połączenia. Po zakończeniu komunikacji połączenie zamyka klient `[MODBUS-TCP §4.2.1.2]`.
- Opcjonalna kontrola dostępu: lista dozwolonych adresów IP klientów; w trybie bezpieczeństwa adresy spoza listy są
  odrzucane `[MODBUS-TCP §4.2.3]`. Innych mechanizmów bezpieczeństwa (uwierzytelnienia, szyfrowania) przewodnik nie
  opisuje.
- Połączenie „półotwarte” po zerwaniu kabla albo restarcie jednej strony wykrywa TCP Keep Alive albo retransmisje TCP
  `[MODBUS-TCP §4.2.2]`. Przewodnik zaleca włączyć SO-KEEPALIVE po obu stronach i TCP-NODELAY (wyłączenie algorytmu
  Nagle'a) oraz SO-REUSEADDR. Podaje typowe wartości stosów Berkeley: 75 s na zestawienie połączenia (do dopasowania do
  wymagań czasu rzeczywistego), Keep Alive po 2 h bezczynności, potem próby co 75 s, najwyżej 8 `[MODBUS-TCP §4.3.2]`.

### 10.4 Limity czasu i ponowienia
- Przewodnik **celowo nie określa** wymaganego czasu odpowiedzi w Modbus/TCP (od skanerów I/O poniżej milisekundy po
  łącza radiowe z opóźnieniem kilku sekund). Limit czasu klienta ma uwzględniać opóźnienia sieci; limit, po którym
  aplikacja ponawia żądanie, powinien być większy od maksymalnego „rozsądnego” czasu odpowiedzi, inaczej grozi
  przeciążenie urządzenia lub sieci. Aplikacje niekrytyczne czasowo mogą zostać przy domyślnych czasach TCP
  `[MODBUS-TCP §4.4.1.4]`.

**Wniosek:** dla licznika przyłącza w EMS ustaw jawnie: limit odpowiedzi (krótszy niż okres odczytu, dłuższy niż
typowy czas odpowiedzi przez bramkę), liczbę ponowień i czas, po którym brak danych przechodzi w awarię pomiaru
(sekcja 12). Domyślne czasy TCP z przewodnika (awaria zgłaszana po kilku sekundach, do 75 s na zestawienie połączenia,
Keep Alive po 2 h bezczynności) są za długie dla sterowania mocą. Przez bramkę TCP–RTU
nie wysyłaj kilku żądań naraz, jeśli bramka tego nie dokumentuje: po stronie szeregowej i tak idzie jedno naraz.

## 11. SunSpec na Modbus: mapa rejestrów, typy, współczynniki skali, wartości niezaimplementowane
Źródło: SunSpec Information Model Specification, dokument 12041, wersja 1.9 `[SUNSPEC-IM]`. Dokument opisuje budowę
modeli i ich mapowanie na rejestry Modbus (nagłówek „Modbus Register Mappings”); dane można przenosić Modbus/TCP, RTU
albo innym protokołem przenoszącym dane Modbus. Kodów funkcji nie podaje.

### 11.1 Mapa urządzenia i wykrywanie
- Mapa urządzenia zaczyna się pod jednym ze znanych adresów bazowych od 32-bitowego identyfikatora ‘SunS’
  (0x53756e53). Gdy rejestr bazowy go nie zwraca, sprawdza się adresy alternatywne; jeśli i to zawiedzie, urządzenie
  nie jest zgodne z SunSpec. Po ‘SunS’ następują: model wspólny (1), modele standardowe, modele producenta i model
  końcowy (nagłówek „Modbus Register Mappings”, s. 16–17) `[SUNSPEC-IM]`.
- Adresy bazowe: preferowany 40001, alternatywne 50001 i 00001. To numery rejestrów liczone od 1, nie kod funkcji i nie
  konwencja Modicon (4x40001). **Rejestr 40001 czyta się z adresem 0x9C40 (40000) w ramce** (nagłówek „Base and
  Alternate Base Register Addresses”, s. 17) `[SUNSPEC-IM]`. To zgodne z regułą Modbus „numer X = adres X−1”
  `[MODBUS-AP §4.4]`.
- Odczyt poza końcem urządzenia może, ale nie musi dać wyjątku Modbus; dane za modelem końcowym są nieważne. Zaleca się,
  by master przeczytał najpierw model wspólny `[SUNSPEC-IM]`.
- Każdy model zaczyna się od 2 rejestrów: ID i długość części danych w rejestrach 16-bitowych (bez ID i L). Klient,
  który nie zna ID, przeskakuje model o L rejestrów. Model końcowy ma ID 0xFFFF i L = 0 (nagłówki „Standard Model”,
  „End Model”, „Canonical Structure”) `[SUNSPEC-IM]`.
- Liczba powtórzeń bloku powtarzalnego: n = (l − f) / i (l: długość modelu z urządzenia, f: długość bloku stałego,
  i: długość instancji). Na punkcie z liczbą instancji (zwykle `N`) czytający nie powinien polegać (nagłówek
  „Determining the Number of Repeating Instances”) `[SUNSPEC-IM]`.
- Model wspólny: `ID` = 1, `L` = 66 (z rejestrem wypełnienia) albo 65; `DA` to dla Modbus adres urządzenia (Modbus
  device ID); połączenie `Mn`, `Md` i `SN` ma być globalnie unikalne dla produktów producenta (nagłówek „Common Model”)
  `[SUNSPEC-IM]`.

### 11.2 Typy danych i wartości „Not Implemented”
- Wartości 16-bitowe zajmują jeden rejestr w porządku big-endian „per the Modbus specification”; 32-bitowe dwa
  rejestry, 64-bitowe cztery, 128-bitowe osiem, zawsze big-endian (najstarsze bajty w pierwszym rejestrze). Liczby
  ze znakiem są w kodzie uzupełnień do dwóch (nagłówki „16-bit Integer Values”–„128 Bit Integer Values”)
  `[SUNSPEC-IM]`.
- Wartości oznaczające brak implementacji (nagłówki j.w., „String Values”, „Floating Point Values”, „Scale Factors”)
  `[SUNSPEC-IM]`:

| Typ | Zakres | Wartość „Not Implemented” |
|---|---|---|
| `int16` | −32767…32767 | 0x8000 |
| `uint16`, `enum16` | 0…65534 | 0xFFFF |
| `bitfield16` | 0…0x7FFF | 0xFFFF |
| `acc16` | 0…65535 | „Not Accumulated”: 0x0000 |
| `int32` | −2147483647…2147483647 | 0x80000000 |
| `uint32`, `enum32` | 0…4294967294 | 0xFFFFFFFF |
| `bitfield32` | 0…0x7FFFFFFF | 0xFFFFFFFF |
| `acc32` | 0…4294967295 | „Not Accumulated”: 0x00000000 |
| `int64` | −9223372036854775807…9223372036854775807 | 0x8000000000000000 |
| `acc64` | 0…9223372036854775807 | „Not Accumulated”: 0 |
| `ipaddr`, `ipv6addr` | adres IPv4 / IPv6 | „Not Configured”: 0 |
| `string` | znaki zakończone lub dopełnione NULL, 2 znaki na rejestr | wszystkie rejestry 0x0000 |
| `float32` | IEEE 754 | 0x7FC00000 (NaN) |
| `sunssf` | −10…10 | 0x8000 |
| `pad` | — | zawsze 0x8000 |

- Jeśli w polu bitowym ustawiony jest najstarszy bit, pozostałe bity się pomija. Wykrycie przepełnienia liczników
  (`acc`) należy do mastera; `acc64` przepełnia się po 0x7fffffffffffffff `[SUNSPEC-IM]`.
- Implementacja musi obsługiwać wszystkie punkty obowiązkowe i mieć przestrzeń adresową na wszystkie punkty modelu;
  nieobsługiwany punkt opcjonalny sygnalizuje wartością „Not Implemented”. Ograniczenia opisuje dokument PICS producenta
  (nagłówek „Rules for Implementing Data Points”) `[SUNSPEC-IM]`.
- **Typy spoza tabeli:** schemat JSON zna też `uint64`, `float64`, `bitfield64`, `raw16`, `eui48` i `count`
  `[SUNSPEC-SCHEMA]`. SunSpec IM 1.9 ich nie definiuje, więc wartości „Not Implemented” dla nich nie podaje (np.
  `TotWhInj` w 701 to `uint64` `[SUNSPEC-M701]`).

### 11.3 Współczynniki skali
- Zamiast liczby zmiennoprzecinkowej wartość może być liczbą całkowitą ze współczynnikiem skali ze znakiem.
  Współczynnik przesuwa przecinek dziesiętny w lewo (wartość ujemna) albo w prawo (dodatnia). Może być stały (w opisie
  punktu) albo zmienny: punkt `Value_SF` typu `sunssf` (16 bitów, uzupełnienie do dwóch, zakres −10…10). **Jeśli
  wartość jest zaimplementowana i ma współczynnik skali, współczynnik też musi być zaimplementowany** (nagłówek „Scale
  Factors”) `[SUNSPEC-IM]`.
- **Wniosek:** wartość fizyczna = wartość rejestru × 10^SF (np. `W` = 1234 i `W_SF` = −1 daje 123,4 W). Wzoru dokument
  nie drukuje; to zapis opisu „przesunięcia przecinka”. Przed przeliczeniem sprawdź, czy wartość i `_SF` nie są „Not
  Implemented” (0x8000 dla obu typów 16-bitowych ze znakiem).
- Dobra praktyka: współczynniki grupuje się w bloku, żeby master czytał mniej rejestrów; w modelach z wieloma
  instancjami osobne współczynniki dla wartości łącznych i instancji (nagłówek „Best Practices for Model Design”)
  `[SUNSPEC-IM]`. Wynika z tego, że wartość i jej współczynnik mogą leżeć daleko od siebie.

**Wniosek:** czytaj wartość i jej współczynnik w jednym żądaniu (jeden blok rejestrów), jeśli to możliwe. Współczynnik
zmienny może się zmienić między dwoma odczytami, a para z różnych chwil daje błąd o rząd wielkości.

### 11.4 Zapis nastaw i obsługa błędów
Nagłówek „SunSpec Procedural Requirements”, s. 18–21 `[SUNSPEC-IM]`:
- **Rejestry niezaimplementowane:** odczyt zwraca wartość „unimplemented”; zapis jest ignorowany, bez wyjątku.
- **Niedozwolona wartość nastawy:** urządzenie musi zwrócić wyjątek 3 (Illegal Data Value) i przerwać zapis. Rejestry
  przed błędnym mogły zostać zapisane, kolejne już nie. Ograniczenia mają być w PICS.
- **Rejestry tylko do odczytu / tylko do zapisu:** zapis do R jest ignorowany bez wyjątku; odczyt z W zwraca 0, jeśli
  rejestr jest obsługiwany, a w przeciwnym razie wartość „unsupported”.
- **Operacje długie:** wyjątek 5 (ACKNOWLEDGE) wolno zwrócić tylko wtedy, gdy model ma rejestr zakończenia operacji;
  inaczej wyjątku nie ma.
- **Kody stanu:** modele z kodem stanu muszą obsługiwać NORMAL = 0x00000000 i ERROR = 0xFFFFFFFE.
- **Zapis grupy nastaw:** powiązane nastawy w ciągłym bloku, pole aktywacji na końcu bloku. Procedura: zapisz nastawy,
  potem włącz pole aktywacji; przy zmianie nowe wartości **nie działają**, dopóki pole aktywacji nie zostanie (ponownie)
  włączone. Nie zaleca się wyłączania sterowania na czas zmiany.

**Wniosek:**
- zapis ignorowany bez wyjątku (rejestr niezaimplementowany albo tylko do odczytu) oznacza, że brak błędu nie
  potwierdza nastawy. Po zapisie limitu falownika lub magazynu odczytaj go z powrotem i sprawdź stan sterowania
  (np. `WMaxLimPctEna` w 704, sekcja 5);
- nastawę z polem aktywacji wysyłaj jako: wartości, potem zapis pola `…Ena`, najlepiej jednym żądaniem 16, gdy
  rejestry leżą obok siebie.

## 12. Wnioski dla EMS i równoważenia mocy
- **Wniosek:** minimalny zestaw do równoważenia mocy na przyłączu z PV i magazynem: prądy fazowe i `W` z licznika
  przyłącza (201/203), `W` z falownika (701), `SoC` i limity mocy magazynu (713/802), stan łączności każdego
  urządzenia. Wynik przekazujesz stacji jako limit zewnętrzny albo CSMS-owi jako dane do profili
  (`references/sterowanie-i-topologie.md`, sekcje 1–3).
- **Wniosek:** przy każdym punkcie sprawdzaj, czy jest `M` czy `O`. Model SunSpec gwarantuje tylko punkty obowiązkowe,
  a w 701 i 704 prawie wszystko jest opcjonalne `[SUNSPEC-M701]` `[SUNSPEC-M704]`.
- **Wniosek:** brak odczytu z licznika traktuj jak awarię pomiaru, a nie jak zero poboru. Zero dałoby całą moc
  przyłącza do ładowania.
- **Wniosek:** gdy pomiary i polecenia idą przez MQTT, stan łączności każdego urządzenia bierz z Will i Keep Alive, a
  świeżość pomiaru ze znacznika czasu w payloadzie. QoS i sesja tego nie zapewniają (sekcje 7.2 i 7.5).

## 13. Rozbieżności i luki w modelach i dokumentach
| Miejsce | Co mówi model lub dokument | Rozstrzygnięcie |
|---|---|---|
| 802 `W` i `W_SF` `[SUNSPEC-M802]` | `W`: „Total power flowing to/from the battery bank”, `detail`: „DC Measurement.”; `W_SF`: „Scale factor for AC power request.” (wspólny dla `W` i `ReqW`) | nierozstrzygnięte. SunSpec IM nie opisuje poszczególnych modeli, więc nie rozstrzyga ani AC/DC, ani znaku `W` (ładowanie czy rozładowanie) `[SUNSPEC-IM]` |
| 802 `W` (`M`) a `W_SF` (`O`) `[SUNSPEC-M802]`; 203 `Hz` (`M`) a `Hz_SF` (`O`) `[SUNSPEC-M203]` | model: punkt obowiązkowy ma opcjonalny współczynnik skali; SunSpec IM, „Scale Factors”: „If a value is implemented and has an associated scale factor, the scale factor must also be implemented.” `[SUNSPEC-IM]` | rozstrzygnięte regułą SunSpec IM: gdy `W` (albo `Hz`) jest zaimplementowany, jego współczynnik też musi być. Oznaczenie `O` przy `_SF` nie zwalnia z tego. Współczynnik równy 0x8000 przy zaimplementowanej wartości traktuj jako błąd urządzenia (**Wniosek**) |
| 203 `W` a 701 `W` | 203 bez znaku, 701 „positive for DER generation” `[SUNSPEC-M203]` `[SUNSPEC-M701]` | to nie sprzeczność, tylko brak definicji w 203; ustalasz przy uruchomieniu (sekcja 4) |
| 704 `WSet` `[SUNSPEC-M704]` | znak tylko w polu `comments` punktu `WSetEna` („Set Active Power Level (may be negative for charging)”), opis `WSet` go nie podaje | przyjmij ujemne = ładowanie magazynu, zgodnie z komentarzem i z 701 |
| Kod wyjątku 03 przy złej wartości nastawy | Modbus, §7: 03 „specifically does NOT mean that a data item submitted for storage in a register has a value outside the expectation of the application program” `[MODBUS-AP §7]`; SunSpec IM, „Invalid Setting Value”: „An exception “3” Illegal Data Value must be returned and processing of the write operation must terminate.” `[SUNSPEC-IM]` | SunSpec nakłada na swoje urządzenia wymaganie ponad Modbus. Od urządzenia SunSpec oczekuj 03 przy niedozwolonej nastawie; od innego urządzenia Modbus nie, a brak wyjątku nie dowodzi przyjęcia wartości (sekcja 11.4) |
| Unit Identifier urządzenia podłączonego wprost do TCP | §4.4.1.2: „the MODBUS Unit Identifier is useless. The value 0xFF has to be used.” i dalej „Remark : The value 0 is also accepted to communicate directly to a MODBUS/TCP device.” `[MODBUS-TCP §4.4.1.2]`; na linii szeregowej 0 to adres broadcast `[MODBUS-SL §2.2]` | używaj 0xFF, chyba że dokumentacja urządzenia wymaga innej wartości. 0 nie wysyłaj przez bramkę TCP–RTU: tam oznacza broadcast (**Wniosek**) |
| Rozmiar żądania w Modbus TCP | §4.3.2 (przykład bufora): „a MODBUS request needs a maximum of 256 bytes + the MBAP header size” `[MODBUS-TCP §4.3.2]`; AP §4.1: PDU = 253 bajty, „TCP MODBUS ADU = 253 bytes + MBAP (7 bytes) = 260 bytes” `[MODBUS-AP §4.1]` | rozmiary definiuje AP: ADU TCP najwyżej 260 bajtów. Liczba 256 w przewodniku TCP to rozmiar ADU szeregowego, użyty w przykładzie doboru bufora |
| Wersja przewodnika TCP | AP §1.1 odsyła do „MODBUS Messaging Implementation Guide V1.0a” `[MODBUS-AP §1.1]`; dostarczony przewodnik to V1.0b z 24.10.2006 `[MODBUS-TCP §1.1]` | korzystamy z V1.0b (wydanie późniejsze). Listy zmian względem V1.0a przewodnik nie zawiera |
| Prędkość domyślna na linii szeregowej | §3.2: „9600 bps and 19.2 Kbps are required and 19.2 is the required default” `[MODBUS-SL §3.2]`; §5, klasa Basic: „9600 ( 19200 is also recommended)”, wartość domyślna „19200 (if implemented, else 9600)” `[MODBUS-SL §5]` | urządzenie klasy Basic może mieć tylko 9600 b/s. Prędkość, parzystość i tryb ustawiaj jawnie na wszystkich urządzeniach magistrali, nie licz na wartości domyślne (**Wniosek**) |
| Domyślne parametry portu w SunSpec | historia zmian SunSpec IM, wersja 1.5: „Add recommendation on default serial port settings (9600,8,N,1)”; w treści wersji 1.9 takiej rekomendacji nie ma `[SUNSPEC-IM]`. Modbus: domyślnie 19200 b/s i parzystość even `[MODBUS-SL §3.2]` `[MODBUS-SL §2.5.1]` | SunSpec IM 1.9 nie zawiera normatywnej rekomendacji portu. Parametry bierz z dokumentacji (PICS) urządzenia; bez niej z Modbus over Serial Line |
| Definicja odpowiedzi wyjątkowej w AP | §4.1: „mb_excep_rsp_pdu = {exception-function_code, request_data}”, a niżej opis pola „exception_code = [1 byte]” `[MODBUS-AP §4.1]` | błąd redakcyjny. Odpowiedź wyjątkowa to kod funkcji + 0x80 i jeden bajt kodu wyjątku, jak w przykładzie z §7 (01 → 81, kod 02) `[MODBUS-AP §7]` |
| Wersja SunSpec IM | strona tytułowa: „Version 1.9”, stopka każdej strony: „Information Model Overview - Version 1.8” `[SUNSPEC-IM]` | obowiązuje 1.9 (strona tytułowa i historia zmian); stopka nie została zaktualizowana |
| Typy danych w schemacie JSON a SunSpec IM | schemat zna `uint64`, `float64`, `bitfield64`, `raw16`, `eui48`, `count` `[SUNSPEC-SCHEMA]`; SunSpec IM 1.9 ich nie definiuje `[SUNSPEC-IM]` | nierozstrzygnięte: wartości „Not Implemented” dla tych typów nie da się sprawdzić (dokument „SunSpec Modbus” niedostępny, sekcja 14) |
| MQTT 3.1.1, rozdział 5 a słowa kluczowe `[MQTT311 §5.1]` `[MQTT311 §1.2]` | §5.1: „This Chapter is provided for guidance only and is Non Normative. However, it is strongly recommended that Server implementations that offer TLS [RFC5246] SHOULD use TCP port 8883”; §1.2: słowa MUST, SHOULD itd. interpretuje się według RFC 2119, bez wyjątku dla tekstu nienormatywnego | traktuj port 8883 jako zalecenie, nie wymaganie. W 5.0 §1.2 wyłącza słowa kluczowe w tekście oznaczonym jako nienormatywny, a §5.1 mówi „should use TCP port 8883” małymi literami `[MQTT5 §1.2]` `[MQTT5 §5.1]` |

## 14. Czego nie da się sprawdzić
Stan na 2026-12-01. Nic z tych dokumentów nie jest w bazie, więc nie opisuję ich z pamięci. Host `sunspec.org` jest
dopuszczony w sieci środowiska, ale strona odrzuca pobieranie automatyczne (HTTP 403); dokumenty może dostarczyć
człowiek ręcznie, tak jak SunSpec IM i trzy dokumenty Modbus. Pozostałe hosty odrzuca proxy sesji: „403 Forbidden
(agent proxy: no rule or network setting allows this host)”.

| Temat | Dokument (wydawca) | Dlaczego niedostępny |
|---|---|---|
| SunSpec poza SunSpec IM 1.9 | specyfikacja „SunSpec Modbus” (wymieniana w OCPP 2.1 `[21-P2 R §2.1]`); dokumenty, do których odsyła SunSpec IM: PICS, SunSpec Model Data Exchange, pliki SMDX i arkusz modeli (SunSpec Alliance) | `sunspec.org` odpowiada HTTP 403 (wyzwanie Cloudflare „Just a moment...”). Bez nich nie da się sprawdzić m.in. wartości „Not Implemented” dla typów 64-bitowych bez znaku i `float64` ani tego, czy nowsze dokumenty zmieniają reguły z SunSpec IM 1.9 |
| M-Bus | norma europejska M-Bus (CEN); numeru normy nie ustalono ze źródła | normy CEN są sprzedawane przez krajowe jednostki normalizacyjne; `www.cencenelec.eu` i `www.m-bus.com` odrzucone |
| DLMS/COSEM, OBIS | IEC 62056 (IEC); dokumenty DLMS User Association | OCMF przywołuje IEC 62056-6-1 i -6-2 dla kodów OBIS `[OCMF #References]` `[OCMF #Extension to Billing Relevant OBIS Representation]`; normy IEC są płatne (`webstore.iec.ch` odrzucony), warunków dostępu do dokumentów DLMS UA nie sprawdzono (`www.dlms.com` odrzucony) |
| CAN w urządzeniach DC | ISO 11898 (ISO); profile CiA (CAN in Automation) | normy ISO są płatne (`www.iso.org` odrzucony); warunków dostępu do profili CiA nie sprawdzono (`www.can-cia.org` odrzucony) |

Czego nie określają same dokumenty z rejestru (to nie brak źródła, tylko luka w źródle): kolejności rejestrów dla
wartości wielorejestrowych w ogólnym Modbus (sekcja 8.2), kodu funkcji do odczytu mapy SunSpec (sekcja 11), wymaganego
czasu odpowiedzi w Modbus TCP (sekcja 10.4), znaczenia `static` (`D`/`S`) w modelach SunSpec (sekcja 2) i
bezpieczeństwa Modbus poza listą dozwolonych adresów IP (sekcja 10.3).

Skutek: w odpowiedzi o odczycie liczników M-Bus/DLMS, ramkach CAN albo o szczegółach z dokumentów SunSpec spoza SunSpec
IM 1.9 mówisz w pierwszym zdaniu, którego dokumentu nie da się sprawdzić i dlaczego. Modbus (AP, linia szeregowa,
TCP), SunSpec IM i MQTT są w rejestrze (`sources/modbus.yaml`, `sources/sunspec.yaml`, `sources/oasis-mqtt.yaml`).
MQTT tematów i formatu danych dla urządzeń w obiekcie nie określa (sekcja 7.7).
