# Jak podłączyć serwer MCP i uruchomić aplikację

Aplikacja `ev-intelligence` ma dwie części: **serwer MCP** (narzędzia dla Claude Code i innych klientów) i
**przeglądarkę wiedzy** (strona z procesami, akcjami, uczestnikami i źródłami). Wiedza pochodzi wyłącznie z rejestru
źródeł oficjalnych. Pełny opis narzędzi: `docs/EV-KB-MCP.md`, wdrożenie na serwerze: `docs/DEPLOY.md`.

**Najkrócej:** `.\app.cmd` (Windows, PowerShell) albo `./app.sh` (macOS / Linux) uruchamia aplikację (strona i MCP pod
jednym adresem) i otwiera ją w przeglądarce; Ctrl+C kończy. Szczegóły wariantów poniżej.

Wybierz wariant:

| Wariant | Kiedy | Wymaga |
|---|---|---|
| **A. Lokalnie przez stdio** | pracujesz sam, na swoim komputerze; tylko tu działa `ev_compare` (profil projektu) | klon repozytorium, Python 3.12+ |
| **B. Serwer zespołu (adres wewnętrzny)** | cały zespół korzysta z jednego miejsca | adres i token od administratora |
| **C. Lokalna aplikacja HTTP** | chcesz sprawdzić stronę i `/mcp` tak jak na serwerze zespołu | jak w A |

## Przygotowanie (raz): klon i środowisko

Windows (PowerShell):
```powershell
git clone https://github.com/circlek-global/evnm-service-knowledge-intelligence.git
cd evnm-service-knowledge-intelligence
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r tools\requirements-mcp.txt
```

macOS / Linux:
```bash
git clone https://github.com/circlek-global/evnm-service-knowledge-intelligence.git
cd evnm-service-knowledge-intelligence
python3 -m venv .venv
.venv/bin/python -m pip install -r tools/requirements-mcp.txt
```

Aktualizacja wiedzy: `git pull`, a potem restart klienta (Claude Code wczytuje nową wersję).

## A. Lokalnie przez stdio (Claude Code)

Windows (podaj pełne ścieżki do Pythona z `.venv` i do skryptu):
```powershell
claude mcp add --scope user ev-intelligence -- C:\ścieżka\do\repo\.venv\Scripts\python.exe C:\ścieżka\do\repo\tools\ev_kb_mcp.py
```

macOS / Linux:
```bash
claude mcp add --scope user ev-intelligence -- /ścieżka/do/repo/.venv/bin/python /ścieżka/do/repo/tools/ev_kb_mcp.py
```

Sprawdzenie: `claude mcp list` (status „Connected”), w sesji `/mcp` pokazuje narzędzia serwera (`ev_search`, `ev_process`, `ev_requirements` i inne). Zapytaj np. „Co robi stacja
po RequestStartTransaction bez evseId?”: odpowiedź ma mieć znaczniki `[ID §…]`. Każdy skill jest też komendą
`/ev-intelligence:<skill>`, np. `/ev-intelligence:ev-design-review`. Scenariusz ręcznego testu z 15 pytaniami i oczekiwanymi odpowiedziami: `docs/MANUAL-TEST.md`.

`--scope user` rejestruje serwer dla wszystkich projektów, `--scope project` zapisuje wpis w `.mcp.json` projektu
(dla zespołu). Claude Desktop: ten sam plik i argumenty w `claude_desktop_config.json`, w sekcji `mcpServers`.

**Profil projektu (`ev_compare`):** skopiuj `integrations/claude-code/profile.example.yaml` do
`.ev-intelligence/profile.yaml` w repozytorium swojego projektu. Narzędzie czyta go tylko przy serwerze lokalnym uruchomionym
w katalogu projektu (poufne dane nie trafiają na serwer zespołu).

## B. Serwer zespołu (adres wewnętrzny)

Administrator podaje adres, np. `https://ev-kb.firma.local`, i token.

```bash
claude mcp add --transport http --scope user ev-intelligence https://<adres-wewnętrzny>/mcp \
  --header "Authorization: Bearer <token>"
```

- Przeglądarka wiedzy jest pod głównym adresem (`https://<adres-wewnętrzny>/`): okno logowania, użytkownik dowolny,
  hasło to token (albo logowanie firmowe, gdy administrator postawił przed aplikacją proxy z SSO).
- `ev_compare` na serwerze zespołu nie działa (profil jest poufny): użyj wariantu A.
- Token to jedyne zabezpieczenie dostępu: nie wpisuj go do repozytoriów ani zrzutów ekranu. Instalacja serwera:
  `docs/DEPLOY.md`, „Wdrożenie wewnętrzne”.

## C. Lokalna aplikacja HTTP (strona + MCP pod jednym adresem)

Jednym poleceniem: `.\app.cmd` (Windows) albo `./app.sh`; `--port N` zmienia port, `--no-open` nie otwiera przeglądarki.
Ręcznie:

Windows:
```powershell
$env:PYTHONUTF8='1'
.\.venv\Scripts\python.exe tools\ev_kb_mcp.py --transport http --port 8765
```
macOS / Linux:
```bash
.venv/bin/python tools/ev_kb_mcp.py --transport http --port 8765
```
- Strona: <http://127.0.0.1:8765/>, MCP: `http://127.0.0.1:8765/mcp`, kontrola stanu: `/healthz`. Przy adresie
  `127.0.0.1` token nie jest wymagany. Pierwsze wejście generuje stronę (kilka sekund), zmiana plików wiedzy odświeża ją.
- Podłączenie klienta: `claude mcp add --transport http ev-intelligence http://127.0.0.1:8765/mcp`.
- Wystawienie na inny adres wymaga tokenu (`EV_KB_TOKEN`, co najmniej 32 znaki); opis i zmienne: `docs/DEPLOY.md`.

Sama strona, bez serwera: `site` (`site.cmd` / `./site.sh`) generuje `site/ev-intelligence.html` i otwiera go w
przeglądarce.

## Rozwiązywanie problemów

| Objaw | Co sprawdzić |
|---|---|
| `claude mcp list` pokazuje błąd | uruchom ręcznie polecenie serwera z rejestracji; brak pakietu `mcp` oznacza, że `pip install -r tools/requirements-mcp.txt` poszło do innego Pythona niż w ścieżce |
| Polskie znaki jako krzaki w konsoli Windows | `$env:PYTHONUTF8='1'` przed uruchomieniem |
| `/mcp` odpowiada 401 | brak albo zły nagłówek `Authorization: Bearer <token>` |
| Strona odpowiada 401 | okno logowania: hasło = token serwera |
| Odpowiedź bez znaczników źródeł | zapytanie nie trafiło w bazę: powiedz wprost, że baza tego nie obejmuje; nie uzupełniaj z pamięci |