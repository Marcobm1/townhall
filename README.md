# Town Hall

Town Hall lets you [add an on-demand debate](#integrate-town-hall) to your
own orchestrator or agent harness. For example, put an **Ask the council**
button next to a draft plan. When you want a second opinion, send the plan
and your question to the models you choose.

Each model answers independently, then critiques the others' replies.
A moderator recommends a course of action and records any remaining
disagreements. The full transcript shows who changed their mind and why.

**[Try the council playground](https://marcobm1.github.io/townhall/)** ·
[See how it works](https://marcobm1.github.io/townhall/#how-it-works) ·
[Give your agent a task](#give-your-agent-a-task) ·
[Integrate in Python or Node](docs/integrate.md)

Choose a reading view. [Forum](https://marcobm1.github.io/townhall/#forum)
keeps the conversation in order, [Studio](https://marcobm1.github.io/townhall/#studio)
compares the latest replies and [Plaza](https://marcobm1.github.io/townhall/#plaza)
lets you follow a speaker. Switch views while typing a follow-up. The same
discussion keeps running.

Select two to four voices under **Models** and click **Apply & replay**. Try
**Review a repo** to debate a double-click bug in the fictional
`sample/cart` checkout. **Examples** shows the original three-reviewer
results and JSON. **Plan a run** lets you search example models, select a
reasoning level, pick a moderator and copy a dry run command. Planning
preserves the current conversation and draft. Click a provider name to go
straight to its models. For example, [open Claude](https://marcobm1.github.io/townhall/#plan/claude),
search for `Opus 5.6` and choose **High** to preview
`--claude-model claude-opus-5-6 --claude-effort high`.
The [offline HTML](townhall/playground.html) and GitHub Pages both use
scripted replies. Your text stays in the page.

## Join a live debate

With Python 3.11+ in a Town Hall checkout, start the local web UI.

```bash
python -m townhall.cli serve
```

1. Open <http://127.0.0.1:8765>, enter your question and choose two or more
   installed reviewers under **Modelos**. The local interface is in Spanish.
   Click a model in the sidebar to adjust the selection. **Cargar modelos**
   queries the selected Codex, Gemini (`agy`) or OpenCode CLI. Claude Code
   offers named versions and aliases. You can also enter an ID. OpenCode
   requires `provider/model`.
   Check **Razonamiento** and click **Aplicar**. Tool detection and catalogs
   do not verify account access or quota.
2. Optionally select a folder or click **Cargar mis repositorios de GitHub**.
   The latter uses an existing GitHub CLI login on your machine. Check the
   default branch, exact commit and visibility before sharing any code.
3. Check the call limit and recipients, then confirm. Select **Foro**,
   **Estudio** or **Plaza**. Type a comment and press
   Enter to redirect the discussion. Shift+Enter inserts a new line.

Replies appear as the tool emits text. Some tools buffer a full answer.
One-shot CLIs receive comments on their next turn. The optional follow-up
reserve lets each reviewer who missed a late comment answer once before
synthesis. Two reviewers and one critique round take five calls, up to seven
with that reserve. The room closes input before the final responses.

GitHub access is optional and read-only. Only the local server uses your
account. Participants inspect a temporary snapshot and can send code to
their providers. Read the [limits and data flow](docs/integrate.md#live-rooms)
before using private projects. To try the room offline, use
`python -m townhall.cli serve --demo` and click **Entrar en la sala**.

## Give your agent a task

**For a one-off review**

> Use https://github.com/Marcobm1/townhall to challenge the plan below.
> Use only the text I supply. Check for two available reviewers and stay
> within my permissions and budget. Tell me if the review is incomplete.
> Return the recommendation, a remaining objection and one check I can run.
> Do not edit my project or act on the advice.

**For an integration**

> Add an on-demand second opinion to this project using https://github.com/Marcobm1/townhall.
> Follow the [integration guide](docs/integrate.md) and reuse our model clients.
> Test a disagreement, a missing reply and a failed critique with simulated
> reviewers. Show what changed and how to undo it. Stay offline until I
> authorize the recipients, inputs and budget for live calls.

## Try it offline

The Python library and CLI require Python 3.11+ and have no runtime dependencies.

```bash
git clone https://github.com/Marcobm1/townhall.git
cd townhall
python -m townhall.cli demo
```

This excerpt comes from the scripted demo. You don't need model accounts or API keys.

> **Should a chat app retry a message after a timeout?**
>
> **Gemini** — Retry once in the background. A brief loss of signal shouldn't make me tap Send again.
>
> **Codex** — What if the server saved the message but its reply got lost? Sending it again could post it twice.
>
> **Gemini, after reading the other replies** — I'd only retry if the server can recognize the original message.

The group agrees on reusing the message ID. They still disagree about
whether to retry automatically or wait for the sender to tap Retry.

To try the local web interface in Spanish, run
`python -m townhall.cli serve --demo` and open <http://127.0.0.1:8765>.
The same server includes the [playground](http://127.0.0.1:8765/playground).

## Integrate Town Hall

Run the [Python example](examples/python/ask_council.py) or the
[Node example](examples/node/ask-council.mjs) after installing the package.
Both use simulated replies. For a single JSON result from the command line,
try `townhall demo --no-guest --json`.

If your harness already calls models, reuse that code. Install Town Hall
with `python -m pip install .` from the cloned repository. Then call this
function only when someone requests a debate.

```python
from townhall import CallableAdapter, Participant, SessionConfig, TownHallEngine


def ask_council(question, model_ids, call_model):
    def reply(turn):
        return call_model(
            model=turn.participant.model,
            system=turn.system_prompt,
            prompt=turn.user_prompt,
            timeout=turn.timeout_seconds,
        )

    participants = [
        Participant(id=model_id, name=model_id, provider="host", model=model_id)
        for model_id in model_ids
    ]
    config = SessionConfig(topic=question, participants=participants, language="en")
    session = TownHallEngine(CallableAdapter(reply)).run(config)
    return session.review_result()
```

Pass at least two distinct model IDs. Adapt `call_model` to your client's
API. It should return text, support parallel calls and keep each turn
read-only. Check `result["review_complete"]` before displaying advice.
On an incomplete review, `result["conclusion"]` is `None`. Keep the original
session if you need the full transcript. Your harness decides what happens next.

See the [integration guide](docs/integrate.md) for subprocess examples, failure
handling and the JSON contract, and [host integration](docs/architecture.md#1-host-integration)
for progress events, cancellation and storage.

## Review a repository

In an active virtual environment, run these commands from the Town Hall
directory to install the CLI and check which model tools are available.

```bash
python -m pip install .
townhall adapters
townhall doctor --workspace .
```

Preview a two-person council on this checkout. `--dry-run` checks for local
tools, prints the commit and counts calls. It saves no session and calls no models.

```bash
townhall run "Which failure cases are missing from the tests?" --workspace . --lang en --participants codex,claude --dry-run
```

Expect **five calls** for two opening replies, two critiques and a synthesis.
The first reviewer moderates unless you set `--moderator`. Confirm the recipients,
input and budget before removing `--dry-run`. Live reviews can send code to
providers and use quota. Detection cannot verify logins, pricing or model access.
For a local form with a confirmation step, run `townhall serve` on loopback.

Choose from `codex`, `claude`, `gemini` (via `agy`) and `opencode` (requires
`--opencode-model provider/model`). With `--participants` there is no guest
unless you supply `--guest-pool`. Without it the original roster of Gemini,
Codex and Claude votes on an OpenCode guest unless you pass `--no-guest`.
See [planning a review](docs/integrate.md#before-a-live-review) for JSON,
model IDs and how to send a draft on stdin.

Repository reviews use a temporary Git checkout of `HEAD` by default, so uncommitted changes
stay out of the discussion. With the default roster a workspace requires this
checkout because `agy` can edit files. If isolation is unavailable, the run
stops before calling any model. A checkout alone cannot restrict a CLI's access
to other files. Read the [permissions and limitations](docs/release.md#4-permissions-and-warnings)
before reviewing private code.

## Run another discussion

- **Council** is the default. Models answer independently, then critique each other's replies. Use `--rounds` to set the number of critique rounds.
- **Open floor** lets speakers build on earlier turns. Try `townhall demo --mode open_floor --max-turns 6`.
- **Recurring reviews** run on a schedule while the local server is running. See `townhall schedule --help`.

The CLI saves sessions in SQLite at `~/.townhall/townhall.sqlite3`.
Run `townhall list` and replace `SESSION_ID` below with the ID you want.

```bash
townhall show SESSION_ID
townhall export SESSION_ID -o review.md
```

## Development

```bash
python -m pip install -e ".[dev]"
ruff check townhall tests examples
pytest -q
python -m examples.build_playground --check
python tests/check_wheel.py
```

The last check needs Node.js. It runs `python -m build` and tests the installed
wheel outside the checkout. See the [playground notes](docs/integrate.md#maintaining-the-playground)
for refreshing the scripted sessions.

See the [architecture](docs/architecture.md) for the Python adapter interface
and [workflow journal](docs/orchestration-journal.md) for the experimental
orchestration features. The [roadmap](docs/team-roadmap.md) tracks upcoming work.

[MIT license](LICENSE) · [Changelog](CHANGELOG.md) · [Security policy](SECURITY.md)
