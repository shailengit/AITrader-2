"""Structured decision dashboard — the shape every decision must satisfy."""
from __future__ import annotations

from datetime import date
from enum import Enum
from typing import List, Optional

from pydantic import BaseModel, Field


class TrendPrediction(str, Enum):
    STRONG_BULL = "strong_bull"
    BULL = "bull"
    NEUTRAL = "neutral"
    BEAR = "bear"
    STRONG_BEAR = "strong_bear"


class DecisionType(str, Enum):
    BUY = "BUY"
    HOLD = "HOLD"
    WATCH = "WATCH"
    SELL = "SELL"


class Confidence(str, Enum):
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"


class BattlePlan(BaseModel):
    ideal_buy: Optional[float] = None
    secondary_buy: Optional[float] = None
    stop_loss: Optional[float] = None
    take_profit: Optional[float] = None


class DecisionDashboard(BaseModel):
    ticker: str
    as_of: date
    sentiment_score: int = Field(ge=0, le=100)
    trend_prediction: TrendPrediction
    operation_advice: str
    decision_type: DecisionType
    confidence: Confidence
    guardrail_reason: str = ""
    core_conclusion: str
    data_perspective: str = ""
    intelligence: str = ""
    battle_plan: BattlePlan = Field(default_factory=BattlePlan)
    evidence_ids: List[str] = Field(default_factory=list)
    stale: bool = False
