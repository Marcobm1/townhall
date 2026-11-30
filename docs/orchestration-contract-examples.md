# DS-02 · Offline contract examples

Run `python -m doctest docs/orchestration-contract-examples.md` from the
repository root. These single-threaded examples use synthetic observations to
check the decisions in the [v1 contract](orchestration-contracts.md). The host
bridge will need its own crash, concurrency and isolation tests in HU-01/HU-02.

## Admit the whole plan before exposing ready tasks

For the document objective, `total` produces the verified summary and
`publish_draft` prepares a local draft from the accepted total. This example
projects the task list down to IDs and dependencies. Checking declared IDs
first matters because Python's topological sorter can add a missing
predecessor to its graph implicitly.

```pycon
>>> from graphlib import CycleError, TopologicalSorter
>>> def admit_edges(tasks):
...     graph = dict(tasks)
...     if not tasks or len(graph) != len(tasks) or any(not key for key in graph):
...         raise ValueError("invalid task IDs")
...     for parents in graph.values():
...         if set(parents) - graph.keys():
...             raise ValueError("unknown prerequisite")
...         if len(parents) != len(set(parents)):
...             raise ValueError("duplicate prerequisite")
...     try:
...         return tuple(TopologicalSorter(graph).static_order())
...     except CycleError:
...         raise ValueError("cycle")
>>> admit_edges([("total", []), ("publish_draft", ["total"])])
('total', 'publish_draft')
>>> admit_edges([("total", []), ("total", [])])
Traceback (most recent call last):
...
ValueError: invalid task IDs
>>> admit_edges([("total", ["missing"])])
Traceback (most recent call last):
...
ValueError: unknown prerequisite
>>> admit_edges([("total", []), ("a", ["b"]), ("b", ["a"])])
Traceback (most recent call last):
...
ValueError: cycle

```

## Recover the document worker after a lost reply

Town Hall has already persisted the dispatching attempt for `total`. The host
stores its binding and the first reply is lost. After restart the coordinator
still has the original request. The example uses a dictionary for the host's
durable binding and projects the request down to its distinguishing fields.

```pycon
>>> jobs = {}
>>> def enqueue(key, request):
...     if key in jobs:
...         previous, job_id = jobs[key]
...         if request != previous:
...             raise ValueError("attempt payload changed")
...         return job_id
...     job_id = f"job-{len(jobs) + 1}"
...     jobs[key] = (request, job_id)
...     return job_id
>>> attempt = ("weekly-brief", "total", 1)
>>> request = (1, "mandate-1", "write_artifact", "work_folder:briefs", "summary.md")
>>> _ = enqueue(attempt, request)  # Host committed. Caller never saw the reply.
>>> enqueue(attempt, request), len(jobs)
('job-1', 1)
>>> enqueue(attempt, (*request[:-1], "another.md"))
Traceback (most recent call last):
...
ValueError: attempt payload changed

```

The recovered ID establishes `in_flight`. Even host success can move `total`
only to `reviewing`. For the matched attempt, the reviewer reads the named
output snapshot and recomputes the total from the bound input snapshot.

```pycon
>>> from hashlib import sha256
>>> input_rows = (7, 5)
>>> def verify_total(contents, reported_digest):
...     return (sha256(contents).hexdigest() == reported_digest
...             and contents.decode() == f"Total: {sum(input_rows)}\n")
>>> output = b"Total: 12\n"
>>> verify_total(output, sha256(output).hexdigest())
True
>>> wrong = b"Total: 13\n"
>>> verify_total(wrong, sha256(wrong).hexdigest())
False

```

Only the first output can release `publish_draft`. For a code objective the
reviewer inspects the actual base-to-head diff and checks the named rounding
test on that head. Here `base` and `head` stand for resolved commit IDs. A
passing report on the wrong input fails even when the changed paths match.

```pycon
>>> def verify_rounding(changed_paths, result_commit, test_report):
...     return (changed_paths == {"rounding.py", "test_rounding.py"}
...             and test_report == (result_commit, "round_1.25_to_1.3", "pass"))
>>> changed = {"rounding.py", "test_rounding.py"}
>>> verify_rounding(changed, "head", ("head", "round_1.25_to_1.3", "pass"))
True
>>> verify_rounding(changed, "head", ("base", "round_1.25_to_1.3", "pass"))
False

```

## Handoff while the document job is in flight

Replay the moment before the result arrived. Lead A offered the assignment to
eligible colleague B at epoch 1. This projection shows the commit guard for
the two authenticated actors and the epoch. The plan, mandate and eligibility
checks in the contract are assumed satisfied here.

```pycon
>>> from dataclasses import dataclass, replace
>>> @dataclass(frozen=True)
... class Checkpoint:
...     lead: str
...     epoch: int
...     mandate: str
...     spent: int
...     active_job: tuple
>>> state = Checkpoint("A", 1, "mandate-1", 3, (attempt, "job-1"))
>>> offer = ("offer-1", "A", "B", 1)
>>> def transfer(state, offer, acceptance):
...     offer_id, outgoing, successor, epoch = offer
...     if acceptance != (offer_id, successor, "accept"):
...         raise ValueError("no agreement")
...     if (state.lead, state.epoch) != (outgoing, epoch):
...         raise ValueError("stale lead")
...     return replace(state, lead=successor, epoch=epoch + 1)
>>> transfer(state, offer, ("offer-1", "B", "decline"))
Traceback (most recent call last):
...
ValueError: no agreement
>>> current = transfer(state, offer, ("offer-1", "B", "accept"))
>>> current == Checkpoint("B", 2, "mandate-1", 3, (attempt, "job-1"))
True
>>> transfer(current, ("offer-2", "A", "C", 1), ("offer-2", "C", "accept"))
Traceback (most recent call last):
...
ValueError: stale lead

```

B observes the original job and Town Hall reconciles its evidence. The
coordinator checks epoch 2 on B's next proposal. The host can report the
already-bound job from epoch 1 across this handoff.
