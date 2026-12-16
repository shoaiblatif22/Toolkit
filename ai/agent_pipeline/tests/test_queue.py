from agent_pipeline.github import labels, queue

READY = [labels.STORY, labels.READY]


def test_oldest_first(github):
    github.add_issue(5, "b", "", READY)
    github.add_issue(3, "a", "", READY)
    assert queue.next_issue(github)["number"] == 3


def test_priority_jumps_queue(github):
    github.add_issue(3, "a", "", READY)
    github.add_issue(9, "urgent", "", READY + [labels.PRIORITY_HIGH])
    assert queue.next_issue(github)["number"] == 9


def test_skips_issue_with_open_dependency(github):
    github.add_issue(1, "dep", "", [labels.STORY])
    github.add_issue(2, "blocked", "### Depends on\n\n#1", READY)
    github.add_issue(4, "free", "", READY)
    assert queue.next_issue(github)["number"] == 4
    github.issues[1]["state"] = "closed"
    assert queue.next_issue(github)["number"] == 2


def test_one_at_a_time(github):
    github.add_issue(1, "running", "", [labels.STORY, labels.IN_PROGRESS])
    github.add_issue(2, "next", "", READY)
    assert queue.next_issue(github) is None


def test_claim_sets_single_state(github):
    github.add_issue(2, "next", "", READY)
    queue.claim(github, 2)
    assert github.label_names(2) == {labels.STORY, labels.IN_PROGRESS}
