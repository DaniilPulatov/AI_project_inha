"""ORM tables (section 3 of the build plan). Alembic migrations are generated from these.

Layers: raw facts (sales_daily, stores, holidays, oil_prices, transactions),
feature store (weekly_sales, feature_store), serving/ops (everything else).
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime

from sqlalchemy import JSON, Boolean, Date, DateTime, Float, Index, Integer, String, Text, Uuid, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

JSONType = JSON().with_variant(JSONB(), "postgresql")


def utcnow() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    pass


# --------------------------------------------------------------------------- raw
class SalesDaily(Base):
    __tablename__ = "sales_daily"
    store_nbr: Mapped[int] = mapped_column(Integer, primary_key=True)
    family: Mapped[str] = mapped_column(String(64), primary_key=True)
    date: Mapped[date] = mapped_column(Date, primary_key=True)
    sales: Mapped[float | None] = mapped_column(Float)  # NULL = planned promotion, actuals not in yet
    onpromotion: Mapped[int] = mapped_column(Integer, default=0)
    # server default: bulk COPY loads (simulator/seed.py) bypass the ORM
    ingested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, server_default=func.now())
    __table_args__ = (Index("ix_sales_daily_date", "date"),)


class Store(Base):
    __tablename__ = "stores"
    store_nbr: Mapped[int] = mapped_column(Integer, primary_key=True)
    city: Mapped[str] = mapped_column(String(64))
    state: Mapped[str] = mapped_column(String(64))
    type: Mapped[str] = mapped_column(String(8))
    cluster: Mapped[int] = mapped_column(Integer)


class Holiday(Base):
    __tablename__ = "holidays"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    date: Mapped[date] = mapped_column(Date, index=True)
    type: Mapped[str] = mapped_column(String(32))
    locale: Mapped[str] = mapped_column(String(32))
    locale_name: Mapped[str] = mapped_column(String(64))
    description: Mapped[str] = mapped_column(String(128))
    transferred: Mapped[bool] = mapped_column(Boolean, default=False)
    __table_args__ = (Index("ux_holidays_natural", "date", "type", "locale", "locale_name", "description", unique=True),)


class OilPrice(Base):
    __tablename__ = "oil_prices"
    date: Mapped[date] = mapped_column(Date, primary_key=True)
    price: Mapped[float | None] = mapped_column(Float)


class Transaction(Base):
    __tablename__ = "transactions"
    date: Mapped[date] = mapped_column(Date, primary_key=True)
    store_nbr: Mapped[int] = mapped_column(Integer, primary_key=True)
    transactions: Mapped[int] = mapped_column(Integer)


# --------------------------------------------------------------------------- feature store
class WeeklySales(Base):
    __tablename__ = "weekly_sales"
    store_nbr: Mapped[int] = mapped_column(Integer, primary_key=True)
    family: Mapped[str] = mapped_column(String(64), primary_key=True)
    week_end: Mapped[date] = mapped_column(Date, primary_key=True)
    sales: Mapped[float] = mapped_column(Float)
    onpromotion: Mapped[int] = mapped_column(Integer)
    n_days: Mapped[int] = mapped_column(Integer)
    is_complete: Mapped[bool] = mapped_column(Boolean)  # n_days == expected days (Christmas weeks: 6)
    __table_args__ = (Index("ix_weekly_sales_week_end", "week_end"),)


class FeatureStore(Base):
    __tablename__ = "feature_store"
    store_nbr: Mapped[int] = mapped_column(Integer, primary_key=True)
    family: Mapped[str] = mapped_column(String(64), primary_key=True)
    week_end: Mapped[date] = mapped_column(Date, primary_key=True)
    feature_version: Mapped[str] = mapped_column(String(16), primary_key=True)
    features: Mapped[dict] = mapped_column(JSONType)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    __table_args__ = (Index("ix_feature_store_week", "week_end", "feature_version"),)


# --------------------------------------------------------------------------- registry
class ModelVersion(Base):
    __tablename__ = "model_versions"
    version: Mapped[str] = mapped_column(String(32), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    artifact_path: Mapped[str] = mapped_column(String(512))
    train_start: Mapped[date] = mapped_column(Date)
    train_end: Mapped[date] = mapped_column(Date)
    val_metrics: Mapped[dict] = mapped_column(JSONType)
    feature_list: Mapped[list] = mapped_column(JSONType)
    categories: Mapped[dict] = mapped_column(JSONType)
    params: Mapped[dict] = mapped_column(JSONType)
    status: Mapped[str] = mapped_column(String(16), default="candidate")  # candidate / champion / archived


class ModelPromotion(Base):
    """Promotion history; rollback walks back through it."""

    __tablename__ = "model_promotions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    version: Mapped[str] = mapped_column(String(32))
    promoted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    promoted_by: Mapped[str] = mapped_column(String(64))
    rolled_back: Mapped[bool] = mapped_column(Boolean, default=False)


class FeatureReference(Base):
    __tablename__ = "feature_reference"
    model_version: Mapped[str] = mapped_column(String(32), primary_key=True)
    feature_name: Mapped[str] = mapped_column(String(64), primary_key=True)
    quantiles: Mapped[list] = mapped_column(JSONType)
    mean: Mapped[float | None] = mapped_column(Float)
    std: Mapped[float | None] = mapped_column(Float)
    nan_share: Mapped[float] = mapped_column(Float)


# --------------------------------------------------------------------------- serving
class ForecastRun(Base):
    __tablename__ = "forecast_runs"
    run_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    model_version: Mapped[str] = mapped_column(String(32))
    origin_week: Mapped[date] = mapped_column(Date)
    target_week: Mapped[date] = mapped_column(Date, index=True)
    n_series: Mapped[int] = mapped_column(Integer)
    latency_ms: Mapped[float] = mapped_column(Float)
    status: Mapped[str] = mapped_column(String(16))
    requested_by: Mapped[str] = mapped_column(String(64))
    series_hash: Mapped[str] = mapped_column(String(64))  # idempotency: (origin, model, series set)
    __table_args__ = (Index("ix_forecast_runs_idem", "origin_week", "model_version", "series_hash"),)


class Prediction(Base):
    __tablename__ = "predictions"
    run_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    store_nbr: Mapped[int] = mapped_column(Integer, primary_key=True)
    family: Mapped[str] = mapped_column(String(64), primary_key=True)
    target_week: Mapped[date] = mapped_column(Date)
    prediction: Mapped[float] = mapped_column(Float)
    prediction_log: Mapped[float] = mapped_column(Float)
    naive_prediction: Mapped[float] = mapped_column(Float)
    lower: Mapped[float | None] = mapped_column(Float)
    upper: Mapped[float | None] = mapped_column(Float)
    __table_args__ = (Index("ix_predictions_target", "target_week", "store_nbr", "family"),)


class FeatureSnapshot(Base):
    __tablename__ = "feature_snapshots"
    run_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    feature_name: Mapped[str] = mapped_column(String(64), primary_key=True)
    mean: Mapped[float | None] = mapped_column(Float)
    std: Mapped[float | None] = mapped_column(Float)
    min: Mapped[float | None] = mapped_column(Float)
    max: Mapped[float | None] = mapped_column(Float)
    nan_share: Mapped[float] = mapped_column(Float)
    n: Mapped[int] = mapped_column(Integer)


class MetricsWeekly(Base):
    __tablename__ = "metrics_weekly"
    model_version: Mapped[str] = mapped_column(String(32), primary_key=True)
    week: Mapped[date] = mapped_column(Date, primary_key=True)
    scope: Mapped[str] = mapped_column(String(16), primary_key=True)  # all / store / family
    scope_key: Mapped[str] = mapped_column(String(64), primary_key=True)  # "all", store number or family
    wape: Mapped[float | None] = mapped_column(Float)
    mase: Mapped[float | None] = mapped_column(Float)
    rel_mase: Mapped[float | None] = mapped_column(Float)
    rmsle: Mapped[float | None] = mapped_column(Float)
    bias: Mapped[float | None] = mapped_column(Float)
    naive_wape: Mapped[float | None] = mapped_column(Float)
    n_series: Mapped[int] = mapped_column(Integer)
    computed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Alert(Base):
    __tablename__ = "alerts"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    severity: Mapped[str] = mapped_column(String(16))  # info / warning / critical
    kind: Mapped[str] = mapped_column(String(32))
    payload: Mapped[dict] = mapped_column(JSONType)
    acknowledged: Mapped[bool] = mapped_column(Boolean, default=False)


class RequestLog(Base):
    __tablename__ = "request_log"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    method: Mapped[str] = mapped_column(String(8))
    path: Mapped[str] = mapped_column(String(256))
    status: Mapped[int] = mapped_column(Integer)
    latency_ms: Mapped[float] = mapped_column(Float)
    error: Mapped[str | None] = mapped_column(Text)


class IngestLog(Base):
    __tablename__ = "ingest_log"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    kind: Mapped[str] = mapped_column(String(16))  # sales / holidays / oil
    n_rows: Mapped[int] = mapped_column(Integer)
    n_duplicates: Mapped[int] = mapped_column(Integer)  # duplicate keys inside the payload
    min_date: Mapped[date | None] = mapped_column(Date)
    max_date: Mapped[date | None] = mapped_column(Date)
    late_rows: Mapped[int] = mapped_column(Integer, default=0)  # rows for weeks older than the newest known week


class Job(Base):
    __tablename__ = "jobs"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    kind: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(16))  # queued / running / done / failed
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    params: Mapped[dict] = mapped_column(JSONType)
    logs: Mapped[str] = mapped_column(Text, default="")
    result: Mapped[dict | None] = mapped_column(JSONType)


class AppConfig(Base):
    __tablename__ = "app_config"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[dict] = mapped_column(JSONType)
