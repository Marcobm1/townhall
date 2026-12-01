# DS-03 · Offline policy examples

Run `python -m doctest docs/orchestration-policy-examples.md` from the
repository root. These single-threaded examples check the decisions in the
[v1 policy](orchestration-policy.md) with synthetic data.
[CO-03's pytest cases](../tests/test_workflow_policy.py) exercise the same
rules through the offline coordinator and durable fake host. The real host
registry, queue and sandbox are in scope for HU-01 and HU-04.

## Allowed work and denied expansion

One mandate covers a repository and a work folder. Scopes are validated
before matching, so a traversal or an excluded file fails even under a
covering prefix.

```pycon
>>> def clean(scope):
...     if not scope or scope.startswith("/") or "\\" in scope or ":" in scope:
...         raise ValueError("invalid scope")
...     parts = scope[:-1].split("/") if scope.endswith("/") else scope.split("/")
...     if any(part in ("", ".", "..") for part in parts):
...         raise ValueError("invalid scope")
...     if any(part.startswith(".env") or part in (".git", ".ssh")
...            or part.endswith((".pem", ".key")) for part in parts):
...         raise ValueError("excluded scope")
...     return scope
>>> def covers(granted, requested):
...     granted, requested = clean(granted), clean(requested)
...     return requested == granted or (granted.endswith("/") and requested.startswith(granted))
>>> mandate = {("read_artifact", "work_folder:briefs", "counts.csv"),
...            ("write_artifact", "work_folder:briefs", "summary.md"),
...            ("write_artifact", "repository:demo", "src/"),
...            ("run_check", "repository:demo", "unit-tests")}
>>> def allowed(grants, capability):
...     operation, resource, scope = capability
...     return any(operation == g_op and resource == g_res and covers(g_scope, scope)
...                for g_op, g_res, g_scope in grants)
>>> allowed(mandate, ("write_artifact", "work_folder:briefs", "summary.md"))
True
>>> allowed(mandate, ("write_artifact", "repository:demo", "src/rounding.py"))
True
>>> allowed(mandate, ("run_check", "repository:demo", "unit-tests"))
True

```

The lead's amendment wants a test file, another folder, a delete and the
network. None is covered, so admission rejects the amendment and asks the
owner for an expansion decision instead of dispatching a subset.

```pycon
>>> amendment = [("write_artifact", "repository:demo", "tests/test_rounding.py"),
...              ("write_artifact", "work_folder:finance", "summary.md"),
...              ("delete_artifact", "work_folder:briefs", "counts.csv"),
...              ("network_fetch", "network:web", "example.org")]
>>> [cap[:2] for cap in amendment if not allowed(mandate, cap)] == [cap[:2] for cap in amendment]
True
>>> allowed(mandate, ("write_artifact", "repository:demo", "src/../.github/workflows/ci.yml"))
Traceback (most recent call last):
...
ValueError: invalid scope
>>> allowed(mandate, ("write_artifact", "repository:demo", "src/.env"))
Traceback (most recent call last):
...
ValueError: excluded scope
>>> allowed(mandate, ("write_artifact", "repository:demo", "srcx/evil.py"))
False

```

## Revocation during enqueue

The host checks its own registered copy of the mandate, never the
request's claims. One method call stands for one host transaction.

```pycon
>>> class Host:
...     def __init__(self, grants):
...         self.registry = {"mandate-1": (1, grants)}  # id -> (active revision, grants)
...         self.keys, self.jobs = {}, {}
...     def revoke(self, mandate_id):
...         self.registry.pop(mandate_id, None)
...     def _authorized(self, mandate_ref, capability):
...         mandate_id, revision = mandate_ref
...         active = self.registry.get(mandate_id)
...         if active is None or active[0] != revision:
...             return "mandate not active"
...         if not allowed(active[1], capability):
...             return "capability not granted"
...     def enqueue(self, key, mandate_ref, capability):
...         if key not in self.keys:
...             reason = self._authorized(mandate_ref, capability)
...             if reason:
...                 self.keys[key] = ("refused", reason)
...             else:
...                 job = f"job-{len(self.jobs) + 1}"
...                 self.jobs[job] = ("queued", mandate_ref, capability)
...                 self.keys[key] = ("job", job)
...         return self.keys[key]
...     def start(self, job):
...         state, mandate_ref, capability = self.jobs[job]
...         if state == "queued":
...             state = "cancelled" if self._authorized(mandate_ref, capability) else "running"
...             self.jobs[job] = (state, mandate_ref, capability)
...         return state
>>> write_summary = ("write_artifact", "work_folder:briefs", "summary.md")
>>> host = Host(mandate)
>>> host.enqueue(("weekly-brief", "total", 1), ("mandate-1", 1), write_summary)
('job', 'job-1')
>>> host.revoke("mandate-1")  # The owner's revocation commits before the start check.
>>> host.start("job-1")
'cancelled'
>>> host.enqueue(("weekly-brief", "total", 2), ("mandate-1", 1), write_summary)
('refused', 'mandate not active')
>>> host.enqueue(("weekly-brief", "total", 2), ("mandate-1", 1), write_summary)  # Delayed copy.
('refused', 'mandate not active')
>>> len(host.jobs)
1

```

A narrower revision 2 makes requests citing revision 1 stale. A request
for a resource the host's copy does not grant is refused even if Town Hall
was tricked into sending it (confused deputy).

```pycon
>>> host = Host(mandate)
>>> host.registry["mandate-1"] = (2, mandate - {("write_artifact", "repository:demo", "src/")})
>>> host.enqueue(("fix", "rounding", 1), ("mandate-1", 1), ("write_artifact", "repository:demo", "src/rounding.py"))
('refused', 'mandate not active')
>>> host.enqueue(("fix", "rounding", 2), ("mandate-1", 2), ("write_artifact", "repository:demo", "src/rounding.py"))
('refused', 'capability not granted')
>>> host.enqueue(("weekly-brief", "total", 1), ("mandate-1", 2), write_summary)
('job', 'job-1')
>>> host.start("job-1")
'running'

```

## Unavailable provider or cost signals

Reservation fails closed. `None` means the host could not report a fact.

```pycon
>>> providers = {
...     "claude:opus": {"roles": {"lead", "worker", "reviewer"}, "automation": True,
...                     "ready": True, "meter": ("usd", 0.5)},
...     "gemini:neon": {"roles": {"worker"}, "automation": False, "ready": True, "meter": ("usd", 0.2)},
...     "codex:sol": {"roles": {"worker"}, "automation": True, "ready": None, "meter": ("usd", 0.4)},
...     "opencode:glm": {"roles": {"worker"}, "automation": True, "ready": True, "meter": None},
...     "local:qwen": {"roles": {"worker"}, "automation": True, "ready": True, "meter": ("gpu_minutes", 1)},
... }
>>> limits, spent, reserved = {"usd": 5.0}, {"usd": 0.0}, {"usd": 0.0}
>>> def reserve(provider_id, role, max_turns):
...     p = providers.get(provider_id)
...     if p is None or role not in p["roles"]:
...         return ("refuse", "not eligible for role")
...     if p["automation"] is not True:
...         return ("refuse", "automation not allowed")
...     if p["ready"] is not True:
...         return ("pause", "readiness unknown")
...     if p["meter"] is None:
...         return ("pause", "cost signal unknown")
...     unit, per_turn = p["meter"]
...     if unit not in limits:
...         return ("pause", "no limit for unit")
...     cost = per_turn * max_turns
...     if spent[unit] + reserved[unit] + cost > limits[unit]:
...         return ("pause", "limit reached")
...     reserved[unit] += cost
...     return ("reserved", unit, cost)
>>> def settle(unit, cost, actual):
...     reserved[unit] -= cost
...     spent[unit] += cost if actual is None else actual
>>> reserve("claude:opus", "worker", 6)
('reserved', 'usd', 3.0)
>>> reserve("claude:opus", "reviewer", 6)  # 3.0 + 3.0 would exceed 5.0.
('pause', 'limit reached')
>>> settle("usd", 3.0, None)  # Usage unknown: charge the full reservation.
>>> spent, reserved
({'usd': 3.0}, {'usd': 0.0})
>>> [reserve(p, "worker", 1)[1] for p in ("gemini:neon", "codex:sol", "opencode:glm", "local:qwen")]
['automation not allowed', 'readiness unknown', 'cost signal unknown', 'no limit for unit']
>>> reserve("missing:model", "lead", 1)
('refuse', 'not eligible for role')

```

## Gate decisions are bound and single-use

An expansion decision approves one exact request. A changed request, a
replay or a chat click does not pass.

```pycon
>>> import hashlib, json
>>> def digest(request):
...     return hashlib.sha256(json.dumps(request, sort_keys=True).encode()).hexdigest()
>>> expansion = {"objective": "fix", "mandate": ["mandate-1", 2],
...              "add": ["write_artifact", "repository:demo", "tests/"]}
>>> decisions = {"d-1": {"actor": "owner", "digest": digest(expansion), "used": False}}
>>> def apply_gate(decision_id, request, actor):
...     d = decisions.get(decision_id)
...     if actor != "owner" or d is None or d["actor"] != "owner":
...         return "not an owner decision"
...     if d["used"]:
...         return "already used"
...     if d["digest"] != digest(request):
...         return "different request"
...     d["used"] = True
...     return "approved"
>>> apply_gate("d-1", expansion, "chat-done-button")
'not an owner decision'
>>> apply_gate("d-1", {**expansion, "add": ["write_artifact", "repository:demo", ".github/"]}, "owner")
'different request'
>>> apply_gate("d-1", expansion, "owner")
'approved'
>>> apply_gate("d-1", expansion, "owner")
'already used'

```
