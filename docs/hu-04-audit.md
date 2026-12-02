# HU-04 permissions and recovery audit

**2026-12-01 · Pilot blocked.** Keep Huo's orchestration write setting disabled.
Close the findings and recheck the deployed integration before the owner can
approve HU-05. No write pilot was run.

The audit starts from the [RL-02 threat model](release.md#5-threat-model), its
[known limitations](release.md#9-known-limitations), and the [DS-03 enforcement
points](orchestration-policy.md#enforcement-points). It covers Town Hall
`ed1e8ed68085c85f7c1ad288703b0b039536fd5a` and Huo/Baton
[`31a7e9c4aa66f0e0470851f08f0c05ce2d353d54`](https://github.com/Marcobm1/baton/tree/31a7e9c4aa66f0e0470851f08f0c05ce2d353d54).
The Huo checks use its pinned Town Hall revision, `a286e37595238de049b8ef21da8f60a755933797`.
Evidence comes from source review, the existing hermetic suites, and the saved
AI-03 runs. The suites use fake providers or simulated process lifecycles.
Production Docker enforcement and live provider behavior remain unverified.

## Findings and closure criteria

### HU-06 · Huo authorization and recovery

- **Approval and publication.** The bridge consumes an attempt gate at enqueue
  and rechecks the mandate and epoch at start. The check at start omits the
  expiry of the consumed attempt approval. Town Hall's portable policy and
  Huo's branch-aware policy also need to agree on which repository operations
  can be admitted. The runner needs to check the actual target branch and
  authorized capabilities at commit time, with exact owner approval for external
  publication. Auto-merge is disabled for managed tasks.
  Close when queued work with an expired gate stays fenced, external publication
  requires current exact approval, and Stop or revocation blocks new starts and
  publication. [Host policy and start](https://github.com/Marcobm1/baton/blob/31a7e9c4aa66f0e0470851f08f0c05ce2d353d54/baton/workflow_bridge.py#L636), [repository completion](https://github.com/Marcobm1/baton/blob/31a7e9c4aa66f0e0470851f08f0c05ce2d353d54/baton/runner.py#L802)
- **Durable dispatch and Stop.** Huo persists the attempt binding separately
  from queue submission. Existing recovery handles a queue row already marked
  failed after a restart. Source review found no repair for a persisted binding
  with a missing queue row. Stop is also written to the Town Hall journal and
  host mandate registry in separate operations. Close when interruption between
  durable transitions converges to one job or one explicit terminal outcome,
  recovery finishes cancellation without losing the host fence, and identical
  delivery after restart returns the existing outcome. Treat ambiguous external
  effects as unresolved until verified. [Enqueue and lookup](https://github.com/Marcobm1/baton/blob/31a7e9c4aa66f0e0470851f08f0c05ce2d353d54/baton/workflow_bridge.py#L768), [Stop and reconciliation](https://github.com/Marcobm1/baton/blob/31a7e9c4aa66f0e0470851f08f0c05ce2d353d54/baton/orchestration.py#L549)

### HU-07 · Town Hall scoped turns and metering

Closed in Town Hall on 2026-12-02. A four-turn loopback HTTP run verified the
granted snapshot payloads and partial usage reports. The standalone CLI refuses
calls without host signals. Huo integration and the write-pilot gate remain
under HU-08 and HU-04. [Implementation and limits](orchestration-journal.md#hu-07-scoped-colleague-turns-and-usage)

- **Read grants and model turns.** AI-03 confirms that `read_artifact` scopes
  govern proposed tasks. The model's own turn sees the workspace exposed to its
  CLI. In one saved run the Codex advisor cited `STATUS.md` outside the grants.
  A detached worktree isolates ordinary edits in the checkout while leaving the
  checkout visible to the process. Use a staged view containing only granted
  inputs with an enforceable process read boundary, or decline the turn. For
  example, a grant for `README.md` should expose that file while leaving other
  workspace content inaccessible. A sparse checkout alone leaves Git metadata
  and process permissions to account for. [AI-03 findings](orchestration-journal.md#ai-03-read-only-pilot-with-two-model-families)
- **Unknown usage.** AI-03 recorded 19 calls. Claude Code supplied output
  tokens and uncached input tokens, Codex supplied no token totals, and neither
  CLI supplied a per-call price. Zero defaults in pilot reporting can make
  missing telemetry look like zero consumption. Standalone AI-03 also assumes
  provider readiness and quota. The journal conservatively charges the
  reservation when metered usage is absent. Close when reports distinguish
  unknown from measured zero, required provider signals gate model calls, and
  supported usage and reservation units are explicit and tested. Keep finite
  elapsed time and turn caps for calls with optional usage telemetry.

### HU-08 · Huo containment, evidence and budget integration

- **Worker isolation.** The bridge mounts the execution directory as a whole,
  with read-only mode when applicable. Write-scope checking happens after the
  worker runs. In the non-repo path, the registered folder itself is the working
  directory, so cancellation or failed verification can leave partial changes.
  Provider-enabled networking also needs an enforceable destination policy.
  Close when repository and folder workers see only granted inputs, writes stay
  in an isolated attempt until validated, and rejected, failed or cancelled
  attempts leave the registered inputs intact. Verify the applicable egress
  policy and attempt limits for the providers selected for the pilot.
  [Sandbox construction](https://github.com/Marcobm1/baton/blob/31a7e9c4aa66f0e0470851f08f0c05ce2d353d54/baton/workflow_bridge.py#L964), [folder execution](https://github.com/Marcobm1/baton/blob/31a7e9c4aa66f0e0470851f08f0c05ce2d353d54/baton/runner.py#L686)
- **Successful status is insufficient evidence.** Huo constructs the
  coordinator with its default success-based reviewer. It displays the host's
  artifacts and digests, but the normal service path does not require the
  AI-02 reviewer to resolve and independently check the expected outputs and
  criteria. Close when the real service accepts only independently verified
  evidence for the settled attempt. Missing, mismatched and unavailable
  evidence must keep the task from acceptance, including after a restart.
  [Service wiring](https://github.com/Marcobm1/baton/blob/31a7e9c4aa66f0e0470851f08f0c05ce2d353d54/baton/orchestration.py#L199), [AI-02 review contract](orchestration-journal.md#ai-02-evidence-based-reviews-and-council-bridge)
- **Quota and accounting.** Huo denies work when quota is missing or
  exhausted. Its default signal otherwise means a positive quota balance. The
  bridge client uses a fixed per-turn value in a host-labelled quota unit by
  default, and managed attempts can settle with unknown usage. Close when the
  pilot uses a defensible reservation in the declared unit, enforces an agreed
  minimum remaining quota, and accounts for unknown usage conservatively.
  [Huo quota signal](https://github.com/Marcobm1/baton/blob/31a7e9c4aa66f0e0470851f08f0c05ce2d353d54/baton/workflow_bridge.py#L413), [Town Hall bridge quote](../townhall/workflow_host.py)

## Verification coverage

| Area | Existing defensive checks | Remaining for HU-04 closure |
| --- | --- | --- |
| Permissions | Town Hall plan grants and standalone admission. Huo's normal grant checks, interface write lock, and no-auto-merge behavior. | Verify actual path and egress containment with the intended pilot configuration. |
| Result integrity | Town Hall host observation validation and AI-02 evidence review. Huo's interface renders evidence and the bridge records terminal results. | Verify evidence rejection and independent acceptance through Huo's ordinary entry point. |
| Stale approval | Town Hall gate expiry and revocation tests. Huo stale form approval and mandate revocation/expiry before start. | Verify that a queued attempt still requires current approval at launch and publication. |
| Races, restart and duplicates | Town Hall concurrent reservation and delivery, lost-reply recovery, and Stop fencing. Huo repeat delivery and recovery of a previously running job. | Verify convergence at Huo's queue and mandate persistence boundaries and during Stop. |
| Missing quota and usage | Town Hall unknown provider signals and budget settlement. Huo unknown quota refusal at enqueue. | Verify the actual configured quota floor, units and unknown usage behavior across the integrated lifecycle. |

On Windows with Python 3.13, Town Hall's editable development install and
`ruff check townhall tests` succeeded. The full `pytest -q` run passed all 220
tests. An initial run put scratch folders under the checkout, where Git could
discover the enclosing repository, so the final run used pytest's normal temp
root. Huo passed 36 tests in `tests/test_workflow_bridge.py` and
`tests/test_orchestration.py`, with the Playwright layout case deselected and
one Starlette TestClient deprecation warning. The Huo suites were run from a
local copy of the pinned source with a separate Python environment. No live
provider, production queue or Docker worker was exercised.

Recheck the pilot prerequisites against the integrated revisions after HU-06,
HU-07 and HU-08. Preserving the write lock is part of the closure check.
