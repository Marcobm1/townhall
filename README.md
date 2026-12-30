# Town Hall

Get a few AI models to argue about your question before you decide. They
answer without seeing each other, then they look for holes in the other
answers, and one of them writes up what they settled and what they didn't.

This bit comes from the scripted demo:

> **Should a chat app retry a message after a timeout?**
>
> **Gemini:** Retry once in the background. A brief loss of signal shouldn't make me tap Send again.
>
> **Codex:** What if the server saved the message but its reply got lost? Sending it again could post it twice.
>
> **Gemini, after reading the others:** I'd only retry if the server can recognize the original message.

They end up agreeing to reuse the message ID. They never agree on whether the
app should retry by itself or wait for someone to tap Retry, and the write-up
says so.

**[Open the demo](https://marcobm1.github.io/townhall/)** ·
[How it works](https://marcobm1.github.io/townhall/#how-it-works) ·
[Run a real one](#join-a-live-debate) ·
[Add it to your project](#integrate-town-hall)

You can use it in the browser, from the terminal or inside your own agent.
That last one is why it exists. Picture an **Ask the council** button next to
a plan your agent has just written.

## The demo

The [demo](https://marcobm1.github.io/townhall/) plays a scripted debate in your
browser. There's no account and nothing you type leaves the page. Read it as a
thread in [Forum](https://marcobm1.github.io/townhall/#forum), compare the latest
answers in [Studio](https://marcobm1.github.io/townhall/#studio) or follow whoever is
talking in [Plaza](https://marcobm1.github.io/townhall/#plaza).

Some things to try:

- Write a message halfway through. The answers you get are scripted too.
- Swap the models under **Models** and click **Apply & replay**.
- Click **Review a repo** to see them discuss a double-click bug in a made-up shop.
- Open **Examples** to see what you get when a model doesn't answer.
- Click a model's name to pick its version and reasoning level, then copy the
  command. [Here it is with Claude](https://marcobm1.github.io/townhall/#plan/claude).

It's all [one HTML file](townhall/playground.html), so you can also download it
and open it offline.

## Join a live debate

This one uses real models, through the command-line tools you already have.
You need Python 3.11 or newer. From a Town Hall checkout, run:

```bash
python -m townhall.cli serve
```

Then open <http://127.0.0.1:8765>. This interface is in Spanish, so the button
names below are too.

1. Write your question and pick at least two models under **Modelos**. Click
   one to choose its version and its reasoning level (**Razonamiento**), then
   click **Aplicar**. **Cargar modelos** asks the Codex, Gemini (`agy`) or
   OpenCode tool what it offers. You can also type an ID. OpenCode needs it as
   `provider/model`.
2. If it's about code, choose a folder or click **Cargar mis repositorios de
   GitHub**, which uses the GitHub CLI login on your computer. Check the branch,
   the commit and whether the repo is private before you share it.
3. Check who will get your question and how many calls it can make, then confirm.

You can switch between **Foro**, **Estudio** and **Plaza** while they talk. To
join in, type a comment and press Enter. Shift+Enter starts a new line.

Before you use it for something that matters:

- Your comments arrive on each model's next turn. If you leave the extra reply
  on, anyone who missed your last comment gets one more turn to answer it. The
  room stops taking comments before the last replies come in.
- Two models and one round of critique make five calls. With those extra
  replies it can reach seven.
- Some tools show their answer as they write it. Others send it all at once.
- Town Hall can tell that a tool is installed. It can't tell if you're logged in
  or have any quota left.
- GitHub access is optional and read-only. The models read a temporary copy, but
  what they read can be sent to their providers. Read the
  [limits and data flow](docs/integrate.md#live-rooms) before you use a private project.

To try the same room without real models, run
`python -m townhall.cli serve --demo` and click **Entrar en la sala**.

## Give your agent a task

You can paste one of these into your coding agent. This one gets you a second
opinion on a plan:

> Use https://github.com/Marcobm1/townhall to challenge the plan below.
> Use only the text I supply. Check for two available reviewers and stay
> within my permissions and budget. Tell me if the review is incomplete.
> Return the recommendation, a remaining objection and one check I can run.
> Do not edit my project or act on the advice.

And this one adds Town Hall to a project:

> Add an on-demand second opinion to this project using https://github.com/Marcobm1/townhall.
> Follow the [integration guide](docs/integrate.md) and reuse our model clients.
> Test a disagreement, a missing reply and a failed critique with simulated
> reviewers. Show what changed and how to undo it. Stay offline until I
> authorize the recipients, inputs and budget for live calls.

## Try it offline

You need Python 3.11 or newer. There's nothing else to install and you don't
need accounts or API keys.

```bash
git clone https://github.com/Marcobm1/townhall.git
cd townhall
python -m townhall.cli demo
```

That prints the whole debate from the top of this page, plus a guest model the
others vote in. For the browser version, run `python -m townhall.cli serve --demo`
and open <http://127.0.0.1:8765>. The public demo is there too, at
[/playground](http://127.0.0.1:8765/playground).

## Integrate Town Hall

Install it from the cloned repository with `python -m pip install .` and run the
[Python example](examples/python/ask_council.py) or the
[Node example](examples/node/ask-council.mjs). Both use made-up replies, so you
can see it work before you connect any model.

If your project already calls models, keep that code and hand it over:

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

Pass at least two different model IDs and adapt `call_model` to your client. It
has to return text and cope with parallel calls, and it must not let a model
change anything. Each debate makes several calls, so start one only when
someone asks for it.

Check `result["review_complete"]` before you show the advice. If a reply or a
critique is missing it will be `False` and `result["conclusion"]` will be `None`. Keep
`session` if you want the full transcript. Town Hall never acts on the result.
That part is up to your code.

From the command line, `townhall demo --no-guest --json` prints a single JSON
result. The [integration guide](docs/integrate.md) covers other languages,
errors and the JSON format. For progress events, cancelling and storage, see
[host integration](docs/architecture.md#1-host-integration).

## Review a repository

From the Town Hall folder, with a virtual environment active, install the
command and see which model tools it finds:

```bash
python -m pip install .
townhall adapters
townhall doctor --workspace .
```

Then do a dry run. It checks your tools, shows the commit it would use and
counts the calls. It doesn't call a model or save anything.

```bash
townhall run "Which failure cases are missing from the tests?" --workspace . --lang en --participants codex,claude --dry-run
```

This one comes to **five calls**: two answers, two critiques and the write-up.
If you're happy with who gets your code and how many calls it makes, take
`--dry-run` off to run it for real. That uses your quota. A dry run can't tell
you the price, or whether you're logged in and have access to a model. If you
prefer a form, `townhall serve` has the same check before it sends anything.

You can choose from `codex`, `claude`, `gemini` (through `agy`) and `opencode`,
which also needs `--opencode-model provider/model`. The first one writes the
conclusion unless you set `--moderator`. If you leave out `--participants`, you
get Gemini, Codex and Claude, and they vote for an OpenCode model to join them.
`--no-guest` skips that vote. When you do pick the participants, nobody else
joins unless you add a `--guest-pool`. There's more on model IDs, JSON and
sending a draft on stdin in [planning a review](docs/integrate.md#before-a-live-review).

The models work on a temporary checkout of your last commit, so they won't see
uncommitted changes. `agy` is able to edit files, so if Gemini takes part and
that checkout can't be made, the run stops before calling anyone. The checkout
doesn't stop a tool from reading other files on your computer. Read the
[permissions and limitations](docs/release.md#4-permissions-and-warnings) before
you review private code.

## Other kinds of debate

What you've seen so far is a council: separate answers first, critique after.
`--rounds` sets how many times they critique each other, from 0 to 3.

When an idea is still half-baked, an open floor works better. They take turns
and each one reads everything said before:

```bash
townhall demo --mode open_floor --max-turns 6
```

You can also repeat a review every so often, as long as the local server is
running. `townhall schedule --help` explains how.

Debates you run from the command line are saved in `~/.townhall/townhall.sqlite3`.
List them, then use an ID to read one or export it:

```bash
townhall list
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

The last one needs Node.js. It builds the package and tests it from outside the
checkout. If you change the scripted debates, see the
[playground notes](docs/integrate.md#maintaining-the-playground).

The [architecture](docs/architecture.md) explains how to write an adapter in
Python. There are also some experimental orchestration features, described in the
[workflow journal](docs/orchestration-journal.md), and a
[roadmap](docs/team-roadmap.md) with what comes next.

[MIT license](LICENSE) · [Changelog](CHANGELOG.md) · [Security policy](SECURITY.md)
