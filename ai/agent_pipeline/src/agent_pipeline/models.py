"""Typed data passed between agents and graph nodes."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class Story(BaseModel):
    """A user story in the shape of the GitHub story issue template."""

    title: str = Field(description="Short imperative title, without a [Story] prefix")
    user_story: str = Field(description="As a <user>, I want <goal>, so that <benefit>.")
    requirements: list[str] = Field(
        default_factory=list, description="Functional and non-functional requirements"
    )
    user_flow: str = Field(
        default="", description="User interaction, design notes and step-by-step user flow"
    )
    acceptance_criteria: list[str] = Field(
        description="Testable criteria, each in Given / When / Then form"
    )
    testing: str = Field(description="Expected unit tests, integration tests and manual checks")
    depends_on: list[int] = Field(default_factory=list, description="Issue numbers that must close first")
    out_of_scope: str | None = None
    definition_of_done: list[str] = Field(
        default_factory=list, description="Team checklist the change must also satisfy"
    )


class DuplicateCandidate(BaseModel):
    number: int
    title: str
    reason: str


class RefinedStory(BaseModel):
    """Ticket agent output when refining a draft."""

    story: Story
    questions: list[str] = Field(
        default_factory=list, description="Clarifying questions for the author, if any"
    )
    assumptions: list[str] = Field(
        default_factory=list, description="Assumptions made to fill gaps in the draft"
    )
    duplicates: list[DuplicateCandidate] = Field(default_factory=list)


class StoryCheck(BaseModel):
    """Ticket agent output when checking a human-written issue."""

    ready: bool = Field(description="True if a developer could build this story without asking questions")
    problems: list[str] = Field(default_factory=list, description="What is missing or unclear")
    comment: str = Field(description="Markdown comment for the issue author explaining the verdict")


class FileChange(BaseModel):
    path: str
    summary: str


class CodeChange(BaseModel):
    """Coding agent output."""

    summary: str
    files: list[FileChange] = Field(default_factory=list)
    criteria_addressed: list[str] = Field(
        default_factory=list, description="Acceptance criteria this change implements"
    )
    tests_added: list[str] = Field(default_factory=list)


class IntegrationResult(BaseModel):
    """Integration test agent output."""

    summary: str
    tests_added: list[str] = Field(default_factory=list)
    conflicts_resolved: list[str] = Field(default_factory=list)
    feedback_for_coding: list[str] = Field(
        default_factory=list,
        description="Blocking only: the feature misses or breaks a requirement or acceptance "
                    "criterion in the story, or the integration tests cannot pass because of it",
    )
    observations: list[str] = Field(
        default_factory=list,
        description="Non-blocking notes for the human reviewer: edge cases, hardening ideas, "
                    "design suggestions and questions the story does not cover",
    )


class TestReport(BaseModel):
    """Result of a test or lint command, produced by code, never by an agent."""

    __test__ = False  # stop pytest collecting this class

    command: str
    passed: bool
    exit_code: int
    output: str = Field(description="Tail of combined stdout and stderr")


class CriterionResult(BaseModel):
    criterion: str
    status: Literal["met", "not_met", "unclear"]
    evidence: str = Field(description="Test name, file and line, or reason")


class ValidationReport(BaseModel):
    """Validation agent output."""

    criteria: list[CriterionResult]
    requirement_gaps: list[str] = Field(
        default_factory=list,
        description="Requirements from the story that the change does NOT implement. Blocking.",
    )
    observations: list[str] = Field(
        default_factory=list,
        description="Non-blocking notes: reasonable choices the story left open, extra validation, "
        "behaviour beyond the story, suggestions",
    )
    summary: str

    def all_met(self) -> bool:
        return bool(self.criteria) and all(c.status == "met" for c in self.criteria)
