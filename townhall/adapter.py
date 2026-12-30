"""Adapter protocol for connecting Town Hall to any AI CLI, HTTP server, or test double."""

from __future__ import annotations

import json
import time
from typing import Callable, Protocol, runtime_checkable

from .models import TurnRequest, TurnResult
from .prompts import MAX_COMBINED_PROMPT_CHARS


@runtime_checkable
class ParticipantAdapter(Protocol):
    """Minimal contract every model backend implements (CLI, HTTP, or mock)."""

    def run_turn(self, request: TurnRequest) -> TurnResult:
        """Execute a single read-only turn and return its result."""
        ...


def prompt_limit(adapter: object) -> int:
    """How many characters one prompt may use. An adapter can declare `max_prompt_chars`."""
    return getattr(adapter, "max_prompt_chars", MAX_COMBINED_PROMPT_CHARS)


class CallableAdapter:
    """Wrap any `(TurnRequest) -> str` callable as a ParticipantAdapter."""

    def __init__(self, fn: Callable[[TurnRequest], str], *, prompt_only: bool = False):
        # Trusted host contract: the callback gives the model no tools or local process.
        self.prompt_only = prompt_only
        self._fn = fn

    def run_turn(self, request: TurnRequest) -> TurnResult:
        t0 = time.monotonic()
        now = time.time()
        try:
            value = self._fn(request)
            # Empty content signals invalid output. Reserve error for provider failures.
            text = value if isinstance(value, str) else ""
            return TurnResult(
                participant_id=request.participant.id,
                participant_name=request.participant.name,
                model=request.participant.model,
                phase=request.phase,
                round_num=request.round_num,
                content=text,
                duration_seconds=time.monotonic() - t0,
                created_at=now,
            )
        except Exception as exc:
            return TurnResult(
                participant_id=request.participant.id,
                participant_name=request.participant.name,
                model=request.participant.model,
                phase=request.phase,
                round_num=request.round_num,
                content="",
                duration_seconds=time.monotonic() - t0,
                error=str(exc) or exc.__class__.__name__,
                created_at=now,
            )


class DemoAdapter:
    """Replay a scripted discussion without calling a model or reading a workspace."""

    SAMPLE_TOPIC = "Should a chat app retry a message after a timeout?"

    # One opening and up to three replies per speaker. Open floor plays the
    # same exchange in sequence, regardless of how many speakers are present.
    _script = {
        "gemini": (
            "Retry once in the background. A brief loss of signal shouldn't make me tap Send again.",
            "I'd only retry if the server can recognize the original message.",
            "Generate a message ID on the first tap and keep it across retries.",
            "I'd still retry once automatically when the connection comes back.",
        ),
        "codex": (
            "What if the server saved the message but its reply got lost? Sending it again could post it twice.",
            "Save the sender and message ID together. A second request with that pair should return the first receipt.",
            "Two requests can arrive together. Enforce uniqueness in the database.",
            "Test that both requests get the same receipt and the recipient sees one message.",
        ),
        "claude": (
            "Keep the message visible as pending. I'd let the sender decide whether to try again.",
            "Even with duplicate protection, a late message can be awkward. I'd still ask before resending.",
            "Keep the original text so the sender can see exactly what will be sent.",
            "Show the time of the first attempt next to the retry button.",
        ),
        "guest": (
            "Send the same text twice on purpose. The app needs to tell two taps apart from a retry.",
            "A new tap gets a new ID, even if the text is identical. A retry keeps the old ID.",
            "Keep pending IDs on disk so reopening the app doesn't create a second message.",
            "Include a restart between losing the reply and retrying in the test.",
        ),
    }
    _floor = tuple(line for group in zip(*_script.values(), strict=True) for line in group)

    def __init__(self, *, guest_preferences: dict[str, tuple[str, str, str]] | None = None):
        self._prefs = guest_preferences or {
            "gemini": (
                "opencode-go/deepseek-v4-pro",
                "opencode-go/qwen4-max",
                "I'd like a second opinion on what can go wrong during a retry.",
            ),
            "codex": (
                "opencode-go/deepseek-v4-pro",
                "opencode-go/kimi-k3.1-pro",
                "Let's ask how to reproduce a lost reply in a test.",
            ),
            "claude": (
                "opencode-go/qwen4-max",
                "opencode-go/deepseek-v4-pro",
                "I'd like someone to look at what the sender sees.",
            ),
        }

    def run_turn(self, request: TurnRequest) -> TurnResult:
        t0 = time.monotonic()
        now = time.time()
        pid = request.participant.id
        pname = request.participant.name

        if request.phase == "vote_guest":
            primary, secondary, reason = self._prefs.get(
                pid,
                ("opencode-go/deepseek-v4-pro", "opencode-go/qwen4-max", "Check for duplicate messages."),
            )
            content = json.dumps(
                {"primary": primary, "secondary": secondary, "reason": reason},
                ensure_ascii=False,
            )
        elif request.phase in ("independent", "debate"):
            lines = self._script.get(pid, self._script["guest"])
            content = lines[0 if request.phase == "independent" else min(request.round_num, len(lines) - 1)]
        elif request.phase == "open_floor":
            content = self._floor[(request.round_num - 1) % len(self._floor)]
        elif request.phase == "synthesis":
            content = json.dumps(
                {
                    "summary": (
                        "In this scripted demo, the chat server may have saved the message even if "
                        "the sender never received a reply. Retrying with a new ID could post it twice."
                    ),
                    "conclusion": (
                        "Only retry a message if the server can recognize a repeat request."
                    ),
                    "agreements": [
                        "Reuse the message ID for retries. Give each new message its own ID.",
                    ],
                    "disagreements": [
                        "Should the app retry automatically or wait for the sender to tap Retry?",
                    ],
                    "action_items": [
                        "Store a unique ID with each outgoing message.",
                        "Return the original receipt when the same sender retries that ID.",
                        "Drop the first reply in a test, retry, and check that only one message appears.",
                    ],
                },
                ensure_ascii=False,
            )
        else:
            content = f"[{pname}] Completed phase {request.phase}."

        def follow_up(focus: str) -> str:
            replies = {
                "gemini": "I would test the smallest reversible change before rolling it out.",
                "codex": "I would make this an acceptance criterion and check the failure case.",
                "claude": "I would ask the sender to confirm if this condition is uncertain.",
            }
            return f"On “{focus}” — " + replies.get(pid, "Include this in the restart test.")

        if request.comments and request.phase != "vote_guest":
            focus = request.comments[-1][:120]
            if request.phase == "synthesis":
                report = json.loads(content)
                report["action_items"].insert(0, f"Check the audience concern before retrying: {focus}")
                content = json.dumps(report)
            else:
                content = follow_up(focus)
        if request.on_text:
            words = content.split()
            spoken = []
            while words:
                if request.cancel_event and request.cancel_event.wait(0.16):
                    break
                changes = request.read_updates() if request.read_updates else ()
                if changes:
                    words = ["…", *follow_up(changes[-1][:120]).split()]
                word = words.pop(0)
                spoken.append(word)
                request.on_text(word + " ")
            content = " ".join(spoken)
        return TurnResult(
            participant_id=pid,
            participant_name=pname,
            model=request.participant.model,
            phase=request.phase,
            round_num=request.round_num,
            content=content,
            duration_seconds=time.monotonic() - t0,
            created_at=now,
        )
