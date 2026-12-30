# Release guide and security review

This guide covers installing, trying and exporting Town Hall. It also covers the
permissions each part uses, the threat model, known limitations and how to roll
back a release. It builds on the GN-05 package (`ai-townhall` 0.1.0, wheel and
source archive) and on the orchestration work up to RL-01.

Publishing a release is the owner's decision (RL-03). This guide does not
publish anything.

## 1. Install

Town Hall needs Python 3.11 or newer and has **no runtime dependencies**.

```bash
# From a wheel built with `python -m build` (see section 6)
pip install dist/ai_townhall-0.1.0-py3-none-any.whl

# From a source checkout, for development
pip install -e ".[dev]"
```

Use a virtual environment (`python -m venv .venv`) so the `townhall` command
does not mix with other tools. The database lives in
`~/.townhall/townhall.sqlite3` unless you pass `--db` or set `TOWNHALL_DB`.

Real sessions use CLIs you have already installed and logged in to:
`claude` (Claude Code), `codex`, `agy` (Gemini) and `opencode`. Town Hall never
asks for or stores their credentials. Check what it finds before a live run:

```bash
townhall adapters                  # which CLIs are on PATH
townhall doctor --workspace .      # CLI versions and Git status, no model call
townhall doctor --participants codex,claude --json  # tools and expected calls
```

## 2. Demo without models or network

The [public demo](https://marcobm1.github.io/townhall/) and the packaged
`playground.html` contain the same scripted sessions. Pages serves static
files only. See [publishing the playground](integrate.md#maintaining-the-playground)
for the separate update and rollback process.

```bash
townhall demo
townhall workflow-demo --output-dir traces/   # orchestration demo, repo and folder objectives
townhall serve --demo                         # web UI on http://127.0.0.1:8765 with mock models
```

`demo` and `serve --demo` replay a scripted example about retrying chat
messages. The example shows a change of position and a remaining disagreement.
You can supply a title with `townhall demo "My session"`. It only labels
the saved session. The replies stay fixed and no model CLI runs.
From a source checkout, `python -m townhall.cli demo` also works before installation.
`workflow-demo` runs both orchestration scenarios with simulated colleagues and
writes one JSON trace and one Markdown report per scenario.

## 3. Export

```bash
townhall list
townhall show <session-id>                 # print the report
townhall export <session-id> -o report.md  # summary, conclusion, plan and full transcript
```

`workflow-pilot --output-dir` writes the pilot trace and report (standalone, a refusal record), and
`workflow-demo --output-dir` writes the demo traces. Exports contain everything
the models wrote, including any file contents they quoted from the workspace.
Read them before sharing them.

## 4. Permissions and warnings

Deliberation is read-only by design. Each CLI runs with its own read-only flags,
and git repositories are also copied into a disposable detached worktree.

| CLI | Read-only control | Residual risk |
| --- | --- | --- |
| Claude Code | `--permission-mode plan`, `--allowedTools Read,Glob,Grep` | Reads anything under the workspace |
| Codex | `-s read-only` sandbox | Reads anything under the workspace |
| OpenCode | deny-first `townhall-ro` agent (read/glob/grep only), `OPENCODE_PERMISSION` stripped | Depends on OpenCode honouring its rules |
| Gemini `agy` | no `--dangerously-skip-permissions` | **Can edit files**. A disposable worktree limits ordinary edits to a throwaway checkout. |

What the CLI does to warn you:

- `townhall run` warns when a supplied workspace lacks a disposable checkout.
  The engine blocks the entire session before voting or model calls if a
  selected adapter requires isolation, including the default `agy` adapter.
  This includes non-Git folders, empty repositories, failed checkouts and
  `--no-worktree`. Use a Git repository with a commit, omit the workspace
  for a question, or supply strictly read-only adapters through Python.
- `townhall serve --host <non-loopback>` prints a **warning**. The UI has no
  login: anyone who reaches the address can read saved sessions and start runs
  with your CLI logins. Keep the default `127.0.0.1`, or put it behind your own
  authenticated proxy.
- Orchestration colleagues require a prompt-only transport. To run the pilot,
  an embedding host supplies granted text snapshots, live provider signals and
  the owner confirmation and mandate callbacks. The standalone `workflow-pilot`
  command records a refusal before launching a provider because it has no source
  of these signals. [Pilot integration](orchestration-journal.md#hu-07-scoped-colleague-turns-and-usage)

The standalone execution backend (RL-01) is a Python API, not a CLI command. Its
only worker copies bytes between declared artifacts in a registered work folder.
It has no filesystem, process, network or credential access.

## 5. Threat model

**Assets:** the owner's repositories and folders, CLI logins and API keys in the
environment, saved transcripts, and model quota.

**Trust boundaries and controls**

| Threat | Control | Test or evidence |
| --- | --- | --- |
| A model edits or deletes the owner's files | Read-only flags, disposable worktree and pre-dispatch isolation check | `tests/test_cli_adapters.py`, `tests/test_integration.py` |
| Host secrets leak to a CLI | `sanitize_env()` strips `BATON_*`, `TOWNHALL_*`, `GITHUB_TOKEN`, `GH_TOKEN`, `GITHUB_PAT`, `ANTHROPIC_API_KEY`, `OPENCODE_PERMISSION`; `doctor` passes only startup variables | `tests/test_cli_adapters.py`, `tests/test_doctor.py` |
| Prompt injection in workspace files or model output | Model output is data: strict JSON validation for leads and reviewers, authoritative IDs and epochs bound outside model JSON, fail-closed on invalid output | `tests/test_workflow_lead.py`, `tests/test_workflow_review.py` |
| A model claims success without doing the work | Host-resolved evidence and reviewer independence (AI-02) | `tests/test_workflow_review.py` |
| Orchestration exceeds its mandate | Owner-approved mandate bound to a digest, budgets and turn limits, refusal of ungranted plans before dispatch | `tests/test_workflow_governance.py`, `tests/test_workflow_policy.py` |
| Cross-site requests to the local web UI | Per-server CSRF token on every POST, HTML escaping, CSP and `nosniff` | `tests/test_scheduler_web.py` |
| DNS rebinding against the local web UI | Loopback server answers only loopback `Host` names (421 otherwise) | `test_loopback_server_rejects_foreign_host_header` |
| Runaway sessions burn quota | Fixed number of calls, time limit per answer, optional overall limit, Stop and Ctrl+C; process tree killed on timeout | `tests/test_engine.py` |
| Malicious or replayed host results | Versioned host protocol, attempt identity checks, and idempotent delivery. Huo still needs independent evidence review on its normal service path. | `tests/test_workflow_host.py`, `tests/test_workflow_standalone.py`, [HU-04 audit](hu-04-audit.md) |
| Supply chain | Zero runtime dependencies; dev tools pinned to exact versions; CI actions pinned by SHA | `pyproject.toml`, `.github/workflows/ci.yml` |

**Out of scope:** a compromised local account, a malicious CLI binary on
`PATH` (or in `TOWNHALL_*_BIN`), and the providers' own handling of prompts.

## 6. Secrets

- Town Hall reads no credential files and stores no tokens. CLIs use their own
  logins.
- Provider keys that are not in the strip list, such as `OPENAI_API_KEY`, stay
  in the environment because the CLIs may need them. Run Town Hall from a shell
  that holds only the credentials you intend to use.
- `ANTHROPIC_API_KEY` is stripped so Claude Code uses the subscription login
  instead of API billing.
- An `OpenAIHTTPAdapter` API key is passed only through the Python API and only
  in the `Authorization` header.
- The SQLite database and exports keep everything models wrote. Do not point
  Town Hall at folders containing secrets, and keep `~/.townhall` private.

## 7. Licenses

Town Hall is MIT licensed (`LICENSE`, `license = "MIT"` in `pyproject.toml`).
The wheel bundles no third-party code. Development tools, not shipped:

| Tool | Version | License |
| --- | --- | --- |
| setuptools (build backend) | 84.0.0 | MIT |
| build | 1.3.0 | MIT |
| pytest | 9.2.0 | MIT (pluggy, iniconfig MIT; pygments BSD-2-Clause) |
| ruff | 0.17.6 | MIT |

The model CLIs are installed separately under their own terms.

## 8. Continuous integration and release checklist

CI (`.github/workflows/ci.yml`) runs tests on Ubuntu and Windows with Python
3.13 and on Ubuntu with 3.11 for every pull request and push to `main`.
It verifies the embedded playground data, builds and tests the wheel with
Python and Node consumers and runs `ruff` on Ubuntu. The workflow has
`permissions: {}` at the top, `contents: read` per job, and only
`actions/checkout` and `actions/setup-python` pinned to full commit SHAs.

Before tagging a release:

1. CI is green on `main`.
2. `pip install -e ".[dev]" && ruff check townhall tests && pytest -q`.
3. Bump `version` in `pyproject.toml` and `townhall/__init__.py`, and add a
   `CHANGELOG.md` entry.
4. `python -m build`, then install the wheel in a fresh virtual environment and
   run `townhall demo "Smoke test"` and `townhall workflow-demo`.
5. Review this guide's limitations and threat model for anything the release
   changed.
6. (Marco) Tag and publish (RL-03).

## 9. Known limitations

- **Write pilot blocked.** Keep Huo orchestration writes disabled. The
  [HU-04 audit](hu-04-audit.md) records blockers in authorization, restart
  recovery, containment, evidence review and accounting. HU-05 requires
  closing and rechecking those findings, then explicit owner approval.
- **Read grants do not limit a colleague's own turn.** In AI-03, read scopes are
  checked on the plan, but the CLI can still read anything in the workspace
  during its turn. A disposable worktree is a separate checkout with the
  original repository's committed contents. It does not impose a process
  filesystem boundary.
- **Token and cost reporting is partial.** Some CLIs do not report usage, so
  budgets count turns and time more reliably than tokens.
- **Non-repository folders are not isolated.** Only git repositories with a
  commit get a disposable worktree.
- **The web UI has no login.** It is safe only on loopback or behind your own
  authenticated proxy.
- **The standalone backend is Python-only.** It has no CLI command, and
  artifacts are limited to 1 MiB.
- **CLI flags change between versions.** A CLI update can break an adapter or
  weaken a read-only flag. `townhall doctor` shows the versions in use.
- The web interface is in Spanish. Use `townhall run --lang en` to request English replies. The offline demo is scripted in English.

## 10. Rollback

Town Hall changes nothing outside its database, its temporary worktrees and the
files you export, so rollback is a package reinstall:

```bash
pip install ai-townhall==<previous-version>   # or the previous wheel file
```

- **Database:** back up `~/.townhall/townhall.sqlite3` before upgrading. The
  orchestration journal refuses a newer schema, so an older version cannot open
  a database a newer one migrated. Restore the backup instead.
- **Worktrees:** an interrupted session can leave a `townhall-wt-*` folder in
  the temporary directory. Remove it with `git worktree prune` in the
  repository and delete the folder.
- **A bad release on an index:** yank it (publishing is owner-only) and point
  users to the previous version in `CHANGELOG.md`.
