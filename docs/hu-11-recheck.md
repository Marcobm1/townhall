# HU-11 write-pilot recheck · 2026-12-02

**HU-05 remains blocked.** Folder publication and deletion evidence pass the original HU-04 failure cases. Both proposed sandbox images pass the live network checks. Huo's application still refuses OpenCode even when the quota source reports sufficient headroom. That leaves Claude Code without the second eligible provider required for independent review. Keep orchestration writes disabled.

## Revisions and scope

`git ls-remote https://github.com/Marcobm1/baton.git refs/heads/main` returned [cc362cdc](https://github.com/Marcobm1/baton/tree/cc362cdc5f380d2c0d8065241e7c01d1959b89d6). Tests imported a local archive of that commit and Town Hall from this worktree at `411b4328dd1a5205fe63d989fe4b764cf3f12f81`. `git diff fcf464abd251de4a0c95d055a0863bfd824c3231 HEAD -- townhall tests` was empty against Baton's dependency pin. The checks below use those sources, disposable fixtures and the local Docker engine. They did not change the running host, inspect provider credentials or submit a pilot job.

## Findings from HU-04

1. **Partial folder publication — fixed for the audited failures.** In `tests/test_hu09_publication.py`, an injected I/O error on the second replacement restored the original bytes and cleared the journal. The service-level retry published both files. When undo also failed, the attempt stayed unresolved. Restart used the surviving journal to finish rollback. An intervening owner edit survived and kept the attempt unresolved. These cases exercise `baton/attempt_workspace.py` and the bridge's settlement and recovery paths. The guarantee is recovery after failure. Readers can still see an intermediate file during a multi-file publication.
2. **Deletion with unavailable storage — fixed.** The same suite calls `HostEvidenceReader.resolve` in `baton/orchestration_review.py` with a missing root, an unavailable directory and a simulated permission error. All yielded unresolvable evidence. A readable folder with an absent path verified, while a present file contradicted the deletion. The repository cases required the recorded commit to exist. The service-level unavailable-folder case rejected the result before model review.
3. **Provider network, caps and budget — partly fixed.** Live egress and CLI checks are below. Shared worker and colleague reservations now enforce the floor in both admission orders. The application quota lookup still excludes one of the two proposed providers, and the per-turn price remains an estimate.

### Pilot configuration and live evidence

| Control | Check and observation |
| --- | --- |
| Write lock and limits | A fresh `web.create_app(Settings(...))` reported `allow_writes=False`, floor 25%, quote 1 percentage point per turn. The service suite refused write approval under the lock. The form defaults to 30 worker turns (maximum 200) and 30 minutes. The bridge takes the smaller of the mandate and runner timeouts. Colleagues get 3 turns. These are integrated application defaults. Effective overrides in the owner's running process were not inspected. |
| Network | Ran `baton.egress.live_check(agent, image, gateway=EgressGateway(environ={}))` sequentially for both default profiles on Docker 29.5.2. Claude's three HTTPS tunnels returned 200 (`api.anthropic.com`, `console.anthropic.com`, `platform.claude.com`). OpenCode's two returned 200 (`opencode.ai`, `models.dev`). Both proxies returned 403 for `example.com`. Direct TCP to `1.1.1.1:443` and `8.8.8.8:53` failed and external DNS lookup failed in each probe. No provider API requests were sent. |
| Claude Code | Image `baton-agents-sandbox:latest` (ID `99f53caa033d`), CLI 2.1.332. In a container with `--network none`, a loopback fixture returned a tool request on every response. Running `claude -p --max-turns N --output-format json` with N=1 and 3 returned `error_max_turns` both times (reported `num_turns` 2 and 4). The host command tests check the worker and colleague cap arguments. |
| OpenCode | Image `baton-opencode-sandbox:latest` (ID `c78978efb0e1`), CLI 2.4.1. With the generated colleague config in `OPENCODE_CONFIG_CONTENT`, `opencode debug agents --standalone` reported `townhall-ro` with `steps=3`. With a two-step agent and a loopback tool-request fixture, `opencode run --standalone --auto --agent hu11 --model fixture/fake` reported “Tools are disabled after the maximum agent steps”. The fixture received three HTTP requests, including one without tools. An agent step cap alone does not establish a bound on billed requests or quota percentage. |
| Admission and usage | `tests/test_hu10_limits.py` refused a 3% colleague hold when a 4% worker hold exhausted headroom at 29% left and a 25% floor. The reverse order counted the colleague hold against a new worker. Release freed the reservation. Codex and Gemini were refused for lack of an enforced cap. HU-08 checks distinguish zero before launch from unknown provider usage. Town Hall's journal conservatively charges the reservation for unknown usage. No account measurement established 1% as a worst-case price. |

### Reproducing the remaining blocker

Run this with the two revisions above on the Python import path and an empty scratch directory. The fixture replaces the quota *source* with public-shaped rows, leaving the application's provider mapping, bridge and admission logic intact. Sandbox readiness is held positive to isolate quota lookup.

```python
from pathlib import Path
from unittest.mock import patch
from baton.config import Settings
from baton.web import create_app

root = Path("hu11-profile").resolve()
settings = Settings(data_dir=root, codex_home=root / "empty", self_update=False)
windows = [dict(provider=p, kind="5h", left=80) for p in ("claude", "opencode")]
with patch("baton.web.quotas.all_windows", return_value=windows):
    ctx = create_app(settings).state.ctx
    bridge = ctx.orchestration.bridge
    bridge.sandbox_ready = lambda agent: True
    for agent in ("claude-code", "opencode"):
        print(agent, ctx.runner.quota_left(agent), bridge.colleague_denial(agent))
```

Claude returned `80, None` (admissible). OpenCode returned `None, "Quota for opencode is unknown or below the floor of 25%."` In `baton/quotas.py`, the rolling Go window uses provider `opencode` and kind `5h`. The `quota_left` callback inside `baton/web.py:create_app` maps only Claude Code and Codex. Both workers and colleagues consume that callback. The existing orchestration fixture substitutes its own quota callback and permits Codex review, which explains how its end-to-end tests can pass. [Host wiring](https://github.com/Marcobm1/baton/blob/cc362cdc5f380d2c0d8065241e7c01d1959b89d6/baton/web.py) · [Quota windows](https://github.com/Marcobm1/baton/blob/cc362cdc5f380d2c0d8065241e7c01d1959b89d6/baton/quotas.py)

**Closure evidence for HU-05.** Repair the host lookup and exercise the real app wiring with a known eligible OpenCode window and with missing or insufficient quota. Demonstrate a distinct eligible worker and reviewer with an explicit OpenCode model. Recheck the intended host's non-secret settings and document the basis for the quote and floor. Keep the write lock in place for that recheck.

## Regression commands

- Town Hall: editable dev install, `python -m ruff check townhall tests`, `python -m pytest -q`. Ruff passed and all 241 tests passed.
- Baton: `python -m pytest -q tests/test_workflow_bridge.py tests/test_orchestration.py tests/test_orchestration_settle.py tests/test_hu08_containment.py tests/test_hu09_publication.py tests/test_hu10_limits.py -k "not layout"` (paths relative to the host source). 108 passed, one layout test deselected, one Starlette TestClient deprecation warning. The suites covered expired approvals, branch and publication fences, Stop in both persistence orders, duplicate/restarted dispatch, scoped staging, scripted independent review and replay of its verdict.
