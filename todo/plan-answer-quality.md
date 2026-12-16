# Plan: answer quality (feedback, escalation, retrieval)

Status: proposed, 2026-12-15. To start after the UX v4 stages (`todo/plan-ux-v4.md`), each item on the owner's go-ahead.

Ideas taken from two ByteByteGo issues the owner pointed to: "8 chunking strategies for RAG-based agents"
(<https://blog.bytebytego.com/p/ep229-8-chunking-strategies-for-rag>) and "How Uber built Genie"
(<https://blog.bytebytego.com/p/how-uber-built-a-genie-to-answer-051>). They are hints for engineering choices, not
sources of facts for `knowledge/`, `skills/` or `taxonomy/`.

## What the base already has

- Answers with sources: `[ID §section]` tags, `ev_check` checks that the document and section exist, `tools/ev_answer.py`
  rejects a normative sentence without a tag.
- "I don't know" instead of a guess: status `UNAVAILABLE`, the unavailable document named in the first sentence.
- Restricted knowledge: confidential sources only through the verdict of `tools/ev_kb_poufne.py`.
- Preparing knowledge apart from answering: Git is the source of truth, the database is a derived index.
- Every tool result carries `trace_id` and `knowledge_version` (`tools/ev_envelope.py`).
- Retrieval split into units by headings (Markdown) and by records (YAML), each with its file title or heading
  (`tools/ev_kb.py`, `blocks` and `yaml_blocks`); the retrieval benchmark F4-04 (`evals/retrieval/questions.yaml`).

## Q1. Feedback on answers (free, no model)

- A way to rate an answer: Resolved, Helpful (partly), Not helpful (wrong or off the question), Not relevant (outside
  what the base can answer).
- Stored with the `trace_id`, the `knowledge_version`, the question, the documents returned and an optional comment.
  The knowledge version matters: a later change to a file must not be mixed into the rating of an older answer.
- Where: an MCP tool (`ev_feedback`) and buttons in the web view of an answer; the runtime store of the database.
- Use: a list of "Not helpful" questions for a person to review; reviewed questions join
  `evals/retrieval/questions.yaml`, so the benchmark grows from real questions.
- Done when: a rating is stored and listed per knowledge version, with tests; no personal data beyond what the
  policy (`tools/ev_policy.py`) allows.

## Q2. A path to a person

- When an answer is `UNAVAILABLE`, `UNKNOWN_DOCUMENT` or rated Not helpful, the question can be handed over as an open
  question for an expert, with the trace id and what the base returned.
- Depends on D-07 (who the experts are, `docs/adr/0012-open-owner-decisions.md`). Until then: a list of open questions
  that the owner reviews.

## Q3. Hierarchical retrieval units (free, measured)

- Search smaller units (paragraphs, list items) and return the parent section with its source tags, so one matching
  sentence is not lost in a long section and no fact is separated from its tag.
- A fourth arm in the F4-04 benchmark next to the file arm, full-text search and (later) vectors. Adopt only if recall@5
  and MRR improve on the same questions.
- Not adopted: fixed-size and recursive splitting (they cut sections and separate facts from tags); LLM rewriting into
  propositions (the model would restate facts and could move or drop tags; paid); agentic choice of method per file
  (two uniform formats). Semantic and late chunking only with vectors, after ADR 0011.

## Q4. Model as a judge (paid, needs D-10)

- Answer check: does the cited section support the sentence? `tools/ev_answer.py` checks only that a tag is there.
  Only for documents whose text the base holds locally; never for unavailable standards.
- Clarity check of `knowledge/` and `skills/` files: missing prerequisites, unclear steps, with suggestions for a
  person. It judges the writing, never the facts; facts are checked against the sources.
- Like `tools/skill_eval.py`: `--dry-run` first, then a run only with the owner's consent.

## Q5. Two answer modes: developer and business (added 2026-12-16)

- The same question can be answered in one of two modes, chosen by the person asking (a switch in the chat and a
  parameter of the answer tool):
  - **Technical (developer):** messages and fields, error codes, requirement ids, sequences, impact on code and tests.
  - **Business:** plain language without field names: what it means for the driver, operations and billing, the risk,
    and what has to be decided.
- The mode changes only how the answer is told, never the facts. Both modes keep the source rule: every fact has a tag
  `[ID §section]`, a recommendation is marked as a conclusion, and an answer that depends on an unavailable standard
  says so in its first sentence.
- The business mode must not drop a source tag to read more smoothly: tags may move to the end of a sentence or to a
  list of sources under the answer, but each fact keeps one.
- Done when: both modes are covered by retrieval and answer tests on the same questions (same tags in both), and the
  chat in the application (open decision on model access) offers the switch.
