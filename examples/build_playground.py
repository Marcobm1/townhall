"""Refresh the static playground's example sessions with the installed Town Hall engine."""

import argparse
import json
from pathlib import Path

from townhall import CallableAdapter, DemoAdapter, SessionConfig, TownHallEngine
from townhall.cli import default_core_participants

PAGE = Path(__file__).resolve().parents[1] / "townhall" / "playground.html"
MARKER = '<script id="sessions" type="application/json">'
OPTIONS = ("complete", "missing", "critique", "synthesis")
WEEK = {
    "gemini": (
        "Try closing on Fridays. A shared day off would make it easier for everyone to disconnect.",
        "I’d stagger days off instead. That keeps the help desk open without cutting anyone’s time off.",
    ),
    "codex": (
        "Friday accounts for one in five support requests. Who will answer them if everyone is away?",
        "Rotate Friday coverage and measure how long customers wait for a first reply.",
    ),
    "claude": (
        "Test a shorter week for a month. Track overtime so we don’t squeeze five days of work into four.",
        "A month may miss busy periods. Include the end of a quarter before making it permanent.",
    ),
}


def answer(turn, topic):
    if topic == "chat":
        return DemoAdapter().run_turn(turn).content
    if turn.phase == "synthesis":
        return json.dumps({
            "summary": "A shared day off would leave Friday support requests unanswered.",
            "conclusion": "Pilot a four-day week with rotating Friday coverage.",
            "agreements": ["Keep support open on weekdays and track overtime."],
            "disagreements": ["Is a month enough, or should the trial include a quarter end?"],
            "action_items": ["Schedule Friday coverage.", "Compare response times and overtime with the previous month."],
        })
    return WEEK[turn.participant.id][int(turn.phase == "debate")]


def simulation(topic, question, scenario):
    def reply(turn):
        if ((scenario == "missing" and turn.participant.id == "codex")
                or (scenario == "critique" and turn.phase == "debate")
                or (scenario == "synthesis" and turn.phase == "synthesis")):
            raise TimeoutError("Simulated timeout")
        return answer(turn, topic)

    config = SessionConfig(
        question, default_core_participants(), language="en", moderator_id="claude",
    )
    engine = TownHallEngine(CallableAdapter(reply, prompt_only=True))
    return engine.run(config, session_id=f"example-{topic}-{scenario}")


def examples():
    for key, title, question in (
        ("chat", "Message retries", DemoAdapter.SAMPLE_TOPIC),
        ("week", "Four-day workweek", "Should our support team try a four-day week?"),
    ):
        runs = {s: simulation(key, question, s) for s in OPTIONS}
        # Only the successful turns are shared. Each result identifies its own failed turns.
        yield {
            "title": title, "question": question,
            "turns": [
                {"id": t.participant_id, "name": t.participant_name, "phase": t.phase, "text": t.content}
                for t in runs["complete"].turns if t.phase != "synthesis"
            ],
            "results": {s: r.review_result() for s, r in runs.items()},
        }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    page = PAGE.read_text(encoding="utf-8")
    before, rest = page.split(MARKER)
    _, after = rest.split("</script>", 1)
    data = json.dumps(list(examples()), ensure_ascii=False, indent=2).replace("<", "\\u003c")
    updated = before + MARKER + "\n" + data + "\n</script>" + after
    if args.check:
        if updated != page:
            raise SystemExit("Run python -m examples.build_playground to update the fixtures.")
    else:
        PAGE.write_text(updated, encoding="utf-8", newline="\n")
