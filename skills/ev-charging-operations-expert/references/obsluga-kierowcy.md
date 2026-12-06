# Obsługa klienta (kierowcy) — infolinia, zgłoszenia, reklamacje, komunikacja przy awarii

Znaczniki jak w `SKILL.md`. Taksonomia: D07.06. Fakty pochodzą z prawa polskiego `[PL-EMOB]` `[PL-R1316]`, AFIR i
rozporządzenia 2025/655, OCPP, OCPI, PSD2, przepisów o dostępności `[EAA]` `[PL-DOST]` oraz (tylko USA) z 23 CFR 680.
Skrypty rozmów, kolejność pytań i listy kontrolne to **Wnioski**. Diagnozę techniczną zgłoszenia opisuje
`diagnostyka.md`, a polecenia zdalne `dzialania-zdalne.md`.

## Spis treści
1. Kto odpowiada za kierowcę (Polska)
2. AFIR: numer helpdesku jako dana, bez wymogu infolinii
3. Numer i status w danych dla aplikacji i partnerów
4. Typowe zgłoszenia: od objawu do działania
5. Komunikacja podczas awarii i prac
6. Reklamacje i zwroty
7. Dostępność kanałów obsługi
8. USA (tylko 23 CFR 680, NEVI)
9. Rozbieżności
10. Czego źródła nie określają

## 1. Kto odpowiada za kierowcę (Polska)
| Obowiązek | Kto | Źródło |
|---|---|---|
| Numer telefonu eksploatującego na stacji, w widocznym miejscu, „w celu umożliwienia zgłoszenia awarii lub nieprawidłowej pracy urządzenia” | eksploatujący stację | `[PL-R1316 § 12]` |
| Instrukcja ładowania w widocznym miejscu (może być na wyświetlaczu), z uwzględnieniem potrzeb osób niepełnosprawnych | eksploatujący stację | `[PL-R1316 § 11]` |
| Oznaczenie graficzne zagrożeń (porażenie) na obudowie | eksploatujący stację | `[PL-R1316 § 12]` |
| Informacje o zasadach korzystania ze stacji i instrukcja obsługi na stacji | operator ogólnodostępnej stacji | `[PL-EMOB art. 3 ust. 1 pkt 9]` |
| Obsługa zgłoszeń i reklamacji, informacja o sesji, płatność, dokumenty sprzedaży — jako część usługi ładowania | dostawca usługi ładowania | `[PL-EMOB art. 3 ust. 2 pkt 2 lit. b]` |
| Cena usługi i warunki jej świadczenia na stronie internetowej | dostawca usługi ładowania | `[PL-EMOB art. 3 ust. 2 pkt 3]` |

- Zakaz uzależniania ładowania na stacji ogólnodostępnej od uprzedniego zawarcia umowy z kierowcą (kara 1000–50 000 zł)
  `[PL-EMOB art. 45 ust. 1]` `[PL-EMOB art. 45 ust. 2]`.
- Instrukcja obsługi od producenta opisuje m.in. sygnalizację stanu i dostępności oraz postępowanie przy
  nieprawidłowościach i pożarze `[PL-R1316 § 22]`.

**Wniosek:** w Polsce reklamację kierowcy przyjmuje dostawca usługi ładowania, a zgłoszenie awarii trafia pod numer
eksploatującego ze stacji. Gdy to różne podmioty (np. kierowca płaci w aplikacji MSP na stacji innego operatora),
infolinia każdej strony musi wiedzieć, komu przekazać sprawę: awaria → operator, rozliczenie → dostawca usługi.

## 2. AFIR: numer helpdesku jako dana, bez wymogu infolinii
- AFIR wymaga udostępnienia danych statycznych „Service support” i „Helpdesk telephone” `[AFIR art. 20 ust. 2 lit. a]`.
- Definicje `[AFIR-655 Annex, tabela A]`:
  - Service support: informacja o obecności personelu na stacji;
  - Helpdesk telephone: numer helpdesku prowadzonego przez operatora lub właściciela punktu, „readable in the recharging
    station”; format: kod kraju, spacja, pełny numer z zerem na początku jako jeden blok, numer wewnętrzny po myślniku,
    bez innych spacji, myślników i nawiasów.
- Dane statyczne aktualizujesz najpóźniej 24 godziny po zmianie `[AFIR-655 art. 2]`.
- **AFIR nie wymaga** infolinii całodobowej, czasu odebrania połączenia ani procedury reklamacyjnej. W tekście
  skonsolidowanym telefon występuje tylko jako typ danych w art. 20 (przeszukane 2026-12-01 hasła „helpdesk”,
  „telephone”, „complain”, „24 hours”, „customer service”).
- Kierowca bez umowy ładuje ad hoc `[AFIR art. 5 ust. 1]`; informacje o cenie przed sesją `[AFIR art. 5 ust. 4]`
  (szczegóły: skill `ev-billing-tariff-expert`).

**Wniosek:** ten sam numer stoi na stacji (§ 12 rozporządzenia), w danych dla NAP (format z tabeli A) i w OCPI
`help_phone`. Zmiana numeru to aktualizacja danych statycznych w 24 h.

## 3. Numer i status w danych dla aplikacji i partnerów
- OCPI `help_phone` (Location, `CiString(25)`, opcjonalne): numer, pod który kierowca dzwoni po pomoc; „will typically
  connect the caller to the CPO’s customer service department” `[OCPI230 §8.3.1]`.
- Status EVSE w OCPI `[OCPI230 §8.4.26]`: `OUTOFORDER` (zepsute), `INOPERATIVE` (czasowo niedostępne, nie zepsute),
  `BLOCKED` (fizyczna przeszkoda, np. samochód), `UNKNOWN` (brak informacji, także offline).
- `status_schedule`: planowane okresy statusu, które eMSP może pokazać kierowcy do planowania podróży; okres MAY nie mieć
  końca; informacja „purely informational”, a przy faktycznej zmianie CPO wysyła status EVSE `[OCPI230 §8.4.27]`.
- AFIR: status operacyjny i dostępność jako dane dynamiczne, aktualizacja najpóźniej minutę po zmianie
  `[AFIR art. 20 ust. 2 lit. f]` `[AFIR-655 art. 2]`. EIPA: dostępność natychmiast po zmianie `[PL-EMOB art. 42 ust. 6]`.

Wartości pól dla aplikacji kierowcy: skill `ev-product-designer`, `references/wymagania-produktu.md` (sekcje 1a i 4).

## 4. Typowe zgłoszenia: od objawu do działania
| Zgłoszenie kierowcy | Co sprawdzasz / co robisz | Źródło |
|---|---|---|
| „Ładowarka nie startuje” | drzewo diagnozy: status złącza, autoryzacja, kabel, `ConnectionTimeOut` | `diagnostyka.md` §1–2 |
| „Nie mogę wyjąć kabla” | `UnlockConnector`; tylko blokada wtyku. W 2.0.1 przy autoryzowanej transakcji stacja odpowie `OngoingAuthorizedTransaction` | `[16 §5.18]` `[201-P2 F05.FR.02]` |
| „Ładuje, ale energia nie płynie” | `SuspendedEV` (pojazd nie pobiera) czy `SuspendedEVSE` (ograniczenie po stronie stacji) | `[16 §7.7]` |
| „Złącze jest zepsute” | CSO może ustawić złącze na niedostępne po telefonie klienta: „A customer calls, complaining about a broken EVSE … The CSO can then set the Connector to unavailable” | `[201-P2 G §1]` |
| „Stacja zajęta przez auto, które nie ładuje” | status `BLOCKED` w OCPI; egzekwowania przepisy nie opisują | `[OCPI230 §8.4.26]` |
| „Stacja w aplikacji, a nie działa” (roaming) | działać może tylko CPO tej stacji; `UNLOCK_CONNECTOR` nigdy bezpośrednio od kierowcy | `[OCPI230 §13.4.3]`, `diagnostyka.md` §5 |
| „Zła kwota” / „podwójne obciążenie” | CDR i ewentualna korekta (sekcja 6); blokada środków na karcie | `[OCPI230 §10.1.1]` `[PSD2 art. 75]` |

**Wniosek — skrypt przyjęcia zgłoszenia (kolejność pytań):**
1. Bezpieczeństwo: czy jest dym, iskrzenie, uszkodzony kabel lub obudowa? Tak → kierowca nie dotyka urządzenia, a
   zgłoszenie idzie do serwisu jako awaria z wyłączeniem z eksploatacji (`serwis-terenowy.md`, sekcja 2).
2. Identyfikacja: numer EVSE z naklejki lub aplikacji, adres, godzina, sposób startu (RFID, aplikacja, karta płatnicza,
   Plug & Charge).
3. Stan w CSMS w trakcie rozmowy (status, ostatnia ramka, transakcja) i działanie według tabeli wyżej.
4. Gdy działanie zdalne nie pomaga: wyłączenie złącza z nowych sesji, wskazanie innego punktu, zlecenie serwisu.
5. Zamknięcie: numer zgłoszenia; przy sporze o kwotę przekazanie do dostawcy usługi ładowania (sekcja 6).

## 5. Komunikacja podczas awarii i prac
- OCPP 2.0.1 (blok O): CSO ustawia, pobiera, zastępuje i usuwa komunikaty na ekranie stacji; komunikatów wbudowanych w
  firmware nie da się zmienić `[201-P2 O §1]`.
  - `startTime` / `endTime`: komunikat nie pojawi się przed początkiem i zniknie po końcu `[201-P2 O01.FR.05]`
    `[201-P2 O01.FR.06]` `[201-P2 O01.FR.07]`;
  - `state` ogranicza wyświetlanie do stanu stacji: `Charging`, `Faulted`, `Idle`, `Unavailable` `[201-P2 §3.53]`;
  - komunikat w języku kierowcy, jeśli stacja go zna; zapas po angielsku jest zalecany `[201-P2 O01.FR.08]`
    `[201-P2 O01.FR.09]`;
  - priorytety i limit liczby komunikatów: skill `ev-product-designer`, `references/wymagania-produktu.md` §4.
  - OCPP 2.1 ma ten sam blok `[21-P2 O01]`. OCPP 1.6 nie ma komunikatu DisplayMessage (przeszukane `16`, `16E`).
- Kanał danych: status EVSE i `status_schedule` w OCPI (sekcja 3), status do NAP i EIPA.

**Wniosek:**
- przy planowanych pracach: komunikat z `state = Idle` i `startTime` przed oknem prac (zapowiedź), potem z
  `state = Unavailable` na czas prac, oraz `status_schedule` dla partnerów;
- przy awarii: komunikat z `state = Faulted` i numerem infolinii, bo stacja w tym stanie i tak nie przyjmie sesji;
- każdy komunikat ma `endTime`, żeby nie wisiał po usunięciu przyczyny (komunikaty przetrwają restart
  `[201-P2 O01.FR.10]`).

## 6. Reklamacje i zwroty
- Reklamacje kierowcy obsługuje dostawca usługi ładowania `[PL-EMOB art. 3 ust. 2 pkt 2 lit. b]`. Terminu odpowiedzi
  ani formy reklamacji ustawa nie określa.
- Roaming (OCPI): wysłanego CDR nie wolno zmienić ani usunąć; CPO wysyła Credit CDR (`credit = true`,
  `credit_reference_id` = id oryginału, ujemne `total_cost`), a potem może wysłać nowy CDR. Jak daleko wstecz, OCPI nie
  określa: „It is up the business contracts between the different parties” `[OCPI230 §10.1.1]`.
- Płatność kartą (PSD2), tylko gdy transakcję zainicjował odbiorca (np. terminal z blokadą kwoty):
  - zwrot przysługuje od **dostawcy usług płatniczych płatnika** (banku kierowcy), gdy autoryzacja nie określała
    dokładnej kwoty, a kwota przekroczyła to, czego płatnik mógł rozsądnie oczekiwać `[PSD2 art. 76]`;
  - wniosek w ciągu 8 tygodni od obciążenia; bank w 10 dni roboczych zwraca całość albo uzasadnia odmowę
    `[PSD2 art. 77]`;
  - blokada i jej zwolnienie: skill `ev-billing-tariff-expert`, `references/platnosc-ad-hoc.md` §7.

**Wniosek:**
- zwrot „z dobrej woli” od operatora albo MSP to sprawa umowy z kierowcą i regulaminu, nie PSD2. Art. 76 opisuje
  roszczenie kierowcy wobec jego banku; infolinia operatora nie powinna go obiecywać jako własnej procedury;
- w roamingu korekta kwoty to Credit CDR od CPO do eMSP, a eMSP koryguje rachunek kierowcy. Kierowca rozlicza się ze
  swoim MSP, więc reklamację rozliczeniową kierujesz do niego.

## 7. Dostępność kanałów obsługi
- EAA: „where available, support services (help desks, call centres, technical support, relay services and training
  services)” podają informacje o dostępności produktu lub usługi i zgodności z technologiami wspomagającymi, w
  dostępnych formach komunikacji `[EAA Annex I]` (sekcja I pkt 3 dla produktów, sekcja III lit. d dla usług).
- Polska: to samo dla usług wsparcia, w tym centrów obsługi telefonicznej, „w przypadku gdy są udostępniane”
  `[PL-DOST art. 22]`.
- Zakres: przepisy dotyczą produktów i usług objętych ustawą (np. terminale płatnicze, usługi handlu elektronicznego);
  usługi ładowania nie są wymienione wprost. Analiza zakresu: skill `ev-product-designer`,
  `references/wymagania-produktu.md` §5.
- Na stacji: sposób umieszczenia instrukcji uwzględnia potrzeby osób niepełnosprawnych `[PL-R1316 § 11]`.

**Wniosek:** jeśli terminal płatniczy na stacji albo aplikacja z zawieraniem umowy są w zakresie EAA, infolinia, która je
obsługuje, udziela informacji o ich dostępności w formie dostępnej (np. nie tylko głosowo). Wymóg nie tworzy infolinii,
tylko obejmuje istniejącą.

## 8. USA (tylko 23 CFR 680, NEVI)
Dotyczy wyłącznie projektów NEVI i finansowanych z tytułu 23 U.S.C. `[US-23CFR680 §680.102]`. W UE i w Polsce nie
obowiązuje.
- Customer service: kierowcy mają mechanizmy zgłaszania przerw, usterek i innych problemów; operator zapewnia dostęp do
  dostępnych platform z obsługą wielu języków; wymagania ADA `[US-23CFR680 §680.106(k)]`.
- Płatność: zbliżeniowa karta oraz automatyczny bezpłatny numer telefonu albo SMS do startu sesji i płatności; dostęp dla
  osób z ograniczoną znajomością angielskiego i z niepełnosprawnościami `[US-23CFR680 §680.106(f)]`.
- Na korytarzach AFC stacja dostępna 24/7 przez cały rok `[US-23CFR680 §680.106(e)]`. To wymóg dostępności stacji,
  nie infolinii.
- Kody błędów nieudanych sesji raportowane kwartalnie `[US-23CFR680 §680.112(a)]`.

## 9. Rozbieżności
- **Format numeru:** AFIR wymaga zapisu „kod kraju, spacja, numer” bez innych znaków `[AFIR-655 Annex, tabela A]`, a
  OCPI `help_phone` to dowolny `CiString(25)` `[OCPI230 §8.3.1]`. **Rozstrzygnięcie:** w źródle danych trzymasz numer w
  formacie AFIR i ten sam zapis wysyłasz do OCPI, pilnując limitu 25 znaków (numer wewnętrzny może go przekroczyć).
- **Kto podaje numer:** rozporządzenie PL mówi o numerze eksploatującego `[PL-R1316 § 12]`, AFIR o helpdesku operatora
  lub właściciela punktu `[AFIR-655 Annex, tabela A]`. **Rozstrzygnięcie:** brak sprzeczności, gdy eksploatujący jest
  operatorem. Gdy nie jest, AFIR przypisuje obowiązek danych operatorowi albo właścicielowi według ich ustaleń
  `[AFIR art. 20 ust. 2]`.

## 10. Czego źródła nie określają
- Godzin pracy infolinii (24/7), czasu odebrania połączenia, czasu reakcji na zgłoszenie i SLA: nie ma ich ani w AFIR,
  ani w ustawie, ani w rozporządzeniu (wyjątek: USA, sekcja 8, i to bez czasów).
- Skryptów rozmów, kategorii zgłoszeń i formatu zgłoszenia: tylko **Wnioski** wyżej.
- Terminu i formy rozpatrzenia reklamacji usługi ładowania. Przepisy ogólne konsumenckie (Kodeks cywilny, ustawa o
  prawach konsumenta) nie są w rejestrze źródeł.
- Zwrotów poza PSD2 (rekompensata za nieudaną sesję, opłata za zajętość przy awarii): nie reguluje ich żaden
  zarejestrowany dokument. Zasady schematów kartowych (chargeback) nie są w rejestrze.
- Komunikacji przy awarii innymi kanałami (SMS, push, strona www): źródła opisują tylko ekran stacji (OCPP blok O) i
  dane statusowe (OCPI, AFIR, EIPA).
