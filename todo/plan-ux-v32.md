# Plan: implement the UX v3.2 design (modern layout)

Goal: the knowledge site (`tools/render_site.py`, served by `tools/ev_web.py` and opened as one file by
`tools/open_site.py`) gets the structure of the UX v3.1 proposal and the look of the v3.2 canvas. Nothing in the
knowledge base changes; this is a change of the page only.

Opened 2026-12-13 at the owner's request. Nothing from this plan is implemented yet.

## Design sources

- Canvas "EV Intelligence — UX v3.2, nowoczesny layout" (16 boards): the look. Board `Main` lists the tokens and the
  five rules (cards instead of lines, one typeface, blue only for actions, a photo only on Explore, pill-shaped
  controls).
- Canvas "EV Intelligence — UX v3.1, propozycje zmian" (19 boards): the behaviour. Board `Main` is the audit with 13
  findings, `IA` the four spaces, `AllScreens` maps every current screen to a space and a board.
- Canvas "EV Intelligence — wspólny design v3": the earlier visual design, kept only for the isometric drawings.

## Where the page stands today

- One generator, `tools/render_site.py` (about 3,400 lines): the CSS is the `CSS` string, the views are `view_*`
  functions, the shell is `_page()`, the navigation is `RAIL_ITEMS` / `RAIL` (12 views and a "Browse" panel with the
  taxonomy tree) and `BNAV` on phones.
- Theme "redesign stage 2": light by default, a dark theme under `html[data-theme="dark"]`, accent teal `#0f766e`,
  font stack `Inter, Figtree, system-ui` with no web font loaded.
- Two delivery modes: the static page (every view an embedded `<template>`) and the server shell
  (`render_parts()`, views loaded from `/site/views/<id>`, `DYNAMIC_VIEWS` rendered per request from the database).
- Explore (`view_explore`) already computes its numbers from the data; `tests/test_site_values_from_data.py` guards
  that rule.
- Tests that read the markup: `tests/test_render_site.py` (41 tests), `tests/test_ev_web.py`,
  `tests/test_site_equipment.py`, `tests/test_site_values_from_data.py`. They look for classes such as `tree`,
  `tree-panel`, `topbar`, `stat`, `card` and for `data-theme`.

## Rules for every stage

- Values on the page come from the data, never from a board. The boards use real counts from 2026-12-13; the code
  computes them. Where a target is missing (a card, a process), the element is hidden, not faked.
- View ids and URLs (`#proces--…`, `#akcja--…`, `#komunikat--…`) stay as they are, so links from skills, MCP answers
  and bookmarks keep working. New spaces are a grouping in the navigation, not new routes.
- Protocol badge colours stay as they are (owner decision).
- Both modes work after each stage: static file and server shell, with and without `EV_DB_URL`.
- UI text is English; Polish content keeps its `PL` marker.
- One stage = one pull request with screenshots at 1440 px and 390 px next to the matching board. Gates:
  `python3 -m unittest discover tests`, `python3 tools/skill_check.py`, a render of both modes.

## Decisions for the owner before stage U1

| # | Question | Options | Proposal |
|---|----------|---------|----------|
| D1 | Accent colour | keep teal `#0f766e`; blue `#0A4F9E` from the canvases | blue, as on all v3 boards |
| D2 | Typeface | system stack as today; Instrument Sans served with the page | Instrument Sans, self-hosted (OFL), latin and latin-ext only |
| D3 | Explore photo | AI-generated image from the canvas; own photo; no photo | the canvas image, with its origin recorded (U3) |
| D4 | Navigation | 12-item rail as today; four spaces with a context panel (v3.1) | four spaces |
| D5 | Dark theme | derive from the new tokens in U1; drop it | derive in U1 |
| D6 | Order | look first (U1 to U3), behaviour after; or one space at a time | look first: visible result early, small diffs |

The owner accepted the proposals D1 to D6 on 2026-12-13.

## Progress

- **U1 done (2026-12-13).** New values of the variables in `CSS` (light and dark), the variables `--on-bg` and
  `--on-fg` for the filled current item, Instrument Sans in `tools/fonts/` (latin and latin-ext, variable weight,
  `OFL.txt`) embedded as `@font-face` by `font_css()`, and one block of overrides at the end of `CSS` for the card
  layout. No markup changed. The static page grows by about 58 kB. Contrast of `--muted` is 5.1:1 on the canvas and
  5.6:1 on a card (dark theme: 6.5 and 6.0). Left for later stages: the orange highlight of the site pictures and of
  Present mode (`#f28c00`) changes with U11, the hero grid texture with U3.

- **U2 done (2026-12-13).** The rail holds the four spaces with their names and a "Sections" button; every view id
  belongs to a space (`SPACES`, `SPACE_VIEWS`, `SPACE_PREFIXES`, `space_of()`), and the space follows the URL hash.
  The former tree panel (`#tree-panel`) is the context panel: one group per space with counts from the data. Reference
  lists processes, actions, requirements, actors, site configurations, step by step and the protocols; Knowledge holds
  the overview, coverage map, graph, sources, unavailable standards and the taxonomy and skills trees; Workspace the four
  server views. From 1100 px the panel is docked next to the content (hidden on Explore, which keeps the full width), and
  the reader can hide it (`ev-ctx` in local storage); narrower screens open it over the content. The bottom bar on
  phones has the same four spaces and "Sections". The breadcrumb starts with the space. Not done here: a Settings item
  (there is no settings view to open; the theme stays in the top bar), a Messages list (no such view exists yet) and
  "Step by step" as the Present button of a process (U8).

- **U3 done (2026-12-13).** Explore follows board `Explore`: the hero card with the heading, the search, the example
  queries and the photo on the right, faded to the left. The photo is `tools/site/explore-hero-768.webp` (embedded in
  both modes) and `-1536.webp` (served by the server at `/site/img/`, added by the script as `srcset`); its origin is in
  `tools/site/explore-hero.md`. Three hotspots (`HERO_SPOTS`, `hero_spots()`) take their labels from the cards: the
  TransactionEvent fields, the OCPP 2.0.1 message of `unlock-connector` and the process `ac-charging-rfid`; a missing
  target is not drawn, and phones get them as a list under the photo. Below: four stat tiles, four tasks (only to
  views that exist), "Recently verified" from `last_verified` of the cards, and "Continue" (local storage `ev-recent`,
  five pages, with a Clear button). The process grid and the domain tiles left Explore (they are in Reference and
  Knowledge); "By protocol", "By role" and the action categories stay. Fixed on the way: the server CSP now allows
  `font-src data:` (the U1 font did not load there) and `img-src 'self'`; `deploy/Dockerfile` copies `tools/fonts/` and
  `tools/site/`; `.gitignore` ignores only the root `/site/`; leaving a docked page for Explore closes the panel (U2).
  Not done here: "Your stack" in the eyebrow and the tiles (U4), "Compare versions" and "Check an implementation"
  as tasks (U7, U9).

- **U4 done (2026-12-13).** "Your stack" sits in the top bar (`lens_html()`): a popover with the protocol versions of
  the base, grouped by family, each with its counts of processes and messages from the data. The choice is kept in
  local storage (`ev-stack`) and in the link (`?stack=ocpp-2.0.1,ocpi-2.3.0`); no choice means all versions. Lists
  mark their items with `data-protos` inside a `data-lens` container: the process cards, the action list (categories
  with no visible action are hidden) and the version cards of an action page. A bar over the list says how many items
  it hides and in which versions, with "Show all"; an empty list offers "Show N in …" (board `States`). Search does
  the same with the `p` field of each record (requirements have no protocol and always show). Not done here: the
  choice "Other versions on a page: as tabs, hidden, side by side" from board `Lens` (side by side is the comparison of
  U7), and the stack in the Explore heading.

- **U5 done (2026-12-13).** A command palette (`<dialog id="pal">`) opens from the top search box, Ctrl K and `/`. It
  ranks with the same index and words as the search page (`qgroups`, `qrank`) over processes, actions, messages,
  requirements, sources, skill files and the pages of the context panel, in groups by kind with a "Best match" row. An
  ID typed in full (`unlock-connector`, `ocpp-2.0.1/TransactionEvent`, `201-P2`) is looked up as it stands and wins.
  "Your stack" puts its versions first and says how many results lie outside it, with "Show". Keys: up and down move,
  Enter opens, Tab and Shift+Tab switch the type filter, Esc closes; the last row opens the full search page. An empty
  palette shows the recently viewed pages (`ev-recent`) and the pages. Records carry the same PL mark as the cards
  (`pl` in the data). On phones the palette fills the screen and has a Close button. Not done here: Shift+Enter peek
  (U6).

- **U6 done (2026-12-13).**
  - **Action pages.** The version cards are tabs (`_vtabs()`): the first tab in "Your stack" opens, and tabs in the
    stack say so. The tabs also list the versions of the same protocol families that have no card in this base
    ("no card yet"), a gap in the base and not a claim about the standard. The cards are no longer hidden by the lens
    (U4); the lens only picks the tab.
  - **Message pages.** Links to the same message in the other versions of its family. OCPI commands are not mixed
    with OCPP messages of the same name.
  - **"Connected" panel.** On action pages: the messages of the cards, the requirement topic with the same ID (with its
    counts), the processes that use the messages, and the gaps. On message pages: request and response, actions and
    processes.
  - **Source peek.** A click on any clause tag opens a side sheet (`<dialog id="peek">`) with the registry entry from
    `sources/*.yaml`: file name, title, document date, retrieval date, registry file, package, licence and SHA-256. It
    has "Open document", "Copy citation" and a link to all citations. In a table row or a paragraph it also shows what
    this base says there, marked as a paraphrase.
  - **Amber peek.** A tag outside the registry and the name on an unavailable-standard card open the sheet in amber.
    The unavailable one shows the access, the owner decision on purchase, the topic, the documents that point to it
    and where to get it, from `sources/niedostepne.yaml`.
  - **Opening the peek elsewhere.** A click with a modifier key still opens the source page. The palette opens the peek
    for a source with Shift+Enter. On phones the sheet comes from the bottom.
  - **Not done here.** "Compare 2.0.1 with…" (U7) and "Copy link".

- **U7 done (2026-12-13).**
  - **Comparison pages.** One page per message that has a card in two adjacent versions of its protocol family
    (`compare_pairs()`, `porownaj--<a>--<b>--<name>`). OCPP 1.6 → 2.0.1 → 2.1 and OCPI 2.2.1 → 2.3.0. A pair is left out
    when neither card lists fields.
  - **Counts.** Computed from the cards (`field_diff()`): fields in each version, added, removed, required or type
    changed, notes differ.
  - **The table.** Changed rows come first; "Changes only" hides the rest. When one card is in Polish and the other
    in English, the page says that some note differences may be only translation.
  - **Overview** (`#porownaj`, in Reference). Per pair, the messages whose fields changed, those where only the notes
    differ, those with no differences, and the cards that exist in one version only. A missing card is a gap in this
    base, not a change in the standard.
  - **Message pages.** "Compare with …" next to the version tabs.

- **U8 done (2026-12-13).**
  - **Scenarios tab, three columns.** The scenario list, the diagram of the chosen scenario, and the step inspector.
    The columns follow the width of the page (container query). On a narrower page the list sits above the diagram
    and the inspector stays to the right. On a phone everything is in one column.
  - **Groups and filter.** A process with six or more scenarios gets a filter. Its list is grouped by what each
    scenario cites first: the document and the letter of the use case (`201-P2 E01–E14`), or the top-level section
    (`OCPI230 §13.3.1–§13.3.4`). The cards have no group field, and the names of the functional blocks are not in the
    data, so the groups are not named from memory.
  - **Deviation from the board.** The list sits in the tab, not in the context column. That column lists the
    Reference sections and hides on narrow screens.
  - **The diagram.** It shows "N tags" in place of the tag chips. Each step is a focusable group: a click, Enter or
    Space opens the step in the inspector. Lanes are narrower (230 px) and a wide diagram scrolls sideways.
  - **Inspector.**
    - Step number and position, with previous and next.
    - From → to, and the messages paired request → response.
    - The description.
    - The tags grouped by document, and the unavailable standards.
    - The other scenarios that contain the step.
    - A link to the step in the Steps tab. A link to the step itself is not done, because the address of a page has
      no step part.
  - **Diagram / Steps list.** A switch per scenario. The steps list is the text alternative: the same steps, numbered
    like the diagram, with from → to, the number of tags and UNAVAILABLE.
  - **Present.**
    - The button in the process heading opens the step-by-step view at the first step of the chosen scenario.
    - The view has "Exit to the process at step N" (also Esc), which comes back to that step.
    - Steps show as a segmented bar, with "Next step" and the keys.
    - "Processes step by step" left the context panel; the view stays at `#prezentacja`.

- **U9 done (2026-12-13).**
  - **Checklist page** (`#checklist`, in Reference under Requirements). Topics as chips with their counts, with a
    list to add a topic and "N of 54". Each chosen topic is a table with every requirement, musts first:
    - a check box;
    - ID, strength, text and the check hint;
    - "For";
    - source tags;
    - a state: To check, Done or Not applicable.
  - **Progress.** "Done x / y", where y leaves out the requirements marked Not applicable. A bar, a line with the
    counts, and a filter: All, To check, Done.
  - **Where the marks live.** In this browser only (`localStorage` key `ev-checklist`: the topics and the marks). The
    page says so. Saving to Workspace waits for the server. Another tab sees the changes.
  - **Export.**
    - CSV (UTF-8 with BOM, one row per requirement, with the topic, the sources and the state).
    - Markdown, copied to the clipboard; where the clipboard is not available, it is downloaded as a file.
    - "Clear marks" keeps the topics.
  - **Entry points.**
    - A "Checklist" button on the Requirements page.
    - "Add to checklist" on each topic page.
    - The recent pages list it. The palette does not: it lists the context panel items, and the checklist is not one.
  - **Fix on the way.** In the dark theme the strength badges lost their colour (`.bd` overrode `.k-must`); they have
    it again on the topic pages too.

- **U10 done (2026-12-13).**
  - **Knowledge: one place in three views.** "Table · Map · Graph" sits above the title of the overview (`#techniczny`),
    the coverage map, the dependency graph and each domain page; the current view is marked.
    - On a domain page, Table is that domain's table.
    - Map opens the whole map. Jumping to the domain would need a cross-page anchor; the map's tiles do that within
      the page.
    - The switch sits above the title, not beside it, so it does not collide with the button of the side panel.
  - **Domain table.** Columns ID, subdomain, skill and topics. A subdomain without a skill shows "Gap: no skill".
    Filter chips: All, Gaps only, Covered. The counts come from the taxonomy.
  - **Context panel.** The taxonomy tree was already there (U2). Each domain now shows its ID (D00…).
  - **Workspace in the static file.** The four views (Company systems, Company processes, Audit runs, Knowledge
    updates) show one state, "Workspace needs the platform server". It has:
    - the four views as cards, with the current one marked;
    - "For administrators: how to start the server";
    - "Go to Reference".
    In the server the four views render as before: not configured, no answer, or the data.
- **U11 done (2026-12-13).**
  - **Three columns on a configuration page.** The configurations list on the left, the drawing in the middle, the
    objects on the right. Below 1080 px of content width the list moves under the drawing; on a phone everything is one
    column.
  - **Configurations list with filter.** A text filter and the chips All / Illustrated, with counts from the data.
    Configurations without a drawing say "text only". The filter state is shared by every list, so it follows the
    reader between pages; the overview page has the same filter over its cards.
  - **Numbered objects.** Each drawn object has a marker on its first drawing, with the same number as in the objects
    list. Equipment of the configuration that is not drawn is numbered after the drawn objects and says "not drawn".
    Selecting a marker or a list row opens the entry below the list; the list stays visible.
  - **Keyboard.** The arrow keys move between objects (Home and End to the first and last), on the drawing or in the
    list, whichever has focus; Escape clears the selection.
  - **Without a drawing.** The middle column says so and shows the summary; the objects are listed on the right.
  - Equipment entries and tags are unchanged. The board's "Full screen" and "Link to this object" buttons are not part
    of this stage.
- **U12 done (2026-12-14).**
  - **Keyboard (board States).**
    - `/` focuses the filter of the current page: configurations, scenarios, or the search field of a list. On a page
      without a filter it opens the search, as before.
    - `[` and `]` move to the previous or next version tab of an object page, or the scenario of a process page.
    - `J` and `K` move to the next or previous step of a process.
    - Shift+Enter on a clause tag opens the source peek. Before, the browser opened the link in a new window.
    - `?` opens a "Keyboard shortcuts" dialog with every shortcut. The search footer points to it.
    - One-key shortcuts work only when the cursor is not in a text field and no other dialog is open.
  - **Focus ring.** A 3 px accent ring with a 2 px gap on every control, clause tags and protocol chips included.
  - **Empty and error states.** Already in place from earlier stages:
    - a search with no match in your stack names the versions where the answer is (U4);
    - the checklist without topics, filters with no match (U10, U11), Workspace without the server (U10).
  - **`prefers-reduced-motion`.** Already switched off all animation and transitions; the Present animation stops
    as well.
  - **Phone (board Mobile).**
    - The search is full screen and the source peek is a bottom sheet, both since U5 and U6.
    - New: a process opens on the steps list instead of the diagram.
    - The keyboard hints of Present and the peek are hidden.
    - The shortcuts dialog is a bottom sheet.
  - **Last pass.** Screenshots of the pages of every board, in both themes, at 1440 px and 390 px. No JS errors.
    Nothing needed a fix beyond the above. The isometric drawings keep their light background in the dark theme:
    they are pictures.

## Stages

### U1. Tokens and the card layout (CSS only)

- Replace the values of the existing variables in `CSS`, keeping their names (the graph script reads `--bg`,
  `--card`, `--fg`, `--muted`, `--accent`): canvas `#F2F3F5`, surface `#FFFFFF`, ink `#151A21`, accent per D1, lines
  `#E4E7EB` / `#EEF0F3`, radii 10 / 18 / 20 px, the two shadows from the canvas.
- Rail, tree panel and content become separate white cards on the grey background; top bar without its bottom line;
  search field and icon buttons without borders, with a shadow.
- Buttons, chips and segmented controls pill-shaped; the active state is the accent with white text everywhere
  (navigation, chips, segments, tabs).
- Font per D2: `@font-face` from files in the repo; in the static page the two `woff2` files are embedded once.
- Dark theme per D5: the same structure, the shadows replaced by lines.
- Done when: the current screens look like the canvas without any markup change, contrast of text 4.5:1 checked in
  both themes, the tests pass unchanged.

### U2. Shell: four spaces and the context panel

- `RAIL_ITEMS` becomes four spaces (Explore, Reference, Knowledge, Workspace) plus Settings; a context panel lists
  the views of the current space with counts from the data and the icons from board `Shell`.
- Map every view id to a space (the table on board `AllScreens` of the v3.1 canvas); the active space and item follow
  the URL hash.
- The taxonomy tree moves from the "Browse" panel into the context panel of Knowledge.
- `BNAV` on phones: the same four spaces.
- Tests: update the tests that look for `tree-panel` and `rmenu`; add a test that every view id has a space.

### U3. Explore with the photo

- Hero card from board `Explore`: heading, search, example queries, photo on the right with the fade to the left.
- Image: export from the canvas upload, store as `webp` in two widths (about 1600 and 800 px), served by the server
  and embedded in the static page only in the small size. Record its origin and licence next to the file (generated
  with Figma AI on 2026-12-13, no brand, no people).
- Three hotspots, each built from the data: connector to the action `unlock-connector`, station to the messages
  station → CSMS with the field count of `TransactionEvent` from its card, car to the process
  `ac-charging-rfid`. A hotspot whose target is missing is not drawn. On phones the hotspots become a list under the
  photo.
- Stat tiles, tasks, "Recently verified" (from the verification dates of the cards) and "Continue" (local
  storage, this browser only).
- Tests: extend `test_site_values_from_data.py` to the hero and the hotspots.

### U4. Protocol lens "Your stack"

- Choice of protocol versions in the top bar, kept in local storage and in the link; lists show the chosen versions
  first and say how many are hidden; an empty result offers the other versions (board `States`).

### U5. Command palette (Ctrl K)

- One search for the whole site on the existing search index; groups by kind; keyboard map from board `States`.

### U6. Object pages and source peek

- Version tabs and the "Connected" panel on action and message pages (board `ObjectPage`).
- Source peek: a side sheet that opens from any clause tag and shows the registry entry (board `SourcePeek`); a tag
  to an unavailable standard says so in amber. Data only from `sources/*.yaml` and `sources/niedostepne.yaml`.

### U7. Compare versions

- Field table of one message in two protocol versions, changed rows first (board `Compare`); counts computed from
  the cards; a card missing in one version is shown as "No card in this base yet".

### U8. Process page

- Scenario groups in the context column, diagram without tags, step inspector on the right, steps list as the text
  alternative (boards `Process` and `States`).
- Present mode keeps its behaviour and gets the new look (board `Present`).
- The "Processes step by step" item leaves the context panel; the process page gets a Present button that opens
  the same view at its first step (board `IA`, rule 2).

### U9. Requirements checklist

- Topics as chips, progress, states per requirement, export to CSV and Markdown; kept in this browser until the
  server can store it in Workspace (board `Checklist`).

### U10. Knowledge and Workspace

- Knowledge: taxonomy tree in the context panel, domain table with gaps, Table / Map / Graph as three views of one
  place (board `Knowledge`).
- Workspace in the static page: the "needs the platform server" state (board `Workspace`); in the server the four
  existing views keep their behaviour in the new frame.

### U11. Site configurations

- List of configurations with filter, drawing with numbered objects in sync with the list, arrow keys between
  objects (board `SiteConfiguration`). The equipment entries and tags stay as they are.

### U12. States, accessibility, phone

- Focus ring, keyboard shortcuts, empty and error states, `prefers-reduced-motion`, phone layouts from board
  `Mobile` (search full screen, steps as a list, source peek as a bottom sheet).
- A last pass over both themes and both modes with screenshots of every board.

## Risks

- Page weight of the static file: the photo and the fonts add to it. Budget: the static page grows by at most 250 kB.
- U2 changes the navigation everyone knows; links stay valid, but the owner should try U2 before U3 starts.
- The single `render_site.py` file grows; splitting the CSS and the scripts into separate files under `tools/site/`
  can be done in U1 without changing the output.
- The dark theme of the new components is not drawn on any board; it is derived in each stage and reviewed in U12.

## Not in this plan

- New knowledge, new kinds or changes to the MCP answers.
- The translation stages E2 to E6 (`todo/plan-english.md`).
