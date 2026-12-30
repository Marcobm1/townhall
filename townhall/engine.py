"""Town Hall deliberation engine supporting `council` and `open_floor` protocols."""

from __future__ import annotations

import tempfile
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import replace
from typing import Callable

from .store import TownHallStore

from . import prompts
from .adapter import ParticipantAdapter, prompt_limit
from .consensus import extract_json_object, parse_guest_vote, rank_candidates, resolve_consensus
from .discussion import LiveDiscussion, with_comments
from .models import (
    DEFAULT_TURN_TIMEOUT_SECONDS,
    Conclusion,
    ConsensusSelection,
    GuestVote,
    Participant,
    SessionConfig,
    SessionEvent,
    SessionRecord,
    TurnRequest,
    TurnResult,
)
from .sandbox import disposable_worktree

EventCallback = Callable[[SessionEvent], None]
ClockFn = Callable[[], float]
MAX_GUEST_FALLBACKS = 2


def _make_guest_participant(model_id: str, provider: str) -> Participant:
    short = model_id.rsplit("/", 1)[-1]
    return Participant(
        id="guest",
        name=f"Guest ({short})",
        provider=provider,
        model=model_id,
        role="guest",
    )


def _str_list(value: object) -> list[str]:
    if isinstance(value, str):
        value = [value]  # A model that writes one item as text still means it.
    if not isinstance(value, list):
        return []
    return [str(x).strip() for x in value if str(x).strip()]


def parse_conclusion(moderator: Participant, raw_content: str) -> Conclusion:
    """Parse moderator JSON report, falling back cleanly to plain prose when needed."""
    data = extract_json_object(raw_content)
    if data:
        summary = str(data.get("summary") or "").strip()
        conclusion = str(data.get("conclusion") or "").strip()
        if summary or conclusion:
            return Conclusion(
                moderator_id=moderator.id,
                moderator_name=moderator.name,
                summary=summary or conclusion,
                conclusion=conclusion or summary,
                agreements=_str_list(data.get("agreements")),
                disagreements=_str_list(data.get("disagreements")),
                action_items=_str_list(data.get("action_items")),
                raw_content=raw_content,
            )
    text = (raw_content or "").strip()
    first_para = text.split("\n\n", 1)[0].strip() if text else ""
    return Conclusion(
        moderator_id=moderator.id,
        moderator_name=moderator.name,
        summary=first_para[:400],
        conclusion=text,
        raw_content=raw_content,
    )


def _is_broken_report(content: str) -> bool:
    """A report that was meant as JSON but cannot be read. Plain prose is still a valid ending."""
    return "{" in content and '"conclusion"' in content and extract_json_object(content) is None


class TownHallEngine:
    """Orchestrates multi-model deliberations with hard budgets and streaming events."""

    def __init__(
        self,
        adapter: ParticipantAdapter | dict[str, ParticipantAdapter],
        *,
        on_event: EventCallback | None = None,
        clock: ClockFn | None = None,
        checkpoints: TownHallStore | None = None,
        discussion: LiveDiscussion | None = None,
        publish_answers: bool = False,
    ):
        self._publish_answers = publish_answers or discussion is not None
        self._discussion = discussion
        self._saved: dict[tuple[str, int, str, str], TurnResult] = {}
        self._adapters = adapter
        self._checkpoints = checkpoints
        self._on_event = on_event
        self._clock: ClockFn = clock or time.monotonic

    def _adapter_for(self, participant: Participant) -> ParticipantAdapter:
        if isinstance(self._adapters, dict):
            if participant.id in self._adapters:
                return self._adapters[participant.id]
            if participant.provider in self._adapters:
                return self._adapters[participant.provider]
            if "default" in self._adapters:
                return self._adapters["default"]
            raise KeyError(
                f"No adapter registered for participant {participant.id!r} "
                f"or provider {participant.provider!r}"
            )
        return self._adapters

    def _prompt_limit(self, participant: Participant) -> int:
        try:
            return prompt_limit(self._adapter_for(participant))
        except KeyError:
            return prompt_limit(None)  # The turn itself reports the missing adapter.

    def _out_of_time(self, record: SessionRecord, **skipped) -> None:
        """Part of the plan was skipped. Save it now, or a resumed session would look complete."""
        record.budget_reached = True
        if self._checkpoints is not None:
            self._checkpoints.save(self._preserve(record))
        self._emit(record.id, "budget_reached", **skipped)

    def _readable_workspace(self, participant: Participant, workspace: str) -> str:
        """A model without file tools must not be told to read files."""
        try:
            return "" if getattr(self._adapter_for(participant), "prompt_only", False) else workspace
        except KeyError:
            return workspace

    def _emit(self, session_id: str, event_type: str, **payload) -> None:
        if self._on_event is None:
            return
        try:
            self._on_event(
                SessionEvent(
                    type=event_type,
                    session_id=session_id,
                    timestamp=time.time(),
                    payload=payload,
                )
            )
        except Exception:
            # Observers must never crash a deliberation.
            pass

    def _requires_isolation(self, participant: Participant) -> bool:
        try:
            adapter = self._adapter_for(participant)
        except KeyError:
            # Missing adapters produce failed turns without starting a process.
            return False
        return getattr(adapter, "requires_isolated_workspace", False)

    @staticmethod
    def _key(turn: TurnResult) -> tuple[str, int, str, str]:
        return turn.phase, turn.round_num, turn.participant_id, turn.model

    def _run_one(self, request: TurnRequest) -> TurnResult:
        saved = self._saved.get((request.phase, request.round_num, request.participant.id, request.participant.model))
        if saved is not None:
            self._emit(request.session_id, "turn_restored", participant_name=saved.participant_name,
                       phase=saved.phase, round_num=saved.round_num)
            return saved
        if self._discussion:
            request = self._discussion.prepare(request)
        self._emit(
            request.session_id,
            "turn_started",
            phase=request.phase,
            round_num=request.round_num,
            participant_id=request.participant.id,
            participant_name=request.participant.name,
            model=request.participant.model,
        )
        t0 = self._clock()
        try:
            res = self._adapter_for(request.participant).run_turn(request)
        except Exception as exc:
            res = TurnResult(
                participant_id=request.participant.id,
                participant_name=request.participant.name,
                model=request.participant.model,
                phase=request.phase,
                round_num=request.round_num,
                content="",
                duration_seconds=max(0.0, self._clock() - t0),
                error=str(exc) or exc.__class__.__name__,
                created_at=time.time(),
            )
        if request.phase == "synthesis" and res.ok and _is_broken_report(res.content):
            # Its list of disagreements is unreadable, so the review must not count as complete.
            res = replace(res, error="The report is not valid JSON")
        stopped = request.cancel_event is not None and request.cancel_event.is_set() and not res.ok
        if self._checkpoints is not None and not stopped:  # A resumed session asks a stopped model again.
            self._checkpoints.checkpoint_turn(request.session_id, res)
        self._emit(
            request.session_id,
            "turn_completed",
            phase=res.phase,
            round_num=res.round_num,
            participant_id=res.participant_id,
            participant_name=res.participant_name,
            ok=res.ok,
            error=res.error,
            duration_seconds=round(res.duration_seconds, 3),
            **({"content": res.content if res.ok else ""} if self._publish_answers
               and res.phase in ("independent", "debate", "open_floor") else {}),
        )
        return res

    def _run_parallel(self, requests: list[TurnRequest]) -> list[TurnResult]:
        if not requests:
            return []
        if len(requests) == 1:
            return [self._run_one(requests[0])]
        results_by_index: dict[int, TurnResult] = {}
        with ThreadPoolExecutor(max_workers=len(requests)) as pool:
            future_to_idx = {
                pool.submit(self._run_one, req): idx for idx, req in enumerate(requests)
            }
            for fut in as_completed(future_to_idx):
                idx = future_to_idx[fut]
                results_by_index[idx] = fut.result()
        return [results_by_index[i] for i in range(len(requests))]

    def _pick_moderator(
        self,
        config: SessionConfig,
        participants: list[Participant],
        ok_ids: set[str] | None = None,
    ) -> Participant:
        if config.moderator_id:
            for p in participants:
                if p.id == config.moderator_id and (ok_ids is None or p.id in ok_ids):
                    return p
        if ok_ids:
            for p in participants:
                if p.id in ok_ids:
                    return p
        return participants[0]

    def run(
        self,
        config: SessionConfig,
        *,
        session_id: str | None = None,
        cancel_event: threading.Event | None = None,
    ) -> SessionRecord:
        sid = session_id or uuid.uuid4().hex[:12]
        cancel = cancel_event or threading.Event()
        if self._discussion and self._discussion.session_id != sid:
            raise ValueError("The live discussion belongs to another session")
        try:
            with disposable_worktree(config.workspace, enabled=config.isolate_workspace) as ws:
                record = self._run_in_workspace(config, sid, cancel, ws.path, ws.isolated)
        finally:
            if self._discussion:
                comments = self._discussion.close()
        if self._discussion:
            record.comments = comments
        return record

    def resume(
        self, config: SessionConfig, record: SessionRecord, *, approved: bool = False,
        cancel_event: threading.Event | None = None,
    ) -> SessionRecord:
        """Continue a host-claimed checkpoint with its original config and a fresh time window.

        The host owns the exclusive transition from interrupted to running, the
        original configuration, workspace admission and the final transaction.
        """
        if approved is not True or self._checkpoints is None or record.status != "running":
            raise ValueError("An approved running checkpoint is required")
        if record.comments:
            raise ValueError("An interrupted live discussion needs a new review with its audience context")
        core = [p for p in record.participants if p.role != "guest"]
        if (record != self._checkpoints.get(record.id) or core != config.participants
                or record.topic != config.topic.strip() or record.mode != config.mode
                or record.workspace != config.workspace or record.language != config.language):
            raise ValueError("Checkpoint or configuration changed")
        # A separate engine keeps concurrent and subsequent sessions independent.
        replay = TownHallEngine(self._adapters, on_event=self._on_event, clock=self._clock,
                                checkpoints=self._checkpoints)
        replay._saved = {self._key(t): t for t in record.turns}
        if len(replay._saved) != len(record.turns):
            raise ValueError("Ambiguous checkpoint")
        cancel = cancel_event or threading.Event()
        if record.turns and record.turns[-1].phase == "synthesis" and not cancel.is_set():
            last = record.turns[-1]
            moderator = next((p for p in record.participants
                              if p.id == last.participant_id and p.model == last.model), None)
            if moderator is None:
                raise ValueError("Unknown moderator")
            return replay._finish_synthesis(replace(record), moderator, last)
        with disposable_worktree(config.workspace, enabled=config.isolate_workspace) as ws:
            result = replay._run_in_workspace(config, record.id, cancel, ws.path, ws.isolated, prior=record)
        return replay._preserve(result)

    def _preserve(self, record: SessionRecord) -> SessionRecord:
        """A cancellation or guest metadata save can precede replay of later turns."""
        if not self._saved:
            return record
        present = {self._key(t) for t in record.turns}
        missing = [v for k, v in self._saved.items() if k not in present]
        return replace(record, turns=[*record.turns, *missing]) if missing else record

    def retry_synthesis(
        self, record: SessionRecord, *, approved: bool = False,
        timeout_seconds: float = DEFAULT_TURN_TIMEOUT_SECONDS,
        cancel_event: threading.Event | None = None,
    ) -> SessionRecord:
        """Retry the same moderator on a detached copy. The caller commits the result."""
        if approved is not True or record.status != "completed" or not record.synthesis_failed:
            raise ValueError("Retry requires approval and a completed session with failed synthesis")
        if timeout_seconds <= 0 or self._checkpoints is not None:
            raise ValueError("Use a positive timeout and a separate engine without live checkpoints")
        cancel = cancel_event or threading.Event()
        if cancel.is_set():
            raise ValueError("Retry cancelled")
        previous = next(t for t in reversed(record.turns) if t.phase == "synthesis")
        moderator = next((p for p in record.participants
                          if p.id == previous.participant_id and p.model == previous.model), None)
        if moderator is None:
            raise ValueError("Original moderator unavailable")
        turns = [t for t in record.turns if t.phase != "synthesis"]
        system, user = prompts.synthesis_prompts(
            record.topic, moderator, turns, record.guest_selection, record.budget_reached, record.language,
            max_chars=self._prompt_limit(moderator),
        )
        # Synthesis needs only the transcript. Do not reopen an old workspace path.
        with tempfile.TemporaryDirectory(prefix="townhall-retry-") as workspace:
            result = self._run_one(TurnRequest(
                session_id=record.id, phase="synthesis", round_num=previous.round_num + 1,
                participant=moderator, system_prompt=system, user_prompt=with_comments(user, record.comments),
                workspace=workspace,
                timeout_seconds=timeout_seconds, read_only=True, cancel_event=cancel,
            ))
        if cancel.is_set():
            return record
        conclusion = parse_conclusion(moderator, result.content) if result.ok else record.conclusion
        return replace(record, turns=[*record.turns, result], conclusion=conclusion, finished_at=time.time())

    def _run_in_workspace(
        self,
        config: SessionConfig,
        sid: str,
        cancel: threading.Event,
        effective_workspace: str,
        workspace_isolated: bool,
        prior: SessionRecord | None = None,
    ) -> SessionRecord:
        start_mono = self._clock()
        deadline = start_mono + (config.max_duration_seconds or float("inf"))

        participants = list(config.participants)
        effective_guest_pool = config.eligible_guests

        record = SessionRecord(
            id=sid,
            topic=config.topic.strip(),
            mode=config.mode,
            status="running",
            workspace=config.workspace,
            language=config.language,
            participants=participants,
            started_at=prior.started_at if prior else time.time(),
        )
        if self._checkpoints is not None and prior is None:
            previous = self._checkpoints.get(sid)
            if previous and (previous.turns or previous.status != "running"):
                raise ValueError("Cannot overwrite a checkpointed session")
            self._checkpoints.save(record)
        self._emit(
            sid,
            "session_started",
            mode=config.mode,
            topic=record.topic,
            workspace_isolated=workspace_isolated,
            participants=[p.to_dict() for p in participants],
        )

        def mark_cancelled() -> SessionRecord:
            record.status = "cancelled"
            record.finished_at = time.time()
            self._emit(sid, "session_cancelled")
            return record

        # Check before voting or parallel calls. Guest adapter lookup uses ID
        # and provider, which are the same for every eligible guest model.
        if cancel.is_set():
            return mark_cancelled()
        if config.workspace and not workspace_isolated:
            seats = list(participants)
            if effective_guest_pool:
                seats.append(_make_guest_participant(effective_guest_pool[0], config.guest_provider))
            if config.require_isolated_workspace or any(self._requires_isolation(p) for p in seats):
                record.status = "failed"
                record.error = "This review requires a disposable Git worktree. No models were called."
                record.finished_at = time.time()
                self._emit(sid, "session_failed", error=record.error)
                return record

        # -------------------------------------------- Phase 0: Consensus guest
        guest_candidates: list[str] = []
        if effective_guest_pool:
            if cancel.is_set():
                return mark_cancelled()
            self._emit(sid, "phase_started", phase="vote_guest", round_num=0)
            vote_reqs = []
            for p in participants:
                sys_p, usr_p = prompts.vote_guest_prompts(
                    record.topic, effective_guest_pool, p, config.language
                )
                vote_reqs.append(
                    TurnRequest(
                        session_id=sid,
                        phase="vote_guest",
                        round_num=0,
                        participant=p,
                        system_prompt=sys_p,
                        user_prompt=usr_p,
                        workspace=effective_workspace,
                        timeout_seconds=config.turn_timeout_seconds,
                        read_only=True,
                        cancel_event=cancel,
                    )
                )
            vote_results = self._run_parallel(vote_reqs)
            record.turns.extend(vote_results)

            ballots: list[GuestVote] = [
                parse_guest_vote(r.participant_id, r.participant_name, r.content, effective_guest_pool)
                for r in vote_results
            ]
            selection: ConsensusSelection = resolve_consensus(ballots, effective_guest_pool)
            record.guest_selection = selection
            guest_candidates = rank_candidates(selection, effective_guest_pool)
            guest = _make_guest_participant(selection.chosen_model, config.guest_provider)
            participants.append(guest)
            if self._checkpoints is not None:
                self._checkpoints.save(self._preserve(record))
            self._emit(
                sid,
                "guest_selected",
                chosen_model=selection.chosen_model,
                method=selection.method,
                scores=selection.scores,
            )

        if cancel.is_set():
            return mark_cancelled()

        # -------------------------------------------- Main deliberation
        if config.mode == "council":
            self._run_council_phases(
                config,
                record,
                participants,
                effective_workspace,
                cancel,
                deadline,
                guest_candidates,
            )
        else:
            self._run_open_floor(
                config, record, participants, effective_workspace, cancel, deadline
            )

        if cancel.is_set():
            return mark_cancelled()

        if self._discussion:
            comments = self._discussion.close()
            if comments and config.allow_follow_up and not record.budget_reached:
                waiting = [p for p in participants if p.id not in comments[-1]["sent_to"]]
                if waiting and self._clock() >= deadline:
                    self._out_of_time(record, phase="debate", follow_up=True)
                elif waiting:
                    self._follow_up(config, record, waiting, effective_workspace, cancel)

        if cancel.is_set():
            return mark_cancelled()

        # -------------------------------------------- Final synthesis
        substantive = [t for t in record.turns if t.ok and t.phase != "vote_guest"]
        if not substantive:
            record.status = "failed"
            record.error = "No participant produced a valid response."
            record.finished_at = time.time()
            self._emit(sid, "session_failed", error=record.error)
            return record

        ok_ids = {t.participant_id for t in substantive}
        moderator = self._pick_moderator(config, participants, ok_ids=ok_ids)
        self._emit(sid, "phase_started", phase="synthesis", round_num=1, moderator_id=moderator.id)
        sys_p, usr_p = prompts.synthesis_prompts(
            record.topic,
            moderator,
            record.turns,
            record.guest_selection,
            record.budget_reached,
            config.language,
            max_chars=self._prompt_limit(moderator),
        )
        synth_res = self._run_one(
            TurnRequest(
                session_id=sid,
                phase="synthesis",
                round_num=1,
                participant=moderator,
                system_prompt=sys_p,
                user_prompt=usr_p,
                workspace=effective_workspace,
                timeout_seconds=config.turn_timeout_seconds,
                read_only=True,
                cancel_event=cancel,
            )
        )
        record.turns.append(synth_res)
        if cancel.is_set():
            return mark_cancelled()
        return self._finish_synthesis(record, moderator, synth_res)

    def _follow_up(self, config: SessionConfig, record: SessionRecord, waiting: list[Participant],
                   workspace: str, cancel: threading.Event) -> None:
        # A late comment gets at most one extra response from each seat still missing it.
        latest = {t.participant_id: t for t in record.turns if t.ok and t.phase != "vote_guest"}
        round_num = config.debate_rounds + 1 if config.mode == "council" else 1
        self._emit(record.id, "phase_started", phase="debate", round_num=round_num, follow_up=True)
        requests = []
        for participant in waiting:
            own = latest.get(participant.id)
            peers = [t for pid, t in latest.items() if pid != participant.id]
            system, user = prompts.debate_prompts(
                record.topic, participant, round_num, own.content if own else "", peers, config.language,
                self._readable_workspace(participant, workspace), max_chars=self._prompt_limit(participant),
            )
            requests.append(TurnRequest(
                session_id=record.id, phase="debate", round_num=round_num, participant=participant,
                system_prompt=system, user_prompt=user, workspace=workspace,
                timeout_seconds=config.turn_timeout_seconds, cancel_event=cancel,
            ))
        record.turns.extend(self._run_parallel(requests))

    def _finish_synthesis(
        self, record: SessionRecord, moderator: Participant, synth_res: TurnResult,
    ) -> SessionRecord:
        if synth_res.ok:
            record.conclusion = parse_conclusion(moderator, synth_res.content)
        elif synth_res.content.strip():
            record.conclusion = Conclusion(
                moderator_id=moderator.id,
                moderator_name=moderator.name,
                summary=f"Moderator synthesis failed ({synth_res.error}); showing it as written.",
                conclusion=synth_res.content.strip(),
            )
        else:
            # Never lose the deliberation if only the moderator failed.
            # A failed final round must not erase a participant's earlier position.
            latest = {t.participant_id: t for t in record.turns
                      if t.ok and t.phase not in ("vote_guest", "synthesis")}
            fallback_text = "\n\n".join(
                f"{t.participant_name}: {t.content.strip()[:240]}" for t in latest.values()
            )
            record.conclusion = Conclusion(
                moderator_id=moderator.id,
                moderator_name=moderator.name,
                summary=f"Moderator synthesis failed ({synth_res.error}); showing latest positions.",
                conclusion=fallback_text,
            )

        record.status = "completed"
        record.finished_at = time.time()
        self._emit(
            record.id,
            "session_completed",
            status=record.status,
            budget_reached=record.budget_reached,
            turn_count=len(record.turns),
        )
        return record

    def _try_guest_fallback(
        self,
        config: SessionConfig,
        record: SessionRecord,
        participants: list[Participant],
        latest_round: list[TurnResult],
        effective_workspace: str,
        cancel: threading.Event,
        deadline: float,
        guest_candidates: list[str],
    ) -> list[Participant]:
        """If the consensus guest failed in Round 1, try next Borda candidates cleanly."""
        guest_idx = next((i for i, p in enumerate(participants) if p.role == "guest"), None)
        if guest_idx is None:
            return participants
        guest_res = next((t for t in latest_round if t.participant_id == participants[guest_idx].id), None)
        if guest_res is None or guest_res.ok:
            return participants

        failed_model = participants[guest_idx].model
        tried = {failed_model.casefold()}
        fallbacks = [m for m in guest_candidates if m.casefold() not in tried][:MAX_GUEST_FALLBACKS]

        for alt_model in fallbacks:
            if cancel.is_set():
                break
            if self._clock() >= deadline:
                self._out_of_time(record, phase="independent", round_num=1)
                break
            alt_guest = _make_guest_participant(alt_model, config.guest_provider)
            sys_p, usr_p = prompts.independent_prompts(
                record.topic, alt_guest, self._readable_workspace(alt_guest, effective_workspace), config.language
            )
            alt_res = self._run_one(
                TurnRequest(
                    session_id=record.id,
                    phase="independent",
                    round_num=1,
                    participant=alt_guest,
                    system_prompt=sys_p,
                    user_prompt=usr_p,
                    workspace=effective_workspace,
                    timeout_seconds=config.turn_timeout_seconds,
                    read_only=True,
                    cancel_event=cancel,
                )
            )
            record.turns.append(alt_res)
            if alt_res.ok:
                participants[guest_idx] = alt_guest
                if record.guest_selection is not None:
                    gs = record.guest_selection
                    method = gs.method if gs.method.endswith("_fallback") else f"{gs.method}_fallback"
                    record.guest_selection = ConsensusSelection(
                        chosen_model=alt_model,
                        method=method,
                        votes=list(gs.votes),
                        scores=dict(gs.scores),
                    )
                for idx, turn in enumerate(latest_round):
                    if turn.participant_id == alt_guest.id:
                        latest_round[idx] = alt_res
                        break
                if self._checkpoints is not None:
                    self._checkpoints.save(self._preserve(record))
                self._emit(
                    record.id,
                    "guest_fallback",
                    failed_model=failed_model,
                    failed_error=guest_res.error,
                    fallback_model=alt_model,
                )
                return participants

        # All guest attempts failed: keep the failed turn for visibility, but drop the
        # unreachable guest from subsequent debate rounds so we don't repeat errors.
        return [p for p in participants if p.role != "guest"]

    def _run_council_phases(
        self,
        config: SessionConfig,
        record: SessionRecord,
        participants: list[Participant],
        effective_workspace: str,
        cancel: threading.Event,
        deadline: float,
        guest_candidates: list[str],
    ) -> None:
        # Phase 1: Blind parallel independent analysis
        if self._clock() >= deadline:
            self._out_of_time(record, phase="independent")
            return
        self._emit(record.id, "phase_started", phase="independent", round_num=1)
        indep_reqs = []
        for p in participants:
            sys_p, usr_p = prompts.independent_prompts(
                record.topic, p, self._readable_workspace(p, effective_workspace), config.language
            )
            indep_reqs.append(
                TurnRequest(
                    session_id=record.id,
                    phase="independent",
                    round_num=1,
                    participant=p,
                    system_prompt=sys_p,
                    user_prompt=usr_p,
                    workspace=effective_workspace,
                    timeout_seconds=config.turn_timeout_seconds,
                    read_only=True,
                    cancel_event=cancel,
                )
            )
        latest_round = self._run_parallel(indep_reqs)
        record.turns.extend(latest_round)

        if cancel.is_set():
            return

        active_participants = self._try_guest_fallback(
            config,
            record,
            participants,
            latest_round,
            effective_workspace,
            cancel,
            deadline,
            guest_candidates,
        )

        # Phase 2: N parallel cross-critique rounds. A failed turn keeps that participant's
        # last valid answer in the discussion instead of erasing it.
        latest = {t.participant_id: t for t in latest_round if t.ok}
        for rnum in range(1, config.debate_rounds + 1):
            if cancel.is_set():
                return
            if self._clock() >= deadline:
                self._out_of_time(record, phase="debate", round_num=rnum)
                return
            self._emit(record.id, "phase_started", phase="debate", round_num=rnum)
            debate_reqs = []
            for p in active_participants:
                own = latest.get(p.id)
                peers = [t for pid, t in latest.items() if pid != p.id]
                sys_p, usr_p = prompts.debate_prompts(
                    record.topic,
                    p,
                    rnum,
                    own.content if own else "",
                    peers,
                    config.language,
                    self._readable_workspace(p, effective_workspace),
                    max_chars=self._prompt_limit(p),
                )
                debate_reqs.append(
                    TurnRequest(
                        session_id=record.id,
                        phase="debate",
                        round_num=rnum,
                        participant=p,
                        system_prompt=sys_p,
                        user_prompt=usr_p,
                        workspace=effective_workspace,
                        timeout_seconds=config.turn_timeout_seconds,
                        read_only=True,
                        cancel_event=cancel,
                    )
                )
            replies = self._run_parallel(debate_reqs)
            record.turns.extend(replies)
            latest.update({t.participant_id: t for t in replies if t.ok})

    def _run_open_floor(
        self,
        config: SessionConfig,
        record: SessionRecord,
        participants: list[Participant],
        effective_workspace: str,
        cancel: threading.Event,
        deadline: float,
    ) -> None:
        self._emit(record.id, "phase_started", phase="open_floor", round_num=1)
        floor_history: list[TurnResult] = []
        for idx in range(config.max_turns):
            if cancel.is_set():
                return
            if self._clock() >= deadline:
                self._out_of_time(record, phase="open_floor", round_num=idx + 1)
                return
            speaker = participants[idx % len(participants)]
            sys_p, usr_p = prompts.open_floor_prompts(
                record.topic,
                speaker,
                idx + 1,
                floor_history,
                config.language,
                total_turns=config.max_turns,
                last_turn=idx + len(participants) >= config.max_turns,
                workspace=self._readable_workspace(speaker, effective_workspace),
                max_chars=self._prompt_limit(speaker),
            )
            res = self._run_one(
                TurnRequest(
                    session_id=record.id,
                    phase="open_floor",
                    round_num=idx + 1,
                    participant=speaker,
                    system_prompt=sys_p,
                    user_prompt=usr_p,
                    workspace=effective_workspace,
                    timeout_seconds=config.turn_timeout_seconds,
                    read_only=True,
                    cancel_event=cancel,
                )
            )
            record.turns.append(res)
            if res.ok:
                floor_history.append(res)
