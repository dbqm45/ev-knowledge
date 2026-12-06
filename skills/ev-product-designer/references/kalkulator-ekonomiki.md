# Kalkulator ekonomiki stacji (`scripts/station_economics.py`)

Kalkulator nie ma źródeł faktów, bo nie zawiera faktów. To czysta arytmetyka finansowa: przepływy pieniężne, NPV, IRR,
okres zwrotu, progi rentowności i wrażliwość. **Wszystkie liczby rynkowe podajesz sam** (CAPEX, OPEX, cena zakupu
energii, opłaty sieciowe, cena sprzedaży, wykorzystanie albo liczba sesji, energia na sesję, prowizje płatnicze, stopa
dyskontowa, stawka podatku, okres amortyzacji, horyzont, dotacje, wartość końcowa). Wzory poniżej to **metoda
narzędzia**, a nie fakty ze źródła. Zdania **Wniosek** to rekomendacje wyprowadzone z tych wzorów.

## Spis treści
1. Do czego służy
2. Uruchomienie
3. Wejście
4. Wzory
5. Wyjście i kody wyjścia
6. Czym narzędzie nie jest
7. Ograniczenia

## 1. Do czego służy
- Liczy roczny rachunek stacji (przychód, koszty zmienne i stałe, EBITDA, podatek, przepływ) i z niego NPV, IRR,
  prosty i zdyskontowany okres zwrotu.
- Szuka progów: przy jakim wolumenie (wykorzystanie albo liczba sesji) i przy jakiej cenie sprzedaży NPV = 0 oraz
  EBITDA = 0 w każdym roku.
- Buduje tabelę wrażliwości dla parametrów i kroków, które wybierasz.
- Tylko biblioteka standardowa Pythona, bez sieci. Testy: `python3 -m unittest tests.test_station_economics`.

Baza nie ma danych o CAPEX, OPEX, wykorzystaniu stacji, przychodach ani aktualnych cenach za kWh
(`references/rynek-dane.md`, pkt 7). Dlatego narzędzie **nie ma presetu danych rynkowych**. Dane EAFO o strukturze cen
(stopień stosowania składników ENERGY, FLAT, TIME i abonament eMSP z 2024 r.) `[EAFO-CENY-CPO]` `[EAFO-CENY-MSP]`
`[EAFO-ABON]` nie są cenami za kWh i nie nadają się na wejście.

## 2. Uruchomienie
```bash
python3 skills/ev-product-designer/scripts/station_economics.py <scenariusz.json> [--set KLUCZ=JSON ...] \
    [--sensitivity volume,selling_price_per_kwh,capex] [--steps=-20,-10,10,20] [--json]
```
- `--set KLUCZ=JSON` dodaje lub nadpisuje pole, np. `--set discount_rate=0.07 --set utilisation=[0.05,0.08,0.1]`.
  Cały scenariusz da się podać samymi `--set`, bez pliku.
- `--sensitivity`: nazwy pól po przecinku; `volume` oznacza pole wolumenu z wybranego trybu (`utilisation` albo
  `sessions_per_year`).
- `--steps`: kroki w procentach. Piszesz je ze znakiem `=`, bo lista zaczyna się od minusa.
- Bez `--sensitivity` i bez `sensitivity` w pliku tabela wrażliwości jest pusta. Narzędzie nie wybiera za ciebie
  parametrów ani kroków.

## 3. Wejście
Kwoty netto w jednej walucie. „Rocznie” znaczy: liczba albo lista z jedną wartością na każdy rok 1…N.

| Pole | Wymagane | Znaczenie |
|---|---|---|
| `years` | tak | horyzont N, liczba całkowita 1–100 |
| `discount_rate` | tak | stopa dyskontowa, > −1 (0,07 = 7 % rocznie); nominalna albo realna, zgodnie z cenami |
| `capex` | tak | liczba albo `{pozycja: kwota}`, wydatek w roku 0 |
| `selling_price_per_kwh` | tak, rocznie | cena sprzedaży netto za kWh |
| `energy_price_per_kwh` | tak, rocznie | cena zakupu energii za kWh |
| `opex_per_year` | tak, rocznie | liczba albo `{pozycja: rocznie}` |
| `points`, `avg_power_kw`, `utilisation` | tryb wykorzystania | liczba punktów, średnia moc w czasie ładowania (nie moc nominalna), udział godzin ładowania 0–1 (rocznie) |
| `hours_per_year` | nie | liczba godzin w roku; bez pola 8760 = 365 × 24 (arytmetyka kalendarza, rok przestępny pominięty) |
| `sessions_per_year`, `kwh_per_session` | tryb sesji | liczba sesji i energia na sesję (rocznie) |
| `session_fee` | nie, tryb sesji | opłata stała za sesję (rocznie) |
| `grid_fee_per_kwh` | nie, rocznie | zmienna opłata sieciowa za kWh, gdy nie jest w cenie energii |
| `payment_fee_share` | nie, rocznie | prowizje (płatności, roaming) jako udział przychodu z ładowania, 0–1 |
| `fixed_grid_fee_per_year` | nie, rocznie | stałe opłaty sieciowe (np. za moc umowną) jako kwota roczna |
| `other_revenue_per_year` | nie, rocznie | przychód poza ładowaniem, bez prowizji |
| `subsidies` | nie | dotacja, odliczana w roku 0 |
| `residual_value` | nie | wartość końcowa, dodawana w roku N |
| `tax_rate` | nie | stawka podatku od zysku 0–1; z nią wymagane `depreciation_years` |
| `depreciation_years`, `depreciable_base` | z `tax_rate` | okres amortyzacji liniowej i podstawa (bez pola: CAPEX − dotacje) |
| `currency` | nie | etykieta waluty w wyniku |
| `sensitivity` | nie | `{"parameters": [...], "steps_pct": [...]}` |

- Podajesz dokładnie jeden tryb wolumenu. Pola obu trybów naraz albo niepełny tryb to błąd wejścia.
- Pola opcjonalne bez wartości liczą się jako 0. Wynik wymienia je w `inputs_not_given_counted_as_zero`, żeby brak
  składnika nie umknął. Zero znaczy „składnika nie ma w scenariuszu”, nie „typowa wartość”.
- Klucze zaczynające się od `_` to komentarze, np. `"_zrodlo_capex": "oferta dostawcy z 2026-11-20"`. Każdą liczbę
  rynkową opisujesz tak źródłem. Inne nieznane pola to błąd wejścia (literówki).

## 4. Wzory
Rok t = 1…N; wszystkie wielkości dotyczą roku t.

| Wielkość | Wzór |
|---|---|
| energia, tryb wykorzystania | kWh = `points` × `avg_power_kw` × `hours_per_year` × `utilisation` |
| energia, tryb sesji | kWh = `sessions_per_year` × `kwh_per_session` |
| przychód z ładowania R | kWh × cena sprzedaży + sesje × `session_fee` |
| prowizje | `payment_fee_share` × R |
| EBITDA | R + przychód dodatkowy − kWh × (cena energii + `grid_fee_per_kwh`) − prowizje − stałe opłaty sieciowe − OPEX |
| amortyzacja D | `depreciable_base` / `depreciation_years` w latach 1…`depreciation_years`, potem 0 |
| podatek | `tax_rate` × max(0; EBITDA − D), bez przenoszenia strat |
| przepływ CF₀ | −(CAPEX − dotacje) |
| przepływ CFₜ | EBITDA − podatek (+ wartość końcowa w roku N) |
| NPV | Σ CFₜ / (1 + r)ᵗ dla t = 0…N, r = `discount_rate` |
| IRR | r, przy którym NPV = 0 |
| okres zwrotu | pierwszy rok, w którym skumulowany CF ≥ 0, z interpolacją liniową w roku: (t − 1) + (−skumulowany CFₜ₋₁) / CFₜ |
| zwrot zdyskontowany | to samo na CFₜ / (1 + r)ᵗ |

**IRR, metoda numeryczna.** NPV liczone jest na siatce stóp od −0,99 do 10 (krok 0,01 do 1, dalej 0,05). Każdą zmianę
znaku zawęża bisekcja do |Δr| < 10⁻¹⁰ (najwyżej 200 kroków). Jeden pierwiastek daje `irr`. Kilka pierwiastków (przepływ
zmienia znak więcej niż raz) daje `irr = null`, listę `irr_candidates` i ostrzeżenie `irr-multiple`. Brak pierwiastka
w przedziale daje `irr = null` i `irr-undefined`.

**Progi.** Narzędzie szuka bisekcją mnożnika k ≥ 0 dla pola wolumenu (w każdym roku) albo dla ceny sprzedaży (w każdym
roku), przy którym NPV = 0. Wynik to k i wartość w roku 1 (`volume_year1`, `kwh_year1`,
`selling_price_per_kwh_year1`). Próg EBITDA = 0 liczony jest osobno dla każdego roku; EBITDA jest liniowa względem k.
Próg ceny zmienia tylko cenę za kWh; `session_fee` zostaje bez zmian.

**Wrażliwość.** Dla każdego parametru i kroku s % parametr jest mnożony przez (1 + s/100) w każdym roku. Pozycje
słownika (`capex`, `opex_per_year`) zmieniają się razem, `capex` jest brutto, a dotacja się nie zmienia. Komórka, w
której udział przekracza 1 (`utilisation`, `payment_fee_share`), ma `null` i notę „poza dziedziną”.

## 5. Wyjście i kody wyjścia
- Tekst: podsumowanie (CAPEX netto, NPV, IRR, zwroty, progi), tabela roczna, wrażliwość, lista pól liczonych jako 0,
  ostrzeżenia i zdanie o metodzie. `--json`: te same dane z zaokrągleniem do 6 miejsc.
- Pola JSON: `npv`, `irr`, `irr_candidates`, `payback_years`, `discounted_payback_years`, `net_capex`, `breakeven`
  (`volume_factor`, `volume_year1`, `kwh_year1`, `price_factor`, `selling_price_per_kwh_year1`,
  `ebitda_zero_volume_by_year`, `ebitda_zero_price_by_year`), `years` (rok 0 i wiersze z kWh, przychodami, kosztami,
  EBITDA, amortyzacją, podatkiem, wartością końcową i CF), `sensitivity`, `inputs_not_given_counted_as_zero`,
  `warnings`, `method`.
- Ostrzeżenia: `subsidies-exceed-capex`, `irr-multiple`, `irr-undefined`, `no-payback`, `no-volume-breakeven`,
  `no-price-breakeven`, `breakeven-utilisation-above-1` (próg wykorzystania powyżej 100 %).
- Kod wyjścia: 0 (policzone), 2 (błąd wejścia: zły JSON, brak pola wymaganego, wartość poza zakresem, nieznane pole,
  dwa tryby wolumenu, nieobsługiwany parametr wrażliwości). Ujemne NPV to wynik, nie błąd.

## 6. Czym narzędzie nie jest
- **Nie jest źródłem danych rynkowych.** Nie ma cen, kosztów, wykorzystania, stóp ani benchmarków, także jako
  wartości domyślnych. Odpowiedź, która podaje wynik, podaje też, skąd użytkownik ma liczby wejściowe. Gdy ich nie ma,
  mówisz wprost, że baza ich nie zawiera.
- **Nie jest poradą inwestycyjną** ani modelem finansowym do decyzji kredytowej. Wynik jest tak dobry, jak założenia.
- **Nie koduje przepisów.** Informacja o cenie dla kierowcy: skill `ev-billing-tariff-expert`
  (`references/ceny-afir-ocpp.md`). Prawo polskie, warunki dotacji, obowiązki operatora: skill `ev-compliance-expert`
  (`references/prawo-pl.md`, `references/afir-mapa.md`). Zasady podatkowe, VAT i amortyzacji sprawdzasz w przepisach
  i u doradcy. Narzędzie przyjmuje tylko stawkę i okres podane przez ciebie.
- **Nie wycenia sesji z taryfy.** Koszt sesji z taryfy OCPI liczy `ev-billing-tariff-expert/scripts/ocpi_tariff_calc.py`.

**Wniosek:** przy pytaniu „czy stacja się zwróci” najpierw zbierasz od użytkownika liczby ze źródłem (oferty, umowa
dystrybucyjna, cennik energii, plan cenowy, dane z własnych CDR). Potem liczysz scenariusz bazowy i wrażliwość dla
parametrów, których jest najmniej pewny, zwykle wolumenu i ceny. Wynik podajesz jako zależność od założeń, nie jako
prognozę.

## 7. Ograniczenia
- Brak finansowania (kredyt, odsetki, leasing), kapitału obrotowego, VAT, inflacji poza tym, co wpiszesz w listach
  rocznych, oraz przenoszenia strat podatkowych.
- Amortyzacja tylko liniowa, od roku 1. Domyślna podstawa (CAPEX − dotacje) to wybór narzędzia. Podatkowe traktowanie
  dotacji sprawdzasz w przepisach.
- Dotacja wpływa w roku 0, a wartość końcowa w roku N. Inne terminy zapisujesz przez `other_revenue_per_year`.
- Tryb wykorzystania zakłada stałą średnią moc w czasie ładowania. Nie modeluje krzywej ładowania, dzielenia mocy
  między punktami ani limitu przyłącza.
- Okres zwrotu to pierwsze przejście przez zero. Gdy skumulowany przepływ potem znowu spada poniżej zera (np. wymiana
  sprzętu w `opex_per_year`), patrzysz na tabelę roczną.
- IRR szukane jest tylko w przedziale stóp od −99 % do 1000 %.
- Rok ma 8760 godzin, chyba że podasz `hours_per_year`.
