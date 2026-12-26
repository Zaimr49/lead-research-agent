"""What goes in and what comes out."""
import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

Answer = Literal["yes", "no", "unknown"]


class Criterion(BaseModel):
    id: str
    question: str
    must: bool = False


class Finding(BaseModel):
    criterion: str
    answer: Answer
    quote: str = Field(default="", description="Exact words from the page, as a full phrase of at least 12 characters. Empty when unknown.")
    url: str = Field(default="", description="The page the quote is on. Empty when unknown.")


class Report(BaseModel):
    summary: str = Field(description="One sentence on what the company does.")
    findings: list[Finding] = Field(description="One finding for every criterion, including the unknown ones.")


class Email(BaseModel):
    subject: str
    body: str


def load_criteria(path: str | Path) -> list[Criterion]:
    return [Criterion(**c) for c in json.loads(Path(path).read_text())["criteria"]]


def verdict(criteria: list[Criterion], findings: list[Finding]) -> str:
    """Decided by code, not by the model, so the same findings always give the same result."""
    answers = {f.criterion: f.answer for f in findings}
    must = [answers.get(c.id, "unknown") for c in criteria if c.must]
    if "no" in must:
        return "not a fit"
    return "needs review" if "unknown" in must else "fit"
