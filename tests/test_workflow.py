import json
import sqlite3
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import asdict, replace
from textwrap import dedent
from threading import Barrier

import pytest

from townhall import workflow_store
from townhall.models import SessionRecord
from townhall.store import TownHallStore
from townhall.workflow import (
    Artifact,
    AttemptKey,
    AttemptRequest,
    BudgetBalance,
    BudgetLimits,
    Capability,
    Criterion,
    CriterionOutputs,
    Mandate,
    Objective,
    Operation,
    Output,
    Plan,
    ProviderEligibility,
    Resource,
    ResourceKind,
    Task,
    TaskCriterion,
    TaskOutput,
    TaskState,
    WorkflowState,
    new_id,
    validate_plan,
)
from townhall.workflow_store import (
    AttemptSettlement,
    EventKind,
    HostOutcome,
    JournalConflict,
    WorkflowJournal,
    replay,
)

USD = "micro_usd"
QUOTA = "quota_basis_points:fake"


@pytest.fixture
def brief():
    folder = Resource(ResourceKind.WORK_FOLDER, "briefs")
    output = Artifact(folder, "summary.md")
    objective = Objective("weekly-brief", "owner", "Summarize weekly counts.",
                          (Criterion("accuracy", "Recompute the sum from the snapshot."),), (folder,))
    total = Task(
        objective.objective_id, "total", "Sum the counts.",
        (Output("total"),), (TaskCriterion("arithmetic", "Recompute the sum.", "total"),),
        inputs=(Artifact(folder, "counts.csv", "week-48"),),
        capabilities=(Capability(Operation.READ_ARTIFACT, folder, "counts.csv"),),
    )
    write = Task(
        objective.objective_id, "write", "Write the computed total to the brief.",
        (Output("summary", output),), (TaskCriterion("matching_total", "Compare the total.", "summary"),),
        depends_on=("total",), capabilities=(Capability(Operation.WRITE_ARTIFACT, folder, "summary.md"),),
    )
    plan = Plan(
        objective.objective_id, 1, "lead", 1, (write, total),
        (CriterionOutputs("accuracy", (TaskOutput("write", "summary"),)),),
    )
    mandate = Mandate(
        objective.objective_id, "weekly-brief-grant", 1, 1, "owner", "approval-1", "2030-01-01T00:00:00Z",
        BudgetLimits(5, 3, 3, 2, 8, 60, {USD: 500, QUOTA: 400}),
        grants=total.capabilities + write.capabilities,
        eligible_providers=(ProviderEligibility("worker", "fake", ("public",)),),
    )
    return objective, plan, mandate


def append(journal, objective_id, kind, payload, **kwargs):
    if not isinstance(payload, dict):
        payload = asdict(payload)
    if "expected_sequence" not in kwargs:
        events = journal.events(objective_id)
        kwargs["expected_sequence"] = events[-1].sequence if events else 0
    kwargs.setdefault("event_id", new_id())
    kwargs.setdefault("actor_id", "coordinator")
    return journal.append(objective_id, kind, payload, **kwargs)


def admitted(journal, brief):
    objective, plan, mandate = brief
    objective_id = objective.objective_id
    append(journal, objective_id, EventKind.OBJECTIVE_REGISTERED, objective)
    append(journal, objective_id, EventKind.PLAN_INSTALLED, plan)
    append(journal, objective_id, EventKind.MANDATE_INSTALLED, mandate, actor_id="owner")
    append(journal, objective_id, EventKind.WORKFLOW_STATE_CHANGED, {"state": WorkflowState.ACTIVE})
    append(journal, objective_id, EventKind.TASK_STATE_CHANGED, {"task_id": "total", "state": TaskState.READY})
    return AttemptRequest(AttemptKey(objective_id, "total", 1), 1, 1, 1, "fake-host", "worker", {USD: 200, QUOTA: 100})


def test_non_repo_plan_orders_dependencies_and_round_trips(tmp_path, brief):
    objective, plan, _ = brief
    assert validate_plan(objective, plan) == ("total", "write")
    journal = WorkflowJournal(tmp_path / "workflow.sqlite3")
    admitted(journal, brief)
    view = journal.load(objective.objective_id)
    assert view.objective == objective
    assert view.objective.resources[0].kind is ResourceKind.WORK_FOLDER
    assert view.plan == plan
    assert view.plan.tasks[0].capabilities[0].operation is Operation.WRITE_ARTIFACT
    assert view.task_states == {"total": TaskState.READY, "write": TaskState.PENDING}


def test_resource_free_plan_and_objective_local_sequences(tmp_path):
    journal = WorkflowJournal(tmp_path / "workflows.sqlite3")
    for objective_id in ("first", "second"):
        objective = Objective(objective_id, "owner", "Compare options.",
                              (Criterion("comparison", "Check that both options are covered."),))
        task = Task(objective_id, "compare", "Compare the options.", (Output("comparison"),),
                    (TaskCriterion("coverage", "Check both options.", "comparison"),))
        plan = Plan(objective_id, 1, "lead", 1, (task,),
                    (CriterionOutputs("comparison", (TaskOutput("compare", "comparison"),)),))
        assert append(journal, objective_id, EventKind.OBJECTIVE_REGISTERED, objective).sequence == 1
        assert append(journal, objective_id, EventKind.PLAN_INSTALLED, plan).sequence == 2
        assert journal.load(objective_id).plan == plan
    assert journal.load("missing") is None


def test_rejects_missing_ids_and_malformed_records(brief):
    _, plan, _ = brief
    task = plan.tasks[0]
    with pytest.raises(ValueError, match="task ID"):
        replace(task, task_id=" ")
    with pytest.raises(ValueError, match="dependency ID"):
        replace(task, depends_on=("",))
    with pytest.raises(TypeError, match="task_id"):
        Task.from_dict({key: value for key, value in asdict(task).items() if key != "task_id"})
    with pytest.raises(ValueError, match="must be an array"):
        Task.from_dict(asdict(task) | {"depends_on": "total"})
    with pytest.raises(ValueError, match="unsupported workflow version"):
        replace(task, version=2)
    with pytest.raises(ValueError, match="unknown criterion output"):
        replace(task, criteria=(TaskCriterion("test", "Check it.", "missing"),))


def test_rejects_invalid_entire_graph_and_keeps_current_plan(tmp_path, brief):
    objective, plan, _ = brief
    objective_id = objective.objective_id
    write, total = plan.tasks
    x = replace(total, task_id="x", depends_on=("y",))
    y = replace(total, task_id="y", depends_on=("x",))
    invalid = (
        (replace(plan, tasks=()), "at least one task"),
        (replace(plan, tasks=(write, total, total)), "duplicate task ID"),
        (replace(plan, tasks=(write,)), "unknown dependency 'total'"),
        (replace(plan, tasks=(write, replace(total, depends_on=("total",)))), "depends on itself"),
        (replace(plan, tasks=(write, total, x, y)), "dependency cycle"),
        (replace(plan, tasks=(write, replace(total, objective_id="another"))), "different objective"),
        (replace(plan, tasks=(write, replace(total, inputs=(Artifact(Resource("repository", "x"), "x"),)))),
         "unknown resource"),
        (replace(plan, completion=()), "bind each objective criterion"),
        (replace(plan, completion=(CriterionOutputs("accuracy", (TaskOutput("write", "absent"),)),)),
         "unknown required task output"),
    )
    journal = WorkflowJournal(tmp_path / "workflows.sqlite3")
    admitted(journal, brief)
    for proposal, reason in invalid:
        with pytest.raises(ValueError, match=reason):
            append(journal, objective_id, EventKind.PLAN_INSTALLED, replace(proposal, revision=2, parent_revision=1))
    assert journal.load(objective_id).plan == plan
    assert len(journal.events(objective_id)) == 5


def test_plan_history_preserves_task_identity(tmp_path, brief):
    objective, plan, _ = brief
    objective_id = objective.objective_id
    journal = WorkflowJournal(tmp_path / "workflows.sqlite3")
    attempt = admitted(journal, brief)
    append(journal, objective_id, EventKind.ATTEMPT_RESERVED, attempt)
    write, total = plan.tasks
    amended = replace(plan, revision=2, parent_revision=1)
    with pytest.raises(ValueError, match="fresh ID"):
        append(journal, objective_id, EventKind.PLAN_INSTALLED,
               replace(amended, tasks=(replace(write, instruction="Different work."), total)))
    replacement = replace(write, task_id="rewrite", depends_on=())
    completion = (CriterionOutputs("accuracy", (TaskOutput("rewrite", "summary"),)),)
    with pytest.raises(ValueError, match="retain accepted and attempted"):
        append(journal, objective_id, EventKind.PLAN_INSTALLED,
               replace(amended, tasks=(replacement,), completion=completion))
    amended = replace(amended, tasks=(replacement, total), completion=completion)
    append(journal, objective_id, EventKind.PLAN_INSTALLED, amended)
    view = journal.load(objective_id)
    assert view.plans == {1: plan, 2: amended}
    assert view.task_states == {"rewrite": TaskState.PENDING, "total": TaskState.DISPATCHING}
    assert view.attempts[attempt.key].request.plan_revision == 1


def test_reservations_settle_per_unit_and_survive_mandate_revision(tmp_path, brief):
    journal = WorkflowJournal(tmp_path / "workflows.sqlite3")
    attempt = admitted(journal, brief)
    objective_id = attempt.key.objective_id
    mandate = brief[2]
    reserved = append(journal, objective_id, EventKind.ATTEMPT_RESERVED, attempt, cause_id="dispatch-total")
    view = journal.load(objective_id)
    assert view.task_states["total"] == TaskState.DISPATCHING
    assert view.budgets == {USD: BudgetBalance(reserved=200), QUOTA: BudgetBalance(reserved=100)}

    renewal = replace(mandate, revision=2, decision_id="approval-2", limits=replace(mandate.limits, cost={USD: 300}))
    append(journal, objective_id, EventKind.MANDATE_INSTALLED, renewal, actor_id="owner")
    append(journal, objective_id, EventKind.ATTEMPT_BOUND, {"key": asdict(attempt.key), "job_id": "job"})
    wrong_job = AttemptSettlement(attempt.key, HostOutcome.SUCCEEDED, "obs", {USD: 120}, "other-job", "result")
    with pytest.raises(ValueError, match="bound job"):
        append(journal, objective_id, EventKind.ATTEMPT_SETTLED, wrong_job)
    settlement = replace(wrong_job, job_id="job")
    settled = append(journal, objective_id, EventKind.ATTEMPT_SETTLED, settlement, cause_id="obs")
    assert append(journal, objective_id, EventKind.ATTEMPT_SETTLED, settlement, cause_id="obs",
                  event_id=settled.event_id, expected_sequence=4) == settled
    with pytest.raises(ValueError, match="already settled"):
        append(journal, objective_id, EventKind.ATTEMPT_SETTLED, settlement)
    assert append(journal, objective_id, EventKind.ATTEMPT_RESERVED, attempt, cause_id="dispatch-total",
                  event_id=reserved.event_id, expected_sequence=5) == reserved
    view = journal.load(objective_id)
    assert view == replay(journal.events(objective_id))
    assert view.mandates == {1: mandate, 2: renewal}
    assert view.attempts[attempt.key].request == attempt
    assert view.attempts[attempt.key].settlement == settlement
    assert view.attempts[attempt.key].settlement.outcome is HostOutcome.SUCCEEDED
    assert view.budgets == {USD: BudgetBalance(spent=120), QUOTA: BudgetBalance(spent=100)}
    assert view.task_states["total"] == TaskState.REVIEWING


def test_budget_check_is_atomic_and_tracks_overage(tmp_path, brief):
    journal = WorkflowJournal(tmp_path / "workflows.sqlite3")
    attempt = admitted(journal, brief)
    objective_id = attempt.key.objective_id
    for reservation, reason in (({USD: 100, QUOTA: 401}, "insufficient"), ({"usd": 1}, "no declared limit")):
        with pytest.raises(ValueError, match=reason):
            append(journal, objective_id, EventKind.ATTEMPT_RESERVED, replace(attempt, reservation=reservation))
    assert journal.load(objective_id).budgets == {USD: BudgetBalance(), QUOTA: BudgetBalance()}
    with pytest.raises(ValueError, match="next one"):
        append(journal, objective_id, EventKind.ATTEMPT_RESERVED, replace(attempt, key=replace(attempt.key, number=2)))
    append(journal, objective_id, EventKind.ATTEMPT_RESERVED, attempt)
    settlement = AttemptSettlement(attempt.key, HostOutcome.FAILED, "obs", {USD: 510, QUOTA: 0}, "job", "result")
    append(journal, objective_id, EventKind.ATTEMPT_SETTLED, settlement)
    assert journal.load(objective_id).budgets[USD] == BudgetBalance(spent=510)
    append(journal, objective_id, EventKind.TASK_STATE_CHANGED, {"task_id": "total", "state": TaskState.READY})
    retry = replace(attempt, key=replace(attempt.key, number=2))
    with pytest.raises(ValueError, match="insufficient"):
        append(journal, objective_id, EventKind.ATTEMPT_RESERVED, retry)


@pytest.mark.parametrize("crash_before_commit", [True, False])
def test_process_crash_and_replay(tmp_path, brief, crash_before_commit):
    path = tmp_path / "workflows.sqlite3"
    journal = WorkflowJournal(path)
    attempt = admitted(journal, brief)
    objective_id = attempt.key.objective_id
    crash_program = dedent("""
        import json
        import os
        import sqlite3
        import sys

        from townhall.workflow_store import WorkflowJournal

        class CrashConnection(sqlite3.Connection):
            def execute(self, sql, *args):
                result = super().execute(sql, *args)
                if sys.argv[2] == "True" and sql.startswith("INSERT INTO workflow_events"):
                    os._exit(51)
                return result

        class CrashJournal(WorkflowJournal):
            def _connect(self):
                conn = sqlite3.connect(self.db_path, factory=CrashConnection)
                conn.row_factory = sqlite3.Row
                return conn

        data = json.load(sys.stdin)
        CrashJournal(sys.argv[1]).append(
            data["key"]["objective_id"], "attempt_reserved", data,
            event_id="reservation", actor_id="coordinator", expected_sequence=5,
        )
        os._exit(52)
    """)
    child = subprocess.run(
        [sys.executable, "-c", crash_program, str(path), str(crash_before_commit)],
        input=json.dumps(asdict(attempt)), text=True, capture_output=True, timeout=20,
    )
    assert child.returncode == (51 if crash_before_commit else 52), child.stderr
    restarted = WorkflowJournal(path)
    view = restarted.load(objective_id)
    assert view == replay(restarted.events(objective_id))
    assert view.sequence == (5 if crash_before_commit else 6)
    assert view.task_states["total"] == (TaskState.READY if crash_before_commit else TaskState.DISPATCHING)
    assert view.budgets[USD].reserved == (0 if crash_before_commit else 200)
    assert (attempt.key in view.attempts) is not crash_before_commit
    saved = append(restarted, objective_id, EventKind.ATTEMPT_RESERVED, attempt,
                   event_id="reservation", expected_sequence=5)
    assert restarted.events(objective_id, after=5) == (saved,)
    assert restarted.load(objective_id).budgets[USD].reserved == 200
    with pytest.raises(ValueError, match="contiguous"):
        replay(restarted.events(objective_id)[:1] + (saved,))


def test_concurrent_writes_fence_stale_decisions(tmp_path, brief):
    journal = WorkflowJournal(tmp_path / "workflows.sqlite3")
    objective = brief[0]
    append(journal, objective.objective_id, EventKind.OBJECTIVE_REGISTERED, objective, event_id="register")
    start = Barrier(2, timeout=10)

    def write(event_id):
        start.wait()
        try:
            return append(journal, objective.objective_id, EventKind.NOTE, {"message": event_id},
                          event_id=event_id, expected_sequence=1)
        except JournalConflict:
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(write, ("note-a", "note-b")))
    (winner,) = [event for event in results if event is not None]
    assert journal.events(objective.objective_id, after=1) == (winner,)
    with pytest.raises(JournalConflict, match="different change"):
        append(journal, objective.objective_id, EventKind.NOTE, {"changed": True}, event_id=winner.event_id)


def test_migration_preserves_existing_sessions_and_events(tmp_path, brief, monkeypatch):
    path = tmp_path / "shared.sqlite3"
    session = SessionRecord("debate", "Saved debate", "council", "completed", "", "en", [], 1.0)
    TownHallStore(path).save(session)
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.execute("PRAGMA user_version=9")
    migrations = workflow_store._MIGRATIONS
    with monkeypatch.context() as patch:
        patch.setattr(workflow_store, "_MIGRATIONS", migrations[:1])
        initial = WorkflowJournal(path)
        admitted(initial, brief)
    objective_id = brief[0].objective_id
    original_events = initial.events(objective_id)
    upgraded = WorkflowJournal(path)
    assert upgraded.events(objective_id) == original_events
    assert TownHallStore(path).get("debate") == session
    with closing(sqlite3.connect(path)) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 9
        assert conn.execute("SELECT version FROM workflow_schema").fetchone()[0] == 2
        for sql in ("UPDATE workflow_events SET reason = 'changed'",
                    "DELETE FROM workflow_events",
                    "INSERT OR REPLACE INTO workflow_events SELECT * FROM workflow_events"):
            with pytest.raises(sqlite3.IntegrityError, match="append-only"):
                conn.execute(sql)
    assert WorkflowJournal(path).events(objective_id) == original_events


def test_migration_failure_rolls_back_and_future_schema_is_rejected(tmp_path, monkeypatch):
    path = tmp_path / "workflows.sqlite3"
    WorkflowJournal(path)
    migrations = workflow_store._MIGRATIONS
    with monkeypatch.context() as patch:
        patch.setattr(workflow_store, "_MIGRATIONS", migrations + (("CREATE TABLE new_data (id INT)", "invalid sql"),))
        with pytest.raises(sqlite3.OperationalError, match="syntax error"):
            WorkflowJournal(path)
    with closing(sqlite3.connect(path)) as conn, conn:
        assert conn.execute("SELECT version FROM workflow_schema").fetchone()[0] == 2
        assert conn.execute("SELECT name FROM sqlite_master WHERE name='new_data'").fetchone() is None
        conn.execute("UPDATE workflow_schema SET version = 99")
    with pytest.raises(ValueError, match="unsupported workflow schema version"):
        WorkflowJournal(path)


def test_detached_cached_projection_and_poll_recover_from_drift(tmp_path, brief, monkeypatch):
    path = tmp_path / "workflow.db"
    journal = WorkflowJournal(path)
    admitted(journal, brief)
    oid = brief[0].objective_id
    expected = replay(journal.events(oid))
    first = journal.load(oid)
    first.task_states.clear()
    assert journal.load(oid) == expected
    journal._cache[oid][2].task_states.clear()
    assert journal.load(oid) == expected
    other = WorkflowJournal(path)
    assert other.load(oid) == expected
    with monkeypatch.context() as patch:
        patch.setattr(workflow_store, "replay", lambda _: pytest.fail("idle replay"))
        assert journal.poll(oid, after=5).events == ()
        assert journal.poll("unknown") is None
    append(other, oid, EventKind.WORKFLOW_STATE_CHANGED, {"state": WorkflowState.CANCELLED})
    update = journal.poll(oid, after=5)
    assert update.state == WorkflowState.CANCELLED and update.sequence == 6
    assert update.events == other.events(oid, after=5)
    assert journal.poll(oid, after=6).events == ()
    assert journal.load(oid) == replay(journal.events(oid))


def test_cached_readers_see_consistent_sequences_during_appends(tmp_path, brief):
    path = tmp_path / "concurrent.db"
    reader = WorkflowJournal(path)
    writer = WorkflowJournal(path)
    oid = brief[0].objective_id
    admitted(writer, brief)
    assert reader.load(oid).sequence == 5
    start = Barrier(3, timeout=15)

    def read():
        start.wait()
        for _ in range(20):
            update = reader.poll(oid, after=5)
            assert [e.sequence for e in update.events] == list(range(6, update.sequence + 1))
            view = reader.load(oid)
            assert view == replay(writer.events(oid)[:view.sequence])

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(read) for _ in range(2)]
        start.wait()
        for i in range(10):
            append(writer, oid, EventKind.NOTE, {"i": i})
        for future in futures:
            future.result()
    assert reader.load(oid) == replay(writer.events(oid))


def test_session_pages_use_stable_ties_and_status_subset(tmp_path):
    store = TownHallStore(tmp_path / "sessions.db")
    for sid in ("a", "b", "c"):
        store.save(SessionRecord(sid, "Demo", "council", "completed", "", "en", [], 1.0))
    assert [r["id"] for r in store.list_sessions(limit=2)] == ["c", "b"]
    assert [r["id"] for r in store.list_sessions(limit=2, offset=2)] == ["a"]
    assert store.session_statuses(["b", "unknown"]) == {"b": "completed"}
    assert store.session_statuses([]) == {}
    with pytest.raises(ValueError):
        store.session_statuses(["b"] * 51)
