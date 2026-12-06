# Etap 0: zależności kroków procesu AC + RFID od źródeł

Notatka robocza do planu (`todo/plan.md`), stan na 2026-12-02. Sprawdzone w zaindeksowanych tekstach OCPP 2.0.1
Edition 4 (część 2) i rejestrze `sources/niedostepne.yaml`. To nie jest treść do `knowledge/`: tam fakty wejdą dopiero
w Etapie 2, po sprawdzeniu każdej sekcji.

## Wniosek dla schematu (Etap 1)
Sam OCPP 2.0.1 opisuje **dwie kolejności** startu, więc proces musi mieć warianty, a nie jedną sekwencję:
- kabel najpierw: `[201-P2 E02]` (scenariusz oparty na `TxStartPoint: EVConnected`),
- token najpierw: `[201-P2 E03]` (scenariusz oparty na `TxStartPoint: Authorized`).

Oba use case'y mówią, że przy innej konfiguracji moment startu i kolejność komunikatów się zmieniają i odsyłają do
`[201-P2 E01]`. Schemat kroku powinien więc mieć pole „warunek konfiguracji” albo osobne warianty procesu.

## Kroki i ich źródła

| Krok z koncepcji | Granica | Źródło w rejestrze | Zależność od normy płatnej |
|---|---|---|---|
| Vehicle connected | `ev-evse` / `evse-csms` | OCPP: stacja wysyła `StatusNotification` (złącze `Occupied`), `[201-P2 E02]` | Wykrycie wpięcia i sygnał Control Pilot to IEC 61851-1 (OCPP tylko je przywołuje w słowniku). Treści normy nie mamy |
| Authorization (RFID) | `evse-csms` | `[201-P2 C01]`: `AuthorizeRequest` z `idToken` typu `ISO14443` i `AuthorizeResponse` | Brak. Odczyt karty przez czytnik (ISO/IEC 14443, norma płatna, jest w `niedostepne.yaml`) to warstwa urządzenia, której OCPP nie opisuje |
| Charging preparation | `ev-evse` | OCPP 2.0.1 mówi tylko, że „komunikacja EV–EVSE zostaje nawiązana” `[201-P2 E02]` | **Tak:** IEC 61851-1 (AC, Control Pilot) i ewentualnie ISO 15118. Obie są w `niedostepne.yaml`. Krok zostaje z oznaczeniem `NIEDOSTĘPNE` |
| Charging started | `evse-csms` | `TransactionEvent` (`Started` / `Updated`), `[201-P2 E02]`, `[201-P2 E03]` | Brak |
| Metering & Monitoring | `evse-csms` | do opracowania w Etapie 2 (blok J, `MeterValues` i `TransactionEvent` `Updated`) | Brak w OCPP; zgodność liczników to osobny temat (MID, OCMF) |
| Charging stopped | `ev-evse` / `evse-csms` | do opracowania (`[201-P2 E06]`, `E07`) | Przyczyny zakończenia po stronie pojazdu: jak wyżej |
| Session completion & Billing | `cpo-emsp` / `payment` | OCPP nie opisuje rozliczeń. Sesje i CDR to moduły OCPI (zaindeksowane 2.2.1 i 2.3.0), sekcji jeszcze nie sprawdzałem | Brak (OCPI jest bezpłatne) |

Kroki oznaczone „do opracowania” nie mają jeszcze sprawdzonych numerów sekcji. Nie wpisujemy ich z pamięci.

## Co mówi OCPP o normach, które ma w sobie
- IEC 61851-1 występuje w słowniku OCPP 2.0.1 jako źródło definicji „Control Pilot signal” (sygnał, którym stacja
  przekazuje pojazdowi maksymalny prąd) i jako pozycja wykazu odniesień (IEC 61851-1, wydanie 2017, wg dokumentu OCA). Wniosek: dokument
  OCA sam odsyła do normy, której nie mamy. Mamy więc tylko to, co OCA przywołuje.
- ISO 15118 jest opisany w OCPP 2.0.1 jako rozszerzenie względem IEC 61851: „działa razem z serią IEC 61851”. Tekst o
  jego zakresie w bloku K i w Plug & Charge też pochodzi z OCPP, nie z normy.
- `C08` w OCPP odsyła do autoryzacji przez ISO 15118 External Identification Means. To wariant poza scenariuszem RFID.

## Co trzeba zgłosić człowiekowi (zasada źródeł z `CLAUDE.md`)
1. **Krok „Charging preparation” nie da się opisać ze źródeł z rejestru.** Pokażemy tylko, co o nim mówi OCPP, i status
   `NIEDOSTĘPNE`. Nie opisujemy sekwencji Control Pilot (stany, napięcia, prądy) z pamięci.
2. **AFIR nie jest zaindeksowany** (nie pobrałem go, bo nie był potrzebny do Etapu 0). Wymaga go ewentualny krok o
   wyświetlaniu ceny i płatności, więc dociągniemy go w Etapie 2, gdy dojdziemy do rozliczeń.
3. **Pytanie o rozstrzygnięcie:** czy dla kroku EV–EVSE wystarcza opis „tylko z OCPP z oznaczeniem luki”, czy chcesz
   zdobyć IEC 61851-1 (płatna). Zakup normy to decyzja właściciela projektu.

## Wpisy w `sources/niedostepne.yaml`
ISO 15118, IEC 61851-1 i ISO/IEC 14443 (karta RFID, typ `ISO14443`) już tam są, razem z listą skilli, które je
przywołują. Nowych wpisów na tym etapie nie dopisuję. Jeśli w Etapie 2 pojawi się inny brakujący dokument,
dopiszę go wtedy.
