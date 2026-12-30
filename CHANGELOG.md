# Changelog

## Unreleased

- Stop cutting [long debates](docs/architecture.md#long-debates). Prompts reach every CLI through standard input, so Claude Code, Codex and OpenCode take 200,000 characters and Gemini 95,000, up from 22,000. An answer may take ten minutes, up from two or three, and every planned round runs unless you set an overall limit. **`max_duration_seconds` now defaults to 0 (no limit) and `turn_timeout_seconds` to 600.** Adapters declare `max_prompt_chars`.
- Let a round that has started finish. Near the limit it got only the seconds left, which spent the calls and lost the answers. `budget_reached` now means that something was skipped.
- Ask for minutes per answer and an optional overall limit in the web forms, and show the longest a run can take in the plan.
- Stop running models on Ctrl+C and when the server closes, and save the session. They kept running without a time limit.
- Treat an empty or failed final answer from Claude Code or Gemini as an error. Outside live rooms it was saved as raw JSON and could pass for a report.
- Keep only the last message of an OpenCode turn, as with the other CLIs, and send prompts to every CLI without changing line breaks on Windows.
- Keep a disagreement that the moderator writes as text instead of a list. It was dropped.
- Make `OpenAIHTTPAdapter` obey Stop and its time limit while the server is silent, and stop telling models without file access to read files.
- Refuse a [council's approval](docs/orchestration-journal.md#hu-07-scoped-colleague-turns-and-usage) when an answer is missing, the moderator's report cannot be read or the council did not see the cited evidence whole. Tell councils which evidence is unusable.
- Mark a file that `FileEvidenceReader` cut at `max_bytes` as truncated, so it cannot support an approval. List evidence that did not fit by ID.
- Refuse replies from leads and reviewers with two different JSON objects or two findings for one criterion, and evidence items that share an ID. The last or the first one won silently.
- Send leads the whole objective, workflow state and handoff offer, with the mandate's limits. Anything past 8,000 characters was cut without telling them.
- Look at each schedule again right before it runs. A tick no longer starts a review that was paused, deleted or already run while an earlier one was working, even from another process.
- Refuse a schedule whose hours or limits could never run, accept `24:00` as an end time and show the time limits in both schedule lists.
- Refuse an approval that cites [evidence the reviewer did not see whole](docs/orchestration-journal.md#hu-07-scoped-colleague-turns-and-usage). Evidence items share the prompt fairly, and a result with no whole item is rejected without a model call. **Hosts must split evidence longer than about 19,000 characters.**
- Show a lead the current plan when it amends it, and the goal and plan when leadership changes hands.
- Count a scheduled review when it starts, so a restart does not repeat it and spend quota again. A schedule that cannot run is saved as a failed session and no longer blocks the others.
- Mark a review as incomplete when the moderator's JSON cannot be read. Answer forms with bad numbers with a 400, and drop old finished runs from server memory.
- Rewrite [what each model is told](docs/architecture.md#what-each-model-is-told) in a debate. Models answer the question first, check each other's claims and keep to a length. The moderator reports disagreement instead of looking for a consensus.
- Keep a model's last valid answer in the discussion when one of its replies fails, and tell the moderator who did not answer.
- Keep a CLI answer that was already complete when a helper process outlives the CLI. It was recorded as empty. An empty Codex answer is now an error.
- Leave Claude Code's private project notes out of debates, because every answer is shown to models from other providers.
- Shorten long answers from the middle, so the moderator still gets how they end. Long open discussions stay within the prompt limit.
- Apply `Participant.persona` to every turn except the final report, and accept languages other than English and Spanish in `SessionConfig.language`.
- Rewrite the README and the **Examples** page in plain language. The README now opens with a debate and separates what to try in the demo from what a live run needs.
- Replace the columned building with a new icon, three seats facing a table, in the demo, local pages and favicon.
- Explain each step, discussion mode and view in [How it works](https://marcobm1.github.io/townhall/#how-it-works). Demo pages have their own links, so Back works, and a paused replay resumes when you return to it.
- Identify Codex, Claude, Gemini and OpenCode by their [product marks](docs/room-design.md#provider-marks) in the demo, room, local setup and report. A guest model gets a neutral mark. Keep the conclusion in view when a debate ends, show the planned model in the sidebar and label report phases in Spanish.
- Open the planner from a provider name and choose a specific Claude version and reasoning level. Search by label or ID, navigate with the keyboard and keep the selection through confirmation and synthesis.
- Search models, select reasoning effort and preview a command in **Plan a run**. Use the same picker in local setup with optional Codex, Gemini and OpenCode catalogs. Refresh both themes, switches and buttons across all three views.
- Switch between [Forum, Studio and Plaza](docs/room-design.md) during a debate. Choose demo participants or select detected tools in the local sidebar, with optional OpenCode model discovery.
- Follow individual speakers in a [live room](README.md#join-a-live-debate), send comments during discussion and optionally reserve bounded follow-up calls. Persist interventions and report which prompts received them.
- Select owned GitHub repositories in the live loopback UI and confirm the exact revision and recipients before reviewing a temporary copy.
- Replay three scripted debates and four outcomes in the [public playground](https://marcobm1.github.io/townhall/). Plan a run, copy a dry run command or download the [offline HTML](townhall/playground.html).
- Select reviewers, models and a preferred moderator with `--participants` or the local form. Preview inputs and call limits with `run --dry-run` and `doctor --participants`. Accept bounded UTF-8 input on stdin.
- Save the final session before notifying local web clients to refresh.
- Add [Python and Node integrations](docs/integrate.md) and a compact v1 result via `SessionRecord.review_result()` and `demo`, `run` and `show --json`. Mark incomplete reviews in Markdown and the local web UI.
- Treat empty and non-text model callback returns as failed turns.
- Block model calls when a requested workspace lacks isolation and a participant or eligible guest requires it. This includes the default Gemini CLI even with `--no-worktree`.

- Run `townhall demo` without a title to try a scripted debate about retrying chat messages. The demo also appears in the local web interface.
- Rename the Markdown report's guest selection heading to `Guest Vote`.
- The local web UI rejects requests with a non-loopback `Host` header when bound to loopback, which blocks DNS rebinding.
- `townhall serve` warns when bound to a non-loopback address, and `townhall run` warns when the workspace is not isolated in a disposable worktree.
- Add the [release guide](docs/release.md) (install, demo, export, permissions, threat model, secrets, licenses, limitations, rollback) and `SECURITY.md`.

## 0.1.0 — 2026-12-01

- Run a structured council with a consensus-selected guest, or a time-limited open discussion. Save the transcript, summary and action plan in SQLite and export them to Markdown.
- Try a council offline with `townhall demo`, or use read-only CLI adapters with disposable Git worktrees for repository reviews.
- Schedule recurring reviews and follow live sessions in the standalone web UI.
- Inspect local CLI versions and workspace Git status with `townhall doctor`.
- Install the Python 3.11+ library and CLI from a wheel with zero runtime dependencies.
