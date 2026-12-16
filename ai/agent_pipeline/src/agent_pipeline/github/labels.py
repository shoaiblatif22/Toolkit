"""Labels that act as the pipeline's state machine on GitHub issues.

triage -> ready -> in-progress -> pr-open | needs-info | blocked
"""

STORY = "story"
TRIAGE = "agent:triage"
READY = "agent:ready"
IN_PROGRESS = "agent:in-progress"
PR_OPEN = "agent:pr-open"
NEEDS_INFO = "agent:needs-info"
BLOCKED = "agent:blocked"
PRIORITY_HIGH = "priority:high"

STATE_LABELS = [TRIAGE, READY, IN_PROGRESS, PR_OPEN, NEEDS_INFO, BLOCKED]

COLOURS = {
    STORY: "1d76db",
    TRIAGE: "fbca04",
    READY: "0e8a16",
    IN_PROGRESS: "5319e7",
    PR_OPEN: "006b75",
    NEEDS_INFO: "d93f0b",
    BLOCKED: "b60205",
    PRIORITY_HIGH: "e99695",
}


def set_state(github, number: int, new: str) -> None:
    """Move an issue to a new pipeline state, removing every other state label."""
    github.swap_label(number, [lbl for lbl in STATE_LABELS if lbl != new], new)
