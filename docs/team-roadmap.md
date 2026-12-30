# Team collaboration roadmap · Town Hall

Approved 2026-12-15. Track completion in [STATUS.md](../STATUS.md). The [companion roadmap](https://github.com/Marcobm1/baton/blob/main/docs/team-roadmap.md) covers TC host tasks.

Town Hall owns read-only deliberation and workflow contracts. Huo owns presentation, authorization, the queue and execution. For cross-repository work verify the named DV dependency on main, pin its tested commit in Huo and check compatibility before enabling the feature. Never infer approval from a debate. Keep writes gated through HU-05 and HU-17. Use offline fixtures, preserve Stop and independent review, and do not launch live agents for these checks.

Record reproducible before/after timings. Initial targets on representative hardware are warm p95 under 300 ms for the module and 1,000-session list, 1 s for visible updates and 20 ms for idle checks. Require zero lost committed turns or duplicate effects on reconnect. Keep old data readable and allow rollback without erasing history.

## 0 · Reliability

### DV-01 · Keep each latest valid position on synthesis failure

Test a missing final speaker and duplicated earlier speakers. Retain one valid response per ID in first appearance order.

### DV-02 · Identify partial results and retry synthesis

Expose missing voices and failed synthesis separately from session lifecycle. Retry only synthesis with approval. Test old records and zero repeated debate turns.

### DV-03 · Checkpoint completed turns durably

Persist completed turns exactly once, including parallel replies. Kill a fake run mid-round and recover all committed replies without replaying successful work.

## 1 · Performance

### DV-04 · Cache journal projections by sequence

Keep append-only events authoritative. Compare cached results to full replay after concurrent appends, restart and corruption of derived data.

### DV-05 · Expose lightweight workflow updates

Return sequence and terminal state without replay on idle polls. Benchmark 1, 50 and 300 events and test reconnect at the last ID.

## 3 · Deliberation

### DV-06 · Add fast, challenge and audit protocols

Use independent answers, structured objections or issue review. Test blind openings, deadlines and read-only adapters for all three.

### DV-07 · Add creative, decision and tutoring protocols

Separate ideation from selection, compare explicit criteria and test understanding. Check deterministic fixtures and budget stops.

### DV-08 · Apply owner input at round boundaries

Record context, directed questions, extra rounds, participant withdrawal and early synthesis. Reject stale or over-budget changes and replay the transcript.

### DV-09 · Link claims and flag stalled rounds

Validate turn references, missing evidence and repeated arguments. Test dissent and false positives. Recommend stopping without silently ending a debate.

## 4 · Orchestration

### DV-10 · Validate edited plan revisions

Check cycles, outputs, dependencies and capabilities. Test rejecting stale approvals and retaining only still-valid accepted outputs.

### DV-11 · Classify failures and bound recovery

Distinguish quota, transient, evidence, ambiguity and permission failures. Test bounded retries, no duplicate uncertain writes and progress on independent branches.

### DV-12 · Simulate a mandate before dispatch

Compute critical path, feasible concurrency, checks and quota ranges. Test deterministic results with no calls or queue writes.

## 5 · Collaboration

### DV-13 · Request bounded read-only councils

Propose a scoped council for disputes. Verify consent, redaction, depth one, budget caps and escalation outside the mandate. Coordinate the Baton adapter.

### DV-14 · Compare independent solution candidates

Define isolated candidate outputs and a fixed rubric. Verify blind comparison, ties, evidence and explicit selection before applying changes.

### DV-15 · Audit the entire delivery independently

Beyond per-task review, link claims to criteria and flag omissions, contradictions and unsupported conclusions. Test deliberately incomplete deliveries.

### DV-16 · Score team outcomes with sample sizes

Extend AD-01 with team-level acceptance, corrections, observed usage and latency. Test sparse samples, unavailable providers and missing data.

### DV-17 · Ask before continuing a debate cut by a restart

The engine can resume a checkpoint, but the local server never calls it. A session cut by a restart stays "En curso" forever. Mark it as interrupted only once its process is known to be gone, because the CLI can share the database. Save the full configuration, then offer Continue with explicit approval and an exclusive claim. Test a real restart with test doubles, a second live process and a session with audience comments.

## Recovery contract

Pass `checkpoints=store` to the engine and save the final record as usual. Completed turns are committed before their events. A running transcript uses completion order until the final transaction restores debate order. Read the stored record after interruption. Never restart a nonempty session under the same ID.

`SessionRecord.partial` is separate from the lifecycle status. Missing participants have no usable substantive reply. A failed last synthesis permits one explicit `retry_synthesis(record, approved=True)` per request on a separate engine without checkpoints. It uses the original moderator, a fresh empty workspace and the transcript alone. Save the returned copy after checking that the source has not changed. Older records need no migration.

### Continuing a checkpoint

For Huo TC-04 the host must retain the exact original configuration, revalidate the workspace, obtain explicit consent for a fresh time window, and atomically claim the interrupted session. Load the claimed running record from the store and call `engine.resume(config, record, approved=True)` with the same checkpoint store. Save the returned record as usual.

The engine rebuilds the protocol in order. A committed result, including a failed turn, is reused by phase, round, participant ID and model. This also distinguishes alternate guest models. A saved synthesis can be finalized offline. Uncommitted in-flight calls may be retried. Cancellation preserves the saved transcript. A changed repository may supply different context to remaining turns.

## Journal measurements

2026-12-15, synthetic local SQLite, Python 3.12. One objective registration followed by notes. Median milliseconds over 50 warm calls after five warmups at each size.

| Events | Previous events + load | New idle poll | Previous load | New load |
| --- | ---: | ---: | ---: | ---: |
| 1 | 0.216 | 0.103 | 0.118 | 0.159 |
| 50 | 0.557 | 0.092 | 0.433 | 0.145 |
| 300 | 2.241 | 0.098 | 2.252 | 0.171 |

The read cache holds 128 objectives per journal in memory. Reads validate the head, extend from the previous event ID or rebuild and return detached copies. A mutation check guards derived data. Appends always validate full replay. A cold read after restart still rebuilds from SQLite. Poll returns events, sequence and state from one transaction. Timings exclude transport and model calls. The extra copying can cost more on very short journals.
