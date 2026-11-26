"""Schemas for Module 4B: SOP RAG copilot."""

from pydantic import BaseModel, Field


class SopQuestion(BaseModel):
    question: str = Field(..., min_length=3, max_length=1000)


class SopCitation(BaseModel):
    ref: int  # the [n] number used in the answer
    doc_title: str
    section: str
    source_file: str
    excerpt: str


class SopAnswer(BaseModel):
    answer: str
    citations: list[SopCitation]
