"""Pydantic request/response models."""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, Field, field_validator

MAX_ROWS = 300_000


class SeriesKey(BaseModel):
    store_nbr: int = Field(ge=1)
    family: str = Field(min_length=1, max_length=64)


class ForecastRequest(BaseModel):
    origin_week: date | None = Field(None, description="Week end (Sunday) of the last known week; default = latest complete week")
    series: list[SeriesKey] | None = Field(None, description="null = all series", max_length=5000)
    horizon_weeks: Literal[1] = 1

    @field_validator("origin_week")
    @classmethod
    def _sunday(cls, v: date | None) -> date | None:
        if v is not None and v.weekday() != 6:
            raise ValueError("origin_week must be a Sunday (weeks end on Sunday)")
        return v


class ForecastItem(BaseModel):
    store_nbr: int
    family: str
    target_week: date
    prediction: float
    naive_prediction: float | None
    lower: float | None = None
    upper: float | None = None


class ForecastRunOut(BaseModel):
    run_id: str
    created_at: str
    model_version: str
    origin_week: date
    target_week: date
    n_series: int
    latency_ms: float
    status: str
    requested_by: str
    reused: bool = False
    skipped: list[dict] = []
    items: list[ForecastItem] = []


# --------------------------------------------------------------------------- ingestion
class SalesRow(BaseModel):
    date: date
    store_nbr: int = Field(ge=1)
    family: str = Field(min_length=1, max_length=64)
    sales: float | None = Field(None, ge=0, description="null = planned promotion only, actuals not known yet")
    onpromotion: int = Field(0, ge=0)


class HolidayRow(BaseModel):
    date: date
    type: Literal["Holiday", "Transfer", "Additional", "Bridge", "Work Day", "Event"]
    locale: Literal["National", "Regional", "Local"]
    locale_name: str = Field(max_length=64)
    description: str = Field(max_length=128)
    transferred: bool = False


class OilRow(BaseModel):
    date: date
    price: float | None = Field(None, gt=0)


class SalesIn(BaseModel):
    rows: list[SalesRow] = Field(max_length=MAX_ROWS)


class HolidaysIn(BaseModel):
    rows: list[HolidayRow] = Field(max_length=MAX_ROWS)


class OilIn(BaseModel):
    rows: list[OilRow] = Field(max_length=MAX_ROWS)


class IngestOut(BaseModel):
    kind: str
    n_rows: int
    n_duplicates: int
    late_rows: int = 0
    weeks_refreshed: list[date] = []


# --------------------------------------------------------------------------- mlops
class RetrainRequest(BaseModel):
    train_end: date | None = None
    window_weeks: int | None = Field(None, ge=26)
    weeks_val: int = Field(8, ge=2, le=26)


class CompareRequest(BaseModel):
    candidate: str | None = Field(None, description="default: newest candidate")
    weeks: int = Field(8, ge=1, le=52)


class ThresholdsIn(BaseModel):
    wape_ratio: float | None = Field(None, gt=0)
    rel_mase: float | None = Field(None, gt=0)
    bias: float | None = Field(None, gt=0)
    psi: float | None = Field(None, gt=0)
    nan_share_jump: float | None = Field(None, gt=0)
    consecutive_weeks: int | None = Field(None, ge=1)


class SimulatorStart(BaseModel):
    scenario: str = "normal"
    speed: float = Field(0, ge=0, le=60)
    weeks: int = Field(8, ge=1, le=16)
    seed: int = 42


class RecomputeRequest(BaseModel):
    weeks: list[date] | None = Field(None, description="target weeks to recompute; default: all")
