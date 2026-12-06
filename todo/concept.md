# EV Charging Knowledge & Protocol Explorer

To, co opisujesz, to znacznie więcej niż zwykła baza dokumentacji. Docelowo powinien powstać **EV Charging Knowledge & Protocol Explorer** – interaktywna platforma wiedzy o całym ekosystemie ładowania pojazdów elektrycznych.

Jej głównym zadaniem byłoby pokazanie, jak działa cały proces ładowania – od podłączenia samochodu do stacji, przez komunikację pomiędzy urządzeniami i systemami, aż po płatność, zakończenie sesji i rozliczenie.

Co ważne, użytkownik powinien móc patrzeć na ten sam proces z różnych perspektyw:

- samochodu (EV),
- stacji ładowania (EVSE),
- protokołów komunikacyjnych,
- CPMS (Charging Point Management System),
- operatora infrastruktury (CPO),
- dostawcy usług mobilności (EMSP),
- systemów płatniczych,
- systemów zewnętrznych i regulacyjnych.

Proponuję potraktować to jako platformę z kilkoma głównymi modułami.

## 1. Główne funkcjonalności platformy

### 1.1 Charging Process Explorer

Interaktywny przewodnik po całym procesie ładowania. Użytkownik wybiera scenariusz i widzi kolejne etapy, komunikaty, uczestników oraz warunki przejścia między etapami.

Przykład: Plug-in → Authorization → Charging → Stop → Billing.

### 1.2 Protocol Message Explorer

Szczegółowy podgląd komunikacji między uczestnikami. Co wysyła EVSE, co odbiera CPMS, jakie wiadomości przekazuje do innych systemów, jakie są odpowiedzi, błędy i timeouty.

Przykład: BootNotification, Authorize, TransactionEvent, RemoteStart.

### 1.3 System & Actor Architecture

Mapa wszystkich uczestników procesu: EV, EVSE, CSMS/CPMS, CPO, eMSP, roaming platform, payment provider, energy management system i backendy.

### 1.4 Knowledge Categories

Oddzielne obszary wiedzy: prawo, standardy, protokoły, dokumentacja techniczna, opisy procesów, architektura systemu, implementacja CPMS i wiedza operacyjna.

### 1.5 AI Knowledge Assistant

Możliwość zadawania pytań o procesy, protokoły, konkretne komunikaty, zależności i różnice pomiędzy standardem a implementacją.

### 1.6 Compliance & Implementation Explorer

Porównanie tego, co wymaga standard, co opisuje producent CPMS, a co rzeczywiście implementuje nasz system. Wykrywanie luk i niezgodności.

## 2. Najważniejsza funkcjonalność: Charging Process Explorer

To moim zdaniem powinien być centralny element platformy.

Użytkownik wchodzi na stronę i wybiera np. **AC Charging – RFID Authorization**.

Zobaczy cały proces w formie diagramu, a po kliknięciu w konkretny krok – szczegółowy opis techniczny.

### Przykładowy proces ładowania

**EV Charging – RFID scenario** (example flow)

1. **Vehicle connected**

   EV zostaje podłączony do EVSE. Stacja wykrywa podłączenie i rozpoczyna procedurę komunikacji z pojazdem.

2. **Authorization**

   Użytkownik przykłada kartę RFID. EVSE wysyła żądanie autoryzacji do CPMS.

   OCPP: `Authorize.req` → `Authorize.conf` (zależnie od sposobu autoryzacji)

3. **Charging preparation**

   Stacja i pojazd uzgadniają warunki rozpoczęcia transferu energii. W zależności od technologii wykorzystywane są mechanizmy IEC 61851 lub ISO 15118.

4. **Charging started**

   Rozpoczyna się sesja ładowania. CPMS otrzymuje informacje o transakcji.

   OCPP 2.0.1: `TransactionEvent`

5. **Metering & Monitoring**

   Stacja raportuje pomiary energii, moc, status i inne dostępne parametry.

6. **Charging stopped**

   Ładowanie zostaje zakończone przez użytkownika, pojazd, stację lub system.

7. **Session completion & Billing**

   CPMS przetwarza dane sesji, a odpowiednie systemy realizują rozliczenie.

> Schemat poglądowy. Rzeczywista kolejność i komunikaty zależą od protokołu, wersji, konfiguracji i scenariusza.

### Co powinno być widoczne po kliknięciu w dany krok?

Przykładowo: użytkownik klika Authorization.

#### Authorization – RFID

OCPP 1.6 / 2.0.1

**1. Business description**

Użytkownik identyfikuje się za pomocą RFID. System sprawdza, czy dany token może rozpocząć sesję ładowania.

**2. Communication flow**

- EV Driver
- Charging Station (EVSE)
- CPMS / CSMS

Communication depends on the selected authorization method and implementation.

**3. Protocol messages**

| Direction   | Message          |
| ----------- | ---------------- |
| EVSE → CPMS | `Authorize.req`  |
| CPMS → EVSE | `Authorize.conf` |

**4. Technical details**

- Message structure and JSON payload.
- Required and optional fields.
- Accepted / Rejected / Invalid outcomes.
- Error handling and timeout behaviour.
- Related protocol requirements.

**5. System implementation**

- Which CPMS service handles the request?
- Which backend components are involved?
- Is external authorization required?
- What happens when CPMS is unavailable?
- Where is the authorization decision stored?

**6. Sources**

- Official OCPP specification.
- CPMS vendor documentation.
- Internal architecture and source code.

> **Ważne:** nie każdy etap ładowania jest komunikatem OCPP. Część komunikacji odbywa się pomiędzy pojazdem a stacją (np. ISO 15118), a część jest realizowana lokalnie przez elektronikę EVSE. Platforma powinna pokazywać te granice, zamiast przedstawiać wszystko jako komunikację CPMS.

## 3. Katalog wszystkich akcji (Action & Use Case Explorer)

Chciałbym, żeby to nie ograniczało się do samego ładowania. Powinna istnieć osobna sekcja prezentująca katalog operacji, które mogą być realizowane w ekosystemie EV Charging.

Proponuję następujące kategorie:

| Kategoria               | Przykładowe akcje                                              |
| ----------------------- | -------------------------------------------------------------- |
| Charging                | Start, Stop, Pause, Resume                                     |
| Authorization           | RFID, Plug & Charge, Remote Authorization                      |
| Remote Control          | Remote Start, Remote Stop, Unlock Connector                    |
| Device Management       | Reset, Get Configuration, Set Configuration                    |
| Availability            | Change Availability, Status Notification                       |
| Reservation             | Reserve, Cancel Reservation                                    |
| Payments & Tariffs      | Tariff, Cost Update, Payment Authorization, Refund             |
| Metering                | Meter Values, Energy Consumption, Session Data                 |
| Smart Charging          | Charging Profiles, Power Limits, Load Balancing                |
| Firmware                | Firmware Update, Diagnostics                                   |
| Certificates & Security | Install Certificate, Renew Certificate, Security Events        |
| Connectivity            | Network Configuration, Reconnect, CSMS Migration               |
| Roaming                 | Token Validation, Session Exchange, CDR                        |
| Error Handling          | Communication Failure, Authorization Rejection, Hardware Error |

Ważne rozróżnienie: katalog powinien obejmować nie tylko funkcje OCPP, ale również scenariusze realizowane przez ISO 15118, IEC 61851, OCPI i systemy płatnicze.

Przykładowo:

- OCPP opisuje komunikację pomiędzy Charging Station i CSMS.
- ISO 15118 opisuje komunikację pomiędzy EV i EVSE.
- IEC 61851 określa wymagania dotyczące przewodowego ładowania i jego sterowania.
- OCPI opisuje wymianę informacji pomiędzy podmiotami e-mobility, m.in. sesje i dane rozliczeniowe.

Oficjalne punkty odniesienia: [ISO 15118-20](https://www.iso.org/standard/77845.html), [IEC 61851-24](https://webstore.iec.ch/en/publication/32582), [OCPI 2.2.1](https://ocpi.github.io/openapi-specification/ocpi/2.2.1/roles/cpo-interface.html).

### Przykład: Reset Charging Station

Użytkownik wybiera `Reset` i otrzymuje następujące informacje:

- **Business purpose** – po co wykonujemy reset?
- **Trigger** – kto lub co inicjuje operację?
- **Preconditions** – jakie warunki muszą być spełnione?
- **Protocol** – jaki protokół jest wykorzystywany?
- **Request** – co wysyłamy?
- **Response** – co otrzymujemy?
- **Expected behaviour** – co powinna zrobić stacja?
- **Impact** – jaki wpływ ma operacja na aktywną sesję?
- **Failure scenarios** – co się dzieje, gdy operacja się nie powiedzie?
- **Dependencies** – jakie systemy i zespoły są zaangażowane?
- **Sources** – gdzie jest to opisane w oficjalnej dokumentacji?

Przykładowy komunikat OCPP 2.0.1:

```json
{
  "type": "Immediate"
}
```

Pole `type` przyjmuje `Immediate` lub `OnIdle`; opcjonalne jest `evseId` (schemat `ResetRequest.json`, `[201-P3]`).

Odpowiedź wskazuje `Accepted`, `Rejected` lub `Scheduled` (schemat `ResetResponse.json`, `[201-P3]`). Rzeczywisty przebieg zależy od wersji protokołu i implementacji.

> Korekta 2026-12-02: wcześniejsza wersja tej sekcji miała zagnieżdżony obiekt `chargingStation.reset` i odpowiedź `Reboot`. Żadne z nich nie występuje w schematach OCPP 2.0.1 (sprawdzone w pliku z paczki OCA, SHA-256 paczki zgodny z `sources/oca-ocpp.yaml`).

Oficjalny katalog use case'ów OCPP 2.0.1 obejmuje m.in. Reset, Remote Start, Remote Stop, Unlock Connector, Transactions, Firmware Management, Security i Smart Charging. Nie wszystkie funkcjonalności są obowiązkowe w każdej implementacji.

## 4. Struktura wiedzy – Knowledge Categories

Proponuję rozdzielić wiedzę na główne domeny. Nie mieszałbym dokumentacji prawnej, standardów, procesów biznesowych i dokumentacji implementacyjnej w jednym katalogu.

### Knowledge Repository

**01. Legislation & Regulatory**

AFIR, wymagania prawne, regulacje UE, obowiązki CPO i EMSP, wymagania dotyczące płatności i transparentności cen.

**02. Standards & Protocols**

OCPP 1.6 / 2.0.1 / 2.1, ISO 15118, IEC 61851, OCPI, inne protokoły i standardy.

**03. Business Processes**

Charging, Authorization, Roaming, Payments, Billing, Refunds, Reservations, Customer Support.

**04. Technical Architecture**

System architecture, components, integrations, APIs, data flows, sequence diagrams.

**05. Technical Documentation**

API specifications, message schemas, JSON payloads, configurations, error codes, implementation details.

**06. CPMS & Vendor Documentation**

Vendor specifications, supported features, limitations, configuration and integration guidelines.

**07. Actual System Implementation**

Source code, actual behaviour, internal APIs, services, configurations, logs and observed system behaviour.

**08. Operations & Troubleshooting**

Incidents, operational procedures, monitoring, troubleshooting, known issues and resolutions.

**09. AI Analysis & Knowledge Gaps**

Detected inconsistencies, missing documentation, unresolved questions and proposed improvements.

### Metadane dokumentu

Każdy dokument powinien mieć metadane:

```yaml
---
title: "OCPP Remote Start Transaction"
category: "Standards & Protocols"
domain: "Charging"
protocol: "OCPP"
protocol_version: "2.0.1"
source_type: "official"
source_url: "..."
source_version: "..."
last_verified: "2026-12-02"
related_processes:
  - Charging
  - Authorization
related_systems:
  - CPMS
  - EVSE
status: "verified"
---
```

Dzięki temu można filtrować wiedzę nie tylko według kategorii, ale również protokołu, wersji, systemu, źródła i statusu weryfikacji.

## 5. Jak powinna wyglądać strona główna?

Proponuję interfejs przypominający połączenie dokumentacji technicznej, interaktywnego eksploratora procesów i katalogu protokołów.

### EV Charging Knowledge – Knowledge Hub

**Explore EV Charging**

Understand how the entire EV charging ecosystem works.

Wyszukiwarka: *Search protocols, processes, messages, actions...*

Zakładki: Processes · Protocols · Actions · Architecture

**Explore by domain**

| Kafel                 | Opis                         |
| --------------------- | ---------------------------- |
| Charging Processes    | End-to-end charging flows    |
| Protocols             | OCPP, ISO 15118, OCPI        |
| Actions & Use Cases   | Reset, Start, Stop, Payment  |
| Legislation           | Regulations and requirements |
| Architecture          | Systems and integrations     |
| AI Assistant          | Ask questions across sources |

**Popular processes**

- AC Charging
- DC Charging
- Plug & Charge
- Remote Reset
- Payment & Billing

**Ask the Knowledge Assistant**

> How does Remote Start work in OCPP 2.0.1? What does CPMS send and what does the charging station return?

*Conceptual UI mockup – proposed information architecture, not an existing application.*

## 6. Oficjalne źródła wiedzy

To bardzo ważny element projektu: podstawą platformy powinny być oficjalne dokumentacje i standardy, a nie artykuły opisujące je w sposób uproszczony.

Proponuję następujące źródła:

| Standard / organizacja                                            | Zakres              |
| ----------------------------------------------------------------- | ------------------- |
| Open Charge Alliance – [OCA](https://openchargealliance.org/)     | OCPP                |
| ISO – [ISO](https://www.iso.org/)                                 | ISO 15118           |
| IEC – [IEC](https://www.iec.ch/)                                  | IEC 61851           |
| EVRoaming Foundation – [EVRoaming](https://evroaming.org/)        | OCPI                |
| European Commission – [Transport](https://transport.ec.europa.eu/) | AFIR i regulacje UE |

Dodatkowe punkty odniesienia:

- [ISO 15118-20 – Vehicle to Grid Communication](https://www.iso.org/standard/77845.html).
- [OCPI 2.2.1 – CPO Interface](https://ocpi.github.io/openapi-specification/ocpi/2.2.1/roles/cpo-interface.html).
- [IEC 61851-24 – Digital Communication for DC Charging](https://webstore.iec.ch/en/publication/32582).
- OCPP 2.0.1 – Functional Blocks and Use Cases: oficjalny dokument OCA (część 2, `[201-P2]`) z rejestru `sources/oca-ocpp.yaml`, a nie strona wtórna (iTeh).

> **Uwaga:** pełne teksty wielu norm ISO i IEC są objęte prawami autorskimi i nie są publicznie dostępne bez licencji. Platforma powinna przechowywać odnośniki, metadane i dozwolone materiały, a nie zakładać możliwość kopiowania całej treści norm.

## 7. Architektura techniczna rozwiązania

Proponowałbym oddzielić repozytorium wiedzy, silnik analityczny AI oraz interfejs.

| Warstwa                         | Zawartość                                              |
| ------------------------------- | ------------------------------------------------------ |
| **Official Knowledge Sources**  | OCA · ISO · IEC · EVRoaming · EU Regulations           |
| **Knowledge Ingestion Pipeline** | Import · Parsing · Metadata · Versioning · Source validation |
| **Knowledge Repository – Obsidian** | Markdown · Categories · Relations · Diagrams · References |
| **Knowledge Engine**            | Search · RAG · Protocol Explorer · Process Engine · AI Analysis |
| **MCP Server + API**            | Structured knowledge access · Search · Protocol queries |
| **Web Application**             | Interactive explorer                                   |
| **AI Assistant**                | Natural language queries                               |

### Przykładowy model opisu operacji

Każda operacja powinna mieć ustandaryzowaną strukturę, aby można było automatycznie generować strony, diagramy i odpowiedzi AI.

```typescript
interface ChargingUseCase {
  id: string;
  name: string;
  domain: string;

  actors: Actor[];
  protocols: ProtocolReference[];

  preconditions: string[];
  steps: ProcessStep[];

  messages: ProtocolMessage[];
  alternativeFlows: Flow[];
  errorScenarios: ErrorScenario[];

  dependencies: Dependency[];
  officialSources: SourceReference[];
  vendorSources: SourceReference[];
  implementationReferences: SourceReference[];
}

interface ProtocolMessage {
  sender: string;
  receiver: string;
  protocol: string;
  version: string;
  messageName: string;
  payloadSchema?: string;
  expectedResponse?: string;
}
```

To pozwoli później budować katalog operacji, diagramy sekwencji i interaktywne scenariusze bez ręcznego tworzenia każdej strony.

## 8. Jak podzieliłbym realizację?

Nie zaczynałbym od budowy kompletnej platformy. Najpierw zweryfikowałbym model wiedzy i sposób prezentowania procesów.

| Etap | Zakres                    | Rezultat                               |
| ---- | ------------------------- | -------------------------------------- |
| 1    | Knowledge Structure       | Kategorie, metadane, źródła            |
| 2    | Protocol Explorer         | OCPP, ISO 15118, IEC 61851             |
| 3    | Charging Process Explorer | Interaktywne scenariusze ładowania     |
| 4    | Action Catalog            | Reset, Start, Stop, Payment itd.       |
| 5    | Web Interface             | Przeglądanie procesów i komunikatów    |
| 6    | MCP Integration           | Dostęp do wiedzy przez MCP             |
| 7    | AI Analysis               | Analiza luk, niezgodności i zależności |

### Rekomendacja dla MVP

Zbudować jeden kompletny scenariusz: **DC Charging with RFID Authorization**, obejmujący:

- komunikację EV – EVSE,
- komunikację EVSE – CPMS przez OCPP,
- autoryzację użytkownika,
- rozpoczęcie i monitorowanie transakcji,
- zakończenie sesji,
- przekazanie danych do rozliczenia.

Na tym jednym scenariuszu sprawdzić, czy można poprawnie prezentować proces biznesowy, diagram sekwencji, komunikaty, payloady, odpowiedzi, błędy i źródła.

## 9. Docelowa wizja

### EV Charging Knowledge Platform

**One platform. Complete EV charging knowledge.**

Użytkownik powinien móc:

1. Zobaczyć, jak działa dowolny proces ładowania.
2. Zrozumieć, jakie komunikaty są wysyłane i odbierane przez poszczególne systemy.
3. Poznać wszystkie operacje i możliwości poszczególnych protokołów.
4. Sprawdzić wymagania oficjalnych standardów i regulacji.
5. Zobaczyć, jak CPMS realizuje daną funkcjonalność.
6. Porównać wymagania standardu z rzeczywistą implementacją.
7. Znaleźć zależności, ograniczenia i nieudokumentowane zachowania.
8. Zadać pytanie AI i uzyskać odpowiedź opartą na konkretnych źródłach.

### North Star

**Understand the entire EV charging ecosystem – from protocols and business processes to actual system implementation.**

Moim zdaniem najważniejsza decyzja produktowa jest taka: **nie budujemy kolejnej dokumentacji OCPP. Budujemy interaktywną mapę wiedzy o całym ekosystemie EV Charging, w której protokoły, procesy, systemy i wymagania prawne są ze sobą powiązane.**

To właśnie odróżni tę platformę od zwykłego wiki czy dokumentacji technicznej.
