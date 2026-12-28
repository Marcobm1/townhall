# Town Hall

Ask several AI models the same question. They answer independently, then
read each other's replies and challenge the parts they disagree with.
A moderator writes a recommendation and records any disagreements.
You can read the full transcript to see who changed their mind and why.

Town Hall is a Python library and command-line tool. It runs locally with
Python 3.11+ and has no runtime dependencies.

## Try it offline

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

## Review a repository

In an active virtual environment, run these commands from the Town Hall
directory to install the CLI and check which model tools are available.

```bash
python -m pip install .
townhall adapters
townhall doctor --workspace .
```

The following command asks Gemini (`agy`), Codex (`codex`) and Claude Code
(`claude`) to review Town Hall itself. Sign in to those tools first.
Live reviews send prompts and potentially code to providers and use your quota.

```bash
townhall run "Which failure cases are missing from the tests?" --workspace . --lang en --no-guest
```

By default, the three models vote on a guest from OpenCode. The example
skips that vote with `--no-guest`. Use `--guest-pool` to supply a
comma-separated list of OpenCode model IDs.

By default, reviews use a temporary Git checkout of `HEAD`, so uncommitted changes
stay out of the discussion. A checkout alone cannot restrict a CLI's access
to other files. Read the [permissions and limitations](docs/release.md#4-permissions-and-warnings)
before reviewing private code.

## Run another discussion

- **Council** is the default. Models answer independently, then critique each other's replies. Use `--rounds` to set the number of critique rounds.
- **Open floor** lets speakers build on earlier turns. Try `townhall demo --mode open_floor --max-turns 6`.
- **Recurring reviews** run on a schedule while the local server is running. See `townhall schedule --help`.

Town Hall saves sessions in SQLite at `~/.townhall/townhall.sqlite3`.
Run `townhall list` and replace `SESSION_ID` below with the ID you want.

```bash
townhall show SESSION_ID
townhall export SESSION_ID -o review.md
```

## Development

```bash
python -m pip install -e ".[dev]"
ruff check townhall tests
pytest -q
python -m build
```

See the [architecture](docs/architecture.md) for the Python adapter interface
and [workflow journal](docs/orchestration-journal.md) for the experimental
orchestration features. The [roadmap](docs/team-roadmap.md) tracks upcoming work.

[MIT license](LICENSE) · [Changelog](CHANGELOG.md) · [Security policy](SECURITY.md)
