# Plan: English everywhere

Decision (owner, 2026-12-03): the application and all knowledge are English only; no language switch.

Rule from 2026-12-04 (owner): **all new work is written in English from now on** (UI, content, messages, docs, tests, comments); recorded in `CLAUDE.md`. Translating the existing Polish content (E2 to E6 below) stays deferred.

Status (2026-12-04): E1 is done and merged. E2 to E6 are deferred to the end of the project by the owner's decision and are listed in `docs/DO-ZROBIENIA.md`. Estimate: about 15 to 20 hours of work (E2 1 h, E3 3 to 4 h, E4 1.5 to 2 h, E5 8 to 11 h, E6 2 to 3 h); shorter with parallel agents (needs the owner's go-ahead).

Sizes of what is still Polish: skills 70 files / 950 KB, knowledge 166 files / 320 KB, docs 41 files / 155 KB, sources registry notes 85 KB, evals 54 files / 187 KB, tests and tools (messages, comments) 550 KB, taxonomy 55 KB, CLAUDE.md. Translation must not change facts: every tag `[ID §section]`, number, identifier and enum value stays as it is, and the gates (`skill_check`, `ev_kb check`, `schema_check`) must stay green after each stage.

## Stage E1: application interface (done in this change)
- [x] Remove the PL/EN switch, `localStorage` language, `.t-en`/`.t-pl` spans; `L()` returns English only; interface labels and the English metadata layer (`i18n/en/`) are shown.
- [x] Tests: page is English only; docs/UZYCIE.md updated.
- Still Polish on the page after E1: the body text of skills, processes, actions, messages, requirements and source notes (translated in E4 to E6).

## Stage E2: tool output and status words
- [x] Status words of the tools (done 2026-12-04): `NIEDOSTEPNE` is `UNAVAILABLE`, `NIEZNANY_DOKUMENT` is `UNKNOWN_DOCUMENT`, `BRAK_TEKSTU` is `NO_TEXT`, `NIE_ZNALEZIONO` is `SECTION_NOT_FOUND`, `SPOZA_REJESTRU` is `NOT_IN_REGISTRY`, `WYSTEPUJE` and `NIE_WYSTEPUJE` are `PRESENT` and `ABSENT`. `ev_cite` reports the cause in `reason`; the response envelope owns `status`. No tool accepts the old words.
- [ ] `tools/ev_kb.py`, `ev_kb_model.py`, `ev_kb_mcp.py`, `ev_profile.py`, `ev_web.py`, `knowledge_check.py`, `schema_check.py`, `skill_check.py`, `render_*.py`: user-facing messages, notices and errors in English (e.g. `NIEDOSTEPNE` becomes `UNAVAILABLE`, `BRAK_TEKSTU` becomes `NO_TEXT`, `NIEZNANY_DOKUMENT` becomes `UNKNOWN_DOCUMENT`); MCP instructions and tool descriptions in English.
- [ ] Tests updated; `docs/EV-KB.md` and `docs/EV-KB-MCP.md` status tables updated.
- [ ] Decide whether to keep reading old Polish status names (no: the knowledge base has no stored statuses).

## Stage E3: knowledge model (`knowledge/`)
- [ ] Processes, actions, messages, requirements, variables: translate text fields (`title`, `summary`, `description`, `trigger`, `expected_behaviour`, `not_specified`, notes, `check_hint`, requirement `text`); keys, ids, tags, enums unchanged.
- [ ] `schema_check.py` literal pattern: replace Polish connecting words (`równym`, `z wartością`, …) with English ones.
- [ ] Split by folder into several PRs: messages, requirements, processes and actions, variables.

## Stage E4: registries and taxonomy
- [ ] `sources/*.yaml` notes and licence texts, `sources/niedostepne.yaml` (rename to `unavailable.yaml` with ids kept), `sources/poufne/` notes.
- [ ] `taxonomy/taxonomy.yaml`: names, descriptions and topics become the English text; remove `name_en` and `i18n/en/taxonomy.yaml`.
- [ ] Merge `i18n/en/*.yaml` into the primary files and delete `i18n/` and the second argument of `L()`.

## Stage E5: skills
- [ ] Translate the 14 skills (SKILL.md and references) one skill per PR; `description` starts with `Use`, `metadata.katalog` contains `Not for`, section headings `## Procedure`, `## Example`, `## Pitfalls`, `## Sources`, paragraphs `**Source rule.**`, `**Unavailable sources.**`, `**Citing in the answer.**`.
- [ ] Update `tools/skill_check.py` structure rules and `docs/SKILLS-WORKFLOW.md` to the English headings; routing (`ev_kb route`) keywords and stemming for English.
- [ ] `evals/skill_evals/*.json` scenarios and prompts in English; `evals/` gate files regenerated (paid evaluation only with owner's consent and `--dry-run`).

## Stage E6: documentation and project rules
- [ ] `docs/*.md`, `integrations/`, `README.md`, `deploy/` comments, `site.cmd` and launcher messages in English.
- [ ] `CLAUDE.md` (project rules for agents): translate after the owner confirms the wording, because it is the owner's instruction file.
- [ ] `todo/` planning files may stay as they are (history) or be translated last.

## Order and cost
E1 and E2 are small. E3 to E5 are mostly translation (about 1.5 MB of text) and are best split into PRs of one folder or one skill each. Parallel translation by several agents is possible but needs the owner's explicit go-ahead.