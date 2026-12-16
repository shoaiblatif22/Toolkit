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


def test_configurable_story_labels(github):
    github.add_issue(6, "chore", "", ["type: chore", labels.READY])
    github.add_issue(9, "story", "", ["type: story", labels.READY])
    github.add_issue(4, "other", "", ["story", labels.READY])
    labels_cfg = ["type: story", "type: chore"]
    assert [i["number"] for i in queue.ordered_ready_issues(github, labels_cfg)] == [6, 9]
    assert queue.next_issue(github, labels_cfg)["number"] == 6


def test_explains_why_nothing_was_picked(github, caplog):
    caplog.set_level("INFO", logger="agent_pipeline.github.queue")
    github.add_issue(8, "dep", "", [labels.STORY])
    github.add_issue(21, "blocked", "## Dependencies\n- Blocked by #8", READY)
    assert queue.next_issue(github) is None
    assert "Skipping #21: blocked by open issue(s) #8." in caplog.text

    caplog.clear()
    github.add_issue(30, "bug", "", ["type: bug", labels.READY])
    github.issues[21]["labels"] = [{"name": labels.STORY}]
    assert queue.next_issue(github) is None
    assert "#30 are labelled agent:ready but have none of the story labels" in caplog.text

    caplog.clear()
    github.add_issue(31, "running", "", [labels.STORY, labels.IN_PROGRESS])
    assert queue.next_issue(github) is None
    assert "#31 is already in progress" in caplog.text
