"""Structured outputs the LLM must return, one model per task."""

from typing import Literal

from pydantic import BaseModel, Field


class AlertClassification(BaseModel):
    impact: Literal["none", "degraded", "partial", "full"]
    urgency: Literal["low", "high"]
    confidence: float = Field(ge=0, le=1)
    reason: str


class LogSummary(BaseModel):
    summary: str


class HypothesisDraft(BaseModel):
    component: str
    failure_mode: str
    mechanism: str
    evidence_ids: list[str]
    contradicting_ids: list[str] = Field(default_factory=list)
    confidence: float = Field(ge=0, le=1)


class HypothesesOut(BaseModel):
    hypotheses: list[HypothesisDraft]


class RemediationText(BaseModel):
    expected_effect: str
    blast_radius: str
    rollback_plan: str


class ReportText(BaseModel):
    summary: str
    follow_ups: list[str]
