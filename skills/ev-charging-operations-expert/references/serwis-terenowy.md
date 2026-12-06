# Serwis terenowy i utrzymanie — obowiązki, badania UDT, praca na stacji

Znaczniki jak w `SKILL.md`. Taksonomia: D07.04. Fakty pochodzą z ustawy o elektromobilności `[PL-EMOB]`, z
rozporządzenia w sprawie wymagań technicznych dla stacji ładowania `[PL-R1316]`, ze specyfikacji OCPP i OCPI oraz (tylko
USA) z 23 CFR 680. Kolejność kroków i listy kontrolne to **Wnioski**. Zdalne polecenia opisuje `dzialania-zdalne.md`, a
diagnozę przed wyjazdem `diagnostyka.md`. Tu ich nie powtarzamy.

## Spis treści
1. Obowiązki eksploatującego w Polsce: konserwacja, przeglądy, pomiary
2. Awaria: wyłączenie urządzenia z eksploatacji
3. Kto może pracować na stacji (kwalifikacje, BHP)
4. Badania techniczne UDT, odbiór i kontrola
5. Części zamienne: kiedy wymiana wymaga badania
6. Zlecenie pracy: przed wyjazdem, na miejscu, po powrocie
7. USA (tylko 23 CFR 680, NEVI)
8. Rozbieżności i uwagi do dokumentów
9. Czego źródła nie określają

## 1. Obowiązki eksploatującego w Polsce: konserwacja, przeglądy, pomiary
- „Eksploatujący” to operator ogólnodostępnej stacji ładowania albo podmiot eksploatujący stację inną niż
  ogólnodostępna `[PL-R1316 § 2]`. Operator ogólnodostępnej stacji zapewnia jej bezpieczną eksploatację i badania UDT
  `[PL-EMOB art. 3 ust. 1]`.
- Eksploatacja jest zgodna z przeznaczeniem i możliwa, gdy stan techniczny zapewnia bezpieczne korzystanie. Stacja ma
  dokumenty określające jej właściwości konstrukcyjne, techniczne i eksploatacyjne `[PL-EMOB art. 14]`.
- Urządzenie może być eksploatowane tylko wtedy, gdy jest sprawne i ma aktualne protokoły pomiarów elektrycznych, a
  zabezpieczenia są sprawne i nie zostały wyłączone `[PL-R1316 § 3]`.
- Warunek eksploatacji: eksploatujący zapewnia konserwację, przeglądy serwisowe i pomiary elektryczne zgodnie z
  instrukcją eksploatacji `[PL-R1316 § 13]`.
  - Przegląd serwisowy sprawdza, czy urządzenie i całe wyposażenie nadają się do użycia.
  - Pomiary obejmują co najmniej: ciągłość przewodów ochronnych (z połączeniami wyrównawczymi), rezystancję izolacji,
    rezystancję uziemień roboczych (jeśli są), działanie wyłączników różnicowoprądowych i skuteczność ochrony
    przeciwporażeniowej.
- Terminy przeglądów i pomiarów ustala producent w instrukcji serwisowej. Musi ona zawierać m.in. sposób serwisowania i
  wymiany podzespołów, kontroli stanu, wykonywania pomiarów (terminy, zakres), testów funkcjonalnych zabezpieczeń
  (terminy, warunki, kryteria akceptacji), schemat elektryczny i terminy przeglądów `[PL-R1316 § 22]`.
- Prace przy przeglądach, konserwacji i naprawach wykonuje się zgodnie z instrukcją eksploatacji i dokumentuje „w sposób
  potwierdzający ich przebieg”. Modernizację także się dokumentuje `[PL-R1316 § 14]`.

**Wniosek:** harmonogram przeglądów budujesz z instrukcji serwisowej każdego modelu, a nie z jednego wzoru dla floty.
Przepisy nie podają częstotliwości. Data ważności protokołu pomiarów to w praktyce data końca dopuszczenia urządzenia
do eksploatacji (patrz sekcja 2), więc system zleceń pilnuje jej jak terminu krytycznego.

## 2. Awaria: wyłączenie urządzenia z eksploatacji
- Przy awarii albo po przekroczeniu terminu pomiarów z instrukcji eksploatujący wyłącza urządzenie z eksploatacji oraz
  `[PL-R1316 § 7]`:
  1. odłącza je od sieci zasilającej;
  2. oznacza je w sposób jednoznacznie wskazujący wyłączenie;
  3. odłącza zainstalowane w nim źródła energii, jeśli są.
- OCPP 2.0.1: CSO wyłącza stację lub EVSE z nowych sesji przez zmianę dostępności, „for example: they need to do
  maintenance” `[201-P2 G §1]`. Skutki i poziomy (stacja, EVSE, złącze): `dzialania-zdalne.md`, sekcja
  ChangeAvailability.
- Dane publiczne: AFIR non-operational obejmuje „technical problem or maintenance works” `[AFIR-655 Annex, tabela F]`,
  a aktualizacja danych dynamicznych ma nastąpić najpóźniej minutę po zmianie `[AFIR-655 art. 2]`. EIPA: dostępność
  punktu „natychmiast po zmianie stanu” `[PL-EMOB art. 42 ust. 6]`.
- OCPI: `OUTOFORDER` = coś jest zepsute, `INOPERATIVE` = czasowo niedostępne, „but not broken or defect”
  `[OCPI230 §8.4.26]`. Mapowanie statusów: skill `ev-cpms-architect`, `references/model-statusow.md`.

**Wniosek:** `ChangeAvailability(Inoperative)` z CSMS to wyłączenie z nowych sesji, a nie wyłączenie z eksploatacji w
rozumieniu § 7. Przy awarii, którą rozporządzenie obejmuje, technik na miejscu odłącza zasilanie i oznacza urządzenie.
Status zdalny ustawiasz dodatkowo, żeby NAP, EIPA i partnerzy roamingowi widzieli niedostępność. Rozporządzenie nie
definiuje „awarii”, więc granicę (np. uszkodzony czytnik RFID a uszkodzona izolacja) ustala procedura operatora.

## 3. Kto może pracować na stacji (kwalifikacje, BHP)
- Przeglądy, konserwacje, naprawy i modernizacje wykonują osoby ze świadectwem kwalifikacyjnym wydanym według ustawy
  Prawo energetyczne `[PL-R1316 § 14]`.
- Protokoły pomiarów dołączane do wniosku o badanie UDT zatwierdza osoba z kwalifikacjami na stanowisku dozoru i
  dołącza kopię świadectwa `[PL-R1316 § 20]` `[PL-R1316 § 23]`.
- Instrukcja obsługi określa sposób spełnienia wymagań BHP, ochrony środowiska i ochrony przeciwpożarowej, opisuje
  postępowanie przy nieprawidłowościach i pożarze oraz zatrzymanie awaryjne `[PL-R1316 § 22]`.
- Zakazy eksploatacyjne: przedłużacze przewodu ładowania `[PL-R1316 § 10]`, praca w strefie zagrożenia wybuchem
  `[PL-R1316 § 9]`. Obowiązkowe zabezpieczenia: wyłącznik główny, różnicowoprądowy (zasilanie AC), nadmiarowoprądowe
  `[PL-R1316 § 5]`, z zasadą selektywności `[PL-R1316 § 6]`.
- OCPP: zalecenie, żeby personel serwisu na miejscu nie używał OCPP do lokalnej obsługi stacji, bo kontrola dostępu
  jest po stronie CSMS. Do serwisu lokalnego mogą służyć inne protokoły `[201-P2 A §1.2]`.

**Wniosek:** w zleceniu pracy zapisujesz nazwisko wykonawcy i numer jego świadectwa kwalifikacyjnego. Bez tego nie
udokumentujesz pracy zgodnie z § 14. Zakres świadectwa (grupa, rodzaj uprawnień) określają przepisy wydane na podstawie
Prawa energetycznego, których nie ma w rejestrze źródeł (sekcja 9).

## 4. Badania techniczne UDT, odbiór i kontrola
| Zdarzenie | Co mówi prawo | Źródło |
|---|---|---|
| Przed budową | Można wystąpić do Prezesa UDT o opinię o dokumentacji; opinia w 30 dni, płatna | `[PL-EMOB art. 15]` |
| Przed oddaniem do eksploatacji | badanie techniczne wstępne | `[PL-EMOB art. 16 ust. 2]` `[PL-R1316 § 17]` |
| Naprawa, modernizacja, więcej punktów, zmiana miejsca punktu | badanie techniczne eksploatacyjne, „każdorazowo” | `[PL-EMOB art. 16 ust. 2]` `[PL-R1316 § 17]` |
| Wynik negatywny | decyzja Prezesa UDT o wstrzymaniu eksploatacji; wznowienie jak przed oddaniem do eksploatacji | `[PL-EMOB art. 16 ust. 4]` |
| Informacja o nieprawidłowościach, zagrożeniu, wypadku albo eksploatacji bez badania | kontrola Prezesa UDT, protokół, możliwa decyzja o wstrzymaniu | `[PL-EMOB art. 29f ust. 1]` `[PL-EMOB art. 29f ust. 7]` |

- Badania obejmują stacje ładowania (nie tylko ogólnodostępne). Wniosek składa operator stacji ogólnodostępnej albo
  podmiot eksploatujący inną stację `[PL-EMOB art. 16 ust. 1]` `[PL-EMOB art. 16 ust. 3]`.
- Przebieg badania: sprawdzenie kompletności dokumentów, weryfikacja wymagań na podstawie dokumentacji, oględziny,
  a pomiary i próby wyrywkowo, gdy zdecyduje inspektor `[PL-R1316 § 18]`.
- Urządzenie jest całkowicie zmontowane i gotowe do eksploatacji. Badanie odbywa się w obecności eksploatującego albo
  osoby upoważnionej. UDT wykonuje je w 30 dni od złożenia kompletnego wniosku i sporządza protokół `[PL-R1316 § 19]`.
- Dokumenty do badania wstępnego: opis techniczny, deklaracja zgodności, instrukcja eksploatacji po polsku,
  poświadczenie prawidłowości montażu (wzór w załączniku), protokoły pomiarów, rysunek usytuowania i ochrony
  mechanicznej, schemat zasilania, protokół odbioru instalacji lub przyłącza, opinia rzeczoznawcy ppoż.
  `[PL-R1316 § 20]`. Opis techniczny zawiera m.in. typ, numer fabryczny, parametry, IP, współrzędne WGS84
  `[PL-R1316 § 21]`.
- Dokumenty do badania eksploatacyjnego: opis naprawy lub modernizacji, dokumentacja zmian, protokoły pomiarów
  `[PL-R1316 § 23]`.
- Opłata: 20 % przeciętnego wynagrodzenia za badanie wstępne; 4 % za każdą rozpoczętą godzinę badania
  eksploatacyjnego, najwyżej 20 % `[PL-R1316 § 24]`.
- Numer EIPA (jeśli podmiot go ma) podajesz we wniosku o badanie `[PL-EMOB art. 41b ust. 4]`. Zgłoszenie stacji
  ogólnodostępnej do rejestru najpóźniej w dniu złożenia wniosku o badanie przed oddaniem do eksploatacji
  `[PL-EMOB art. 42 ust. 5]`. Mapa EIPA pokazuje tylko stacje po badaniach i oznacza stacje z decyzją o wstrzymaniu
  `[PL-EMOB art. 42 ust. 4a]`.
- Kara za niezapewnienie badań albo eksploatację mimo decyzji o wstrzymaniu: 20 000 zł za każdą stację
  `[PL-EMOB art. 45 ust. 1]` `[PL-EMOB art. 45 ust. 2]`.

**Wniosek:** odbiór stacji po montażu to w praktyce ścieżka: pomiary, poświadczenie montażu, zgłoszenie do EIPA,
wniosek o badanie wstępne, badanie, a dopiero potem uruchomienie usługi i publikacja (OCPI `PLANNED` → `AVAILABLE`,
`[OCPI230 §8.4.26]`). Planowany termin uruchomienia możesz pokazać partnerom w `status_schedule`. Jest on „purely
informational”, a przy faktycznej zmianie CPO wysyła nowy status `[OCPI230 §8.4.27]`.

## 5. Części zamienne: kiedy wymiana wymaga badania
- Badanie eksploatacyjne nie jest wymagane przy pracach polegających „wyłącznie na wymianie części lub podzespołów
  urządzenia na części lub podzespoły o takich samych parametrach i charakterystykach lub spełniające wymagania
  producenta” `[PL-EMOB art. 16 ust. 2]`. To samo wyłączenie zawiera rozporządzenie `[PL-R1316 § 3]`.
- Instrukcja serwisowa opisuje wymianę podzespołów i elementów `[PL-R1316 § 22]`.

**Wniosek:** w magazynie części oznaczasz, czy część jest zamiennikiem tożsamym albo dopuszczonym przez producenta. Inna
część to naprawa lub modernizacja z badaniem eksploatacyjnym przed powrotem do eksploatacji. Logistyki części (stany
minimalne, czasy dostaw) źródła nie regulują.

## 6. Zlecenie pracy: przed wyjazdem, na miejscu, po powrocie
**Przed wyjazdem (zdalnie):**
- Diagnoza wg `diagnostyka.md`, logi `GetDiagnostics` / `GetLog`, wersja firmware z `BootNotification`
  (`dzialania-zdalne.md`, sekcja „Pola poleceń serwisowych”).
- Planowane prace: `ChangeAvailability` z wyprzedzeniem; przy trwającej sesji odpowiedź `Scheduled` `[16 §5.2]`
  `[201-P2 G03]`. Planowane okno możesz ogłosić partnerom w `status_schedule` EVSE `[OCPI230 §8.3.2]`.
- Komunikat dla kierowców na ekranie (2.0.1, blok O): `obsluga-kierowcy.md`, sekcja 5.

**Na miejscu:** prace według instrukcji eksploatacji, dokumentacja przebiegu `[PL-R1316 § 14]`; przy awarii
odłączenie i oznaczenie `[PL-R1316 § 7]`.

**Po powrocie:** status operacyjny potwierdza `StatusNotification` po włączeniu tego samego poziomu, który był
wyłączony (`dzialania-zdalne.md`). Naprawa inna niż wymiana tożsama → badanie eksploatacyjne przed oddaniem do
eksploatacji (sekcja 4–5).

**Wniosek — minimalna treść zlecenia pracy:**
- [ ] identyfikatory: EVSE ID / `evse_uid`, numer fabryczny (tabliczka znamionowa `[PL-R1316 § 4]`), numer EIPA;
- [ ] objaw, dane z CSMS (status, `errorCode` / `vendorErrorCode`, logi), wersja firmware;
- [ ] stan dostępności ustawiony zdalnie i godzina zmiany (do NAP, EIPA i KPI);
- [ ] wykonawca i numer świadectwa kwalifikacyjnego;
- [ ] wykonane czynności według instrukcji, wymienione części (tożsame czy nie), wyniki pomiarów;
- [ ] decyzja: powrót do eksploatacji czy wniosek o badanie eksploatacyjne UDT;
- [ ] potwierdzenie `StatusNotification` po przywróceniu.

## 7. USA (tylko 23 CFR 680, NEVI)
Dotyczy wyłącznie projektów finansowanych z programu NEVI i z tytułu 23 U.S.C. `[US-23CFR680 §680.102]`. W UE i w
Polsce nie obowiązuje.
- Kwalifikacje: elektrycy instalujący, obsługujący lub utrzymujący EVSE mają certyfikat EVITP albo ukończony
  zarejestrowany program praktyk z treningiem dla ładowarek. Przy kilku elektrykach co najmniej jeden spełnia te
  wymogi, a co najmniej jeden jest w programie praktyk `[US-23CFR680 §680.106(j)]`.
- Utrzymanie zgodności przez co najmniej 5 lat od uruchomienia `[US-23CFR680 §680.106(i)]`.
- Dostępność 24/7 na korytarzach AFC nie zakazuje pojedynczych lub tymczasowych przerw na konserwację i naprawy
  `[US-23CFR680 §680.106(e)]`. Planowana konserwacja to wyłączenie z uptime (`T_excluded`), jeśli operator wykaże, że
  port inaczej by działał `[US-23CFR680 §680.116(b)(3)]` (`kalkulator-dostepnosci.md`).
- Dane: koszt utrzymania i napraw na stację rocznie `[US-23CFR680 §680.112(b)]`, podmioty odpowiedzialne za
  eksploatację i utrzymanie (jednorazowo, korytarze AFC) `[US-23CFR680 §680.112(c)]`, czas trwania każdej przerwy
  kwartalnie `[US-23CFR680 §680.112(a)]`.
- Zdalne aktualizacje, monitoring i diagnostyka wymagane `[US-23CFR680 §680.114(a)]`.

## 8. Rozbieżności i uwagi do dokumentów
- **„Badania doraźne”:** rozporządzenie zna tylko badanie wstępne i eksploatacyjne `[PL-R1316 § 17]`. Ustawa nie
  przewiduje okresowych badań UDT. Zamiast tego jest kontrola Prezesa UDT po informacji o nieprawidłowościach
  `[PL-EMOB art. 29f ust. 1]`. **Rozstrzygnięcie:** w bazie nie używamy pojęcia „badanie doraźne”; okresowość
  przeglądów wynika z instrukcji eksploatacji `[PL-R1316 § 13]`.
- **Zakres zdarzeń wymagających badania:** rozporządzenie z 2019 r. odsyła do art. 16 ust. 2 pkt 2 ustawy
  `[PL-R1316 § 17]`, a obecne brzmienie tego punktu dodaje zwiększenie liczby punktów i zmianę miejsca punktu
  `[PL-EMOB art. 16 ust. 2]`. **Rozstrzygnięcie:** stosujesz brzmienie ustawy (tekst jednolity 2026), bo
  rozporządzenie tylko do niego odsyła.
- **Status serwisowy w danych:** AFIR ma jedną wartość non-operational dla awarii i konserwacji
  `[AFIR-655 Annex, tabela F]`, OCPI rozróżnia `OUTOFORDER` i `INOPERATIVE` `[OCPI230 §8.4.26]`. Oba trafiają do NAP
  jako non-operational (`ev-cpms-architect`, `references/model-statusow.md`).

## 9. Czego źródła nie określają
- Częstotliwości przeglądów, pomiarów i konserwacji: odsyłają do instrukcji producenta `[PL-R1316 § 13]`.
- Czasów reakcji i usunięcia awarii (SLA), dyspozytorskich reguł przydziału zleceń, formatu zlecenia pracy, logistyki
  części zamiennych (stany, magazyny, czasy dostaw). To sprawy umowy i procedur operatora.
- Treści przepisów Prawa energetycznego o świadectwach kwalifikacyjnych (grupy, zakres, egzamin) i przepisów BHP:
  nie są w rejestrze źródeł. Polskie Normy, do których odsyła art. 13 ustawy, są płatne
  (`sources/niedostepne.yaml`).
- Definicji „awarii” w § 7 rozporządzenia.
- Zdalnego serwisu „na miejscu” przez OCPP: specyfikacja zaleca inne protokoły do serwisu lokalnego, ale ich nie
  wskazuje `[201-P2 A §1.2]`.
- Wymogów utrzymania w AFIR: rozporządzenie nie zawiera wymogów konserwacji ani kwalifikacji serwisu (przeszukane
  2026-12-01 hasła „maintenance”, „repair”), poza danymi o statusie operacyjnym.
