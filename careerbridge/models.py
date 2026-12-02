from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

Note = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=340)]
Question = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=250)]


class ClosedModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Rating(StrEnum):
    supported = "Supported"
    weak = "Weakly Supported"
    unsupported = "Unsupported"


class Source(ClosedModel):
    id: str
    kind: Literal["resume", "job", "project", "transcript"]
    label: str
    text: str
    media: str | None = None
    origin: str = ""
    confirmed: bool = False


class Citation(ClosedModel):
    source: str
    start: int = Field(ge=0)
    end: int = Field(gt=0)
    quote: str = Field(min_length=1, max_length=500)


class Claim(ClosedModel):
    skill: str
    rating: Rating
    resume: Citation
    evidence: list[Citation]
    reason: str


class Gap(ClosedModel):
    skill: str
    status: Literal["Demonstrated", "Needs evidence", "Missing"]
    requirement: Citation
    evidence: list[Citation]


class Criterion(ClosedModel):
    name: str
    score: int = Field(ge=0, le=4)
    met: list[str]
    missing: list[str] = Field(default_factory=list)
    next_step: str
    evidence: list[Citation]


class Coaching(ClosedModel):
    plan: list[Note] = Field(min_length=1, max_length=5)
    questions: list[Question] = Field(min_length=5, max_length=5)
    note: str = Field(default="", max_length=700)


class Report(ClosedModel):
    sources: list[Source]
    claims: list[Claim]
    gaps: list[Gap]
    rubric: list[Criterion]
    coaching: Coaching


class Attempt(ClosedModel):
    id: str
    title: str
    question: str
    created: str
    method: str
    sample: bool
    state: Literal["draft", "in_review", "approved"]
    revision: int
    reviewed: str | None
    report: Report
