# Plan: charging site equipment and site configurations

Goal: the knowledge base describes every piece of equipment that can be on a charging site (station, EVSE, connector,
payment terminal, metering, protection, cooling, grid side, storage) and the typical site configurations. The
application and the interactive presentation (isometric view of the processes) draw only equipment that has an entry
here, so every element in the picture can show where it comes from.

Opened 2026-12-12 at the owner's request, after the first presentation prototype. Gap register entry: G-059 in
`todo/plan-gaps.md`.

Rules (from `CLAUDE.md`): nothing from model memory; every fact has a tag checked in the document text; grouping and
recommendations are marked **Conclusion**; what the sources do not define is written as such; paid or blocked documents
go to `sources/niedostepne.yaml` and are never cited.

## What the registered sources already give us

Checked in the cached text on 2026-12-12.

- **Physical components of the OCPP Device Model:** 55 standardized components in `[201-APP §3.2]`, from
  `AccessBarrier` `[201-APP §3.2.1]` to `VehicleIdSensor` `[201-APP §3.2.55]`. The OCPP 2.1 appendices list the same
  55 names `[21-APP §3.2]`. 17 of them have a row in the hardware card
  `skills/ev-evse-hardware-expert/references/karta-urzadzenia.md`: station, EVSE, connector, controller, data link,
  electrical feed, fiscal metering, token reader, AC/DC converter, liquid cooling, plug retention lock, cable breakaway
  sensor, RCD and recloser, overcurrent protection, ground isolation protection and CP PWM controller. The other 38
  components are not described anywhere in the knowledge base yet.
- **Site topologies:** OCPP 2.0.1 part 1 chapter 8 describes the station configurations seen by the CSMS. These are a
  station directly connected `[201-P1 §8.1]`, several stations through a local proxy `[201-P1 §8.2]` or a local
  controller `[201-P1 §8.3]`, non-OCPP stations through an OCPP local controller `[201-P1 §8.4]`, DSO control signals
  to the CSMS `[201-P1 §8.5]` and parallel control by CSMS and EMS `[201-P1 §8.6]`. EVSE and connector numbering is in
  `[201-P1 §7.1]` and `[201-P1 §7.2]`. The knowledge base uses only the local controller part (process
  `smart-charging-local-external`).
- **Payment terminal:**
  - OCPP 2.1 has use cases for a locally connected payment terminal. These are `[21-P2 C18]` (authorization),
    `[21-P2 C19]` and `[21-P2 C20]` (cancellation before and after the start of a transaction) and `[21-P2 C21]`
    (settlement at the end of a transaction). There is also prepaid card authorization `[21-P2 C17]`, plus the
    controllers `WebPaymentsCtrlr` `[21-APP §3.1.13]` and `TariffCostCtrlr` `[21-APP §3.1.18]`. None of these are
    modelled yet.
  - The roaming side (OCPI 2.3.0 Terminals) is modelled in the process `payment-terminal` `[OCPI230 §16.2]`.
- **Data model hierarchy:** Charging Station → EVSE → Connector in OCPP, and Location → EVSE → Connector in OCPI. The
  hierarchy is described in `skills/ev-cpms-architect/SKILL.md`. Connector types and power are in
  `skills/ev-evse-hardware-expert/references/zlacza-i-moc.md`.

## What no registered source covers

- **Power cabinet and dispenser (split DC system).** The words "dispenser", "power cabinet", "power unit" and
  "satellite" do not occur in any cached OCA document (OCPP 1.6, 2.0.1, 2.1 parts and appendices, searched
  2026-12-12). OCPI 2.3.0, OICP 2.3 and AFIR were checked later (S4, 2026-12-12) with the same result.
  - Candidate sources, to be checked (hints, not facts):
    - IEC 61851-23 (DC charging station; probably a paid standard),
    - AFIR definitions of recharging point, station and pool (`sources/eu-afir.yaml`; checked in S4),
    - OCPI 2.3.0 Locations.
  - Until a source is found, the presentation must not present the split system as described by a standard.
  - **Conclusion** (to verify against the sources): in OCPP terms a power cabinet with several dispensers can be one
    Charging Station with several EVSEs. Its shared converter would then be the `AcDcConverter` component
    `[201-APP §3.2.2]`.
- **Grid side of the site:** transformer, main switchboard, grid connection point and their ratings. OCPP gives only
  the station view (`ElectricalFeed` `[201-APP §3.2.24]`, `UpstreamProtectionTrigger` `[201-APP §3.2.53]`, DSO
  signals `[201-P1 §8.5]`). Candidate sources: national grid codes and connection rules (not registered), and
  IEC 60364-7-722 (paid, already named in the hardware card as unavailable).
- **Local generation and storage:** `LocalEnergyStorage` `[201-APP §3.2.40]` exists as a component. PV and battery
  devices behind an EMS are partly covered by the field device registries (`sources/sunspec.yaml`,
  `sources/modbus.yaml`, `sources/urzadzenia-polowe.yaml`); their link to the site picture is not modelled.

## Work packages

- [x] **S1. Equipment catalogue.** New kind `knowledge/equipment/<id>.yaml`, a model decision similar to the data
  types in G-015.
  - Done 2026-12-12: 55 files, one per physical component, each citing `[201-APP §3.2.N]` and `[21-APP §3.2.N]` (the
    section numbers and the typical variable names are the same in both appendices). As built, the name field is
    `title`, the variable names are in `device_model_variables`, and `variables` links to described files of
    `knowledge/variables/`. Validated by `knowledge_check.py`, served by `ev_kb.py equipment` and the MCP tool
    `ev_equipment`, stored as `equipment` records (migration 0019), tested in `tests/test_site_equipment.py`.
  - The categories are `station`, `evse-connector`, `power`, `metering`, `protection`, `user-interface`,
    `cooling-environment`, `tamper`, `site-parking`, `general`. **Conclusion:** this grouping is editorial; OCPP does
    not group the components. A payment terminal is not a physical component of the appendix, so it has no entry (S3).
  - Fields: `id`, `name`, `category`, `ocpp_component`, `description`, `variables`, `sources`, `not_specified`,
    `unavailable`.
  - Supporting work: schema check in `knowledge_check.py`, a database migration and an `ev_kb` command.
  - First batch: the 55 Device Model components from `[201-APP §3.2]` with their standardized variables. Compare each
    description with `[21-APP §3.2]`. The 2.0.1 appendices mark some components as updated in a later version, e.g.
    `ConnectedEV` `[201-APP §3.2.13]` and `LocalEnergyStorage` `[201-APP §3.2.40]`.
  - Category grouping (station, EVSE and connector, user interface and payment, metering, protection and safety,
    cooling and environment, site and parking) is editorial: mark it as **Conclusion**.
- [x] **S2. Site configurations.** New kind `knowledge/site-configurations/<id>.yaml` from `[201-P1 §8.1]` to
  `[201-P1 §8.6]`, plus EVSE and connector numbering `[201-P1 §7.1]` and `[201-P1 §7.2]`.
  - Each configuration lists its equipment (S1), its actors and the processes that apply.
  - The OCPP 2.1 part 1 is not in the registry yet (G-005).
  - Done 2026-12-12: 9 files. Six topologies (`direct-to-csms`, `local-proxy`, `local-controller`,
    `non-ocpp-via-local-controller`, `dso-signals-to-csms`, `csms-and-ems-parallel`), `multi-evse-station` (numbering
    and electrical feeds `[201-APP §3.2.24]`), and two OCPP 2.1 payment setups, `integrated-payment-terminal`
    `[21-P2 C18]` and `stand-alone-payment-kiosk` `[21-P2 C24]`. Elements outside the catalogue (local proxy, EMS,
    payment terminal) are named in `other_elements`. Served by `ev_kb.py site` and the MCP tool
    `ev_site_configuration`, stored as `site_configuration` records linked to equipment and processes (migration 0019).
- [x] **S3. Payment terminal in OCPP 2.1.** New process for the locally connected payment terminal (`[21-P2 C17]` to
  `[21-P2 C21]`) with requirements, messages and the `WebPaymentsCtrlr` and `TariffCostCtrlr` variables.
  - Link it to the OCPI process `payment-terminal`.
  - Ad hoc payment rules stay blocked on AFIR (G-004).
  - Done 2026-12-12: process `payment-terminal-ocpp` (C18 to C23, ten variants: authorization by the PSP only or by
    the CSMS, refusal, VAT number check, incremental authorization, settlement through the terminal or by the CSMS,
    failed settlement, cancellation before and after the start), requirements topic `payment-terminal-ocpp` (13
    requirements, all covered by the process), messages `NotifySettlement` and `VatNumberValidation` with responses,
    the enumeration `PaymentStatusEnumType`, and ten `PaymentCtrlr` variables from `[21-P2 Variables §2.4.1]`. The site
    configuration `integrated-payment-terminal` and the OCPI process `payment-terminal` link to it.
  - Not in this package: C17 (prepaid card, no terminal), C24 (stand-alone kiosk, described as a site configuration
    only), C25 (QR code with `WebPaymentsCtrlr`), and the `TariffCostCtrlr` variables of the default tariff (I07).
- [x] **S4. Split DC system.** Search OCPI 2.3.0, OICP and the registered EU acts for a definition of a dispenser or
  power cabinet.
  - Add paid standards to `sources/niedostepne.yaml` with the skills and files that need them.
  - Until then, the equipment catalogue gets no power cabinet entry. The picture may show one only with the label
    "illustrative, no source".
  - Done 2026-12-12. Searched the registered texts of OCPI 2.3.0, OICP 2.3 (CPO data types and services) and AFIR
    (all downloaded with matching SHA-256 and indexed) besides the OCA documents: none defines a power cabinet or a
    dispenser for charging; AFIR uses "dispenser" only for hydrogen. What the sources do give: an EVSE / recharging
    point serves one vehicle at a time (`[OCPI230 §2.2]`, `[AFIR art. 2 pkt 48]`), AFIR power output exists per point,
    station and pool (`[AFIR art. 2 pkt 44]`), and OCPP internal load balancing lets the EVSEs of one station share a
    fixed limit (`[201-P2 K04]`). This is the new site configuration `shared-power-station`; the power cabinet itself
    stays without a catalogue entry.
  - IEC 61851-23 is recorded in `sources/niedostepne.yaml` as blocked (webstore.iec.ch refused by the proxy, edition
    and price not checked); no registered document refers to it. Buying it stays an owner decision (below).
- [ ] **S5. Grid side and site energy.** Register the sources for the grid connection, main switchboard, site
  metering, PV and storage, or record them as unavailable.
  - Map the `ElectricalFeed`, `LocalEnergyStorage`, `FiscalMetering` and `ControlMetering` components to them.
- [ ] **S6. Illustration library.** Move the isometric generator into `tools/` with tests.
  - The drawing kit: station, EVSE, connector, dispenser, cabinet, transformer, kiosk, storage, vehicle, person.
  - Each drawn object takes its id from S1, and the presentation opens its catalogue entry on click.
  - Objects without an entry are drawn with the "illustrative" label.
  - Variants to draw:
    - individual supply per charger,
    - shared supply with all-in-one chargers,
    - local controller with several stations,
    - power cabinet with dispensers (after S4),
    - site with EMS, PV and storage.
- [ ] **S7. Application and presentation.** Add the equipment layer and the configuration switch to the presentation.
  Serve it from `tools/ev_web.py` and keep `skill_check.py` and the tests green.

## Decisions for the owner

- Whether to buy or request IEC 61851-23 or other paid standards for the split DC system (current decision of
  2026-12-03: no purchase of paid standards).
- AFIR text still has to be delivered by hand (G-004); the site definitions and ad hoc payment depend on it.
- Whether to register OCPP 2.1 part 1 (G-005) for the 2.1 topology chapter.
