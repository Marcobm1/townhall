# Give a project an on-demand second opinion

Work from the consuming project's rules. Decide whether this is a one-off
question or an explicit action to keep in an app. Start with simulated
reviewers and no workspace, credentials or background job.

## Try it without a model

Open the [public playground](https://marcobm1.github.io/townhall/) or
download [playground.html](../townhall/playground.html). Its examples let
you remove a reviewer, lose a critique round or interrupt synthesis. Compare
**Verdict** and **JSON**. **Try your own question** prepares text locally for
your agent. It never submits that text. **Plan a run** lets you select
reviewers and copy a dry run for a local checkout. Only a local command
can check which tools are installed.

For a real engine run with scripted replies, use a fresh Python 3.11+ virtual
environment. From this checkout run the following commands. Installation may
need the network to obtain the build tools.

```bash
python -m pip install .
python examples/python/ask_council.py
townhall demo --no-guest --json
node examples/node/ask-council.mjs
```

The Python example runs in memory. It prints one recommendation and two
incomplete reviews, then checks all three. Node is optional and uses the
installed Python CLI. CLI sessions persist in SQLite. Set `TOWNHALL_DB` to a
temporary database path for disposable tests. Pin the reviewed commit or
wheel in the host's dependency file. The distribution is `ai-townhall` and
the import is `townhall`.

## Connect an existing model client

Use [ask_council](../examples/python/ask_council.py) from a button or command.
Pass two distinct model IDs. Replace the scripted callback with a function that
takes one `TurnRequest` and returns non-empty text. For example, adapt the
following call to your client's interface.

```python
def reply(turn):
    return client.complete(
        model=turn.participant.model,
        system=turn.system_prompt,
        prompt=turn.user_prompt,
        timeout=turn.timeout_seconds,
    )

session = ask_council(question, approved_model_ids, reply, cancel_event=stop)
result = session.review_result()
if result["review_complete"]:
    report = result["conclusion"]
    display(report["conclusion"], report["disagreements"], report["action_items"])
else:
    explain_gap(result)
```

Use a new conversation per call, disable tools, support concurrent requests
and enforce timeouts. Avoid putting sensitive text in exceptions. The full
session records errors. The call blocks, so a UI can start it on a worker.
Set the `threading.Event` passed as `stop` to request cancellation and have
the client honor `turn.cancel_event` to interrupt calls in flight.

With two models and no guest, one critique round means five model calls.
Set `debate_rounds=0` on `SessionConfig` for two opinions and a synthesis
without peer critique. Synthesis has its own timeout after the discussion
budget. The CLI has a different roster. Its three core participants make
seven calls with `--no-guest` and one critique round, or normally twelve
with guest selection and no replacements.

## Call from another language

Use the [Node example](../examples/node/ask-council.mjs) as a subprocess
pattern. Use an argument array without a shell. Keep stdout and stderr
separate. Set `TOWNHALL_PYTHON` for this example to choose a specific Python
interpreter. Use `--stdin` on the Node example to inspect a saved compact
result. It reads one JSON object. The CLI uses Town Hall's own adapters.
A host that needs to supply every model reply can use the Python callback.

```bash
townhall demo --no-guest --json
townhall show SESSION_ID --json
```

Substitute the first result's `id` for `SESSION_ID`. A run that returns a
session writes one JSON object to stdout. Phase names go to stderr.
`demo` and `run` exit 0 for completed sessions, including partial ones, and
1 for failed or cancelled sessions. `show` exits 0 when a record exists,
regardless of its state. Invalid input, a missing session or a process error
can produce no result. Check the exit status and schema before showing
advice. Never use a broken pipe, invalid JSON or a timeout as approval to retry.

## Compact result v1

`session.review_result()` and `--json` on `demo`, `run` and `show` share this
contract. A host should tolerate extra fields and reject unknown versions.

| Field | Meaning |
| --- | --- |
| `schema_version`, `id`, `mode` | Integer 1, session ID and discussion protocol. |
| `status` | Lifecycle state, one of `running`, `completed`, `cancelled`, `failed`. |
| `partial` | The existing recovery flag for a completed session with a missing speaker or failed synthesis. |
| `participant_ids`, `missing_participant_ids` | Selected seats and those with no usable substantive reply. Votes and synthesis do not count as replies. |
| `critique_replies`, `critique_attempts` | Successful and attempted critique turns. Zero attempts is valid in open floor or with zero critique rounds. |
| `failed_turns` | Unsuccessful discussion turns with `participant_id`, `phase` and `round`. Excludes votes, synthesis and a replaced guest's failures. |
| `synthesis_failed`, `budget_reached` | Failure of the last moderator turn and exhaustion of discussion time. |
| `review_complete` | Requires a completed review with at least two participants, no missing voice, no failed discussion turn, no budget stop and a usable final report. |
| `conclusion` | Null unless complete. Otherwise a report with `moderator_id`, `moderator_name`, `summary`, `conclusion`, `agreements`, `disagreements`, `action_items`. |

For instance, both reviewers may answer initially and then time out during
critique. The session can have `status="completed"` and `partial=false` while
`review_complete=false`. A complete review can still contain disagreement.
It confers no authority to edit, merge or execute a plan.

The compact response omits the topic, raw transcript, error details and
workspace field. The model's own prose may still quote sensitive information.
Use the full `SessionRecord` or the server's existing session endpoint for
diagnosis and [approved recovery](team-roadmap.md#recovery-contract).

## Before a live review

Start with a preview. Both commands below stay offline and skip SQLite.

```bash
townhall doctor --participants codex,claude --moderator claude --json
townhall run "Are retries safe?" --participants codex,claude --rounds 1 --dry-run
```

Use the first command for tool discovery without a question. Use the second
with the exact options you would send. Both accept `--json`. A v1 preview
has `kind="preview"`, selected participants and model IDs, the input source
and character count, workspace details, time limits, retention and a call
breakdown. Check `ready` and `issues`. A blocked preview exits 1. Invalid
arguments exit 2. A preview omits the question, executable paths and file names.
It cannot establish account access, token counts or price.

Choose at least two distinct seats. Use `--codex-model`, `--claude-model`
or `--gemini-model` for explicit IDs, otherwise the corresponding CLI uses
its default. OpenCode requires `--opencode-model provider/model`. Verify
that your selected tools actually use independent models. The preferred
moderator defaults to the first selected seat. If it fails, a responding
participant can synthesize. Guests require an explicit `--guest-pool` with
this selection. The local `townhall serve` form also previews a guest-free
run and checks the tools and Git revision again on confirmation.

| Full run | Expected calls | Maximum calls |
| --- | ---: | ---: |
| Two selected speakers, zero critique rounds | 3 | 3 |
| Two selected speakers, one critique round | 5 | 5 |
| Default three speakers, `--no-guest` | 7 | 7 |
| Default three speakers with guest election | 12 | 14 |

Use `townhall.estimate_calls(config)` from Python. Each count covers Town Hall
adapter invocations. A provider CLI might make additional requests internally.
Council mode adds one opening and one turn per critique round per participant,
then one synthesis. A guest adds a vote per core speaker and up to two
replacement attempts. Open floor uses the turn cap in place of openings
and critiques. Synthesis has a separate timeout. Cancellation, missing
replies and time limits may shorten a run.

For a draft or patch, supply up to 12,000 bytes of UTF-8 on standard input.
An agent can pipe a reviewed text buffer without putting it in the command
line. This example uses a POSIX shell and a hand-picked file.

```bash
townhall run - --participants codex,claude --dry-run --json < selected-patch.txt
```

Keep `--workspace` off when using stdin. Removing `--dry-run` starts the
live session and stores the transcript, including the supplied question.
Review the selected content first. A local CLI starts in an empty directory
for a question-only run. Its permissions still depend on the adapter.

Confirm the input, recipients, permitted tools, retention and budget. A CLI
on the path does not prove a login is valid. For the [repository example](../README.md#review-a-repository),
a disposable checkout sees committed files only. A draft can be sent as
explicitly approved text through a host callback. Do not give edit-capable
tools an unisolated workspace. See the [limitations](release.md#4-permissions-and-warnings).
To remove an integration, disconnect its action, remove its dependency and
review any database or exports under the host's retention policy.

## Maintaining the playground

The [fixture builder](../examples/build_playground.py) uses the engine and
scripted replies to record two questions under four conditions each. The
standalone HTML file contains the resulting data, styles and script. No
runtime network, model client or JavaScript package is required. This keeps
the public demo separate from the local server with provider access.

Run `python -m examples.build_playground` after changing those fixtures or
the result contract. Run `python -m examples.build_playground --check` to
compare the embedded results against fresh engine runs. Use only synthetic
examples. Open the file directly or visit `/playground` on the local server.

GitHub Pages serves only `index.html` and `.nojekyll` from the root of
`gh-pages`. The latter disables site generation. Publication is explicit
so changes to the local server or provider settings cannot be deployed
with the demo. To update the site after reviewing a change, check the
fixtures, copy `townhall/playground.html` to `index.html` in a clean
`gh-pages` checkout, inspect the diff and publish that branch to origin.
Compare the public HTML with the reviewed file after normalizing line endings.
Revert the deployment commit on that branch to roll back an update.
