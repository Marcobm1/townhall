# AGENTS.md — working on Town Hall

Town Hall is an open-source multi-agent deliberation library and CLI designed to
run standalone and mount inside [Huo / Baton](https://github.com/Marcobm1/baton).
Read `README.md` and `docs/architecture.md` first. For future product direction,
read [docs/orchestration-vision.md](docs/orchestration-vision.md): the planned
collaborative orchestrator belongs here, with rotating AI leadership and a
standalone design embeddable in Huo. This does not authorize implementation or
relax the current read-only deliberation rules. The executable roadmap is in
[STATUS.md](STATUS.md); its design and phase gates are explained in
[docs/orchestration-plan.md](docs/orchestration-plan.md). The owner's four
product requirements are binding for this roadmap: initial lead recommendation
and human confirmation, maximum in-mandate autonomy, colleague-agreed handoffs,
and general-purpose work from the start. Do not confuse these requirements with
permission to bypass existing execution safeguards.

- Talk to the owner (Marco) in Spanish; code, comments, docs and commits in English.
- Marco builds this to learn: explain the *why* of each step in the conversation
  (alternatives, trade-offs, new concepts with an example, what each part of a
  command does, the cause of any failure), and record important decisions in `docs/`.
- Keep the core package (`townhall/`) standard-library only unless Marco
  approves an optional extra, and pin all dependencies to exact versions in
  `pyproject.toml`.
- **Read-only by design:** Town Hall participants review, debate, and synthesize
  — they must NEVER mutate the target repository. Any CLI adapter that can edit
  files (such as `agy`) must run inside a disposable git worktree or strict
  read-only boundary.
- **No secrets in the repo:** never read, store, or forward provider credentials;
  strip host secrets from subprocess environments.
- **GitHub Actions:** `permissions: {}` at top level, minimal per-job permissions,
  only GitHub-made `actions/*` pinned to a full commit SHA with the version in a comment.
- Run linter and tests before finishing: `pip install -e ".[dev]" && ruff check townhall tests && pytest -q`.

## Project status (Baton / Huo)

This repository is tracked with [Baton / Huo](https://github.com/Marcobm1/baton).
`STATUS.md` is the single source of truth for where the project stands.

- **Before you start:** read `STATUS.md`. Its `next` field and its "Next" list
  say what comes next. If the owner asked for something else, do that.
- **When you finish a work session that changed anything** (code, docs, data,
  decisions), update `STATUS.md` in the same commit or pull request:
  - front matter: `updated` = today (YYYY-MM-DD), `updated_by` = your tool
    (`claude-code`, `codex`, `gemini`, `antigravity`, `human`, ...), `next` = the
    next concrete step. Change `status` or `priority` only when the owner decides it;
  - tick finished tasks (`- [x]`) and add new ones (`- [ ]`) under "Next";
    prefix actions only Marco can take with `(Marco)`. For an ongoing project,
    make the first unchecked agent task something an agent can complete
    independently: a short title and a description indented by two spaces,
    with the work and how to verify it, even if provisional. Set `next` to the
    same title. Add a line `Recommended: <agent>, <model>, <effort>` to its
    description (agent: claude-code, codex, gemini, opencode or local) with
    what fits it best; if it must be done in another repository, add
    `Repo: <owner/repo>`. Prefix finished titles with YYYY-MM-DD when the
    completion date is known;
  - then compare the other unchecked tasks with what you just did: tick any
    your work finished, made obsolete or duplicated, with the date and a short
    reason (`- [x] [AP-03] YYYY-MM-DD Obsolete: covered by AP-02`) instead of
    deleting it, and fix dependencies it made wrong. Leave owner-only tasks and
    unrelated tasks alone, and list these changes in your report;
  - if `## Next` uses task-map groups (`### Group (PFX)`), task IDs (`[AP-01]`),
    dependencies (`(after: AP-00)`), or two-space indented subtasks (`  - [ ] …`),
    preserve them (when ticking a task with an ID, place the date after the ID:
    `- [x] [AP-01] YYYY-MM-DD Title`);
  - update "Blockers" and "Decisions" if they changed;
  - add one line at the top of "Log": `- YYYY-MM-DD (tool): what changed`.
- Keep it short: `STATUS.md` is a dashboard, not a diary, and every agent reads
  it before starting. One line per finished task (no description), decision
  and log entry; put the detail in the repository's docs and link it. What
  only grows leaves the file: keep the last 3 "Done recently" lines, the last
  6 log lines and at most 8 decisions (those that shape daily work, newest
  first). When `baton check STATUS.md` warns, run `baton status compact`: it
  moves finished tasks to `docs/tasks-done.md`, older decisions to
  `docs/decisions.md` and older lines to `docs/history.md`. `(after: …)` may
  name an archived task: Baton reads the archive, agents need not.
  `baton check` warns over 10 KB, per section past its cap, and for a line
  over 300 characters.
- Never put secrets, tokens, passwords or personal data in `STATUS.md`.
