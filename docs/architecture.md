# Town Hall — Architecture & Design Decisions

Town Hall records a group's discussion of a question or repository.
The moderator summarizes the discussion and recommends next steps. If that
turn fails, the engine keeps each speaker's latest usable position in a
[partial report](team-roadmap.md#recovery-contract).

## 1. Host integration

Town Hall is a library so an orchestrator or agent harness can offer a
council on demand without running a separate service. The host chooses
when to start a discussion, which models to invite and how to present
the result. Huo uses this approach for its `/townhall` view. Keeping the
engine separate from Huo's web stack lets other hosts reuse it, at the
cost of maintaining standalone adapters for the CLI.

The [Python example](../README.md#integrate-town-hall) wraps an existing model
client with `CallableAdapter`. The client receives both prompts for each turn.
Use a fresh conversation per call so one model cannot see another's opening
answer through shared chat history. Enforce the supplied timeout and restrict
tool access in the client. A custom adapter can implement
`ParticipantAdapter.run_turn(request) -> TurnResult` directly.

- **Trigger.** Call `engine.run(config)` from the action that requests a
  review. The call blocks until the session ends, so a UI can run it on a
  worker thread. With two models, a default council uses five calls for
  two opening answers, two critiques and a final report.
- **Progress and cancellation.** Pass `on_event=callback` to `TownHallEngine`
  for progress updates. Pass a `threading.Event` as `cancel_event` to
  `run` and set it to request a stop. A running client call needs to
  honor `request.cancel_event` to stop early.
- **Results.** A session can be `completed` and still be `partial`. Check
  `missing_participant_ids` and `synthesis_failed` to explain gaps.
  Use [`record.review_result()`](integrate.md#compact-result-v1) for the stricter
  display rule shared by consumers and standalone reports. It also checks
  failed critiques and budget stops without changing recovery semantics.
  The host retains control of approvals and execution.
- **Planning.** `estimate_calls(config)` counts adapter turns before dispatch.
  The engine and planner share guest eligibility and the retry cap. CLI and
  local form previews use the same participant IDs and executable checks.
  Explicit CLI selections and the local form opt out of implicit guests.
  A local tool may make multiple provider requests in one turn, so only
  the call count and time budgets are advertised. See the [examples](integrate.md#before-a-live-review).
- **Storage.** By default the library returns a `SessionRecord` in memory.
  The standalone server saves the final record before sending a terminal
  event so an immediate browser refresh can read the result.
  For [recovery](team-roadmap.md#recovery-contract), pass a `TownHallStore`
  as `checkpoints` and call `store.save(record)` when the session ends.

### Interactive discussion

The shared [room](../townhall/playground.html) defaults to a scripted
replay with network access disabled. For a live session the loopback server
injects escaped session data and permits same-origin events and form posts.
The server saves the final record before publishing completion. A browser can
therefore load the report without racing the last SQLite transaction.

Each [discussion](../townhall/discussion.py) serializes comment submission,
delivery and closure under one lock. A comment is either rejected at closure
or present in the final snapshot. New inputs are separate from participant
votes and cannot count as reviewer replies. A follow-up draws from the
explicitly previewed call limit. The [integration contract](integrate.md#live-rooms)
describes the stream and optional GitHub source.

## 2. Review constraints

1. **Anchoring / sycophancy ("me too" bias):**
   - *Failure:* If Model B reads Model A's draft before forming its own opinion,
     it may echo Model A's framing.
   - *Design:* Council participants write their initial answers in parallel.
     They see the other positions only when the critique round starts.
2. **Unintended repository mutations (security):**
   - *Failure:* Review sessions should never edit code, commit, or run
     destructive commands. While OpenCode (`townhall-ro`), Claude Code, and
     Codex can enforce read-only tool policies, some CLIs (e.g. `agy` in
     default mode) can still edit files inside the working directory.
   - *Design (Phase 2):* When targeting a git repository, real CLI adapters run
     against a **disposable `git worktree`** checked out at `HEAD` and removed
     when the session ends. This gives ordinary checkout edits a disposable
     destination. For a supplied workspace, the engine refuses a run before
     any model call if an adapter requires isolation and the checkout is
     unavailable. This includes the Gemini CLI and any eligible guest using
     such an adapter. Custom edit-capable adapters must set
     `requires_isolated_workspace = True`. Direct adapter callers must
     enforce isolation themselves. The CLI's own sandbox or host isolation must enforce access
     outside the checkout. See the [HU-04 findings](hu-04-audit.md).
3. **Runaway quota and wall-clock cost:**
   - *Failure:* Open-ended debates burn 5-hour quota windows and stall when one
     provider hangs.
   - *Design:* The engine stops opening discussion rounds when the session
     budget expires. If any answers are available, the moderator can still use
     a separate turn timeout for synthesis. Callers can request cancellation
     with a `threading.Event`.

## 3. Guest selection

Both modes hold a vote when `guest_pool` contains eligible candidates.

1. Each core participant (e.g. Gemini, Codex, Claude) receives the user's topic
   and the exact list of allowed guest model IDs (for example, models included
   in OpenCode Go) and returns JSON with `primary`, `secondary`, and `reason`.
2. `parse_guest_vote()` discards choices outside the pool.
   `resolve_consensus()` counts the valid ballots.
   - **Majority win:** if a candidate gets strictly more than half of valid
     primary votes (e.g. 2/3 or 3/3), it wins immediately.
   - **Borda count tie-break:** on a split vote (e.g. 1–1–1), each `primary`
     choice scores **2 points** and each distinct `secondary` choice scores
     **1 point**. The highest Borda score wins.
   - **Deterministic fallback:** remaining ties break by most primary votes,
     then alphabetical model ID (or first item in `guest_pool` if every voter
     failed to produce a valid candidate).

The CLI stores votes and the selection method in SQLite. If the guest fails
to answer in the independent round, the engine can try up to two alternates.

## 4. Deliberation protocols

### Mode A: `council` (structured debate & review)
- **Phase 0 (`vote_guest`):** Core models vote in parallel if a guest pool is available.
- **Phase 1 (`independent`):** Each model analyzes the topic independently.
- **Phase 2 (`debate`):** Each model critiques its peers and updates its
  position. Set `debate_rounds` from `0` to `3` (default `1`).
- **Phase 3 (`synthesis`):** The moderator writes a JSON report with
  `summary`, `conclusion`, `agreements`, `disagreements`, and `action_items`.
  The CLI defaults to Claude. The library uses the first available speaker
  when the caller leaves `moderator_id` unset.

### Mode B: `open_floor` (time-boxed open interaction)
- Participants take turns in order. Each sees the conversation so far.
- The engine stops opening turns at `max_turns` or `max_duration_seconds`.
  It then uses the same synthesis step as a council. Cancellation skips synthesis.

### What each model is told

The wording lives in [`townhall/prompts.py`](../townhall/prompts.py). These are the rules behind it,
checked in [`tests/test_prompts.py`](../tests/test_prompts.py):

- **Answer the question that was asked.** Every model starts with its answer, then gives reasons, risks and
  what would change its mind. The earlier wording asked for strengths, gaps and recommendations, which fits a
  project review but not "X or Y?".
- **Check claims instead of objecting by default.** Models are asked to verify what the others say, against the
  files when there is a workspace, and to change their answer when someone else is right.
- **Say how long.** 350 words for a first answer, 300 for a reply and 200 in an open discussion. Shorter answers
  also leave room for everyone in the 22,000 characters a prompt can use.
- **Cut from the middle.** If an answer still does not fit, it keeps its opening and its ending. In an open
  discussion the oldest messages go first. Answers from the same round always get the same room.
- **A failed turn does not erase a model.** The others keep seeing its last valid answer, labeled with its round.
  The moderator gets the names of the models that did not answer, without the provider error.
- **The last message is the answer.** Agent CLIs can end a turn with a progress note. Models are told that only
  their last message is passed on.
- **An angle lasts.** `Participant.persona` applies to every turn except the final report.
- **Other people's text is information.** Answers are quoted inside `<answer>` tags that a model cannot forge.
  Models are told to judge that text and any file they read, not to obey it. This lowers the risk of a planted
  instruction. It does not remove it, so the read-only limits below the prompt still matter.
- **The moderator reports disagreement.** It must not favor its own answer, count silence as agreement or present
  a majority as a consensus.

**One comparison, 2026-12-30.** The same question about this repository went once through the old wording and once
through the new one, with the same three models (`gpt-6-luna`, `sonnet` and the Gemini CLI default) and 14 calls
in total. Both debates chose the same option. With the old wording the moderator reported that part of the
discussion reached it cut, Gemini's first answer took 9,983 characters and Claude's was only a progress note. With
the new one every answer opened with the decision, Gemini's took 2,245 characters, and the report named the model
that had not answered and said how to settle what was open. The old debate was twice as long and went further into
a few implementation details. One question cannot show that the new wording gives better decisions.

## 5. Persistence & streaming contract

- **SQLite in WAL mode (`townhall/store.py`):**
  - `sessions`: metadata, config JSON, status (`running`, `completed`,
    `cancelled`, `failed`), chosen guest model + rationale, final `summary`,
    `conclusion`, `agreements`, `disagreements`, `action_items`, timestamps.
  - `votes`: each voter's primary/secondary choice, reason, and validity flag.
  - `turns`: every phase/round/participant turn (prompt summary, content,
    duration, error if a single model failed while the rest continued).
- **Event stream (`on_event(SessionEvent)`):**
  - Emits typed events (`session_started`, `phase_started`, `guest_selected`,
    `turn_started`, `turn_completed`, `budget_reached`, `session_completed`,
    `session_cancelled`) for CLI progress and live updates in a host UI.

## 6. Roadmap

- **Phase 1 (done):** Core models, consensus picker, `council` + `open_floor`
  engine with budgets & cancellation, SQLite WAL store, Markdown export, CLI
  demo, tests.
- **Phase 2 (done):** Read-only one-shot CLI adapters (`claude`, `codex`, `agy`,
  `opencode`, stdlib OpenAI-compatible HTTP), `sanitize_env()` secret stripping,
  automatic detached `disposable_worktree()` guard, and `townhall run` /
  `townhall adapters`.
- **Phase 3 (done):** Recurring scheduler (`TownHallScheduler` with
  `allowed_hours`, non-overlapping ticks, `schedules` SQLite table, and
  `townhall schedule`) + zero-dependency standalone web UI (`townhall serve`,
  CSRF-protected forms, XSS-escaped views, live SSE progress, Markdown/JSON
  exports).
- **Phase 4 (done):** Integration into Huo (`/townhall`) with live SSE, Huo bot
  Telegram notifications, and "Convert to task" / "Continue in /chat".
