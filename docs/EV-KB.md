# `tools/ev_kb.py` — dostęp do wiedzy i kontrola cytatów

Rdzeń integracji EV Intelligence z innymi narzędziami (np. tryb Talos w fabryce tf). Kolejne warstwy, czyli serwer
MCP (`tools/ev_kb_mcp.py`, opis: `docs/EV-KB-MCP.md`) i plugin, wywołują te same funkcje. Zależności: Python 3, PyYAML; do indeksowania PDF `pdftotext`.

| Polecenie | Co robi |
|---|---|
| `route "<zadanie>"` | skille (po `description` i `metadata.slowa`) i poddomeny taksonomii; pokazuje skille jeszcze nieopracowane |
| `search "<pytanie>"` | fragmenty skilli i `knowledge/` razem ze znacznikami źródeł; brak trafień = baza tego nie obejmuje |
| `cite "[ID §…]"` | metadane z `sources/*.yaml` (URL, data, SHA-256, licencja) i fragment sekcji z lokalnej kopii |
| `check <plik/katalog/->` | każdy znacznik: dokument w rejestrze? sekcja w tekście dokumentu? |
| `process [id] [--variant W] [--query Q]` | proces z `knowledge/processes/` (bez argumentów lista); wynik JSON z `unavailable_details` przy krokach zależnych od norm płatnych |
| `action [nazwa] [--protocol P] [--version V] [--category K]` | karta akcji z `knowledge/actions/` |
| `message [nazwa] [--protocol P] [--version V]` | komunikat z `knowledge/messages/` z oczekiwaną odpowiedzią |
| `requirements [--topic T] [--artifact code\|story\|design] [--kind K] [--query Q]` | wymagania z `knowledge/requirements/` (parafrazy) |
| `variable [id] [--query Q]` | zmienna konfiguracji z `knowledge/variables/` |
| `sources [id] [--registry R] [--query Q] [--limit N] [--offset N]` | źródła z rejestru `sources/*.yaml`: podsumowanie, jedno źródło albo strona wyników (bez tekstu dokumentów) |
| `unavailable [--query Q] [--access A]` | rejestr norm i dokumentów niedostępnych (`sources/niedostepne.yaml`) |
| `process-coverage <proces> [--variant V] [--topic T]… [--requirement ID]…` | pokrycie wymagań przez proces referencyjny według wspólnych znaczników źródeł |
| `process-validate <proces>` | deterministyczne kontrole definicji procesu (pass, fail, unknown) |
| `tests [id] [--requirement FR] [--use-case X00] [--profile P] [--system evse\|csms] [--query Q]` | przypadki testowe OCA z `knowledge/tests/`: podsumowanie, jeden przypadek albo strona wyników |
| `requirement-tests [--topic T]… [--requirement ID]…` | wymagania powiązane z przypadkami testowymi OCA przez wspólny identyfikator FR (`inferred`) |
| `index <pliki…>` | dodaje kopie dokumentów do `.cache/ev-kb/`; plik przyjmowany **tylko** przy zgodnym SHA-256 z rejestru |

Porównanie profilu implementacji projektu z wymaganiami (bez `ev_kb.py`): `python3 tools/ev_profile.py [--profile PLIK] [--topic T]`; to samo robi narzędzie MCP `ev_compare` tylko przy serwerze lokalnym (docs/KNOWLEDGE-MODEL.md, „Profil implementacji”).

Wszystkie polecenia mają `--json`. Katalog kopii: `--docs`, `EV_KB_DOCS` albo `.cache/ev-kb/` (ignorowany przez git).

## Statusy `check`
- `OK`: dokument w rejestrze, a każda sprawdzalna część lokalizatora jest w tekście (poza spisem treści).
- `UNKNOWN_DOCUMENT`: identyfikatora nie ma w `sources/*.yaml`. **Błąd.**
  Dotyczy też znacznika w samych nawiasach kwadratowych (np. w YAML), jeśli po identyfikatorze stoi lokalizator
  (`[XYZ §1.2]`, `[XYZ E01.FR.02]`); nawias bez lokalizatora (`[RFC6455]`) i wzorzec `[ID §…]` nie są znacznikami.
- `UNAVAILABLE`: znacznik wskazuje normę albo dokument z `sources/niedostepne.yaml` (np. ISO 15118). **Błąd.**
  `search`, `cite` i `check` (także w MCP) zwracają wtedy pole `unavailable` z komunikatem, który odpowiedź ma podać
  w pierwszym zdaniu.
- `SECTION_NOT_FOUND`: sekcji, artykułu, ustępu lub wymagania nie ma w tekście. **Błąd.**
- `AMBIGUOUS_SECTION`: goły numer sekcji z kropką (`§2.7.4`) w części 2 OCPP 2.x pasuje do więcej niż jednego
  nagłówka, bo obszary po blokach liczą rozdziały od nowa; znacznik potrzebuje kwalifikatora obszaru (niżej). **Błąd.**
- `NO_TEXT`: brak lokalnej kopii; błąd tylko z `--require-text`.
- `NIESPRAWDZONE`: lokalizator, którego narzędzie nie umie sprawdzić (np. „tabela F”).

Rozpoznawane lokalizatory: `§10.3.1`, `§8.4.5–8.4.6`, `§2` (także „Chapter 2”), `rozdz. 8`, `I03.FR.04`, `E13`,
`N02–N06`, blok `I`, `art. 5 ust. 4`, `Annex II`, `cz. 2 pkt 6`, `Preface`, kotwica AsciiDoc `#eRoamingAuthorizeStart`
(OICP, wiersz `[[eRoamingAuthorizeStart]]`) albo tytuł nagłówka Markdown `#CDRInfo` (OCHP, wiersz `### CDRInfo *class*`). Kilka części rozdziela przecinek.
Przypadek użycia OCPP 2.x (`K11`) wskazuje nagłówek „K11 - …”, a wymaganie (`K11.FR.04`) wiersz tabeli wymagań, który
zaczyna się od identyfikatora; wzmianka w zdaniu albo w zawiniętej linii prozy („K11.FR.04 and K13.FR.03)”) nie jest
brana pod uwagę. Dopiero gdy takiego nagłówka lub wiersza nie ma, lokalizator wskazuje pierwszą wzmiankę.
Sekcja z literą bloku OCPP 2.x (`E §1.3.2`, `J §2.1`) jest szukana tylko między nagłówkiem tego bloku („E. Transactions”)
a następnym, bo numery sekcji powtarzają się w każdym bloku części 2. Bez litery `§x` szuka w całym dokumencie.
Obszary części 2 po blokach też liczą rozdziały od nowa, więc mają kwalifikatory: `Messages §1.6` (komunikaty),
`Datatypes §2.10` (typy danych), `Enumerations §3.3` (enumeracje), `Variables §2.7.4` (komponenty i zmienne)
oraz `General §2.1.2` (wstęp przed blokiem A). Przykład: `[201-P2 Variables §2.7.4]`. Goły numer z kropką, który w takim
dokumencie występuje w kilku miejscach, daje `AMBIGUOUS_SECTION`.

**Ograniczenie:** `check` potwierdza, że sekcja **istnieje**, a nie że zdanie w skillu wiernie oddaje jej treść. To
nadal sprawdza autor, czytając fragment z `cite`.

## Pliki źródłowe
Dokumentów nie ma w repozytorium (licencje, rozmiar). Pobierz je z adresów w `sources/*.yaml` (pakiety OCA rozpakuj),
potem:

```bash
python3 tools/ev_kb.py index ~/pobrane/OCPI-2.3.0.pdf ~/pobrane/OCPP-2.0.1_all_files/*.pdf
```

Bez kopii `check` sprawdza tylko rejestr. `skill_check.py` uruchamia `check skills knowledge` w każdym przebiegu.
