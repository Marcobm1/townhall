# Town Hall

An open-source multi-agent deliberation library and CLI where your AI models
debate a question, review a project, choose a 4th guest model by consensus, and
deliver **three artefacts every time**:

1. **Conclusion & action plan** — what the models agreed on (and any open disagreements).
2. **Executive summary** — who voted for which 4th model, key agreements, and trade-offs.
3. **Full transcript** — every round and message saved in SQLite and exportable to Markdown.

Town Hall is built as a **zero-dependency Python library** (standard library
only) so anyone can run it standalone via CLI/Python, and hosts like
[Huo / Baton](https://github.com/Marcobm1/baton) can mount it directly into a
web UI (`/townhall`) with live SSE streaming, Telegram alerts, and task bridges.

## Future direction

Town Hall is also the planned home of a collaborative orchestration module,
with AI colleagues taking turns leading, delegating and reviewing assignments.
See the [orchestration vision](docs/orchestration-vision.md) for the agreed
product direction and roadmap. The [offline workflow journal and coordinator](docs/orchestration-journal.md)
run dependency graphs with simulated colleagues. The
[standalone runner](docs/orchestration-journal.md#rl-01-standalone-execution-backend)
can also copy approved work-folder artifacts through the Python API.
Deliberation modes remain read-only.

## Two deliberation modes

- **`council` (structured debate & project review):**
  1. **Phase 0 — Consensus guest pick:** your core models (e.g. Gemini, Codex/GPT, Claude)
     vote on a 4th model from an OpenCode/guest pool (`majority -> Borda count -> deterministic tie-break`).
  2. **Phase 1 — Blind independent analysis (parallel):** all 4 inspect the topic/folder
     without seeing each other's answers (prevents anchoring / sycophancy).
  3. **Phase 2 — Cross-critique (1–2 rounds, parallel):** each model reads the other 3
     positions and states what it accepts, challenges, or changes.
  4. **Phase 3 — Synthesis:** the chosen moderator produces the summary, conclusion,
     open disagreements, and prioritized action plan.
- **`open_floor` (time-boxed open discussion):**
  - Participants converse turn-by-turn until a time budget (`max_duration_seconds`)
    or turn cap (`max_turns`) is reached, then a moderator closes with a summary
    and conclusion so no session ever runs away or burns quotas indefinitely.

## Quick start

```bash
pip install -e ".[dev]"

# 1. Offline demo (4 mock participants: Gemini, Codex, Claude + consensus OpenCode guest)
townhall demo "Review the project homepage and decide what is missing"

# 2. Check which real CLIs are detected locally (claude, codex, agy, opencode)
townhall adapters
townhall doctor --workspace /path/to/repo  # CLI versions and Git status, no model call

# 3. Run a real read-only Town Hall over a git repository (uses a disposable detached worktree)
townhall run "Review the project status and list what is missing" --workspace /path/to/repo

# 4. Launch the standalone local web UI + recurring scheduler (add --demo to test offline)
townhall serve --demo

# 5. Manage weekly/daily scheduled reviews from the CLI
townhall schedule add "Weekly review" "Check STATUS.md and missing tests" --hours 168 --allowed-hours 09:00-21:00
townhall schedule list
townhall schedule tick --demo

# 6. Inspect and export saved sessions
townhall list
townhall show <session-id>
townhall export <session-id> -o report.md
```

## Development

```bash
pip install -e ".[dev]"
ruff check townhall tests
pytest -q
python -m build
```

The build produces a source archive and an installable wheel in `dist/`.
See [CHANGELOG.md](CHANGELOG.md) for release notes, and the
[release guide](docs/release.md) for installation, permission warnings, the
threat model, known limitations and rollback. Report vulnerabilities as
described in [SECURITY.md](SECURITY.md).

See [docs/architecture.md](docs/architecture.md) for the design, security model
(read-only + disposable worktrees), and roadmap (Phases 1–4).
