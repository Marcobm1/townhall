# Town Hall — Architecture & Design Decisions

Town Hall records a group's discussion of a question or repository.
The moderator summarizes the discussion and recommends next steps. If that
turn fails, the engine keeps each speaker's latest usable position in a
[partial report](team-roadmap.md#recovery-contract).

## 1. Core library + host integration (why a separate repo)

**Decision:** Build `townhall` as a standalone, standard-library-only Python
package (`Marcobm1/townhall`) and mount it inside Huo (`Marcobm1/baton`) in
Phase 4.

- **Alternatives considered:**
  - *Build directly inside Huo:* fastest initial wiring, but ties the protocol
    to Huo's FastAPI app and makes open-source reuse hard.
  - *Microservice over HTTP:* extra port, process lifecycle, and auth surface
    for no benefit on a single desktop PC.
- **Why library-first wins here:** `townhall` defines a tiny `ParticipantAdapter`
  protocol (`run_turn(TurnRequest) -> TurnResult`). Anyone can use it from CLI
  or Python with built-in CLI/HTTP adapters, while Huo can plug in its own
  catalog, `agent_env()`, SSE stream, Telegram notifications, and "Convert to
  task" button without duplicating the deliberation engine.
- **Trade-off:** Phase 2 needs lightweight one-shot CLI adapters in `townhall`,
  though they are far simpler than Huo's interactive `/chat` adapters because
  deliberation turns are read-only and non-interactive.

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
     destination. The CLI's own sandbox or host isolation must enforce access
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
    `session_cancelled`) so CLI progress bars and Huo's future SSE endpoint share
    one clean contract.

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
