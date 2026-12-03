# HU-13 integrated pilot recheck · 2026-12-03

**HU-05 is still blocked.** HU-12 fixed the lookup that HU-11 found broken. The real `create_app` wiring now admits Claude Code and OpenCode when their five-hour window is known. It refuses both when the window is missing, below the floor or too small for the quote. Both sandbox profiles pass the live network checks. One problem is left. Admission does not check how old a quota reading is. On the intended host, the OpenCode Go reading was 179 hours old. Its reset time had passed, so the app counted the window as 100% free and would admit OpenCode on that basis. The 1 percentage point per-turn quote and the 25% floor are still unmeasured first estimates. Keep orchestration writes disabled.

## Revisions and profile

`git ls-remote https://github.com/Marcobm1/baton.git refs/heads/main` returned [ef70b2d9](https://github.com/Marcobm1/baton/tree/ef70b2d963904a1e55b3ea46735de8de8f887e86). It includes HU-12 ([baton #214](https://github.com/Marcobm1/baton/pull/214)). The checks used a scratch clone of that commit with its pinned Town Hall `fcf464ab`. `git diff fcf464ab HEAD -- townhall tests` in this worktree (`8118345`) was empty.

The intended host is the owner's Baton checkout, which runs as the `Baton` scheduled task (`python -m baton serve --port 8787`). That checkout was on `main` at `ef70b2d`, with a clean tree. It was pulled at 08:43 and the server processes started at 08:56. The server is therefore running the revision under test. Its venv has the same Town Hall pin.

**Provider pair.** Claude Code is the worker (`baton-agents-sandbox:latest`, image `99f53caa033d`). OpenCode is the reviewer with an explicit Go model (`baton-opencode-sandbox:latest`, image `c78978efb0e1`; HU-12's tests use `opencode-go/gpt-6-luna`). Both image IDs match HU-11, so its CLI turn-cap results still apply. They were not re-run.

**Effective non-secret settings.** The host's `.env` was searched only for named non-secret keys. No other lines were read or printed. It sets no `BATON_ORCHESTRATION_*`, sandbox-image or `BATON_DATA_DIR` override. Those variables are also unset in the process, user and machine environments. The only related override found was `BATON_TASK_TIMEOUT_MINUTES=180`. An OpenCode Go usage key is configured. Only the key's name was checked, never its value. Effective values follow from the defaults in `baton/config.py`:

| Setting | Effective value |
| --- | --- |
| `BATON_ORCHESTRATION_WRITES` | off (`allow_writes=False`, confirmed on a fresh `create_app`) |
| `BATON_ORCHESTRATION_QUOTA_FLOOR` | 25 (% of the provider's five-hour window) |
| `BATON_ORCHESTRATION_QUOTA_PER_TURN` | 1 (percentage point per allowed turn; a colleague turn holds 3) |
| Runner timeout | 180 minutes (the bridge uses the smaller of this and the mandate's limit) |
| Quota data | default `~/.baton` (`claude-usage.json`, `opencode-go.json`) and `~/.codex` |

## App admission probe (real `create_app`)

As in HU-11, only `baton.web.quotas.all_windows` (the quota *source*) was replaced with public-shaped rows. Sandbox readiness was held positive. The application's callback, bridge and reservation logic were left as shipped. Each case uses a fresh scratch data directory and calls `bridge.admit_colleague(agent)`, then releases the hold.

| Five-hour reading | Claude Code | OpenCode |
| --- | --- | --- |
| 80% left (known) | `80`, admitted | `80`, admitted |
| OpenCode has only a weekly reading | `80`, admitted | `None`: “Quota for opencode is unknown or below the floor of 25%.” |
| 24% left (below floor) | refused, same message | refused, same message |
| 27% left (above floor, short of the 3% hold) | “Not enough quota … 27% left, floor 25%, 0% held …, this one needs 3%.” | same, for `opencode` |

`tests/test_hu12_app_admission.py` covers the worker side through the same wiring. It also covers the shared reservation (at 31% left, a 3% colleague hold blocks a 4% worker and the reverse) and the full locked objective. In that objective, a Claude Code worker's report is accepted after review by OpenCode with an explicit Go model. All six cases passed (see the regression commands below).

## Live egress checks

`baton.egress.live_check(agent, image, gateway=EgressGateway(environ={}))` ran in sequence for both profiles on Docker 29.5.2. Docker Desktop was not running when the session started and was started for this check.

| Profile | Allowed hosts (CONNECT) | `example.com` | Direct `1.1.1.1:443`, `8.8.8.8:53` | Outside DNS | Result |
| --- | --- | --- | --- | --- | --- |
| `claude-code` | `api.anthropic.com`, `console.anthropic.com`, `platform.claude.com`: 200 | 403 | blocked | no | ok |
| `opencode` | `opencode.ai`, `models.dev`: 200 | 403 | blocked | no | ok |

The probe opens tunnels only. It sent no provider request and no credentials.

## Quota readings on the intended host

`quotas.all_windows` on the host's data directories reported only percentages, ages and sources:

| Provider | Window | Left | Reading age | Source | Note |
| --- | --- | --- | --- | --- | --- |
| claude | 5h | 92% | under 0.1 h | ping | fresh |
| opencode | 5h | 100% | 179.3 h | opencode-go | reset time passed, so `used` is treated as 0 |
| opencode | week | 100% | 179.3 h | opencode-go | same |
| opencode | month | 91% | 179.3 h | opencode-go | not expired |

The host asks OpenCode's usage endpoint about every five minutes (`AppContext.refresh_go`). A 179-hour-old file means that every refresh in the last week failed. The reason is shown on the host's `/quotas` page. That page needs the access key, so this check did not open it.

### Stale readings are admitted

`Window.view` reports an expired window as 0% used. The app's `quota_left` callback returns that value with no limit on the reading's age, and so do the worker and colleague checks that use it. A second probe used the real quota source, without patching it. It wrote synthetic `opencode-go.json` files into scratch data directories:

| Synthetic Go reading | `quota_left("opencode")` | Colleague admission |
| --- | --- | --- |
| Taken 179 h ago at 90% used, reset time passed | `100.0` | admitted |
| Taken 4 h ago at 70% used, resets in 1 h | `30.0` | admitted (30 ≥ 25 + 3) |

In both cases the provider's real usage since the reading is unknown. Unknown quota is meant to refuse admission, but here it is admitted. OpenCode Go is also spent outside Huo (`baton delegate`, Town Hall sessions), so the stored value can be wrong in either direction. Claude's reading comes from frequent pings and was fresh, but the same code path would accept a stale Claude reading too.

## Evidence for the per-turn quote and the floor

- **Per-turn quote (1 percentage point).** This is an estimate, not a measurement. `baton/config.py` calls it “the declared worst case of one turn”. `docs/orchestration-bridge.md` in Baton calls the floor and the quote “first estimates for Marco to confirm”. HU-11 found no account measurement. HU-12 added none, and none was taken here. Only fixture or mocked turns have run through the pilot path, so no billed turn has a recorded before-and-after reading. HU-11 also showed that OpenCode's step cap does not bound billed requests: a two-step agent made three requests. A turn cap therefore does not bound quota spent either.
- **Floor (25%).** This is a policy choice with no measurement behind it. It keeps a quarter of each five-hour window for the owner's own work. The code enforces it as designed, for workers and colleague holds together in either order (HU-10 and HU-12 tests). Whether 25% is enough depends on the quote, which is itself unmeasured.

**What HU-05 must watch** (once unblocked):

1. Take a fresh reading (a few minutes old at most) for both providers before and after every attempt and colleague turn. Record the change next to the turns used and the reservation held.
2. Stop the pilot if one attempt's change exceeds its reservation. Stop it too if a provider's five-hour reading drops below the floor while work is in flight.
3. Keep mandates small (for example 4 worker turns, as in HU-12's locked objective) until those numbers exist. A 30-turn mandate reserves 30% and needs 55% left.
4. Treat the readings' granularity as a limit on what can be measured. If a provider reports whole percentages, one turn may not show up at all. Then measure across the whole attempt instead.

## Gate decision

**HU-05 is still blocked.** What works now: the provider pair, the write lock, admission with known, missing, below-floor and short-of-quote readings, the shared reservations, and both network profiles. Two things are still missing:

1. **Admission trusts stale quota readings** (Baton). This is a code defect. It must refuse when the five-hour reading is older than a short limit, or when its reset has passed since the reading was taken. Follow-up: HU-14.
2. **The host's OpenCode Go usage refresh is failing** (owner). The stored reading is a week old. Even after HU-14, OpenCode would then be refused, correctly, until the refresh works. Follow-up: HU-15 (Marco), checking the error on `/quotas`.

The unmeasured quote and floor are not blockers by themselves. Marco can accept them as estimates for HU-05 if the watch list above is followed. They must not be described as measured.

**Closure evidence for HU-05.** Rerun the two probes in this report against the HU-14 revision. Stale and expired readings must be refused, and fresh ones admitted. The host's `/quotas` page must show an OpenCode Go reading only minutes old. Writes stay locked until Marco approves HU-05.

## Regression commands

- Town Hall (this worktree): editable dev install in a scratch venv, `python -m ruff check townhall tests` (passed), `python -m pytest -q` (241 passed).
- Baton `ef70b2d` (scratch clone and venv, `pip install -e ".[dev]"`): `python -m pytest -q tests/test_hu12_app_admission.py tests/test_workflow_bridge.py tests/test_orchestration.py tests/test_orchestration_settle.py tests/test_hu08_containment.py tests/test_hu09_publication.py tests/test_hu10_limits.py -k "not layout"`. Result: 114 passed, 1 deselected, and one Starlette TestClient deprecation warning.
- No runtime code was changed, no pilot job was submitted, and the running host was not reconfigured. The scratch clone, venvs and probe data live in a temporary directory outside the repository.
