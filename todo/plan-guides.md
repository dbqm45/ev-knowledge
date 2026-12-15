# Plan: guides in plain language

Status: deferred to the end of the project (owner decision, 2026-12-15). Start only on the owner's go-ahead, after the UX
v4 stages (`todo/plan-ux-v4.md`) and the answer quality plan (`todo/plan-answer-quality.md`).

Inspiration for the form only: OCPP.md (<https://github.com/alexeimoisseev/ocpp.md>), a reference for AI agents with
topic deep-dives, answers to "what is the difference" questions and markers where the specification is silent or the
behaviour is vendor-dependent. Its texts are not copied and are not sources; facts come only from the documents in
`sources/*.yaml`, as everywhere in the base (CLAUDE.md, "Zasada źródeł").

## Idea

A layer that explains a topic in plain language on top of the records the base already has (processes with steps and
variants, actions, messages, requirements, variables, version comparisons). The records stay the source of truth; a
guide links them and tells the story in order.

## G1. Topic guides

- A new knowledge kind `knowledge/guides/` (schema, checks, import to the database, MCP tool, site view), wired like the
  other kinds.
- Short connective text in English that walks through a topic and links the existing records. Every sentence with a
  fact carries a `[ID §section]` tag; a recommendation is marked **Wniosek**; what the source does not specify is said
  plainly. A guide that depends on an unavailable standard says so in its first sentence.
- Checked like the rest of the base: `ev_check` for the tags, `tools/ev_answer.py` rules for untagged normative
  sentences.
- Pilot: one guide first (station start-up with BootNotification, or offline transactions), then a decision whether the
  form works.

## G2. "Decisions on your side"

- Collect the sentences where a source does not specify something (the same wording `tools/ev_answer.py` recognises as
  "not specified") and list them on the process or guide page: here the specification is silent, here you decide.
- Each item links the record and the source section that is silent, so the list is evidence, not opinion.

## G3. "What is the difference" cards

- Short comparisons of two related things (two statuses, two messages, two versions of one message), built only from
  facts the base holds, each with its tag. Start from the existing version comparisons.

## G4. One sentence first

- On a message or action page, above the details: what it is for and when it is sent, in one sentence with its tag.

## G5. Examples of messages

- Only examples that appear in the OCA documents or follow directly from the schema. No invented values ("do not invent
  parameters", F4-09).

## Costs and limits

- Content work: every guide needs checking against the sources, so it is slower than a UI stage.
- New text is English (language rule, 2026-12-04); most existing knowledge stays Polish until the translation stages
  E2 to E6.
- Covers OCPI, regulations and unavailable standards too, not only OCPP.
