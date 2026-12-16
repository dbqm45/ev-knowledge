# Plan: apply the light design with the blue accent (UX v4)

Goal: the knowledge site (`tools/render_site.py`) gets the look and the page layouts of the canvas
"EV Intelligence — wszystkie strony (jasny styl)". Nothing in the knowledge base changes; this is a change of the
page only.

Opened 2026-12-15 at the owner's request ("zaaplikuj design z artefaktu … do aplikacji").

## Design source

- Canvas "EV Intelligence — wszystkie strony (jasny styl)" (33 boards, one per page or tab). Every board is the real
  page of 2026-12-13 restyled; twelve boards also have a new layout (accordions, tabs, hero, meta cards).
- Canvas "EV Intelligence — jasny styl z niebieskim akcentem": the tokens and the shell (sidebar, top bar).

## Rules for every stage

- The rules of `todo/plan-ux-v32.md` still hold: values come from the data, never from a board; view ids and URLs stay;
  protocol badge colours stay; both delivery modes (static file, server shell) work after each stage; the dark theme
  keeps working.
- Where a board shows a value the data does not have, the page leaves the element out.
- Accordions and tabs work without JavaScript as far as the static page allows (`<details>`, every panel visible).
- One stage is one pull request, opened on the owner's request.

## Stages

### V1. Tokens, font and shell (every page)

- Palette of the canvas: background `#F5F7FA`, text `#0F172A`, secondary `#475569`, lines `#E3E8EF`, accent
  `#2563EB` / ink `#1D4ED8`, accent tint `#EEF4FF`; radius 8/12 px; a light shadow.
- Font Inter (SIL OFL 1.1), variable weight 400 to 700, embedded as two subsets (Latin, Latin Extended) like the
  previous font, so the static page needs no network.
- Shell: one white sidebar (brand, the four spaces, the sections of the current space), a white top bar with the
  search, the stack lens and an icon theme button. The rail and its "Sections" button are hidden on wide screens; the
  phone bar stays.
- Base components: cards, tables, chips, pills, buttons, segmented controls, tabs, form fields.

### V2. Explore

Boards `Explore`, `Explore · Search results`.

### V3. Reference lists

Boards `Processes`, `Actions` (protocol tabs, category icons, per-protocol aside), `Actors`, `Requirements`,
`Requirements checklist`, `Site configurations`, `Compare versions` (tabs per version pair, composition bar, diff
chips, accordions).

### V4. Reference detail pages

Boards `Process`, `Processes step by step`, `Action`, `Message`, `Actor`, `Protocol` (tabs Processes / Actions /
Messages, accordions), `Requirement topic`, `Site configuration`, `Comparison of one message`.

### V5. Knowledge lists

Boards `Skills and taxonomy`, `Coverage map` (domain accordion), `Dependency graph`, `Source documents` (registry
accordion), `Unavailable standards` (accordion with topic and type badge).

### V6. Knowledge detail pages

Boards `Domain` (tabs Subdomains / Content files / Sources), `Subdomain`, `Skill`, `Skill file`, `Source document`
(metadata box, "Cited in" accordion).

### V7. Workspace

Board `Workspace · static copy`, and the server views in the same style.

## Progress

- V1: done on 2026-12-15 (Inter embedded, palette, one sidebar with the spaces, white top bar, base components).
- V2: done on 2026-12-15 (Explore hero as a split card with the drawing, outlined protocol cards, quick tasks as buttons; the search page with a big query field, kind tabs, best match, grouped result cards and an aside counted from the results).
- V3: done on 2026-12-15 (Processes with stat tiles, a toolbar for filter, protocol, unavailable steps, sort and grid or list, and cards with counts; Actions with protocol tabs, category accordions with icons and an aside per protocol; Compare versions with a tab per version pair, a composition bar, diff cards and accordions; site configurations as process cards; requirement stat tiles. Actors and the checklist keep their layout, which already matches the light style. The canvas groups of processes and the "Paid standards" badge are left out: neither is in the data.)
- V4: done on 2026-12-15 (the process page with the title, id and protocols in one row and stat tiles for steps, scenarios, roles and steps on unavailable standards; the protocol page with tabs for processes, actions by category and message cards that put a request and its response together, grouped alphabetically. The action, message, actor, requirement topic, site configuration, comparison and step-by-step boards were drawn from the current pages, so those pages keep their layout.)
- V5: done on 2026-12-15 (the coverage map shows each domain as an accordion with its id and how many subdomains are covered; the source documents page shows each registry file as an accordion with its document count; the unavailable standards page shows each entry as an accordion with its topic, a paid standard badge and the document, access, references, skills and where to look. Every list has Expand all and Collapse all, and a jump chip opens its accordion. The skills table and the dependency graph boards were drawn from the current pages, so those keep their layout.)
- V6: done on 2026-12-15 (the domain page with info cards for priority, coverage and skills and tabs for its subdomains as accordions with topic chips, its content files as cards and its source documents with bars; the subdomain page with info cards, topic cards, skill file cards and the other subdomains aside; the skill page with stat tiles, "Use it for", "Not for, ask instead" taken from the catalogue text, the taxonomy, file cards with tag bars and a grid of source documents; the skill file page with info cards, the text in a card and aside the headings of the page, its source documents and the files that link to it; the source document page with its registry entry in a box and one accordion per citing file.)
- V7: done on 2026-12-15 (the static Workspace page already matched the board, so it keeps its layout: the four cards, the current one outlined, and the button to Reference without an underline. The server views (Knowledge updates, Company systems, Audit runs, an audit report and Company processes) use the stat tiles of the reference lists with a label above the number and its tone, the domain filter is a select like the search fields, the list of domains without a company process and the findings of a report open from rounded summaries, a run id stays on one line and the download buttons of a report have no underline. The board draws only the static page; the server views follow the Reference and Knowledge pages.)
- Review on 2026-12-16 (dark theme at 1440 px and on a phone): button-like links, segmented views, version tabs and actor card titles lose the underline; the coverage map and the source list use the same stat tiles as the other lists; the skill date is labelled "Next review" (`metadata.przeglad` holds dates after today); on a phone the skill chips of a subdomain accordion go below its title. The colour decisions and the larger findings are deferred in `docs/DO-ZROBIENIA.md` ("Po nowym wyglądzie").
- Isometric drawings on 2026-12-16: the site configuration pictures and the step-by-step process picture use the blue line art of the canvas (`ev_iso.line_art()`, style "line"), like the Explore hero; stage, highlight, flow arrow, step dots and the main button lose the orange. `tools/ev_iso.py render --style fill` keeps the earlier warm picture.

## Not in this plan

- The "Settings" item of the canvas sidebar: the page has no settings.
- JetBrains Mono for identifiers: the page keeps the system monospace font, so no second web font is embedded.
