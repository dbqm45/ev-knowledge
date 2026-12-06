# Walidator identyfikatorów (`scripts/ev_id_check.py`)

**Źródła niedostępne.** Pełnej składni EVSE ID i eMA ID nie da się sprawdzić: OCPI odsyła do dokumentu EVRF
„E-mobility ID-codes” (2.3.0) albo eMI3 V1.0 Part 2 (2.2.1), a OICP opiera wyrażenia na DIN SPEC 91286 i ISO 15118-1.
Żadnego z nich nie ma w rejestrze (`sources/niedostepne.yaml`), więc narzędzie nie sprawdza ani tej składni, ani cyfry
kontrolnej. Sprawdza tylko reguły zapisane w OICP 2.3 `[OICP23-CPO-DT]`, OCPI 2.3.0 `[OCPI230]` i 2.2.1 `[OCPI221]`,
dokumentacji EIPA `[EIPA-OPIS]` `[EIPA-API]` oraz akcie AFIR 2025/655 `[AFIR-655]`. Zdania **Wniosek** to rekomendacje
wyprowadzone z cytowanych faktów. Zdania „zachowanie narzędzia” opisują wybór skryptu tam, gdzie źródło czegoś nie
określa.

## Spis treści
1. Do czego służy
2. Uruchomienie
3. Wynik i kody wyjścia
4. Reguły OICP 2.3
5. Reguły OCPI 2.3.0 i 2.2.1
6. Reguły EIPA i AFIR
7. Wielkość liter i separatory
8. Rozbieżności między dokumentami
9. Czego narzędzie nie sprawdza

## 1. Do czego służy
- Sprawdza identyfikator względem każdego formatu, który definiuje zarejestrowane źródło, i przy każdym werdykcie podaje
  znacznik źródła.
- Rodzaje (`--type`): `evse`, `operator`, `provider`, `contract`, `uid`, `evse-uid`, `party`, `country`, `pool`.
  `auto` (domyślnie) sprawdza wszystkie i wypisuje, do których formatów identyfikator pasuje.
- Tylko biblioteka standardowa Pythona, bez sieci. Nie sprawdza, czy kod operatora lub dostawcy jest nadany w rejestrze.
- Wiedza o identyfikatorach i rolach: `references/identyfikatory-i-role.md`.

## 2. Uruchomienie
```bash
python3 skills/ev-domain-expert/scripts/ev_id_check.py <ID> [<ID> ...] [--type auto|evse|operator|provider|contract|uid|evse-uid|party|country|pool] \
    [--system oicp,ocpi,eipa,afir] [--eipa-operator PL-S77] [--json]
```
- `--system`: które systemy sprawdzać (domyślnie wszystkie). Np. `--system oicp` odpowiada na pytanie „czy Hubject to
  przyjmie”.
- `--eipa-operator`: identyfikator operatora EIPA. Pozwala odciąć część operatora od kodu punktu albo bazy (sekcja 6).
- Testy: `python3 -m unittest tests.test_ev_id_check`.

## 3. Wynik i kody wyjścia
- Każde sprawdzenie ma system, format, źródło, status i powód. Statusy:

| Status | Znaczenie |
|---|---|
| `ZGODNY` | pasuje do reguły ze źródła |
| `ZGODNY_PO_KONWERSJI` | nie pasuje w podanej postaci, ale pasuje po zmianie wielkości liter, którą opisuje źródło (sekcja 7); pole `normalized` |
| `NIEZGODNY` | nie pasuje; przy częstych przypadkach jest wskazówka (np. „z `*` zamiast `-` pasowałby”) |
| `NIE_DA_SIE` | źródło nie definiuje formatu albo odsyła do dokumentu spoza rejestru |

- Werdykt identyfikatora: `ZGODNY`, gdy pasuje do co najmniej jednego sprawdzonego formatu; `NIEZGODNY`, gdy do żadnego;
  `NIE_DA_SIE`, gdy żadnego formatu nie dało się sprawdzić. Lista `not_checked` wymienia dokumenty, bez których
  werdykt jest niepełny.
- W trybie `auto` tekst pokazuje pełne dopasowania formatów, a sprawdzenia OCPI (tylko długość i znaki) i niedopasowania
  w skrócie. `--type` pokazuje wszystkie sprawdzenia.
- Kod wyjścia: 0 (każdy identyfikator pasuje do co najmniej jednego formatu albo nic nie dało się sprawdzić),
  1 (co najmniej jeden nie pasuje do żadnego), 2 (błąd wejścia: pusty identyfikator, nieznany `--system` lub `--type`).

## 4. Reguły OICP 2.3
Wyrażenia regularne są skopiowane z dokumentu znak w znak (test `test_regexes_are_verbatim`). Wariant ISO albo DIN
narzędzie podaje według tego, która alternatywa wyrażenia pasuje.

| Typ | Wyrażenie z dokumentu | Przykłady z dokumentu | Znacznik |
|---|---|---|---|
| EvseID | `^(([A-Z]{2}\*?[A-Z0-9]{3}\*?E[A-Z0-9\*]{1,30})\|(\+?[0-9]{1,3}\*[0-9]{3}\*[0-9\*]{1,32}))$` | `DE*AB7*E840*6487`, `DEAB7E8406487`, `+49*810*000*438` | `[OICP23-CPO-DT #EvseIDType]` |
| OperatorID | `^(([A-Za-z]{2}\*?[A-Za-z0-9]{3})\|(\+?[0-9]{1,3}\*[0-9]{3}))$` | `DE*A36`, `DEA36`, `+49*536` | `[OICP23-CPO-DT #OperatorIDType]` |
| ProviderID | `^([A-Za-z]{2}\-?[A-Za-z0-9]{3}\|[A-Za-z]{2}[\*\|-]?[A-Za-z0-9]{3})$` | `DE8EO`, `DE-8EO`, `DE*8EO` | `[OICP23-CPO-DT #ProviderIDType]` |
| EvcoID | `^(([A-Za-z]{2}\-?[A-Za-z0-9]{3}\-?C[A-Za-z0-9]{8}\-?[\d\|A-Za-z])\|([A-Za-z]{2}[\*\|\-]?[A-Za-z0-9]{3}[\*\|\-]?[A-Za-z0-9]{6}[\*\|\-]?[\d\|X]))$` | ISO `DE-8EO-CAet5e4XY-3`, `DE8EOCAet5e43X1`; DIN `DE*8EO*Aet5e4*3`, `DE-8EO-Aet5e4-3`, `DE8EOAet5e43` | `[OICP23-CPO-DT #EvcoIDType]` |
| UID (RFID) | `^([0-9A-F]{8,8}\|[0-9A-F]{14,14}\|[0-9A-F]{20,20})$` | `7568290FFF765F` (o `AFFH1768`: sekcja 8) | `[OICP23-CPO-DT #UIDType]` |
| ChargingPoolID | `([A-Za-z]{2}\*?[A-Za-z0-9]{3}\*?P[A-Za-z0-9\*]{1,30})` | `IT*123*P456*AB789` | `[OICP23-CPO-DT #ChargingPoolIDType]` |

(W tabeli `\|` to znak `|` wyrażenia; ukośnik jest tylko dla składni tabeli Markdown.)

- EvseID ISO: kraj alfa-2, separator `*` opcjonalny, litera `E` po OperatorID. DIN: kod kraju według ITU-T E.164,
  separator `*` obowiązkowy `[OICP23-CPO-DT #EvseIDType]`.
- EvcoID ISO: instancja 8 znaków z `C` na początku, opcjonalny separator tylko `-`. DIN: instancja 6 znaków, separator
  `*` albo `-` `[OICP23-CPO-DT #EvcoIDType]`. Ostatni znak narzędzie sprawdza tylko co do dozwolonych znaków.
  Dokument wspomina o cyfrze kontrolnej eMA ID tylko przy Evse Pool ID („no check digit is specified for the Evse Pool
  ID”) `[OICP23-CPO-DT #ChargingPoolIDType]`, a jej algorytmu nie podaje.
- ProviderID `*` (Offer-to-All) jest dozwolony tylko w danych cenowych `[OICP23-CPO-DT #PricingProductDataType]`
  `[OICP23-CPO-DT #EVSEPricingType]`. Narzędzie zwraca go jako osobny format, bo wyrażenie ProviderIDType go nie przepuszcza.
- ChargingPoolID: dokument podaje strukturę ABNF i wyrażenie bez `^…$` `[OICP23-CPO-DT #ChargingPoolIDType]`.
  Zachowanie narzędzia: wymaga dopasowania całego ciągu, bo ABNF opisuje cały identyfikator. Gdy instancja zaczyna się
  od `*`, ostrzega: ABNF wymaga na początku znaku alfanumerycznego, a wyrażenie dopuszcza `*`.

## 5. Reguły OCPI 2.3.0 i 2.2.1
OCPI określa tylko typ i długość pól. Format `evse_id` i `contract_id` zostawia dokumentowi zewnętrznemu.

| Pole | Typ | Format | Znacznik |
|---|---|---|---|
| `country_code` | `CiString(2)` | „ISO-3166 alpha-2 country code” | `[OCPI230 §7.4.1]` `[OCPI221 §7.4.1]` |
| `party_id` | `CiString(3)` | „following the ISO-15118 standard” (norma płatna) | `[OCPI230 §7.4.1]` `[OCPI221 §7.4.1]` |
| `EVSE.uid` | `CiString(36)` | identyfikator techniczny, nie do wyświetlania | `[OCPI230 §8.3.2]` `[OCPI221 §8.3.2]` |
| `EVSE.evse_id` | `CiString(48)` | 2.3.0: „E-mobility ID-codes” (EVRF); 2.2.1: „eMI3 standard version V1.0” Part 2 | `[OCPI230 §8.3.2]` `[OCPI221 §8.3.2]` |
| `Token.uid` | `CiString(36)` | dla RFID zwykle ukryty ID nośnika; unikalna para `uid` + `type` | `[OCPI230 §12.3.2]` `[OCPI221 §12.3.2]` |
| `Token.contract_id` | `CiString(36)` | „Recommended to follow” format eMA ID (EVRF / eMI3) | `[OCPI230 §12.3.2]` `[OCPI221 §12.3.2]` |

- `CiString`: „Case Insensitive String. Only printable ASCII allowed” `[OCPI230 §17.4]` `[OCPI221 §16.1]`. Zachowanie
  narzędzia: drukowalne ASCII to znaki 0x20–0x7E (ze spacją). Znak spoza tego zakresu albo za długi ciąg daje
  `NIEZGODNY`.
- Długość w nawiasie narzędzie traktuje jako maksymalną. Rozdział typów tego nie definiuje, ale OCPI pisze
  „maximum length of string(20)” `[OCPI230 §12.3.2]`.
- `country_code`: poza `CiString(2)` narzędzie wymaga dwóch liter. Kod alfa-2 to w OICP dwie litery (wariant ISO
  EvseID, `^…[A-Z]{2}…`) `[OICP23-CPO-DT #EvseIDType]`. Czy kod istnieje w ISO 3166-1, nie da się sprawdzić.
- `#NA` w `CdrLocation.evse_id` jest dozwolony tylko dla CDR rezerwacji bez sesji ładowania `[OCPI230 §10.4.4]`.
  Narzędzie tylko o tym przypomina.
- `party_id` i `country_code` nie mają bezpośredniego związku z kodami w EVSE ID i Contract ID `[OCPI230 §7.3.1]`.
  Narzędzie ich nie porównuje.

## 6. Reguły EIPA i AFIR
- **EIPA, punkt:** w API pole `code` punktu ma wzorzec `^E[A-Z0-9]{8}$` (9 znaków, przykład `E272W2100`)
  `[EIPA-API definitions/Point3/code]`. Opis danych: identyfikator punktu składa się z części nadanej przez Rejestr
  (identyfikator operatora) i części od operatora, która „zaczyna się od litery E, po której występuje 8 znaków”.
  Przykład: `PL-S77-E12345ABC` `[EIPA-OPIS §3]`.
- **EIPA, baza:** wzorzec `^P[A-Z0-9]{8}$` (przykład `P882GA125`) `[EIPA-API definitions/Pool3/code]`, identyfikator
  `PL-S77-P12345ABC` `[EIPA-OPIS §3]`.
- **EIPA, operator:** tylko przykłady (`PL-S77`, `PL-BOS`) i informacja, że nadaje go Rejestr `[EIPA-OPIS §3]`. Formatu
  nie ma, więc status to `NIE_DA_SIE`.
- Zachowanie narzędzia dla pełnego identyfikatora EIPA: sam kod (`E…`, `P…`) sprawdza wzorcem API. Pełny identyfikator
  dzieli z `--eipa-operator` (prefiks i jeden `-` jak w przykładzie), a bez tej opcji po ostatnim `-`, według przykładu.
  Separatora między częściami żaden tekst nie określa.
- **AFIR:** „Recharging Point ID code” zawiera kod operatora nadany przez IDRO, a format danych to „Discrete/numeric
  value (combination of string/text and numeric)” `[AFIR-655 Annex, tabela B]`. Struktury nie ma, więc status to
  `NIE_DA_SIE`.

**Wniosek:** kod punktu EIPA (`E` + 8 znaków A–Z, 0–9) pasuje do części po literze `E` w EvseID ISO OICP. Ten sam punkt
w OICP zapisujesz z `*`, np. `PL*S77*E12345ABC`, a nie w postaci z przykładu EIPA (sekcja 8).

## 7. Wielkość liter i separatory
Narzędzie normalizuje tylko tam, gdzie źródło to opisuje:

| Identyfikator | Reguła źródła | W narzędziu |
|---|---|---|
| pola OCPI (`CiString`) | bez rozróżniania wielkości liter `[OCPI230 §17.4]` | klucz porównania wielkimi literami (wybór narzędzia), bez zmiany werdyktu |
| UID w OICP | „Hubject will automatically convert all characters from lower case to upper case” `[OICP23-CPO-DT #RFIDmifarefamilyIdentificationType]` `[OICP23-CPO-DT #RFIDIdentificationType]` | małe litery: `ZGODNY_PO_KONWERSJI` |
| EvcoID w OICP | to samo zdanie przy `QRCodeIdentification` i `RemoteIdentification` `[OICP23-CPO-DT #QRCodeIdentificationType]` `[OICP23-CPO-DT #RemoteIdentificationType]` | wyrażenie ma wielkie `C` (ISO) i `X` (DIN): przy małych `ZGODNY_PO_KONWERSJI` z uwagą, że przy `PlugAndChargeIdentification` dokument konwersji nie podaje `[OICP23-CPO-DT #PlugAndChargeIdentificationType]` |
| ChargingPoolID | „Alpha characters SHALL be interpreted case insensitively” `[OICP23-CPO-DT #ChargingPoolIDType]` | małe `p`: `ZGODNY_PO_KONWERSJI` (sekcja 8) |
| EvseID w OICP | brak reguły; wyrażenie ISO dopuszcza tylko A–Z `[OICP23-CPO-DT #EvseIDType]` | małe litery: `NIEZGODNY` ze wskazówką |
| kody EIPA | wzorce API tylko z wielkimi literami `[EIPA-API definitions/Point3/code]` | małe litery: `NIEZGODNY` |

- **Separatory:** żadne źródło nie mówi, że `DE*AB7*E840*6487` i `DEAB7E8406487` to ten sam identyfikator. Separator
  jest tylko opcjonalny w wyrażeniu `[OICP23-CPO-DT #EvseIDType]`. Narzędzie nie usuwa separatorów i nie podaje postaci
  „kanonicznej”.

**Wniosek:** do porównań w systemie OCPI używasz klucza bez wielkości liter `[OCPI230 §17.4]`. Do Hubject wysyłasz
EvseID wielkimi literami, bo wyrażenie ISO innych nie przyjmuje `[OICP23-CPO-DT #EvseIDType]`.

## 8. Rozbieżności między dokumentami
| Rozbieżność | Cytaty | Rozstrzygnięcie |
|---|---|---|
| Przykład EIPA a EvseID OICP | EIPA: `PL-S77-E12345ABC` `[EIPA-OPIS §3]`; OICP ISO: separator „*” „is optional”, w wyrażeniu tylko `\*?` `[OICP23-CPO-DT #EvseIDType]` | postać z `-` nie przejdzie walidacji Hubject (test `test_eipa_example_vs_oicp_evse`); do OICP `PL*S77*E12345ABC` |
| Przykład EIPA operatora a OperatorID OICP | `PL-S77` `[EIPA-OPIS §3]`; wyrażenie OperatorID dopuszcza tylko `*` `[OICP23-CPO-DT #OperatorIDType]` | jak wyżej: do OICP `PL*S77` albo `PLS77` |
| Przykład UID OICP a wyrażenie | przykład „AFFH1768”; wyrażenie dopuszcza tylko cyfry 0–9 i wielkie A–F `[OICP23-CPO-DT #UIDType]` | wiąże wyrażenie (`H` nie jest cyfrą szesnastkową); przykład to `NIEZGODNY` |
| Przykłady `contract_id` OCPI a EvcoID OICP | „DE8ACC12E46L89” `[OCPI230 §12.3.2.1]` `[OCPI221 §12.3.2.1]`, „FA54320” `[OCPI230 §4.1.7.3]`; EvcoID ISO wymaga `C` + 8 znaków + znak końcowy, DIN 6 znaków + cyfra albo `X` `[OICP23-CPO-DT #EvcoIDType]` | OCPI tylko zaleca format eMA ID `[OCPI230 §12.3.2]`, więc w OCPI te wartości są poprawne (`CiString(36)`); w Hubject obowiązuje wyrażenie. `NL-TST-C12345678-S` `[OCPI230 §9.3.1.1]` spełnia EvcoID ISO |
| Znak `\|` w wyrażeniach EvcoID i ProviderID | wyrażenie `[\*\|\-]?`, `[\d\|X]`; tekst: „The optional separating character can either be “*” or “-“” `[OICP23-CPO-DT #EvcoIDType]` | `\|` w klasie znaków to zwykły znak, więc wyrażenie go przepuszcza. Oba wymagania to MUST, więc EvcoID z `\|` jako separatorem jest `NIEZGODNY`. Przy ProviderID tekst separatorów DIN nie wymienia: `ZGODNY` z ostrzeżeniem |
| ProviderID `*` | „the asterix character (*) can be set as the value in this field” `[OICP23-CPO-DT #PricingProductDataType]`; wyrażenie go nie przepuszcza `[OICP23-CPO-DT #ProviderIDType]` | `*` poprawny tylko w danych cenowych (osobny format w narzędziu) |
| ChargingPoolID: wielkość liter i długość | wyrażenie ma wielkie `P` i instancję `{1,30}`; tekst: „Alpha characters SHALL be interpreted case insensitively”, ABNF: instancja „between 1 and 31”, zaczyna się od znaku alfanumerycznego `[OICP23-CPO-DT #ChargingPoolIDType]` | wielkość liter według tekstu (`ZGODNY_PO_KONWERSJI`); długość według wyrażenia, które dokument podaje jako wynik ABNF („This leads to the following regular expression”); `*` na początku instancji: ostrzeżenie |
| OperatorID a EvseID: wielkość liter | OperatorID ISO dopuszcza małe i wielkie litery `[OICP23-CPO-DT #OperatorIDType]`, EvseID ISO tylko wielkie `[OICP23-CPO-DT #EvseIDType]` | każdy typ sprawdzany własnym wyrażeniem: `de*a36` jest poprawnym OperatorID, a `de*a36*e1` nie jest poprawnym EvseID |

## 9. Czego narzędzie nie sprawdza
- Składni EVSE ID i eMA ID według EVRF „E-mobility ID-codes” i eMI3 V1.0 Part 2, do których odsyła OCPI
  `[OCPI230 §8.3.2]` `[OCPI221 §8.3.2]`: dokumenty niezarejestrowane.
- Cyfry kontrolnej eMA ID / EMAID: algorytmu nie podaje żaden zarejestrowany dokument (ISO 15118 to norma płatna).
  Narzędzie sprawdza tylko, czy znak końcowy EvcoID jest z dozwolonego zbioru.
- Wariantów DIN (DIN SPEC 91286) poza wyrażeniem OICP, istnienia kodu kraju (ISO 3166-1) i numeru kierunkowego
  (ITU-T E.164).
- Formatu `party_id` „following the ISO-15118 standard” `[OCPI230 §7.4.1]`: sprawdza tylko `CiString(3)`.
- Formatu identyfikatora operatora EIPA i kodu IDRO z AFIR: źródła go nie podają (sekcja 6).
- Czy kod jest nadany w rejestrze (IDRO, rejestry krajowe, Rejestr EIPA) i czy identyfikator jest unikalny.
