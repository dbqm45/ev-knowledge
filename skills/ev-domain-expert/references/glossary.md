# Glossary: terms that mean the same thing

Each entry names one system or role, lists the names the sources use for it and says which name to write where.
Every fact carries a tag checked in the source text. Sentences marked **Wniosek** are this project's recommendation,
not a rule from a source.

## Contents
1. CSMS, CPMS and Central System
2. CSO and CPO

## 1. CSMS, CPMS and Central System
The back office that manages charging stations has three names in the sources, one per OCPP generation, and AFIR adds a descriptive one.

| Name | Where | Definition in the source | Tag |
|---|---|---|---|
| Central System | OCPP 1.6 | "Charge Point Management System: the central system that manages Charge Points and has the information for authorizing users for using its Charge Points." | `[16 §2.2]` |
| Charging Station Management System (CSMS) | OCPP 2.0.1 | "manages Charging Stations and has the information for authorizing Users for using its Charging Stations." | `[201-P0 §1.2.1]` `[201-P0 §1.2.2]` |
| Charging Station Management System (CSMS) | OCPP 2.1 | the same term and abbreviation as 2.0.1 | `[21-P0 §1.2.1]` `[21-P0 §1.2.2]` |
| recharging point management system | AFIR | used without a definition, in the title of the back-end communication specifications | `[AFIR Annex II pkt 2.2]` |
| CSMS | OCPI 2.3.0 | used without a definition, only in the Payments module | `[OCPI230 §16.2]` `[OCPI230 §16.6.1]` |

- OCPP 2.0.1 calls this system "a backoffice, in OCPP the Charging Station Management System" `[201-P1 §1.1]`.
- OCPP 1.6 names the term "Central System" and spells it out as "Charge Point Management System". The 1.6 text does not
  use the abbreviation CPMS `[16 §2.2]`.
- The definitions in 1.6 and 2.0.1 say the same thing; the managed object was renamed from Charge Point to Charging
  Station `[16 §2.2]` `[201-P0 §1.2.1]`.
- The old name survives in at least one sentence of OCPP 2.0.1: "the Central System SHALL assume them to be readonly and
  set to true" `[201-P1 §4.2]`. It refers to the same system.
- OCPI 2.3.0 uses CSMS only in the Payments module: the terminal assignment flow shows a separate "CSMS" next to the
  "CPO system" `[OCPI230 §16.2]`, and `customer_reference` of a terminal "will be used to link the terminal to a CSMS"
  `[OCPI230 §16.6.1]`. Elsewhere OCPI names market roles (CPO, eMSP), not the management system.
- The texts of OICP 2.3 (CPO data types and services), AFIR and OCPP 1.6 contain neither the abbreviation CSMS nor
  CPMS. No checked source uses the abbreviation CPMS.

**Wniosek:** CSMS, CPMS and Central System are one system. Write CSMS in facts about OCPP 2.x messages and processes,
so the term matches the tag. Write Central System only when quoting OCPP 1.6. CPMS is the common industry name: it fits
architecture and product text (the skill `ev-cpms-architect`, domain D05 "CPMS / CSMS") and is a search word, but none of
the sources checked above uses that abbreviation.

## 2. CSO and CPO
- OCPP 2.0.1 defines "CSO: Charging Station Operator, equivalent to Charge Point Operator (CPO)"
  `[201-P2 General §2.3]`.
- The CPO role in OCPI and AFIR, and who may hold it: `references/identyfikatory-i-role.md`, section 6.

**Wniosek:** in OCPP text the operator is the CSO; in roaming and regulation text it is the CPO. Both name the same
role.
