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

## Implementation contract

The [offline document](../townhall/playground.html) owns the CSS between
`/* Town Hall tokens */` and `/* End tokens */`. The [local renderer](../townhall/server.py)
reuses those rules and the SVG definitions. The static distribution remains
a single HTML file with no font, icon, tracking or script requests.

### Spacing and shape

| Tokens | Values | Use |
| --- | --- | --- |
| `--s1`, `--s2` | 4, 8 px | Related labels, icon gaps, segmented controls |
| `--s3`, `--s4` | 12, 16 px | Input and row padding, grouped controls |
| `--s6`, `--s8`, `--s12` | 24, 32, 48 px | Sections, text alignment and wide reading gutters |
| `--r-control`, `--r-card`, `--r-dialog` | 8, 12, 16 px | Fields and buttons, grouped rows, outer surfaces |
| `--line`, `--edge` | 1 px | Quiet divisions and stronger editable boundaries |
| `--shadow` | 0 8px 32px #1129211f, 0 2px 8px #1129210d | Floating panels and dialogs only |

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
| Reading question | 32 / 40 | 400 Georgia |
| Code samples | 14 / 20 | System monospace |

Use Segoe UI with a system sans fallback for interface text. Icons use a
24-unit grid, a 1.75-unit rounded stroke and a 20 px box. Compact marks use
16 px. Participant badges pair a geometric mark with a readable name.
Characters are reserved for Plaza. Keep an accessible name on icon-only
buttons and visible text on view selectors.

### Color and interactions

| Role | Light | Dark |
| --- | --- | --- |
| Canvas / surface / subtle | #f4f4ef / #fffefa / #f4f5ef | #101816 / #192320 / #202f2b |
| Text / secondary | #192d28 / #536760 | #f3f5ef / #b0c1ba |
| Divider / input edge | #dce1d8 / #919f97 | #35453f / #738780 |
| Action / hover / selected surface | #11644e / #0a4b39 / #e3f2e9 | #8bdfb8 / #b0f3d4 / #244238 |
| Focus / warning / danger | #2876bd / #894210 / #ac3629 | #83bdff / #ffce96 / #ffa69e |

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
delivery acknowledgements. The local OpenCode catalog returned 44 valid IDs
on the test machine. No paid inference or account validation was performed.

Run `python -m pytest -q` for the spacing, form and catalog guards. For a
manual pass, type a draft, switch views, send it and check the names in the
receipt. Repeat with a narrow window, keyboard navigation, both system
themes and an unavailable provider. The layout exercises are separate from
the Python suite. A first-use study with new repository visitors remains open.
