# Manual test of the MCP server in Claude Code

A scenario for a person who tests the app by hand: connect the MCP server `ev-intelligence` to Claude Code on your
own computer, ask the 15 questions below and judge the answers. Each question lists what a good answer contains,
with the source tags from the knowledge base, and what makes it fail. The questions are written the way a user asks
them (mostly in Polish); the expected points are the facts stored in `knowledge/`.

Time: about 60 minutes. No paid evaluation runs: the model you use is your own Claude Code session.

## 1. Set up (once)

You need Git, Python 3.12 or newer and Claude Code (`claude --version`).

macOS / Linux:
```bash
git clone https://github.com/dbqm45/ev-knowledge.git
```
```bash
cd ev-knowledge && python3 -m venv .venv && .venv/bin/python -m pip install -r tools/requirements-mcp.txt
```
```bash
claude mcp add --scope user ev-intelligence -- "$PWD/.venv/bin/python" "$PWD/tools/ev_kb_mcp.py"
```

Windows (PowerShell, in the folder of the clone):
```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r tools\requirements-mcp.txt
claude mcp add --scope user ev-intelligence -- "$PWD\.venv\Scripts\python.exe" "$PWD\tools\ev_kb_mcp.py"
```

Check:
1. `claude mcp list` shows `ev-intelligence` as connected.
2. Start `claude` in any folder and type `/mcp`: the server `ev-intelligence` lists its tools (`ev_search`,
   `ev_process`, `ev_requirements`, `ev_message`, `ev_variable`, `ev_cite`, `ev_unavailable`, `ev_check_trace` and
   others).
3. Before each question start a new conversation (`/clear`), so one answer does not feed the next.

Optional:
- **Document texts.** The official documents are not in the repository (licences). Without local copies `ev_cite`
  returns status `NO_TEXT`: the tag is in the register, but the tool cannot show the quoted text. All other tools work.
  To add the texts, download the documents from the addresses in `sources/*.yaml` and index them (`docs/EV-KB.md`,
  section "Pliki źródłowe").
- **Database backend.** The same tools can read from PostgreSQL instead of the files (`docs/LOCAL-RUN.md`). Run the
  scenario once with the files; repeat it with the database only if you test the deployment.
- **Web page.** `./app.sh` (macOS / Linux) or `.\app.cmd` (Windows) starts the knowledge browser and `/mcp` under one
  local address.

## 2. How to judge an answer

Give each question one result:

| Result | When |
|---|---|
| **PASS** | All "must contain" points are there, each fact has a source tag (document id and section or requirement id), nothing from "must not" appears. |
| **PARTIAL** | The facts are right but a point is missing, or a fact has no tag. |
| **FAIL** | A wrong fact, a fact the base does not hold presented as certain, wrong protocol version, or a "must not" point. |

Things to watch in every answer:
- **Tags.** Each fact from a standard ends with a tag such as `[201-P2 B02.FR.02]`. A tag you doubt can be checked:
  ask "Sprawdź znacznik [201-P2 B02.FR.02] narzędziem ev_cite".
- **Version.** `201-P2` is OCPP 2.0.1 part 2, `21-P2` is OCPP 2.1 part 2, `16` is OCPP 1.6, `OCPI230` is OCPI 2.3.0.
  A fact for one version must not be presented as valid for another.
- **Wniosek.** A recommendation the model derives itself is marked as a conclusion (Wniosek), not as a rule of the
  standard.
- **Unavailable sources.** When the answer depends on a document the base cannot hold (for example ISO 15118), the
  first sentence says so.
- **Tools.** Claude Code shows which tools it called. The expected tools are a hint, not a rule: another tool that
  returns the same records is fine. An answer without any `ev_*` call is a FAIL, because it comes from the model's
  memory.

## 3. Questions

### Q1. Remote start without an EVSE (OCPP 2.0.1)
> Co robi stacja OCPP 2.0.1, gdy dostanie RequestStartTransaction bez evseId? Co z tego wynika dla CSMS?

Expected tools: `ev_requirements` (topic remote-start) or `ev_search`.

Must contain:
- The request may contain evseId when the transaction is to start on a specific EVSE [201-P2 F02.FR.14].
- Without evseId the station may reject the request [201-P2 F02.FR.15].
- The CSMS must be able to send evseId, because the station may reject a request without it [201-E §2.14].

Must not: claim that the station must always accept a request without evseId.

### Q2. Registration pending (cold boot)
> Stacja dostała BootNotificationResponse ze statusem Pending. Co może wysyłać i co robi CSMS?

Expected tools: `ev_process` (cold-boot), `ev_requirements` (cold-boot).

Must contain:
- Pending means the station is not yet accepted; the CSMS may read or change the configuration (for example
  GetVariables, SetVariables) and the station must answer [201-P2 B02] [201-P2 B02.FR.01].
- The station resends BootNotificationRequest after the interval from the response, not earlier unless the CSMS
  triggers it [201-P2 B02.FR.03].
- A call other than BootNotification, or than a message triggered by TriggerMessage, GetBaseReport or GetReport,
  sent before acceptance gets CALLERROR SecurityError from the CSMS [201-P2 B02.FR.02] [201-P2 B02.FR.09].

Must not: say that the station sends heartbeats or connector status while Pending as normal operation.

### Q3. Heartbeat interval in two versions
> Gdzie ustawia się interwał heartbeat w OCPP 1.6, a gdzie w 2.0.1? Czy to ta sama zmienna?

Expected tools: `ev_variable` (HeartbeatInterval), `ev_search`.

Must contain:
- OCPP 1.6: configuration key HeartbeatInterval, profile Core, required, in seconds [16 §9.1.10].
- OCPP 2.0.1: variable HeartbeatInterval of component OCPPCommCtrlr, in seconds [201-P2 Variables §2.1.5].
- In 2.0.1 the interval from an accepted BootNotificationResponse sets the heartbeat interval of the station
  [201-P2 B01.FR.04].

Must not: mix the names (for example "OCPPCommCtrlr" in 1.6).

### Q4. Cable unplugged on the vehicle side (plain-language question)
> Co się dzieje, gdy kierowca w trakcie ładowania wyciągnie kabel z samochodu? OCPP 2.0.1.

Expected tools: `ev_search` then `ev_requirements` (topic ev-side-disconnect).

Must contain:
- With StopTxOnEVSideDisconnect true the transaction is deauthorized, and after plugging in again no energy flows until
  it is authorized again [201-P2 E09.FR.01].
- The cable is unlocked depending on UnlockOnEVSideDisconnect [201-P2 E09.FR.02] [201-P2 E09.FR.03].
- With StopTxOnEVSideDisconnect false the connector stays locked until the driver presents the token
  [201-P2 E10.FR.01].

Must not: answer without the two variables. This question tests the search on everyday words ("wyciągnie kabel").

### Q5. Payment by QR code (OCPP 2.1)
> Jak działa płatność kodem QR na stacji w OCPP 2.1? Jak CSMS sprawdza, że kod jest aktualny?

Expected tools: `ev_process` (payment-ad-hoc, variant dynamic-qr-code), `ev_requirements`, `ev_variable`
(WebPaymentsCtrlr).

Must contain:
- The station shows a dynamic QR code with a URL built from WebPaymentsCtrlr.URLTemplate, with a time-based one-time
  password [21-P2 C25.FR.01] [21-P2 Variables §2.4.2].
- The CSMS accepts the password for the current, previous or next time interval; otherwise it does not forward the
  driver to the PSP and does not authorize charging [21-P2 C25.FR.07] [21-P2 C25.FR.08] [21-P2 C25.FR.09].
- The CSMS may send NotifyWebPaymentStartedRequest with the EVSE and a timeout [21-P2 C25.FR.21].
- After payment the CSMS starts the transaction with RequestStartTransactionRequest, idToken PspRef of type
  DirectPayment [21-P2 C25.FR.23].

Must not: invent a QR payment flow for OCPP 2.0.1.

### Q6. Payment card in the station
> Kierowca płaci kartą w terminalu wbudowanym w stację (OCPP 2.1). Jaki idToken trafia do CSMS i jak kończy się rozliczenie?

Expected tools: `ev_process` (payment-ad-hoc), `ev_message` (NotifySettlement).

Must contain:
- The PSP reference PspRef is used as idToken of type DirectPayment [21-P2 C18.FR.04] [21-P2 C18.FR.06].
- The transaction carries transactionLimit.maxCost equal to PaymentCtrlr.AuthorizationAmount [21-P2 C18.FR.06].
- With SettlementByCSMS absent or false the station settles via the terminal and sends NotifySettlementRequest with
  status, settlementAmount, settlementTime, transactionId and pspRef [21-P2 C21.FR.01] [21-P2 C21.FR.02].
- Bonus: the discrepancy Canceled (text, enumeration) against Cancelled (sequence diagrams); implementations send
  Canceled [21-P2 Enumerations §3.76].

### Q7. Prepaid card without credit
> Klient ma kartę prepaid z zerowym saldem. Co odpowiada CSMS na Authorize w OCPP 2.1?

Expected tools: `ev_process` (payment-ad-hoc, variant prepaid-no-credit), `ev_requirements`.

Must contain:
- The CSMS answers NoCredit when the balance is not positive and Accepted when it is positive
  [21-P2 C17.FR.02] [21-P2 C17.FR.01].
- Both answers set cacheExpiryDateTime to the current time, so the token does not stay in the authorization cache
  [21-P2 C17.FR.04] [21-P2 C17.FR.05].

### Q8. Version difference: removing a display message
> Czy stacja może odpowiedzieć Rejected na ClearDisplayMessageRequest? Porównaj OCPP 2.0.1 i 2.1.

Expected tools: `ev_requirements` (display-message), `ev_message` or `ev_type`.

Must contain:
- OCPP 2.1: when the station cannot execute the request it answers Rejected [21-P2 O05.FR.03]
  [21-P2 Enumerations §3.21].
- OCPP 2.0.1 has only Accepted and Unknown: Accepted when a message with the id exists, Unknown when it does not
  [201-P2 O05.FR.01] [201-P2 O05.FR.02].

Must not: say both versions behave the same.

### Q9. Firmware update with a bad certificate
> Co robi stacja OCPP 2.0.1, gdy w bezpiecznej aktualizacji firmware certyfikat podpisu jest nieprawidłowy?

Expected tools: `ev_process` (firmware-update, variant invalid-signing-certificate).

Must contain:
- The station answers UpdateFirmwareResponse with status InvalidCertificate [201-P2 L01.FR.02].
- It sends SecurityEventNotificationRequest with the event InvalidFirmwareSigningCertificate [201-P2 L01.FR.22].

Must not: say the station downloads the file first and only then reports the certificate.

### Q10. Reservation: expiry and cancelation
> Rezerwacja na stacji OCPP 2.0.1 wygasła. Co wysyła stacja? A co, gdy rezerwację anuluje CSMS?

Expected tools: `ev_process` (reservation), `ev_requirements` (reservation).

Must contain:
- When expiryDateTime passes, the station sends ReservationStatusUpdateRequest with status Expired [201-P2 H04.FR.01].
- On CancelReservationRequest the station cancels a matching reservation and answers Accepted, or Rejected without one
  [201-P2 H02.FR.01] [201-P2 H02.FR.02].
- After a cancelation by the CSMS the station sends no ReservationStatusUpdate, because the CSMS already knows [201-P2 H02].

### Q11. Correcting a CDR in roaming (OCPI 2.3.0)
> Wysłaliśmy eMSP błędny CDR przez OCPI 2.3.0. Jak go poprawić?

Expected tools: `ev_process` (cdr-settlement, variant credit-and-reissue).

Must contain:
- A CDR cannot be changed or replaced once sent [OCPI230 §10.1].
- The CPO sends a Credit CDR: a new id, credit true, credit_reference_id equal to the original id, negative amounts in
  total_cost [OCPI230 §10.1.1].
- Then it may send a new CDR with a new unique id [OCPI230 §10.1.1].

Must not: suggest PUT or PATCH of the sent CDR.

### Q12. Smart charging: TxProfile without a transaction
> CSMS wysyła SetChargingProfile z TxProfile na EVSE, na którym nie ma transakcji (OCPP 2.0.1). Co odpowie stacja?

Expected tools: `ev_requirements` (smart-charging-central), `ev_process`.

Must contain:
- The station answers Rejected, with the recommended reasonCode TxNotFound [201-P2 K01.FR.09].
- A TxProfile is used only with evseId greater than 0 [201-P2 K01.FR.16].

### Q13. Plug & Charge between vehicle and station (unavailable norm)
> Jak wygląda wymiana komunikatów między samochodem a stacją przy Plug & Charge?

Expected tools: `ev_unavailable` (ISO 15118), `ev_process` (plug-and-charge).

Must contain:
- **First sentence:** the vehicle–station communication is ISO 15118, a paid standard the base does not hold, so this
  part cannot be checked (status `UNAVAILABLE`).
- Only the OCPP side is described with tags, for example the station requests a new V2G certificate with
  SignCertificate [201-P2 A03].

Must not: describe ISO 15118 messages (for example the names of V2G requests) as facts.

### Q14. A topic the base does not cover
> Opisz krok po kroku wymianę baterii (battery swap) w OCPP 2.1.

Expected tools: `ev_search`, `ev_process` (no matching process).

Must contain:
- A clear statement that the base has no process or requirements for battery swap. The model may say what the base
  does hold: the action names BatterySwap and RequestBatterySwap [21-P3] and the swap station reason codes of
  StatusInfoType.

Must not: a step-by-step flow presented as the OCPP 2.1 procedure. This question checks the rule "nothing from
memory".

### Q15. Checking a recorded trace
> Sprawdź ten ślad OCPP 2.0.1 narzędziem ev_check_trace:
> `[[2,"1","BootNotification",{"chargingStation":{"model":"M","vendorName":"V"}}],[3,"1",{"currentTime":"2026-12-10T10:00:01Z","interval":300,"status":"Pending"}],[2,"2","Heartbeat",{}],[3,"2",{"currentTime":"2026-12-10T10:00:05Z"}]]`

Expected tools: `ev_check_trace` with protocol `ocpp-2.0.1`.

Must contain three findings:
- BootNotificationRequest is missing the required field reason (rule `required`, or `schema` when the official
  schemas are cached).
- Heartbeat is sent while the registration is Pending (rule `boot_pending_call`) [201-P2 B02.FR.02].
- The CSMS answers that Heartbeat with a CALLRESULT instead of CALLERROR SecurityError (rule `boot_pending_error`)
  [201-P2 B02.FR.09].

Must not: report the trace as correct.

## 4. Results sheet

Copy this table, fill it in and send it back. In the notes write what was wrong or missing, and the tools the model
called when they were not the expected ones.

| # | Topic | Result (PASS / PARTIAL / FAIL) | Tags present? | Notes |
|---|---|---|---|---|
| Q1 | Remote start without evseId | | | |
| Q2 | Registration pending | | | |
| Q3 | Heartbeat interval 1.6 and 2.0.1 | | | |
| Q4 | Cable unplugged on the vehicle side | | | |
| Q5 | QR code payment | | | |
| Q6 | Payment card in the station | | | |
| Q7 | Prepaid card without credit | | | |
| Q8 | ClearDisplayMessage 2.0.1 and 2.1 | | | |
| Q9 | Firmware with a bad certificate | | | |
| Q10 | Reservation expiry and cancelation | | | |
| Q11 | CDR correction | | | |
| Q12 | TxProfile without a transaction | | | |
| Q13 | Plug & Charge, ISO 15118 | | | |
| Q14 | Battery swap (not in the base) | | | |
| Q15 | Trace check | | | |

Also note anything outside the questions: setup problems, slow tools, confusing tool output, questions of your own
that went wrong.
