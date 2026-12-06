Zrealizowałbym to jako **wewnętrzną platformę AI Knowledge & Engineering Intelligence dla EV Charging**, która łączy trzy obszary:

1. **Knowledge Base** – aktualizowana automatycznie baza wiedzy oparta na oficjalnych specyfikacjach, dokumentacji producentów, standardach i dokumentacji wewnętrznej firmy.
2. **Process Intelligence** – system rozumiejący procesy biznesowe i techniczne CPMS, przepływy komunikacji, integracje oraz zależności między komponentami.
3. **CPMS Auditor / AI Architect** – agent AI, który potrafi analizować istniejącą implementację, wykrywać błędy, wskazywać niezgodności ze standardami, proponować usprawnienia i projektować nowe procesy.

Co ważne, nie budowałbym tego jako zwykłego chatbota z dokumentacją OCPP. To byłoby zdecydowanie za mało.

Zbudowałbym system, który zna nie tylko specyfikację OCPP, ale również **wie, jak Wasz CPMS faktycznie działa, jak powinien działać i gdzie występują różnice**.

Przykładowo użytkownik mógłby zapytać:

- Jak powinien wyglądać proces Remote Start Transaction w OCPP 2.0.1?
- Co się stanie, jeżeli ładowarka straci połączenie z CPMS podczas aktywnej transakcji?
- Czy nasza implementacja obsługuje wszystkie wymagane scenariusze związane z TransactionEvent?
- Jak powinien wyglądać proces rozliczenia sesji roamingowej, jeżeli CDR przychodzi z opóźnieniem?
- Czy nasz proces obsługi RFID jest zgodny z OCPP i OCPI?
- Zaprojektuj proces obsługi ładowarki, która jest offline przez 48 godzin.
- Przeanalizuj naszą implementację i wskaż miejsca, w których możemy stracić informację o zakończeniu transakcji.

To ostatnie jest szczególnie istotne: system powinien móc przejść od odpowiedzi na pytania do rzeczywistego audytu architektury i implementacji.

## 1. Architektura całego rozwiązania

Proponuję architekturę modułową. Rozdzieliłbym pozyskiwanie wiedzy, przechowywanie wiedzy, analizę CPMS i warstwę AI.

## EV Charging Intelligence Platform

**AI Workspace**

Chat · Process Designer · Architecture Review · CPMS Audit

**AI Orchestration Layer**

RAG Engine

Wyszukiwanie wiedzy

Reasoning Engine

Analiza procesów

Graph Engine

Zależności i relacje

Audit Engine

Weryfikacja CPMS

**MCP Integration Layer**

**Knowledge MCP**

Dokumentacja i standardy

**CPMS MCP**

API, konfiguracja, dane

**Code MCP**

Repozytoria i kod

**Process MCP**

Procesy i diagramy

**Device MCP**

Modele i firmware

**Audit MCP**

Testy i niezgodności

**Knowledge & Data Layer**

PostgreSQL

Metadane i procesy

Vector DB

Wyszukiwanie semantyczne

Graph DB

Relacje i zależności

Object Storage

Oryginalne dokumenty

**Automated Knowledge Ingestion**

Scheduled crawlers · API · Git · Webhooks · Document parsing · Change detection

Najważniejsza decyzja architektoniczna: MCP nie powinien być bazą wiedzy ani silnikiem RAG. MCP powinien być warstwą udostępniającą dane i funkcjonalności agentom AI. Baza wiedzy, indeksy, logika analityczna i integracje powinny działać niezależnie.

To zgodne z modelem MCP, który udostępnia narzędzia, zasoby i prompty przez wyspecjalizowane serwery.

## 2. Automatyczna baza wiedzy z oficjalnych źródeł

To jeden z najważniejszych elementów projektu. Zrobiłbym osobny moduł: **Knowledge Ingestion & Update Engine**.

Nie chciałbym, żeby ktoś musiał ręcznie pobierać PDF-y, aktualizować dokumentację i ponownie wrzucać ją do systemu.

### Źródła, które należy podłączyć

Podzieliłbym je na kilka kategorii.

**A. Oficjalne standardy i protokoły**

**OCPP – Open Charge Alliance**

- OCPP 1.6
- OCPP 2.0.1
- OCPP 2.1
- Errata i changelogi
- Test cases
- Certification profiles
- Security whitepapers

Źródło: [Oficjalne dokumenty OCA](https://openchargealliance.org/my-oca/ocpp/)

**OCPI – EVRoaming Foundation**

- OCPI 2.2.1
- OCPI 2.3.0
- Locations
- Tokens
- Sessions
- CDRs
- Tariffs
- Commands
- Hub connectivity

Źródło: [Oficjalne dokumenty OCPI](https://evroaming.org/ocpi-downloads/)

**ISO / IEC / EN**

- ISO 15118
- IEC 61851
- IEC 63584
- ISO 27001
- ISO 15118-20

Źródło: oficjalne katalogi ISO i IEC. Należy uwzględnić licencje i dostęp do pełnych tekstów norm.

**Prawo i regulacje UE**

- AFIR
- Rozporządzenia wykonawcze
- Wymagania dotyczące NAP
- eIDAS, GDPR
- Wymagania dotyczące płatności i dostępności infrastruktury

Źródło: [EUR-Lex](https://eur-lex.europa.eu/) oraz [European Alternative Fuels Observatory](https://alternative-fuels-observatory.ec.europa.eu/).

**B. Dokumentacja producentów urządzeń**

Automatycznie pobierana dokumentacja:

- ABB
- Alpitronic
- Kempower
- Ekoenergetyka
- Autel
- Alfen
- Siemens
- Delta
- Schneider Electric

Przykładowo: instrukcje integracji, OCPP implementation guides, firmware release notes, listy wspieranych funkcji, ograniczenia i znane błędy.

Ważne: sama zgodność z OCPP nie oznacza, że każdy producent obsługuje wszystkie funkcje danego protokołu. Dlatego potrzebna jest osobna baza capabilities dla konkretnych modeli i wersji firmware.

**C. Dokumentacja roamingowa i partnerzy**

- Hubject
- Gireve
- e-clearing.net
- partnerzy CPO i eMSP
- operatorzy kart RFID
- dostawcy płatności
- operatorzy SIM/APN

Tutaj istotne są także dokumenty kontraktowe i dokumentacja prywatna, której nie znajdziemy w publicznym internecie.

**D. Wasza dokumentacja wewnętrzna**

To moim zdaniem równie ważne jak standardy.

- Architektura CPMS.
- Opis mikroserwisów.
- API specifications.
- Bazy danych i modele encji.
- Diagramy BPMN.
- Runbooki.
- Procedury operacyjne.
- Dokumentacja integracji.
- ADR (Architecture Decision Records).
- Znane problemy i postmortemy.
- Test cases.

### Jak automatycznie aktualizować dokumentację?

Zbudowałbym następujący pipeline:

1. **Source Registry**

   Rejestr wszystkich źródeł, adresów URL, API, repozytoriów i dokumentów.
2. **Scheduled Crawlers**

   Codzienne lub cotygodniowe sprawdzanie źródeł, zależnie od ich charakteru.
3. **Change Detection**

   Porównanie ETag, Last-Modified, checksum SHA-256, wersji dokumentu i zawartości.
4. **Document Processing**

   Pobranie PDF/HTML/JSON/OpenAPI, OCR, ekstrakcja tabel, schematów i treści.
5. **Versioning & Diff**

   Zachowanie poprzedniej wersji i wygenerowanie różnic pomiędzy dokumentami.
6. **Semantic Processing**

   Podział na logiczne fragmenty: wymagania, komunikaty, warunki, ograniczenia, procedury.
7. **Validation**

   Sprawdzenie, czy ekstrakcja się powiodła, czy dokument nie jest uszkodzony i czy wersja jest prawidłowa.
8. **Knowledge Index Update**

   Aktualizacja indeksów wyszukiwania, grafu zależności i metadanych.
9. **Change Notification**

   Powiadomienie zespołu o zmianach, które mogą wpłynąć na CPMS.

Przykład:

OCA publikuje nową erratę do OCPP 2.0.1.

System:

1. Wykrywa zmianę.
2. Pobiera nowy dokument.
3. Porównuje go z poprzednią wersją.
4. Identyfikuje zmienione wymagania.
5. Sprawdza, które procesy CPMS wykorzystują te wymagania.
6. Generuje raport wpływu.
7. Informuje zespół, że określone obszary implementacji mogą wymagać weryfikacji.

To jest znacznie bardziej wartościowe niż samo powiadomienie, że pojawił się nowy PDF.

Kluczowa funkcjonalność

**Impact Analysis** – system powinien wiedzieć, które części Waszego CPMS mogą być dotknięte zmianą konkretnego standardu.

Jedna uwaga: nie każde źródło pozwala na automatyczne pobieranie pełnej dokumentacji. Na przykład standardy ISO/IEC mogą wymagać zakupu lub odpowiedniej licencji. W przypadku OCA także należy respektować warunki dostępu i dystrybucji. System powinien przechowywać metadane i linki do źródła, a treść indeksować tylko w zakresie, do którego firma ma prawa.

## 3. Najważniejszy element: wiedza nie może być tylko RAG

Zwykły RAG, czyli wyszukiwanie fragmentów dokumentów na podstawie embeddingów, nie wystarczy do takiego projektu.

Potrzebujesz trzech uzupełniających się mechanizmów.

### A. Vector Search

Do wyszukiwania semantycznego:

- Jak działa autoryzacja RFID?
- Jakie są wymagania dotyczące zakończenia transakcji?
- Co mówi dokumentacja producenta o offline authorization?
- Jak działa roaming przez hub?

### B. Structured Knowledge

Dane protokołów powinny być przechowywane również w ustrukturyzowanej postaci.

Przykładowa encja:

```
{
  "protocol": "OCPP",
  "version": "2.0.1",
  "message": "TransactionEvent",
  "direction": "ChargePoint -> CSMS",
  "event_types": [
    "Started",
    "Updated",
    "Ended"
  ],
  "related_entities": [
    "Transaction",
    "EVSE",
    "Connector",
    "IdToken",
    "MeterValue"
  ],
  "source": "OCPP 2.0.1 Part 2",
  "source_version": "Edition 4"
}
```

W praktyce model danych powinien być bardziej rozbudowany i przechowywać referencje do konkretnych sekcji specyfikacji, schematów JSON, warunków obowiązkowości i zależności.

### C. Knowledge Graph

To element, który dałby systemowi naprawdę dużą przewagę.

Przykładowe relacje:

**OCPP 2.0.1**

defines

**TransactionEvent**

used by

**CPMS Transaction Service**

publishes data to

**OCPI CDR Module**

used for

**Roaming Billing**

Dzięki temu AI może odpowiedzieć nie tylko na pytanie, co oznacza dany komunikat, ale też wskazać, jakie komponenty CPMS są od niego zależne.

Przykładowe technologie:

- PostgreSQL + pgvector – baza danych i wyszukiwanie wektorowe.
- Neo4j – graf zależności.
- S3-compatible Object Storage – oryginalne dokumenty.
- OpenSearch – wyszukiwanie pełnotekstowe.

Nie musisz od początku wdrażać wszystkich czterech. Na MVP wybrałbym PostgreSQL z pgvector i graf relacji w PostgreSQL, a Neo4j dodał dopiero wtedy, kiedy skala i złożoność relacji to uzasadnią.

## 4. MCP – jak udostępnić tę wiedzę agentom AI?

Nie tworzyłbym jednego ogromnego serwera MCP. Zrobiłbym kilka wyspecjalizowanych serwerów, które można niezależnie rozwijać.

Proponowany podział:

| Serwer MCP         | Odpowiedzialność                      |
| ------------------ | ------------------------------------- |
| `ev-knowledge`     | Standardy, specyfikacje, dokumentacja |
| `ev-process`       | Procesy biznesowe i techniczne        |
| `ev-device`        | Urządzenia, firmware, capabilities    |
| `ev-cpms`          | Architektura, API, konfiguracja CPMS  |
| `ev-roaming`       | OCPI, huby, partnerzy                 |
| `ev-audit`         | Audyt implementacji i niezgodności    |
| `ev-observability` | Logi, zdarzenia, metryki, monitoring  |

### Przykładowe narzędzia MCP

**Knowledge MCP**

```
search_knowledge(query, filters)
get_specification(protocol, version, section)
compare_spec_versions(version_a, version_b)
get_requirement(requirement_id)
get_source_metadata(source_id)
get_recent_changes(date_from)
```

**Process MCP**

```
get_process(process_id)
search_processes(query)
validate_process(process_id)
compare_process_with_standard(process_id)
simulate_process(scenario)
generate_process_diagram(process_id)
```

**Device MCP**

```
get_device_model(model_id)
get_device_capabilities(model_id, firmware)
compare_device_capabilities(model_a, model_b)
get_supported_ocpp_features(model_id)
get_device_known_issues(model_id, firmware)
```

**CPMS MCP**

```
get_service_architecture()
get_api_definition(service, endpoint)
get_database_schema(service)
search_code(query)
get_component_dependencies(component_id)
get_implementation_details(feature)
```

**Audit MCP**

```
audit_process(process_id)
audit_implementation(component_id)
detect_standard_deviations(protocol, version)
analyze_transaction_flow(transaction_id)
generate_audit_report(scope)
```

Ostatni serwer powinien mieć dostęp do rzeczywistych danych i kodu, a nie tylko do dokumentacji.

### Ważna rzecz: MCP powinien rozróżniać dostęp do danych od możliwości wykonywania operacji

Przykładowo:

- `get_transaction()` – odczyt.
- `analyze_transaction()` – analiza.
- `replay_transaction()` – potencjalnie operacja ingerująca w system.
- `change_charging_profile()` – operacja produkcyjna.

Dwie ostatnie wymagają osobnych uprawnień, kontroli dostępu i zatwierdzenia przez człowieka.

## 5. CPMS Auditor – funkcjonalność, która robi największą różnicę

To byłby moim zdaniem najciekawszy i najbardziej wartościowy biznesowo element całego projektu.

System powinien mieć możliwość połączenia:

1. Oficjalnej specyfikacji protokołu.
2. Dokumentacji konkretnego urządzenia.
3. Dokumentacji Waszego CPMS.
4. Rzeczywistej implementacji w kodzie.
5. Logów komunikacyjnych.
6. Rzeczywistych procesów biznesowych.

Dopiero takie połączenie pozwala wykrywać problemy, których nie wykryje zwykły chatbot.

### Przykład audytu: obsługa transakcji

Załóżmy, że chcecie zweryfikować proces zakończenia sesji ładowania.

System analizuje:

**Obszar audytu: Transaction Lifecycle**

1. **Standard**

   OCPP 1.6 / 2.0.1 – wymagania dotyczące rozpoczęcia, aktualizacji i zakończenia transakcji.
2. **Implementacja**

   Transaction Service, kolejki zdarzeń, zapis do bazy, idempotency, obsługa retry.
3. **Urządzenia**

   Różnice w zachowaniu producentów, wersjach firmware i obsługiwanych funkcjach.
4. **Roaming**

   Generowanie sesji i CDR, synchronizacja z hubem, opóźnienia i korekty.
5. **Monitoring**

   Porównanie komunikatów OCPP z zapisami transakcji i CDR.

System mógłby wykryć na przykład:

| Potencjalny problem                      | Ryzyko                   |
| ---------------------------------------- | ------------------------ |
| Brak idempotency przy obsłudze retry     | Podwójne sesje           |
| Nieprawidłowa obsługa duplikatów zdarzeń | Błędne rozliczenia       |
| Brak trwałego przechowywania zdarzeń     | Utrata danych            |
| Niewłaściwa obsługa offline              | Niekompletne transakcje  |
| Błędna synchronizacja czasu              | Nieprawidłowy czas sesji |
| Brak mechanizmu uzgadniania CDR          | Rozbieżności roamingowe  |

To są przykładowe klasy ryzyka, nie stwierdzenie, że Wasz system ma takie błędy.

### Jak AI powinno przedstawiać wyniki?

Każdy problem powinien mieć:

- ID problemu.
- Komponent, którego dotyczy.
- Opis problemu.
- Odpowiednie wymaganie standardu.
- Źródło i wersję dokumentacji.
- Fragment kodu lub logu potwierdzający problem.
- Wpływ biznesowy.
- Poziom ryzyka.
- Proponowane rozwiązanie.
- Sposób reprodukcji.
- Test potwierdzający naprawę.

Przykładowy wynik:

**AUD-0241 · Transaction Service**

High risk

**Potencjalny brak idempotentnej obsługi zdarzeń**

Obszar: OCPP Transaction Lifecycle

**Ustalenie**

W analizowanej implementacji nie znaleziono jednoznacznego mechanizmu deduplikacji zdarzeń przed aktualizacją stanu transakcji.

**Możliwe konsekwencje**

- Wielokrotna aktualizacja stanu.
- Rozbieżności pomiędzy sesją i CDR.
- Nieprawidłowe rozliczenie.

**Rekomendacja**

Zweryfikować klucze idempotency, trwałość eventów oraz sposób obsługi ponownych dostarczeń.

Status: Requires verification · Dowód i konkretna referencja do kodu wymagane przed uznaniem problemu za potwierdzony.

**Bardzo ważne:** AI nie może przedstawiać braku informacji w dokumentacji jako dowodu błędu. Powinna rozróżniać:

- Confirmed violation.
- Potential issue.
- Design risk.
- Missing evidence.
- Improvement opportunity.

To pozwoli uniknąć fałszywych alarmów.

## 6. Projektowanie i walidacja nowych procesów

Drugi ważny obszar to możliwość zaprojektowania procesu, zanim zostanie zaimplementowany.

Przykład:

> Zaprojektuj proces obsługi sesji roamingowej, gdy ładowarka jest offline, a użytkownik rozpoczyna ładowanie kartą RFID wydaną przez zewnętrznego eMSP.

AI powinno:

1. Zidentyfikować wymagane protokoły.
2. Ustalić, jakie informacje są dostępne offline.
3. Określić zależności pomiędzy CPO, eMSP i hubem.
4. Zaproponować przepływ zdarzeń.
5. Zdefiniować obsługę wyjątków.
6. Określić wymagane stany i przejścia.
7. Zdefiniować zasady synchronizacji.
8. Wskazać konsekwencje dla billing i CDR.
9. Wygenerować diagram BPMN lub sequence diagram.
10. Zweryfikować projekt z dokumentacją i wymaganiami.

Co więcej, chciałbym, żeby AI generowało nie tylko diagram, ale również **test cases dla zaprojektowanego procesu**.

Przykładowo:

- Normal flow.
- Charger offline.
- Hub unavailable.
- Duplicate event.
- Delayed CDR.
- Invalid token.
- Transaction without final meter value.
- Charger reboot during transaction.

W ten sposób dokumentacja staje się narzędziem projektowania, a nie tylko miejscem przechowywania informacji.

## 7. Proponowany stack technologiczny

Nie komplikowałbym technologii na początku.

| Warstwa          | Proponowana technologia                                         |
| ---------------- | --------------------------------------------------------------- |
| Backend          | Python + FastAPI                                                |
| MCP              | Python MCP SDK                                                  |
| AI orchestration | LangGraph                                                       |
| LLM              | Model z mocnymi możliwościami rozumowania i pracy z narzędziami |
| Embeddings       | Model embeddingowy wielojęzyczny                                |
| Relacyjna baza   | PostgreSQL                                                      |
| Vector search    | pgvector                                                        |
| Knowledge Graph  | PostgreSQL na start, Neo4j opcjonalnie                          |
| Dokumenty        | MinIO / S3                                                      |
| Crawling         | Scrapy + Playwright                                             |
| Workflow         | Temporal lub Dagster                                            |
| Kolejki          | RabbitMQ / Kafka                                                |
| Search           | OpenSearch                                                      |
| Monitoring       | OpenTelemetry + Grafana                                         |
| Frontend         | React / Next.js                                                 |
| Diagramy         | BPMN + Mermaid                                                  |

### Dlaczego LangGraph?

Ponieważ nie chcemy jednego promptu, który próbuje zrobić wszystko.

Chcemy kontrolowanego workflow, w którym agent może:

- rozpoznać typ pytania,
- pobrać odpowiednie źródła,
- wywołać kilka serwerów MCP,
- porównać wyniki,
- przeprowadzić analizę,
- zweryfikować wnioski,
- wygenerować odpowiedź z dowodami.

Niektóre zadania powinny być wykonywane przez deterministyczne reguły i walidatory, a nie przez LLM.

## 8. Jak bym to wdrażał – roadmap

Nie zaczynałbym od pełnego audytu kodu i wszystkich urządzeń. Najpierw zbudowałbym solidny fundament wiedzy.

1. **Etap 1 – Knowledge Base**

   MVP

   Orientacyjnie 3–4 tygodnie
   - OCPP 1.6, 2.0.1, 2.1.
   - OCPI 2.2.1 i 2.3.0.
   - Automatyczne pobieranie dokumentacji.
   - Wersjonowanie i change detection.
   - RAG i cytowanie źródeł.
   - Chat z wiedzą techniczną.

   **Rezultat:** wiarygodny asystent techniczny EV.
2. **Etap 2 – Process Intelligence**

   Orientacyjnie 3–5 tygodni
   - Baza procesów firmy.
   - Modelowanie procesów.
   - Knowledge Graph.
   - Powiązanie wymagań z procesami.
   - Analiza i projektowanie nowych procesów.

   **Rezultat:** AI rozumie standardy i procesy firmy.
3. **Etap 3 – CPMS Integration**

   Orientacyjnie 4–6 tygodni
   - Integracja z Git.
   - Dokumentacja API.
   - Schematy baz danych.
   - Architektura mikroserwisów.
   - Integracja z logami i monitoringiem.
   - MCP dla CPMS.

   **Rezultat:** AI rozumie rzeczywistą architekturę produktu.
4. **Etap 4 – CPMS Auditor**

   Orientacyjnie 4–8 tygodni
   - Audyt implementacji.
   - Wykrywanie niezgodności.
   - Analiza przepływów transakcji.
   - Analiza roamingu.
   - Raporty ryzyka.
   - Generowanie test cases.

   **Rezultat:** AI potrafi wskazywać rzeczywiste problemy.
5. **Etap 5 – Continuous Intelligence**

   Rozwój ciągły
   - Automatyczny impact analysis.
   - Monitoring zmian standardów.
   - Okresowe audyty CPMS.
   - Analiza regresji.
   - Powiadomienia o nowych ryzykach.
   - Integracja z Jira i procesem developmentu.

   **Rezultat:** system stale pilnuje jakości i zgodności CPMS.

To orientacyjne czasy dla zespołu, który ma już dostęp do dokumentacji i kodu. Nie są to gwarantowane terminy.

## 9. Funkcja, którą zdecydowanie bym dodał: Requirement Traceability

To może być jedna z najbardziej wartościowych funkcjonalności całej platformy.

Każde wymaganie powinno mieć powiązania:

**Standard Requirement**

Wymaganie z OCPP / OCPI / ISO

**Business / Technical Process**

Proces realizujący wymaganie

**CPMS Component**

Mikroserwis / moduł

**Code / Configuration**

Implementacja konkretnego wymagania

**Test Case / Evidence**

Dowód poprawnego działania

Dzięki temu można zadać pytanie:

> Które wymagania OCPP 2.0.1 nie mają pokrycia w naszych testach?

Albo:

> Jeżeli zmienimy Transaction Service, jakie procesy, wymagania i integracje mogą zostać naruszone?

Albo:

> Które wymagania dotyczące OCPI 2.3.0 mamy zaimplementowane, ale nie mamy dla nich testów integracyjnych?

To już jest poziom narzędzia wspierającego architekturę, development, QA i compliance.

## 10. Co jeszcze jest ważne?

Kilka rzeczy, których nie pomijałbym przy budowie:

**1. Wersjonowanie wiedzy**

OCPP 1.6, OCPP 2.0.1 i OCPP 2.1 to różne wersje standardu, a OCPP 1.6 i 2.0.1 nie są kompatybilne. System musi wiedzieć, z którą wersją pracuje dany proces i urządzenie. Ponadto powinien uwzględniać wydania i erraty, nie tylko numer główny. Aktualne materiały OCA obejmują m.in. OCPP 2.1 Edition 2 i OCPP 2.0.1 Edition 4.

**2. Vendor-specific behavior**

Trzeba oddzielić:

- wymagania standardu,
- zachowanie certyfikowane,
- deklarowane możliwości producenta,
- faktycznie zaobserwowane zachowanie urządzenia.

**3. Security**

Kod źródłowy, logi i konfiguracje CPMS mogą zawierać dane wrażliwe. Potrzebne są RBAC, audyt dostępu, maskowanie danych, izolacja tenantów i kontrola przepływu danych do modeli AI.

**4. Ewaluacja AI**

Zbudowałbym zestaw 100–200 pytań referencyjnych z odpowiedziami zatwierdzonymi przez ekspertów. Każda zmiana modelu, promptów lub indeksów powinna przechodzić testy:

- poprawności odpowiedzi,
- zgodności z dokumentacją,
- jakości cytowań,
- wykrywania błędów,
- odporności na sprzeczne źródła.

**5. Ochrona przed błędami w dokumentacji**

Nowy dokument nie może automatycznie nadpisywać starej wiedzy. Potrzebny jest status: draft, verified, superseded, withdrawn. Zmiany o dużym wpływie powinny wymagać zatwierdzenia eksperta.

## 11. Jak wyglądałby docelowy produkt?

Zrobiłbym jeden portal z kilkoma obszarami.

**EV Intelligence**

Knowledge synced

# EV Charging Intelligence

Knowledge · Processes · Architecture · Compliance

Ask your EV engineering assistant

Jakie ryzyka widzisz w naszej obsłudze transakcji OCPP 2.0.1?

Search standards

Analyze CPMS

**Platform modules**

**Knowledge Base**

Dokumentacja i standardy

1,248 documents

**Process Explorer**

Procesy i diagramy

Process library

**Architecture Map**

Komponenty i zależności

CPMS topology

**Compliance & Audit**

Niezgodności i ryzyka

Audit workspace

**Device Registry**

Urządzenia i capabilities

Vendor intelligence

**Knowledge Updates**

Zmiany w źródłach

Automated monitoring

Illustrative product concept

EV CPMS Intelligence

Poglądowa koncepcja interfejsu, nie rzeczywiste dane systemu.

## 12. Moja rekomendacja – od czego konkretnie zacząć?

Gdybym miał podejmować decyzje architektoniczne dla takiego produktu, zacząłbym od trzech rzeczy:

1. **EV Knowledge Engine** – automatycznie aktualizowana wiedza z OCPP, OCPI, ISO/IEC, dokumentacji producentów i wewnętrznych materiałów firmy.
2. **Process & Requirement Graph** – powiązanie standardów, procesów, urządzeń, komponentów CPMS i testów.
3. **CPMS Intelligence Agent** – agent wykorzystujący MCP do zadawania pytań, analizowania procesów i późniejszego audytu implementacji.

Nie inwestowałbym na początku w rozbudowaną multi-agentową architekturę. Jeden dobrze zaprojektowany agent orkiestrujący kilka serwerów MCP, z deterministycznymi walidatorami i solidną bazą wiedzy, będzie lepszym początkiem.

## Trzy kwestie, które chciałbym ustalić przed zaprojektowaniem konkretnej architektury

Mam trzy pytania, bo od odpowiedzi zależy kilka istotnych decyzji technologicznych.

**1. Na jakim etapie jest Wasz CPMS?**

Mamy własny, działający CPMS i rozwijamy go

Jesteśmy w trakcie budowania CPMS

Mamy działający CPMS i projektujemy nową wersję

Zaczynamy od zera

**2. Do czego AI powinno mieć dostęp?**

Możesz zaznaczyć kilka odpowiedzi.

Repozytoria Git (kod źródłowy)

API i dokumentacja OpenAPI

Bazy danych CPMS

Logi OCPP, OCPI i aplikacyjne

Monitoring i metryki

Dokumentacja i diagramy

**3. Gdzie ma działać platforma?**

Cloud (np. AWS, Azure)

On-premise, we własnej infrastrukturze

Hybrid – część on-premise, część cloud

Nie mamy jeszcze decyzji

**Dodatkowe informacje (opcjonalnie)**

Przygotuj docelową architekturę

Na podstawie tych odpowiedzi zaprojektowałbym już nie tylko koncepcję, ale konkretny **Technical Architecture Blueprint**: strukturę serwisów, schemat danych, pipeline aktualizacji dokumentacji, kontrakty MCP, przepływy agentów AI oraz plan realizacji MVP.

# EV Intelligence – docelowa architektura techniczna

Na podstawie Twoich odpowiedzi przyjąłbym następujące założenie:

**Budujemy platformę AI dla istniejącego, własnego CPMS, która początkowo działa jako system read-only, ma dostęp do kodu źródłowego, API, logów i baz danych, a docelowo potrafi analizować architekturę, procesy i rzeczywiste zachowanie systemu.**

Nie budowałbym tego jako kolejnego mikroserwisu CPMS. To powinna być niezależna platforma, która obserwuje CPMS, rozumie jego architekturę i może go audytować, ale nie wpływa bezpośrednio na jego działanie.

Moja rekomendacja to architektura:

- Cloud-native.
- Python jako główny język backendu i integracji AI.
- PostgreSQL jako centralna baza wiedzy i metadanych.
- pgvector do wyszukiwania semantycznego.
- Object Storage do przechowywania dokumentów i snapshotów.
- LangGraph do orkiestracji agentów.
- MCP jako standard integracji agentów z systemami.
- Git jako źródło prawdy dla kodu i dokumentacji technicznej.
- Automatyczny pipeline aktualizacji dokumentacji.
- Oddzielny silnik walidacji procesów i implementacji.

## 1. Architektura systemu

Tak wyglądałby docelowy układ komponentów.

## EV Intelligence Platform

**Web Application**

Chat · Knowledge Explorer · Process Designer · CPMS Audit · Architecture Explorer

**AI Application Layer**

**AI Orchestrator**

LangGraph

**LLM Gateway**

Modele i routing

**RAG Engine**

Hybrid retrieval

**Validation Engine**

Reguły i testy

**MCP Gateway**

Knowledge MCP

Process MCP

Code MCP

CPMS MCP

Logs MCP

Device MCP

Audit MCP

Roaming MCP

Architecture MCP

**Knowledge & Intelligence Data Layer**

**PostgreSQL**

Metadane, procesy, wymagania

**pgvector**

Embeddingi i wyszukiwanie

**Object Storage**

PDF, JSON, snapshoty, logi

**Search Index**

Pełnotekstowe wyszukiwanie

**Data Ingestion & Integration**

Official Sources

OCA, OCPI, ISO, IEC, UE

Git Integration

Code, commits, OpenAPI

CPMS Integration

API, schema, config

Observability

Logs, traces, metrics

Ważne: nie oznacza to dziewięciu osobnych mikroserwisów od pierwszego dnia. Na początku zrobiłbym modularny backend i wydzielił osobne procesy tylko tam, gdzie uzasadnia to bezpieczeństwo, skalowanie albo niezależny cykl pracy.

## 2. Konkretna struktura komponentów

Proponuję podział na siedem logicznych modułów.

| Moduł                       | Odpowiedzialność                       | Priorytet |
| --------------------------- | -------------------------------------- | --------- |
| Knowledge Ingestion         | Pobieranie i aktualizacja dokumentacji | P0        |
| Knowledge Engine            | Wyszukiwanie i RAG                     | P0        |
| AI Orchestrator             | Rozumowanie i wywoływanie narzędzi     | P0        |
| Git & Architecture Analyzer | Analiza kodu i architektury            | P1        |
| CPMS Integration            | API, DB, logi                          | P1        |
| Process Intelligence        | Procesy i ich walidacja                | P1        |
| CPMS Auditor                | Wykrywanie niezgodności                | P2        |

### 2.1. Knowledge Ingestion Service

Osobny komponent odpowiedzialny za aktualizację wiedzy.

Proponowane subkomponenty:

- `source-registry` – rejestr źródeł.
- `source-crawler` – pobieranie dokumentów.
- `change-detector` – wykrywanie zmian.
- `document-parser` – ekstrakcja treści.
- `document-classifier` – klasyfikacja.
- `knowledge-extractor` – wyodrębnianie wymagań i encji.
- `embedding-worker` – tworzenie embeddingów.
- `index-publisher` – publikowanie do indeksów.
- `impact-analyzer` – ocena wpływu zmian.

Przykładowy proces aktualizacji:

1. Scheduler uruchamia sprawdzenie źródeł.
2. Fetcher sprawdza metadane i pobiera zmienione dokumenty.
3. Parser wydobywa tekst, tabele, schematy i referencje.
4. Version Comparator porównuje nową wersję z poprzednią.
5. Knowledge Extractor rozpoznaje zmienione wymagania.
6. Ekspert zatwierdza zmiany wymagające weryfikacji.
7. System aktualizuje indeksy i relacje.
8. Impact Analyzer generuje listę procesów i komponentów do ponownego audytu.

Do orkiestracji tego procesu wybrałbym Temporal. Daje trwałość workflow, retry, obsługę błędów i możliwość wznowienia pracy po awarii.

Dla MVP można zacząć od prostszego schedulera i kolejki zadań, ale nie pisałbym własnego silnika workflow.

### 2.2. Knowledge Engine

Ten moduł powinien obsługiwać trzy rodzaje wyszukiwania:

1. Full-text search – dokładne nazwy komunikatów, parametrów i wymagań.
2. Vector search – pytania zadane językiem naturalnym.
3. Structured search – konkretne wersje protokołów, urządzenia, procesy, komponenty.

Wykorzystałbym hybrid search, a następnie reranking wyników.

Przykład:

Pytanie:

„Jak powinien działać proces obsługi sesji, kiedy ładowarka traci połączenie z CSMS?”

System powinien znaleźć:

- wymagania OCPP dotyczące komunikacji offline,
- odpowiednie komunikaty i konfiguracje,
- ograniczenia konkretnego modelu ładowarki,
- wewnętrzny proces CPMS,
- mechanizm synchronizacji po odzyskaniu połączenia,
- powiązane testy.

Dopiero z tego zestawu buduje odpowiedź.

## 3. Schemat baz danych

Na początek zastosowałbym jeden PostgreSQL z pgvector. Nie wdrażałbym od razu Neo4j, Elasticsearch, osobnego graph database i kolejnych baz.

Najważniejsza jest spójność modelu wiedzy.

Proponuję dziewięć głównych obszarów danych.

### A. Źródła i dokumentacja

| Tabela             | Najważniejsze pola                                     |
| ------------------ | ------------------------------------------------------ |
| `sources`          | id, name, url, type, authority_level, update_frequency |
| `source_versions`  | id, source_id, version, checksum, published_at         |
| `documents`        | id, source_version_id, title, document_type, language  |
| `document_chunks`  | id, document_id, content, embedding, page, section     |
| `document_changes` | id, old_version_id, new_version_id, diff, status       |

### B. Standardy i wymagania

| Tabela                   | Najważniejsze pola                                          |
| ------------------------ | ----------------------------------------------------------- |
| `protocols`              | id, name                                                    |
| `protocol_versions`      | id, protocol_id, version, edition                           |
| `requirements`           | id, protocol_version_id, code, description, mandatory       |
| `requirement_references` | requirement_id, document_chunk_id                           |
| `requirement_relations`  | source_requirement_id, target_requirement_id, relation_type |

Wymagania powinny być atomowe. Nie traktowałbym całego rozdziału specyfikacji jako jednego wymagania.

### C. Urządzenia

| Tabela                | Najważniejsze pola                                  |
| --------------------- | --------------------------------------------------- |
| `vendors`             | id, name                                            |
| `device_models`       | id, vendor_id, model, category                      |
| `firmware_versions`   | id, device_model_id, version                        |
| `device_capabilities` | id, firmware_version_id, capability, support_status |
| `device_known_issues` | id, firmware_version_id, description, source_id     |

### D. Architektura CPMS

| Tabela                   | Najważniejsze pola                                        |
| ------------------------ | --------------------------------------------------------- |
| `repositories`           | id, name, git_url                                         |
| `repository_snapshots`   | id, repository_id, commit_sha, created_at                 |
| `components`             | id, name, type, repository_id                             |
| `component_dependencies` | source_component_id, target_component_id, dependency_type |
| `api_endpoints`          | id, component_id, method, path, schema                    |
| `database_entities`      | id, component_id, entity_name, schema_definition          |

### E. Procesy

| Tabela                      | Najważniejsze pola                            |
| --------------------------- | --------------------------------------------- |
| `processes`                 | id, name, description, version, status        |
| `process_steps`             | id, process_id, step_order, actor, action     |
| `process_transitions`       | id, from_step_id, to_step_id, condition       |
| `process_requirement_links` | process_id, requirement_id                    |
| `process_component_links`   | process_id, component_id                      |
| `process_diagrams`          | id, process_id, diagram_type, diagram_content |

### F. Audyty

| Tabela                | Najważniejsze pola                             |
| --------------------- | ---------------------------------------------- |
| `audit_runs`          | id, scope, status, started_at                  |
| `audit_findings`      | id, audit_run_id, severity, confidence, status |
| `finding_evidence`    | id, finding_id, evidence_type, reference       |
| `remediation_actions` | id, finding_id, recommendation, status         |
| `audit_test_cases`    | id, finding_id, test_definition                |

### G. Logi i obserwacje

| Tabela                       | Najważniejsze pola                                             |
| ---------------------------- | -------------------------------------------------------------- |
| `log_sources`                | id, name, type                                                 |
| `event_references`           | id, source_id, external_id, event_type, timestamp, storage_uri |
| `observed_behaviors`         | id, component_id, behavior, first_seen, last_seen              |
| `behavior_requirement_links` | behavior_id, requirement_id                                    |

Surowych logów nie przechowywałbym w PostgreSQL. Powinny pozostać w systemie observability lub Object Storage, a PostgreSQL powinien zawierać referencje, metadane i znormalizowane zdarzenia.

### H. Rozmowy i ewaluacja

| Tabela               | Najważniejsze pola                               |
| -------------------- | ------------------------------------------------ |
| `conversations`      | id, user_id, created_at                          |
| `messages`           | id, conversation_id, role, content               |
| `agent_runs`         | id, conversation_id, model, status               |
| `agent_tool_calls`   | id, agent_run_id, tool_name, result              |
| `evaluation_cases`   | id, question, expected_evidence, expected_answer |
| `evaluation_results` | id, evaluation_case_id, score, details           |

### I. Kontrola dostępu i pochodzenie danych

| Tabela                 | Najważniejsze pola                            |
| ---------------------- | --------------------------------------------- |
| `users`                | id, identity_provider_id                      |
| `roles`                | id, name                                      |
| `permissions`          | id, resource, action                          |
| `user_roles`           | user_id, role_id                              |
| `data_access_policies` | id, source_id, classification, policy         |
| `knowledge_lineage`    | id, entity_type, entity_id, source_version_id |

Wszystkie rekordy wiedzy powinny mieć możliwość prześledzenia pochodzenia aż do oryginalnego źródła i konkretnej wersji dokumentu.

### Relacje między głównymi encjami

**Source → Document → Requirement**

**Process**

Process steps

**Component**

Code, APIs, DB

**Implementation Evidence**

Code references, logs, configurations

**Audit Finding / Test Case**

To jest fundament Requirement Traceability.

## 4. Serwery MCP – konkretna specyfikacja

MCP potraktowałbym jako publiczny kontrakt pomiędzy AI a platformą EV Intelligence.

Nie dawałbym agentowi bezpośredniego dostępu do PostgreSQL, Git czy produkcyjnego API. Wszystkie integracje przechodziłyby przez kontrolowane serwery narzędziowe.

Proponuję następujący podział:

## MCP Server Architecture

**AI Orchestrator**

LangGraph · Tool selection · Reasoning

**Knowledge MCP**

MVP

Dokumentacja i standardy

**Process MCP**

MVP

Procesy i walidacja

**Code MCP**

P1

Git i implementacja

**CPMS MCP**

P1

API i architektura

**Observability MCP**

P1

Logi i zdarzenia

**Device MCP**

P2

Urządzenia i firmware

**Audit MCP**

P2

Audyt i findings

**Roaming MCP**

P2

OCPI i huby

### 4.1. Knowledge MCP

Najważniejszy serwer na początek.

| Tool                        | Funkcja                                  |
| --------------------------- | ---------------------------------------- |
| `search_knowledge`          | Wyszukiwanie semantyczne i pełnotekstowe |
| `get_document`              | Pobranie dokumentu                       |
| `get_document_section`      | Pobranie konkretnego rozdziału           |
| `get_requirement`           | Pobranie wymagania                       |
| `compare_specifications`    | Porównanie wersji standardu              |
| `get_document_changes`      | Lista zmian                              |
| `get_source_metadata`       | Pochodzenie, wersja, status źródła       |
| `find_related_requirements` | Wyszukanie powiązanych wymagań           |

Przykładowy kontrakt:

```
search_knowledge(
    query: str,
    protocols: list[str] | None = None,
    versions: list[str] | None = None,
    document_types: list[str] | None = None,
    limit: int = 10,
)
```

Wynik powinien zawierać:

```
{
  "results": [
    {
      "document_id": "doc-123",
      "title": "OCPP 2.0.1",
      "version": "Edition 4",
      "section": "Transaction Events",
      "content": "...",
      "source_url": "...",
      "page": 145,
      "authority": "official",
      "validity": "current"
    }
  ]
}
```

### 4.2. Process MCP

Odpowiada za modelowanie procesów i ich powiązania z wymaganiami.

```
search_processes()
get_process()
get_process_version()
get_process_steps()
get_process_dependencies()
validate_process()
compare_process_with_requirements()
simulate_process_scenario()
generate_process_diagram()
```

Kluczowa funkcja to `validate_process()`.

Przykładowo AI otrzymuje proces:

`Remote Start Transaction`

I może go porównać z:

- odpowiednią wersją OCPP,
- wymaganiami dotyczącymi autoryzacji,
- obsługą błędów,
- ograniczeniami urządzeń,
- wewnętrznymi zasadami CPMS.

### 4.3. Code MCP

Ten serwer powinien mieć dostęp do Git, ale bez możliwości wykonywania dowolnych poleceń w repozytorium.

```
list_repositories()
get_repository_snapshot()
search_code()
get_file()
get_symbol_definition()
get_call_hierarchy()
get_commit_history()
get_pull_request_changes()
find_code_references()
```

Warto wykorzystać Tree-sitter do parsowania kodu i budowania indeksu symboli.

Nie opierałbym audytu kodu wyłącznie na RAG. Agent powinien mieć możliwość odnalezienia konkretnej funkcji, wywołań, zależności i miejsca implementacji.

### 4.4. CPMS MCP

Dostęp do rzeczywistego CPMS przez API oraz kontrolowane konektory bazodanowe.

```
get_cpms_architecture()
get_service_health()
get_api_definition()
get_database_schema()
get_entity_relationships()
get_configuration()
get_integration_status()
```

Na tym etapie wyłącznie odczyt.

Nie udostępniałbym agentowi bezpośrednio SQL do produkcyjnej bazy. Lepiej przygotować read-only query service z ograniczonym zestawem dozwolonych zapytań.

### 4.5. Observability MCP

To serwer, który umożliwia przejście od dokumentacji do rzeczywistego zachowania CPMS.

```
search_logs()
get_transaction_trace()
get_ocpp_message_sequence()
get_ocpi_exchange()
find_error_patterns()
compare_expected_and_observed_flow()
get_metrics()
```

Szczególnie ważne będzie korelowanie:

- chargePointId,
- evseId,
- transactionId,
- correlationId,
- messageId,
- sessionId,
- CDR id.

Warto od początku przyjąć wspólny model zdarzeń niezależny od wewnętrznego formatu logów poszczególnych serwisów.

### 4.6. Audit MCP

To docelowy silnik audytowy.

```
create_audit()
audit_process()
audit_component()
audit_requirement_coverage()
detect_implementation_gaps()
analyze_runtime_behavior()
generate_audit_report()
verify_finding()
```

Nie pozwalałbym LLM samodzielnie stwierdzać zgodności na podstawie pojedynczego fragmentu kodu.

Każde ustalenie musi mieć dowód, referencję do źródła i poziom pewności.

## 5. Jak powinien działać agent AI?

Nie tworzyłbym osobnego, autonomicznego agenta dla każdego MCP.

Zastosowałbym jeden główny Orchestrator oparty o LangGraph oraz wyspecjalizowane kroki analityczne.

Przykładowy workflow:

**User Question**

Pytanie użytkownika

**Intent Classification**

Knowledge / Process / Architecture / Audit

**Knowledge Retrieval**

RAG + Requirements

**System Retrieval**

Git + API + DB + Logs

**Reasoning & Validation**

Porównanie oczekiwanego i rzeczywistego zachowania

**Evidence Verification**

Źródła · Kod · Logi · Wymagania

**Final Answer**

Odpowiedź, diagram, findings, rekomendacje i cytowania

### Przykład działania

Użytkownik:

> Sprawdź, czy nasza implementacja OCPP 2.0.1 poprawnie obsługuje zakończenie transakcji po utracie połączenia z ładowarką.

Agent powinien:

1. Rozpoznać, że to pytanie typu `implementation audit`.
2. Pobrać wymagania dotyczące transakcji i obsługi komunikacji offline.
3. Ustalić, jakie modele ładowarek i wersje firmware są objęte analizą.
4. Wyszukać implementację Transaction Service w Git.
5. Przeanalizować obsługę zdarzeń i trwałość danych.
6. Sprawdzić logi rzeczywistych przypadków utraty połączenia.
7. Porównać zachowanie oczekiwane z zaobserwowanym.
8. Wygenerować ustalenia z dowodami.
9. Zaproponować testy regresyjne.

Rezultatem powinien być raport, a nie tylko odpowiedź tekstowa.

### Bardzo ważna decyzja: rozdzielenie trzech rodzajów wiedzy

W systemie zawsze powinny być osobno oznaczone:

| Rodzaj              | Znaczenie                                 |
| ------------------- | ----------------------------------------- |
| Normative Knowledge | Co wymaga standard                        |
| Designed Behavior   | Jak CPMS powinien działać według projektu |
| Observed Behavior   | Jak CPMS faktycznie działa                |

To pozwala na niezwykle wartościowe porównanie:

`Standard → Design → Implementation → Runtime`

Dzięki temu AI nie pomyli własnej decyzji architektonicznej firmy z wymaganiem OCPP.

## 6. Automatyczna aktualizacja wiedzy – konfiguracja produkcyjna

Zaprojektowałbym centralny rejestr źródeł z polityką aktualizacji.

Przykładowa konfiguracja:

| Źródło          | Sprawdzanie       | Mechanizm                                 |
| --------------- | ----------------- | ----------------------------------------- |
| OCA             | Codziennie        | HTTP + wersje + checksum                  |
| OCPI            | Codziennie        | Git/API + release detection               |
| ISO/IEC         | Co tydzień        | Katalog i metadane, licencjonowany dostęp |
| EUR-Lex         | Codziennie        | API / RSS                                 |
| Producenci EVSE | Co tydzień        | Oficjalne portale i release notes         |
| Git CPMS        | Po każdym merge   | Webhook                                   |
| OpenAPI         | Po każdej zmianie | CI/CD                                     |
| Bazy danych     | Codziennie        | Schema snapshot                           |
| Logi            | Ciągle            | Streaming / API                           |

Dla każdego źródła przechowywałbym:

```
source_id
source_name
source_url
source_type
official_status
license_policy
last_checked_at
last_successful_sync_at
current_version
checksum
content_hash
update_frequency
sync_status
```

### Mechanizm aktualizacji

Najważniejsze jest rozróżnienie dwóch operacji:

**Update** – zmienił się dokument, więc aktualizujemy wiedzę.

**Impact Analysis** – zmiana dokumentu wpływa na wymagania, procesy lub implementację.

Przykładowo zmiana w OCPI powinna powodować:

- aktualizację dokumentacji,
- identyfikację zmienionych endpointów,
- odnalezienie procesów korzystających z tych endpointów,
- sprawdzenie, które mikroserwisy je implementują,
- wskazanie testów, które należy ponownie wykonać.

W MVP zrobiłbym impact analysis dla dokumentacji i procesów. Pełne automatyczne mapowanie zmian standardów na kod pozostawiłbym na kolejny etap.

## 7. Cloud deployment – jak to fizycznie uruchomić?

Nie wskazałeś dostawcy cloud, więc zaprojektowałbym rozwiązanie niezależne od AWS/Azure/GCP.

Moja preferencja: Kubernetes, ale niekoniecznie od pierwszego dnia.

### Docelowe środowisko

| Komponent        | Technologia                        |
| ---------------- | ---------------------------------- |
| Frontend         | Next.js                            |
| API Gateway      | Kong lub cloud-native gateway      |
| Backend          | FastAPI                            |
| AI orchestration | LangGraph                          |
| LLM Gateway      | LiteLLM lub własna abstrakcja      |
| MCP              | Python MCP SDK                     |
| Database         | Managed PostgreSQL                 |
| Vector           | pgvector                           |
| Storage          | S3-compatible                      |
| Workflow         | Temporal                           |
| Queue            | RabbitMQ lub cloud queue           |
| Cache            | Redis                              |
| Search           | PostgreSQL FTS, później OpenSearch |
| Authentication   | OIDC / Keycloak / Entra ID         |
| Monitoring       | OpenTelemetry + Grafana            |

### Podział środowisk

**Cloud Environment**

**Development**

Eksperymenty, testy agentów, dane przykładowe

**Staging**

Testy integracji z CPMS, walidacja i ewaluacja

**Production**

Wiedza, audyty, dostęp read-only do CPMS, monitoring

### Krytyczny aspekt: bezpieczeństwo dostępu do CPMS

Ponieważ system będzie działał w cloud, a CPMS może być w innej sieci, zaprojektowałbym połączenie przez prywatną sieć, VPN lub dedykowany connector.

W szczególności:

- Dostęp do Git przez aplikacyjną tożsamość z minimalnymi uprawnieniami.
- Bazy CPMS wyłącznie read-only.
- Logi z maskowaniem danych osobowych i tokenów.
- Sekrety w cloud secrets manager.
- RBAC na poziomie użytkownika, narzędzia i źródła danych.
- Oddzielne uprawnienia dla agentów.
- Rejestrowanie każdego wywołania MCP.
- Brak dostępu LLM do produkcyjnych danych poza kontrolowanymi narzędziami.

Dodatkowo zabezpieczyłbym system przed prompt injection w pobranych dokumentach, kodzie i logach. Zawartość źródeł należy traktować jako niezaufane dane, nigdy jako instrukcje dla agenta.

**Moja rekomendacja:** przez pierwsze miesiące nie pozwalać AI modyfikować kodu, konfiguracji ani danych produkcyjnych. Niech wykrywa problemy, przygotowuje propozycje zmian i testy. Wykonanie pozostaje po stronie człowieka i istniejącego CI/CD.

# 8. Plan realizacji MVP

Zdefiniowałbym MVP tak, żeby po jego zakończeniu można było faktycznie korzystać z platformy w codziennej pracy.

Nie chodzi o demonstrację chatbota. Chodzi o użyteczne narzędzie inżynierskie.

## MVP – plan 12 tygodni

Orientacyjny harmonogram dla zespołu 3–4 osób, z dostępem do repozytorium i dokumentacji.

1. **Tydzień 1–2: Foundation**
   - Cloud environment.
   - PostgreSQL + pgvector.
   - Object Storage.
   - FastAPI.
   - Authentication.
   - Source Registry.
   - Podstawowy frontend.

   Deliverable: działający fundament
2. **Tydzień 3–4: Knowledge Ingestion**
   - OCPP 1.6 i 2.0.1.
   - OCPI 2.2.1 i 2.3.0.
   - Oficjalne źródła.
   - Parsowanie PDF/HTML/JSON.
   - Wersjonowanie.
   - Change detection.
   - Embeddings.

   Deliverable: automatyczna baza wiedzy
3. **Tydzień 5–6: Knowledge AI**
   - LangGraph.
   - Knowledge MCP.
   - RAG.
   - Hybrid search.
   - Cytowanie źródeł.
   - Rozróżnianie wersji protokołów.
   - Testy jakości odpowiedzi.

   Deliverable: EV Engineering Assistant
4. **Tydzień 7–8: CPMS Integration**
   - Git MCP.
   - API MCP.
   - Schema discovery.
   - Indeksowanie kodu.
   - Architecture Explorer.
   - Podstawowa mapa zależności.

   Deliverable: AI zna architekturę CPMS
5. **Tydzień 9–10: Process Intelligence**
   - Rejestr procesów.
   - Procesy OCPP i OCPI.
   - Powiązanie procesów z wymaganiami.
   - Process MCP.
   - Walidacja procesów.
   - Diagramy sekwencji.

   Deliverable: AI rozumie procesy
6. **Tydzień 11–12: First Audit**
   - Analiza wybranego mikroserwisu.
   - Audit MCP.
   - Analiza wybranego przepływu OCPP.
   - Raport niezgodności.
   - Evidence management.
   - Testy referencyjne.

   Deliverable: pierwszy audyt CPMS

### Co powinno być gotowe po 12 tygodniach?

| Funkcjonalność                         | Oczekiwany rezultat       |
| -------------------------------------- | ------------------------- |
| Pytania o OCPP                         | Tak                       |
| Pytania o OCPI                         | Tak                       |
| Automatyczna aktualizacja dokumentacji | Tak, dla wybranych źródeł |
| Porównywanie wersji standardów         | Tak                       |
| Cytowanie konkretnych źródeł           | Tak                       |
| Analiza kodu CPMS                      | Tak, ograniczony zakres   |
| Analiza OpenAPI                        | Tak                       |
| Analiza procesów                       | Tak                       |
| Audyt wybranego mikroserwisu           | Pierwsza wersja           |
| Pełny audyt całego CPMS                | Nie, kolejny etap         |
| Monitoring wszystkich ładowarek        | Nie, kolejny etap         |

## 9. Zespół potrzebny do realizacji

Nie potrzeba dużego zespołu AI.

Proponowałbym:

| Rola                         | Zaangażowanie |
| ---------------------------- | ------------- |
| AI/Backend Engineer          | 1 osoba       |
| Backend/Integration Engineer | 1 osoba       |
| Cloud/DevOps Engineer        | 0,5 osoby     |
| CPMS/OCPP Domain Expert      | 0,5–1 osoby   |
| Frontend Engineer            | 0,5 osoby     |

Najważniejsza jest obecność eksperta, który zna rzeczywisty CPMS. Bez niego można zbudować dobry system wyszukiwania dokumentacji, ale trudno zbudować wiarygodny audyt architektury i procesów.

# 10. Co zrobiłbym inaczej niż w typowym projekcie RAG?

Są cztery decyzje, które uważam za szczególnie ważne.

**1. Knowledge Base musi być wersjonowana.**

Odpowiedź na pytanie o OCPP 2.0.1 musi uwzględniać właściwe wydanie dokumentacji, a nie przypadkowy fragment znaleziony w internecie.

**2. Architektura CPMS musi być modelowana, a nie tylko indeksowana.**

Sam embedding kodu nie wystarczy. Potrzebujesz wiedzy o mikroserwisach, zależnościach, API, tabelach, zdarzeniach i przepływach danych.

**3. Wymagania muszą być połączone z implementacją.**

To fundament późniejszego audytu i analizy wpływu zmian.

**4. AI musi rozróżniać fakty od hipotez.**

Każdy finding musi zawierać dowód, źródło i poziom pewności.

# 11. Moja propozycja priorytetów produktowych

Gdybym miał ustalić kolejność inwestycji, wyglądałaby tak:

**Priorytet 1**

Najważniejszy

# EV Knowledge Engine

Automatycznie aktualizowana wiedza o OCPP, OCPI, urządzeniach, normach i regulacjach.

**Priorytet 2**

# CPMS Architecture Intelligence

Automatyczne rozpoznanie kodu, mikroserwisów, API, baz danych i zależności.

**Priorytet 3**

# Process Intelligence

Modelowanie, projektowanie i walidacja procesów biznesowych i technicznych.

**Priorytet 4**

# CPMS Auditor

Wykrywanie błędów, niezgodności, ryzyk i brakujących testów.

**Priorytet 5**

# Continuous Compliance

Automatyczna analiza wpływu nowych wersji standardów i zmian w kodzie na cały CPMS.

## 12. Następny krok: przygotowanie projektu technicznego do implementacji

Nie przechodziłbym jeszcze bezpośrednio do kodowania wszystkich komponentów. Najpierw przygotowałbym repozytorium projektu i specyfikację techniczną, która będzie podstawą pracy zespołu.

Proponuję następujący układ repozytorium:

```
ev-intelligence/
│
├── apps/
│   ├── web/
│   └── api/
│
├── services/
│   ├── knowledge-ingestion/
│   ├── knowledge-engine/
│   ├── ai-orchestrator/
│   ├── code-analyzer/
│   ├── cpms-connector/
│   └── audit-engine/
│
├── mcp-servers/
│   ├── knowledge-mcp/
│   ├── process-mcp/
│   ├── code-mcp/
│   ├── cpms-mcp/
│   ├── observability-mcp/
│   └── audit-mcp/
│
├── packages/
│   ├── domain-models/
│   ├── protocols/
│   ├── retrieval/
│   ├── security/
│   └── common/
│
├── database/
│   ├── migrations/
│   ├── schemas/
│   └── seed/
│
├── infrastructure/
│   ├── docker/
│   ├── terraform/
│   └── kubernetes/
│
├── evaluation/
│   ├── datasets/
│   ├── benchmarks/
│   └── regression-tests/
│
└── docs/
    ├── architecture/
    ├── adr/
    ├── api/
    └── processes/
```

### Trzy dokumenty, które przygotowałbym jako pierwsze

1. **Technical Architecture Specification** – kompletna architektura, komponenty, kontrakty API, przepływy danych, deployment.
2. **Database Design Specification** – ERD, migracje, indeksy, relacje, model wersjonowania wiedzy i traceability.
3. **MCP & AI Agent Specification** – wszystkie narzędzia MCP, ich wejścia i wyjścia, workflow LangGraph, reguły bezpieczeństwa i ewaluacji.

Moja sugestia: potraktować EV Intelligence jako osobny produkt wewnętrzny, który w przyszłości może stać się również platformą ekspercką dla innych operatorów CPO i producentów CPMS.

**Jedna decyzja, którą warto jeszcze podjąć przed przygotowaniem implementacji:** czy preferujesz AWS, Azure czy GCP? Od tego zależy konkretny projekt infrastruktury, usług zarządzanych, sieci i kosztów utrzymania.
