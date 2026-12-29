# From a repository link to a second opinion

Research baseline · 2026-12-29 · [Reviewed commit](https://github.com/Marcobm1/townhall/tree/011990e4506c45a5d5983c2273625d2f7ad4649b)

For current behavior, use the [integration guide](integrate.md) and
[playground](https://marcobm1.github.io/townhall/). The observations and install pin
below refer to the original investigation. Steps 1–3 are implemented, including
the [no-call preview](integrate.md#before-a-live-review). See
[STATUS.md](../STATUS.md) for outstanding work.

The first useful outcome is a decision someone can inspect. For example, an
agent reviewing a retry policy should be able to say *reuse the message ID to
prevent duplicates, the reviewers still disagree about automatic retries, and
the next check is to drop the first receipt*. It should also know when only
one reviewer answered.

Put two distinct requests near the top of the [README](../README.md).

| What the visitor wants | What their agent should deliver |
| --- | --- |
| **Use it once** to challenge a plan, patch or document | An answer, the strongest objection, who contributed, and one check that could change the decision. No changes to the caller's project. |
| **Add it to my app** | One explicit action using the host's model clients where available, a small result view, an offline test and a removal path. No background runs. |

## Two requests to copy

**Use it once**

> Use https://github.com/Marcobm1/townhall to challenge the plan below.
> Check whether two independent reviewers are available within my permissions.
> Use only the text I supplied. If a live review needs further permission,
> show me the proposed recipients and call count first. Report what changed,
> the strongest remaining objection and one check I can run. If a reviewer
> is missing, say so. Do not edit the project or install anything globally.

**Add it to my app**

> Add an on-demand second opinion to this project using https://github.com/Marcobm1/townhall.
> Find where we already call models and show the smallest integration there.
> Start with two simulated reviewers. Demonstrate a disagreement and a missing
> reply. Show the test, what changed and how to undo it. Before any live call,
> tell me what would be sent, to whom and how many calls it could take.
> Stay offline unless I authorize that scope. Never apply the advice automatically.

Keep integration guidance separate from [maintainer instructions](../AGENTS.md).
An agent visiting from another project should keep its own project's rules.

## What works today

On Windows with Python 3.13.15, a built wheel and a separate installation from
the public commit archive both worked outside the checkout. The archive's 81
files matched the local snapshot after line-ending normalization. The PyPI
project lookup for `ai-townhall` returned 404 on the review date. In an empty
virtual environment, the tested route uses the distribution name `ai-townhall`
and the import and command name `townhall`. Installation needs network access.

```bash
python -m pip install "ai-townhall @ https://github.com/Marcobm1/townhall/archive/011990e4506c45a5d5983c2273625d2f7ad4649b.zip"
townhall demo
```

The demo saves a scripted session in SQLite. For a test with no database,
run this in a separate Python application after installation. The replies
are fixed so the assertions test the integration, including degraded service.

```python
import json

from townhall import CallableAdapter, Participant, SessionConfig, TownHallEngine


def review(missing=None, skip_critiques=False):
    def answer(turn):
        if turn.participant.id == missing or (skip_critiques and turn.phase == "debate"):
            raise TimeoutError("simulated")
        if turn.phase == "synthesis":
            return json.dumps({
                "conclusion": "Reuse the message ID.",
                "disagreements": [] if missing else ["Retry automatically or ask the sender?"],
            })
        return {"a": "Retry once.", "b": "Ask before retrying."}[turn.participant.id]

    people = [Participant(i, i, "fake", i) for i in ("a", "b")]
    config = SessionConfig("Retry after a timeout?", people, language="en")
    return TownHallEngine(CallableAdapter(answer, prompt_only=True)).run(config)


def describe(record):
    if record.status != "completed" or record.partial:
        return "Review incomplete"
    critics = {t.participant_id for t in record.turns if t.phase == "debate" and t.ok}
    if critics != {"a", "b"}:
        return "Critique incomplete"
    return record.conclusion.conclusion


full = review()
assert full.status == "completed" and not full.partial
assert len(full.turns) == 5 and full.conclusion.disagreements
limited = review(missing="b")
assert limited.status == "completed" and limited.partial
assert limited.missing_participant_ids == ["b"]
unchallenged = review(skip_critiques=True)
assert describe(unchallenged) == "Critique incomplete"
print(describe(full), full.conclusion.disagreements)
print(describe(limited), limited.missing_participant_ids)
print(describe(unchallenged))
```

## Where a visiting agent gets stuck

| Observation from the baseline | Consequence for the design |
| --- | --- |
| The [CLI](../townhall/cli.py) mixed progress, a Markdown transcript and a storage path. Node 24 could not parse that output as JSON. The [web session endpoint](../townhall/server.py) already returns structured data. | Reuse the [record fields](../townhall/models.py) in a compact, versioned response. A temporary Python wrapper let Node distinguish two replies from one without a web server. |
| With three simulated participants and only one answering, `run --no-guest` exited 0 and the report header said `completed`. Python recorded both missing IDs. Failed synthesis also exited 0. With no replies the command exited 1. | Lifecycle and quality are separate. Make participation visible before the recommendation. Do not equate success with agreement. |
| Both critiques could fail while `partial` stayed false because both opening answers existed. A callback returning `None` became the literal answer `"None"` in [CallableAdapter](../townhall/adapter.py). | Report critique coverage separately. Reject invalid callback values before converting them to text. Preserve usable opening answers. |
| A two-person Python council took five turns. The fixed three-person CLI took seven without a guest and twelve with the default vote and guest. These were successful scripted paths without replacements. | Let people choose two participants and preview calls. The existing `debate_rounds=0` takes three turns with two speakers and skips critique. |
| In a scratch Git repository all five turns saw the committed file. None saw its local edit or an untracked file. Without Git, a warning still allowed the simulated turns to start. | Label the exact input. Require isolation for edit-capable tools. Offer explicitly supplied text for drafts and patches. |

Ruff and all 257 baseline tests passed. These probes used simulated replies.
They establish integration behavior only. Provider quality, billing and how
quickly unfamiliar agents can integrate remain unmeasured.

## Suggested delivery order

Each step can ship independently. The proposed flags and files below are
design sketches. Track approved work in [STATUS.md](../STATUS.md).

### 1. Give the visitor one working path

- Add the two handoffs, a short `docs/integrate.md` and an executable
  `examples/python/ask_council.py` with a fake client. Link the existing
  [host adapter contract](architecture.md#1-host-integration).
  Show the trigger, fresh conversations, timeouts, cancellation, and how to
  replace the fake client. Keep prompts and access policy with the host.
  If there is only one available model, offer the scripted demo or explain
  what is missing. Never count the same model twice as independent providers.
- Build the wheel and run the example from outside the checkout in CI. Cover
  Python 3.11 and the existing 3.13 environment across Linux and Windows.
  Keep the core standard-library only. Use a temporary database for CLI tests.
- **Exit test** — With no provider tools or logins, a new consumer can run one
  test and see both the disagreement and the missing voice. Removing the
  integration leaves the host's ordinary model path unchanged.

### 2. Make incomplete reviews unmistakable

- Show respondents, failed phases, budget stop and failed synthesis above
  the conclusion in Markdown and the local UI. Keep existing `status` and
  `partial` semantics for Python and Huo. Show individual positions if only
  one voice remains or synthesis fails. Never label those as consensus.
- Add opt-in JSON to `demo`, `run` and `show`. Emit one UTF-8 object on
  stdout, progress on stderr. Version the shape and include the session ID,
  lifecycle, missing speakers, critique coverage, synthesis and budget flags,
  advice, disagreements and next checks. Omit raw prompts, paths and
  transcripts by default. Keep existing exit codes and Markdown as the
  default human format. Add a runnable `examples/node/ask-council.mjs`.
- **Exit test** — A Node subprocess handles complete, missing, failed critique,
  failed synthesis, cancelled and failed sessions using fixtures. A malformed
  callback cannot count as a reply. A failed or truncated process result
  cannot become a recommendation. No user has to parse Markdown.

### 3. Make the first live run predictable

- Let the caller select the exact speakers and moderator. Keep guests opt-in
  on this new path. Extend `doctor` with a no-call preview of available tools,
  selected recipients, input source, retention, expected and maximum attempts,
  and the additional synthesis timeout. Report unknown costs as unknown.
  A detected executable cannot establish account access.
- Accept bounded text on stdin for a selected plan or patch. A repository
  review must show the commit and warn about excluded local changes. If a
  tool can edit and isolation fails, stop before dispatch across CLI, web and
  scheduled runs. A worktree cannot restrict access to the rest of the machine.
  Keep approval, environment filtering and read-only enforcement with trusted code.
- **Exit test** — Two selected fake tools make five calls with one critique
  round. An unavailable required tool, an invalid moderator or failed required
  isolation makes zero calls. A supplied patch reaches the reviewers without
  including adjacent files. Test cancellation, Unicode and multiline input.

### 4. Measure adoption and decision quality before adding more interfaces

Give fresh agents only the repository link and one request. Try a Python host,
a Node application and a one-off document review twice each. Record the six
outcomes, time to first passing offline check, clarifications and mistakes.
Aim for at least five independent successes within ten minutes each, with
zero unauthorized calls and zero partial results presented as full reviews.
These are proposed targets. Keep the raw counts visible.

Separately, with authorization, compare one model and a council on the same
budget and pre-scored cases. Include a duplicate-message bug, a conflicting
policy draft and a sound plan that needs no change. Record missed issues,
false alarms, preserved dissent, elapsed time and observed usage. If the
council adds no useful findings, recommend the cheaper path for that task.
Feed the cases into [DV-06 and DV-09](team-roadmap.md) and the later AD-01
comparison. Do not duplicate those workstreams.

## Later choices

- [LLM Council](https://github.com/karpathy/llm-council) demonstrates a standalone
  multi-model app. Town Hall's opportunity is to put a second opinion inside
  a workflow the visitor already uses.
- [GitHub CLI](https://cli.github.com/manual/gh_help_formatting) illustrates opt-in
  structured output. [Context7](https://github.com/upstash/context7) offers CLI
  with skills and MCP. Start with a link and executable examples. Package the
  guide as an optional [Agent Skill](https://agentskills.io/specification) if
  agents struggle to find it. Evaluate a single read-only [MCP tool](https://modelcontextprotocol.io/specification/2025-11-25/server/tools)
  if clients need tool discovery. Neither should install global rules, choose
  credentials or grant permission to act on a conclusion.
- A JSON result lets Node use Town Hall's configured adapters. A Node host
  that owns its own model clients also needs a way to receive and answer
  turn requests. Test that demand before adding a two-way protocol.
- Keep publication under [RL-03](release.md). The [orchestration gates](orchestration-plan.md)
  and HU-05/HU-17 remain unchanged. No live pilot, write permission or release
  follows from this proposal.
