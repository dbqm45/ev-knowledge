# OCMF: format podpisanych odczytów licznika i walidator (`scripts/ocmf_check.py`)

Źródło: specyfikacja Open Charge Metering Format, rewizja 1.4.1, wydawca S.A.F.E. e.V. `[OCMF]` (repozytorium
wydawcy, `sources/safe-ocmf.yaml`; licencja CC BY-ND 4.0 `[OCMF #License]`, więc opisujemy własnymi słowami, bez
tłumaczenia dokumentu). Dokument nie ma numerów sekcji: znacznik wskazuje tytuł nagłówka, np. `[OCMF #Readings]`.
Metrologia prawna (MID, MessEG, nota OCA o podpisanych wartościach w OCPP) jest w [metrologia.md](metrologia.md) i nie
jest tu powtarzana. Zdania **Wniosek** to interpretacja; „zachowanie narzędzia” to wybór skryptu tam, gdzie
specyfikacja milczy.

## Spis treści
1. Czym jest OCMF
2. Budowa rekordu
3. Pola
4. Podpis i klucz publiczny
5. Narzędzie `ocmf_check.py`
6. Czego narzędzie nie sprawdza
7. Rozbieżności w specyfikacji
8. Związek z innymi dokumentami

## 1. Czym jest OCMF
- Niezależny format zapisu odczytów licznika ze stacji ładowania istotnych w świetle prawa metrologicznego. Ma służyć
  też weryfikacji formatu i podpisu w Transparenzsoftware inicjatywy S.A.F.E. `[OCMF #Goal]`.
- Rekord przesyła się w OCPP jako wartość „SignedData” obok zwykłych wartości. Mechanizm dotyczy startu, odczytów w
  trakcie i końca transakcji, opcjonalnie CDR całej transakcji, oraz odczytów „Fiscal Metering” bez odniesienia do
  transakcji `[OCMF #Embedding in OCPP]`.
- Według specyfikacji z reguły istotne prawnie są wartości początkowa i końcowa transakcji oraz zmiany taryfy
  `[OCMF #Embedding in OCPP]`.
- Wersjonowanie: major (zmiana niezgodna wstecz), minor (nowe pola lub wartości, zgodność wstecz), rewizja (tylko
  dokumentacja). W rekordzie `FV` ma postać `<major>.<minor>`, bez rewizji `[OCMF #Versioning of the Document]`
  `[OCMF #General Information]`.

## 2. Budowa rekordu `[OCMF #Sections]`
- `OCMF|<sekcja danych>|<sekcja podpisu>`: nagłówek `OCMF` `[OCMF #Header]`, potem dwa obiekty JSON
  `[OCMF #Payload Data Section]` `[OCMF #Signature Section]`.
- Znak `|` w sekcjach jest niedozwolony. Białe znaki w JSON są dopuszczalne, ale między podpisaniem a weryfikacją sekcji
  danych nie wolno zmieniać, także przez dodanie lub usunięcie spacji `[OCMF #JSON based OCMF Format]`.
- `RV` to liczba JSON, której zapisu nie wolno przekształcać (wykładnik, obcięcie miejsc po przecinku), bo zmienia to
  liczbę cyfr znaczących. Dla kWh zalecane są dwa miejsca po przecinku `[OCMF #Readings]`.

**Wniosek:** systemy pośrednie (CSMS, CPMS, eMSP) przechowują rekord jako tekst, bez parsowania i ponownej
serializacji JSON; inaczej podpis przestanie się zgadzać.

## 3. Pola
| Grupa | Pola | Reguły | Źródło |
|---|---|---|---|
| ogólne (komponent podpisujący, „gateway”) | `FV`, `GI`, `GS`, `GV` | tekst, 0..1; `GS` warunkowo obowiązkowe | `[OCMF #General Information]` |
| paginacja | `PG` | 1..1; litera kontekstu `T` (transakcja, obowiązkowy) albo `F` (fiskalny, opcjonalny) i numer bez zer wiodących; licznik każdego kontekstu rośnie o 1 | `[OCMF #Pagination]` |
| licznik | `MV`, `MM`, `MS`, `MF` | `MS` 1..1, pozostałe 0..1 | `[OCMF #Meter Identification]` |
| przypisanie użytkownika | `IS`, `IL`, `IF`, `IT`, `ID`, `TT` | obecne dokładnie wtedy, gdy jest odniesienie do transakcji; `IS` (bool) i `IT` 1..1; `IF` zawsze tablica, 0..4; `TT` do 250 znaków | `[OCMF #User Assignment]` |
| stan przypisania `IL` | `NONE`, `HEARSAY`, `TRUSTED`, `VERIFIED`, `CERTIFIED`, `SECURE`; błędy `MISMATCH`, `INVALID`, `OUTDATED`, `UNKNOWN` | tabela 11 | `[OCMF #State / Error]` |
| szczegóły `IF` | grupy RFID, OCPP, ISO 15118, PLMN (tabele 13–16) | np. `RFID_PLAIN`, `OCPP_RS_TLS`, `ISO15118_PNC` | `[OCMF #Relation Details of the User Assignment]` |
| typ identyfikacji `IT` | m.in. `ISO14443` (4 albo 7 bajtów hex), `ISO15693` (8 bajtów hex), `EMAID` (14 albo 15 znaków), `EVCCID` (do 12 bajtów hex), `PHONE_NUMBER` (z „+”), `CENTRAL`, `LOCAL` | obszar danych do 40 bajtów | `[OCMF #Identification Type]` |
| parametry EVSE | `CF` (do 25 znaków), `LC` | `CF`: wersja firmware kontrolera ładowania | `[OCMF #EVSE Metrologic parameters]` |
| kompensacja strat kabla `LC` | `LN` (do 20 znaków), `LI`, `LR` 1..1, `LU` 1..1 (`mOhm`, `uOhm`) | | `[OCMF #Cable Loss Compensation Parameters]` |
| punkt ładowania | `CT` (`EVSEID`, `CBIDC`), `CI` | `CBIDC`: ID stacji i złącza rozdzielone spacją | `[OCMF #Assignment of the Charge Point]` `[OCMF #Charging Point Assignment]` |
| odczyty `RD` | `TM`, `TX`, `RV`, `RI`, `RU`, `RT`, `CL`, `EF`, `ST` | opis niżej | `[OCMF #Readings]` |

Odczyty `[OCMF #Readings]`:
- `TM` (1..1): `RRRR-MM-DDThh:mm:ss,mmm±hhmm`, spacja i stan czasu: `U` niesynchronizowany, `I` informacyjny, `S`
  synchronizowany, `R` czas względny zgodny z prawem metrologicznym od zegara informacyjnego `[OCMF #Time Status]`.
- `TX`: `B` początek, `C` w trakcie, `X` wyjątek (czas lub energia od tego odczytu bezużyteczne), `E` koniec albo
  dokładniej `L`, `R`, `A`, `P`; `S` zawieszenie, `T` zmiana taryfy. Bez odniesienia do transakcji pola nie ma.
- `RU` z tabeli 20 (`kWh`, `Wh`, `mOhm`, `uOhm`) `[OCMF #Units]`, `RT` `AC` albo `DC` `[OCMF #Current Types]`, `RI`
  kod OBIS.
- `CL`: skumulowana strata odjęta przy kompensacji, w jednostce `RV`, zerowana przy `TX=B`.
- `EF`: `E` energia, `t` czas nie nadają się do rozliczenia z powodu błędu.
- `ST` (1..1): stan licznika z tabeli 10, `G` = OK; pozostałe to błędy (np. `M` manipulacja, `X` wymiana licznika)
  `[OCMF #State / Error of the Meter]`.
- Pole równe wartości z poprzedniego odczytu się pomija, ale tylko w obrębie jednego podpisanego rekordu. `RV`, `RI`,
  `RU`, `RT` można pominąć, gdy odczyt sygnalizuje tylko zdarzenie licznika.
- Rozszerzone kody OBIS (tabela 25): Mains / Device / Transaction Energy, import `B0`–`B3`, eksport `C0`–`C3`
  `[OCMF #Extension to Billing Relevant OBIS Representation]`. Sama norma OBIS (IEC 62056-6-1) nie jest w rejestrze.
- Pola producenta: w sekcji danych nazwy od `U` do `Z`; w sekcji podpisu `U`–`Z` (producent) i `A`–`F` (dalsze
  przetwarzanie) `[OCMF #Extension Points in Payload Data Section]` `[OCMF #Extension Points in Signature Section]`.

## 4. Podpis i klucz publiczny
- Sekcja podpisu: `SA` (algorytm, domyślnie `ECDSA-secp256r1-SHA256`), `SE` (`hex` domyślnie albo `base64`), `SM`
  (`application/x-der`, domyślnie), `SD` (dane podpisu, 1..1) `[OCMF #Signed Data]`.
- Algorytmy z tabeli 22: ECDSA na krzywych secp192k1, secp256k1, secp192r1, secp256r1, brainpool256r1, secp384r1,
  brainpool384r1, zawsze z SHA-256 `[OCMF #Signature methods]`. Tabela 23 to typy kluczy publicznych (te same krzywe,
  bez skrótu) `[OCMF #Public Key Types]`.
- Weryfikacja: odtworzyć sekcję danych w oryginalnej postaci (oddzielić nagłówek i podpis), policzyć skrót i sprawdzić
  podpis ECDSA `[OCMF #Signing and Verification Process]`.
- Klucz publiczny przychodzi do weryfikatora innym kanałem (np. z centralnego rejestru), razem z numerami seryjnymi
  albo ID punktu ładowania (podrozdział „Relation of Serial Numbers, Charge Point and Public Key” w
  `[OCMF #JSON based OCMF Format]`). Rejestr kluczy w Niemczech i wymogi OCPP opisuje
  [metrologia.md](metrologia.md), pkt 4.
- Ciągłość: kolejne rekordy łączy ciągła paginacja; pierwszy oznacza początek, ostatni koniec ładowania; nie wolno
  usunąć ani dodać rekordu; stany błędów i wielkości bezużyteczne mają dawać błąd sprawdzenia; wszystkie rekordy z
  jednego źródła (numer seryjny) `[OCMF #Signing and Verification Process]`.
- Zalecane przez S.A.F.E. dodatkowe klucze konfiguracji OCPP: `StopTransactionSignatureFormat` (`MR` start i stop w
  jednym rekordzie, `SR` w dwóch), `StopTransactionSignatureContexts`, `MeterValuesSignatureContexts`
  `[OCMF #Best Practice - Additional OCPP Configuration Keys]`. To zalecenie wydawcy OCMF, nie OCA; klucze z noty OCA
  są w [metrologia.md](metrologia.md), pkt 4.

## 5. Narzędzie `ocmf_check.py`
```bash
python3 skills/ev-compliance-expert/scripts/ocmf_check.py <plik|-> [--json]
```
- Biblioteka standardowa, bez sieci. Testy: `python3 -m unittest tests.test_ocmf_check` (podstawą jest przykład z
  `[OCMF #Example File]`).
- Wejście: jeden albo kilka rekordów rozdzielonych białymi znakami. Kilka rekordów narzędzie traktuje jako jeden proces
  ładowania w podanej kolejności.
- Sprawdza: budowę rekordu i znak `|`; typy, krotności i długości pól z tabel; wartości z tabel 10, 11, 13–23; format
  `TM` i `ID` według `IT`; przypisanie użytkownika obecne przy `PG=T…` i nieobecne przy `PG=F…` (wtedy także bez
  `TX`); `LC`; kodowanie `SD` zgodne z `SE`; pola producenta. Dziedziczy pominięte pola odczytu w obrębie rekordu.
- Para początek–koniec w każdym rejestrze `RI`: energia = koniec − początek w `Decimal`, na niezmienionym zapisie liczby
  (np. `29.500`), z `CL` z odczytu końcowego i nazwą kodu z tabeli 25.
- Problem (kod 1): `EF` z `E` albo `t`, `TX=X`, `ST` różne od `G`; przy kilku rekordach luka w paginacji, inne źródło
  (`GS`/`MS`), brak `B` w pierwszym lub końca w ostatnim rekordzie.
- Zachowanie narzędzia (**Wniosek**, specyfikacja tego nie mówi): rejestr energii (`kWh`, `Wh`) w transakcji nie maleje,
  czas w jednym rejestrze się nie cofa, koniec ≥ początek. Jednostek nie przelicza: różne `RU` początku i końca to
  problem. Odczyt bez własnego `RV` liczy jako zdarzenie (ostrzeżenie, zob. pkt 7). Stan czasu `U` albo `I` daje
  ostrzeżenie. Brak `MS` przy obecnym `GS` lub `CI` to ostrzeżenie, bez wszystkich trzech problem.
- Pojedynczy rekord bez pary `B`/koniec (tryb `SR`) daje ostrzeżenie: ciągłość sprawdzisz, podając wszystkie rekordy.
- Kody wyjścia: 0 brak problemów, 1 problemy, 2 błąd wejścia (plik nieczytelny, brak nagłówka `OCMF|`, sekcja, która
  nie jest obiektem JSON). Każdy komunikat ma znacznik źródła.

## 6. Czego narzędzie nie sprawdza
- **Podpisu.** Wynik zawsze zawiera „podpis niesprawdzony (wymaga klucza publicznego i biblioteki kryptograficznej)”.
  Klucz przychodzi spoza rekordu, a specyfikacja nie podaje kodowania klucza ani parametrów krzywych; biblioteka
  standardowa Pythona nie ma ECDSA. Do weryfikacji służy Transparenzsoftware wydawcy (host niedostępny z sieci sesji,
  niesprawdzony).
- Długości `SD` względem „Block Length” z tabeli 22 (przy DER długość jest zmienna, zob. pkt 7).
- Znaczenia kodu OBIS w `RI` (IEC 62056-6-1 poza rejestrem) poza nazwą kodów z tabeli 25.
- Zgodności z prawem metrologicznym, ważności legalizacji, dokumentacji stacji (np. `CF`) ani tego, czy `TX=A`/`P`
  rozliczyć.
- Wartości z tabeli 9 (predefiniowani producenci i modele liczników) `[OCMF #Manufacturer and Model of the Meter]`.

**Wniosek:** rekord bez problemów i z niesprawdzonym podpisem nie jest dowodem rozliczeniowym. Przed wystawieniem
rachunku podpis sprawdza się narzędziem kryptograficznym z kluczem z rejestru albo z konfiguracji stacji.

## 7. Rozbieżności w specyfikacji
| Miejsce | Tekst | Inny fragment | Rozstrzygnięcie |
|---|---|---|---|
| licznik | tabela 3: `MS` 1..1 `[OCMF #Meter Identification]` | zdanie nad tabelą: identyfikacja licznika opcjonalna, gdy komponent podpisujący jest już zidentyfikowany w danych ogólnych | narzędzie: brak `MS` przy `GS`/`CI` to ostrzeżenie |
| odczyty | tabela 7: `RV` i `RU` 1..1, `RI` 0..1 `[OCMF #Readings]` | „RI i RU tworzą grupę” oraz „RV, RI, RU, RT można pominąć przy zdarzeniu” | brak `RV` = zdarzenie; RI bez RU (lub odwrotnie) = ostrzeżenie |
| odczyty | pominięte pole = wartość z poprzedniego odczytu `[OCMF #Readings]` | pominięte `RV` = samo zdarzenie | specyfikacja nie rozstrzyga dla `RV`; narzędzie: zdarzenie z ostrzeżeniem |
| przypisanie użytkownika | tabela 4: `IL` z „table 11” `[OCMF #User Assignment]` | tabela 11 stoi pod nagłówkiem drugiego poziomu `## State / Error` `[OCMF #State / Error]`, a „Details” odsyła do tabeli 11 zamiast 12 | błąd redakcyjny; wartości `IL` z tabeli 11 |
| OBIS | tabela 25: `01-00:B1.08.00*xx` `[OCMF #Extension to Billing Relevant OBIS Representation]` | przykład: `01-0B:B1.08.00*FF` `[OCMF #Example File]`; wiersz zarezerwowany zapisany `xx-xx.BF.08.xx` (kropka zamiast dwukropka) | narzędzie rozpoznaje kod po części `B0`–`C3.08.00` |
| podpis | tabela 22: „Block Length” 64 dla secp256r1 `[OCMF #Signature methods]` | `SM` domyślnie DER `[OCMF #Signed Data]`; `SD` w przykładzie ma 48 bajtów | przykład ma zmyślony `SD`; długości narzędzie nie sprawdza |
| ciągłość | pierwszy rekord = początek, ostatni = koniec `[OCMF #Signing and Verification Process]` | tryb `MR`: start i stop w jednym rekordzie `[OCMF #Best Practice - Additional OCPP Configuration Keys]` | reguła dotyczy ciągu rekordów; jeden rekord może mieć oba |
| wersja | ostatni wiersz „Revision Overview”: 1.4.1 (2025-01-15) `[OCMF #Revision Overview]` | późniejsze commity zmieniły treść (m.in. opis `EVCCID`) bez nowego wiersza; wiersz 1.0 ma datę 2009-02-21 | cytujemy plik z commita w rejestrze |
| rozszerzenia | „Analogous to the extension points in section 0” `[OCMF #Extension Points in Signature Section]` | sekcje nie są numerowane | chodzi o `[OCMF #Extension Points in Payload Data Section]` |

## 8. Związek z innymi dokumentami
- Nota OCA wymienia OCMF i EDL jako najczęstsze kodowania i ich nie narzuca `[OCA-AN-SMV §2.2.1]`. Odsyła do tego
  samego repozytorium wydawcy i zaznacza, że OCMF opisuje OCPP 1.5, ale przywołane elementy istnieją w 1.6 i 2.x
  `[OCA-AN-SMV §2.2.2]`. Transport w OCPP, klucze konfiguracji i rejestr kluczy BNetzA: [metrologia.md](metrologia.md),
  pkt 4.
- `SignedData` w CDR OCPI: [metrologia.md](metrologia.md), pkt 5, i skill `ev-billing-tariff-expert`.
- Format EDL pozostaje niezarejestrowany (`sources/niedostepne.yaml`).
