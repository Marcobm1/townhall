"""An offline two-reviewer integration. Replace the callback to use a host's models."""

import json

from townhall import CallableAdapter, Participant, SessionConfig, TownHallEngine


def ask_council(question, model_ids, reply, *, cancel_event=None):
    """Call from an explicit review action. The host supplies a read-only callback."""
    people = [Participant(i, i, "host", i) for i in model_ids]
    config = SessionConfig(topic=question, participants=people, language="en")
    return TownHallEngine(CallableAdapter(reply)).run(config, cancel_event=cancel_event)


def scripted_reply(turn):
    if turn.phase == "synthesis":
        return json.dumps({
            "conclusion": "Reuse the message ID.",
            "disagreements": ["Retry automatically or ask the sender?"],
        })
    answers = {
        "a": ("Retry once.", "Only if we can detect a duplicate."),
        "b": ("Ask before retrying.", "Keep the original ID, but let the sender decide."),
    }
    return answers[turn.participant.id][int(turn.phase == "debate")]


def demo():
    def missing(turn):
        if turn.participant.id == "b":
            raise TimeoutError("Simulated missing reply")
        return scripted_reply(turn)

    def no_critique(turn):
        if turn.phase == "debate":
            raise TimeoutError("Simulated missing critique")
        return scripted_reply(turn)

    for callback in (scripted_reply, missing, no_critique):
        session = ask_council("Retry after a timeout?", ["a", "b"], callback)
        result = session.review_result()
        if result["review_complete"]:
            report = result["conclusion"]
            print(report["conclusion"], *report["disagreements"])
        else:
            print("Review incomplete", result["failed_turns"])
        yield session


if __name__ == "__main__":
    full, limited, unchallenged = demo()
    assert len(full.turns) == 5 and full.review_result()["review_complete"]
    assert full.conclusion.disagreements == ["Retry automatically or ask the sender?"]
    assert limited.status == "completed" and limited.missing_participant_ids == ["b"]
    assert limited.review_result()["conclusion"] is None
    assert not unchallenged.partial and unchallenged.review_result()["critique_replies"] == 0
    assert unchallenged.review_result()["conclusion"] is None
