# Town Hall room design

The first task is to read a debate and intervene. Start in
[Forum](https://marcobm1.github.io/townhall/#forum). Switch to
[Studio](https://marcobm1.github.io/townhall/#studio) when independent
answers arrive together, or [Plaza](https://marcobm1.github.io/townhall/#plaza)
to follow a speaker. A change of view keeps the draft, transcript, selected
reviewers and event stream. A view link contains only the layout name.

## Audit and decisions

| Area | Previous behavior | Change and reason |
| --- | --- | --- |
| First screen | The largest element was a ring of characters. Long replies occupied a narrow history column. | Forum gives the question and transcript the main column. The sender and the text align. An activity indicator identifies the current speaker. |
| Parallel replies | One caption changed as speakers took turns. Comparing unfinished answers required scrolling. | Studio gives each participant a stable position and an independent scroll area. Below 1001 px the columns become rows. This favors comparison over reading earlier turns. |
| Following a speaker | A triangle and orbit lines competed with the captions. | Plaza retains three original characters and adds a fourth when selected. A single row of arches follows the participant order. Select a character to pin the caption and use the explicit follow action to release it. |
| Participants | The public planner and local form used different entry points. Tool availability and model IDs were easy to confuse. | Use the left sidebar, or **Models** on small screens. In local setup, unavailable tools show a reason. Selecting a tool reveals its model field. The moderator list follows the selection. |
| Consent | A change of recipient can share private context or incur more calls. | The demo warns before a roster change clears messages. In local sessions, confirm the recipients and repository revision before dispatch. Start another debate to change recipients. |
| Intervention | A visible comment could be mistaken for delivery to every provider. | The composer stays in place. The receipt names reviewers only after their prompts include the message. Studio and Plaza also display the latest intervention under the replies. |
| Actions | The header and footer competed with the main task. Fixture JSON was available during scripted playback. | The local plan starts in the model sidebar. Replay and pause sit together. Result inspection appears when playback finishes. A changed roster links to the original example explicitly. |
| Visual hierarchy | The form, report, demo and dialogs had separate palettes, small spacing differences and multiple shadows. | All use one token block. Dividers and alignment separate content. Shadows indicate a drawer or dialog above the page. |

These choices apply Norman's mapping and feedback principles. A checked box
maps to a visible model field, and a delivery receipt maps to an actual prompt.
Krug's recognition principle guides the three text labels alongside their
icons. A visitor can try every layout without first reading this guide.

## Model selection

The original dialog required exact model IDs and mixed platform checkbox
styles. The new picker separates three decisions. The switch includes a
reviewer, the center list chooses a model and the last column sets its
reasoning level. Selecting a model also enables that reviewer. On narrow
screens the providers move above the two lists. A check identifies each
choice alongside the blue accent. The selected speaker has a separate
activity indicator in the debate.

The offline builder offers examples and manual entry. Local setup loads
supported catalogs on request. **Aplicar** updates the setup form, while
**Cancelar** discards the edits. The live preview names each recipient
and effort override. **Copy dry run** remains visible while scrolling
through options. The planner pauses a playing demo and resumes it on close.

The original Claude list exposed only family aliases. A review could change
versions as the CLI updated its defaults. The demo and local form now share
eight explicit releases from the T3 Code catalog seen on 2026-12-30. The
Claude Code CLI accepts a full ID or an alias and a separate effort setting
through `max`. The built-in list makes no account request. Keep aliases and
manual IDs available for other installations.

In the demo, clicking a name opens its settings. The adjacent switch still
controls the scripted roster. A link such as [#plan/claude](https://marcobm1.github.io/townhall/#plan/claude)
opens the planner without changing the roster. Search accepts a label or
ID. Press Enter to select the first match, or use the arrow keys, Home and
End to navigate. A stable list height keeps the actions in place as results
change. On desktop, nine 32 px rows fit the default and eight releases.
On phones the selected version appears below the effort choices.

The sidebar repeats a planned choice, such as **Plan: Opus 5.6**. The word
"Plan" matters because the demo replies stay scripted whichever model is chosen.

## Provider marks

Codex, Claude, Gemini and OpenCode use the marks shown in
[T3 Code](https://github.com/pingdotgg/t3code) (MIT), stored as SVG symbols in
the offline document. Town Hall reaches Gemini through `agy`, so that seat has
the Antigravity mark. It was redrawn as a vector to keep one sharp file and
avoid an image request. Names and logos belong to their owners and only
identify the tool that replies.

- Show a mark at 20 px in a list or conversation and at 24 px in a card.
  Codex and OpenCode follow the text color. Claude and Gemini keep their own.
- Do not add a tinted tile behind a mark. Four tiles competed with the switches.
- A guest or unknown participant gets the neutral `mark-other`. Previously it
  borrowed the OpenCode icon, which would misstate who replied.

## Icon

Three seats face a table. They stand for the reviewers and the moderator.
The previous building looked like a bank or a museum and said nothing about
a debate. Codex and Gemini each drew five options, and both picked a
half circle of seats as their best one. Marco chose it on 2026-12-30.

- `#logo` in the offline document is the only copy for the demo and the local
  pages. The favicon repeats its path because a data URI cannot reference it.
  A test keeps them equal.
- Use one flat color. Keep the seats thick, as thinner ones closed up at 16 px.

## Closing review, 2026-12-30

| Problem | Change |
| --- | --- |
| **Inspect result JSON** appeared at the end, shrank the feed and hid the conclusion. | The feed follows its own size and stays at the last message. The conclusion has a selected surface. |
| The first phase appeared twice, in the heading and beside the first reply. | The conversation marks only later phases. |
| "Waiting for a reply" looked like a reply. | Placeholder and failed text use the secondary color. |
| A sidebar note explained how to use the sidebar. | The note is gone. Included rows are plain and excluded rows are dimmed. |
| **Try a question** did not say what it would ask. | **Risks**, **Cost** and **Privacy** fill the composer. The visitor still decides when to send. |
| On a phone, **Models** was plain text beside two similar labels. | The button shows the marks of the current participants. Keyboard hints give way to the topics. |
| A finished local debate still said that it was preparing the report. | The message clears when the report link appears. |
| The local report printed `independent` and `completed` in a Spanish page. | Phases, modes and states have Spanish labels and each turn shows its mark. |

## How it works page

[How it works](https://marcobm1.github.io/townhall/#how-it-works) answers
three questions from a new visitor. What happens to my question, which mode
do I need, and where can I run it?

- Each step sits beside what the reviewers said in the scripted example. The
  text comes from the same engine output as the replay, so they cannot drift.
- A small diagram shows who reads whom. A council and an open floor differ in
  that, and it is hard to picture from a sentence. Each mode and view says
  what to use it for.
- The page says which parts need the local app, and that shared code can reach
  the chosen providers.
- **Debate**, **How it works** and **Examples** are links. Before, one button
  changed its own label, which gets confusing with three pages. On a phone the
  link to the current page is hidden to leave room for the others.
- **Plan a run** moved from the header to this page. It is still in the model
  sidebar. Leaving the room pauses the replay and returning resumes it, unless
  the visitor had paused it.

A test compares the explained modes and views with the ones in the code.

Write this page, **Examples** and the README the way you would explain them to
someone next to you. The first version read like generated text. Its headings
repeated one pattern ("Choose how they talk", "Choose how you follow it") and
every card had the same "Use it for" label.

- Name things in headings, or ask what the reader is asking.
- Let sentences and cards differ. Don't fill a template.
- Give the reason or the catch, such as the first speaker's influence.
- Say what happened ("Codex doesn't answer") before any internal term
  ("missing reviewer", "null conclusion").

## Proposed next

These are suggestions, not scheduled work.

1. Show progress through a debate, such as opening, critique and synthesis,
   with calls used out of the reserved total.
2. Address one reviewer with `@Claude` instead of everyone.
3. Offer English and Spanish in both places. The public demo is in English and
   local setup is in Spanish.
4. Publish one recorded debate between real models, labeled with its date and
   versions, beside the scripted examples.
5. Mark who changed position between the opening and the critique. Builds on DV-09.
6. Pin favorite models and select the first eight with Ctrl+1 to Ctrl+8.
7. Copy or download the verdict from the room as Markdown.

## Implementation contract

The [offline document](../townhall/playground.html) owns the CSS between
`/* Town Hall tokens */` and `/* End tokens */`. The [local renderer](../townhall/server.py)
reuses those rules, the SVG definitions and the `modelPicker` script.
The static distribution remains
a single HTML file with no font, icon, tracking or script requests.

### Spacing and shape

| Tokens | Values | Use |
| --- | --- | --- |
| `--s1`, `--s2` | 4, 8 px | Related labels, icon gaps, segmented controls |
| `--s3`, `--s4` | 12, 16 px | Input and row padding, grouped controls |
| `--s6`, `--s8`, `--s12` | 24, 32, 48 px | Sections, text alignment and wide reading gutters |
| `--r-control`, `--r-card`, `--r-dialog` | 8, 12, 16 px | Fields and buttons, grouped rows, outer surfaces |
| `--line`, `--edge` | 1 px | Quiet divisions and stronger editable boundaries |
| `--lift` | 0 1px 2px | Buttons and raised selection |
| `--shadow` | 0 16px 48px, 0 4px 12px | Drawers and dialogs |

Use zero or automatic alignment where needed. Keep margin, padding and gap
on the seven spacing tokens. Icon geometry, borders, the circular status dot
and the stage silhouette have their own dimensions.

### Typography and icons

| Role | Size / line height | Weight and face |
| --- | --- | --- |
| Metadata, receipts | 12 / 16 | 400, 600 for status |
| Secondary copy, button or speaker label | 14 / 20 | 400 or 600 |
| Reply and composer | 16 / 24 | 400 |
| Section title | 20 / 28 | 600 |
| Compact question, dialog heading | 24 / 32 | 600 |
| Reading question | 28 / 36 | 600 |
| Code samples | 14 / 20 | System monospace |

Use Segoe UI with a system sans fallback for interface text. Icons use a
24-unit grid, a 1.75-unit rounded stroke and a 20 px box. Compact marks use
16 px. A [provider mark](#provider-marks) always sits beside a readable name.
Characters are reserved for Plaza. Keep an accessible name on icon-only
buttons and visible text on view selectors.

### Color and interactions

| Role | Light | Dark |
| --- | --- | --- |
| Canvas / surface / subtle | #f4f6fb / #fff / #f7f8fc | #101113 / #1b1c20 / #16171b |
| Text / secondary | #151d32 / #58647b | #f1f2f5 / #a9adb9 |
| Divider / input edge | #e1e5ef / #b5bed0 | #303238 / #474b54 |
| Action / hover / selected surface | #395ae2 / #2849cd / #edf1ff | #3665e6 / #4169dd / #242f49 |
| Focus / warning / danger | #456deb / #874615 / #bc3047 | #99baff / #ffc788 / #ff9eae |

- Primary actions use a solid fill. Secondary actions use an outline.
  Utilities use text or a named icon. Pressing a button offsets it by 1 px.
- Keyboard focus uses a 2 px outline with 2 px clearance. Escape closes
  the active drawer. Selected views expose `aria-pressed`. Reduced motion
  disables the speaking and character animations.
- Show a reason beside a blocked action. At least two reviewers are required.
  Model discovery is opt-in. The manual OpenCode field survives an empty list,
  a slow CLI or an account error. The list cannot prove model access.

## Verification and limits

On 2026-12-30 the room was exercised at 360, 728 and 1200 px with all 11
valid demo rosters, three topics, three views and two states per combination.
Checks covered draft retention, transcript access, intervention delivery and
overflow. The original viewer covered 48 fixture states and 112 planner
combinations. A simulated live stream exercised overlapping replies and
delivery acknowledgements. The revised picker passed 112 combinations at
320, 360, 390, 680, 728 and 1200 px, including invalid input, search and
selection checks. On the test machine the CLI catalogs returned 9 Codex,
17 Gemini and 44 OpenCode IDs. A simulated catalog error verified the
manual fallback. No inference or account validation was performed.

The Claude update was checked in both themes at 320, 360, 390, 540, 680,
704, 768 and 1280 px. In both the public planner and local form, eight
versions paired with six effort settings, including the default, gave 48
combinations per picker. Checks covered the exact command or form fields,
search, keyboard selection, manual IDs, cancellation and narrow layouts.
The four sidebar buttons preserved the draft and roster across all three
views. Tests also cover confirmation, synthesis and a fake CLI invocation.

The closing review was checked at 320, 360, 390, 540, 680, 768, 1024 and
1280 px in both themes with four participants. The 286 checks cover overflow,
toolbar alignment, draft retention, text contrast of at least 4.5:1, symbol
references, the planned model and a follow-up. Another 480 checks cover the
three demo pages at twelve widths from 320 to 1280 px in both themes, the
Back button, direct links and the paused replay.

Run `python -m pytest -q` for the spacing, form and catalog guards. For a
manual pass, type a draft, switch views, send it and check the names in the
receipt. Repeat with a narrow window, keyboard navigation, both system
themes and an unavailable provider. The layout exercises are separate from
the Python suite. A first-use study with new repository visitors remains open.
