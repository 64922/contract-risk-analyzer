from sqlalchemy import JSON, Boolean, ForeignKey, Index, Integer, LargeBinary, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Document(Base):
    __tablename__ = "documents"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    filename: Mapped[str] = mapped_column(String(255))
    original: Mapped[bytes] = mapped_column(LargeBinary)
    body: Mapped[str] = mapped_column(Text)
    parsed: Mapped[dict | None] = mapped_column(JSON(none_as_null=True))


class Review(Base):
    __tablename__ = "reviews"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    document_id: Mapped[str] = mapped_column(ForeignKey("documents.id"), index=True)
    contract_type: Mapped[str] = mapped_column(String(12))
    party_a: Mapped[str] = mapped_column(String(60))
    party_b: Mapped[str] = mapped_column(String(60))
    party_a_role: Mapped[str | None] = mapped_column(String(60))
    party_b_role: Mapped[str | None] = mapped_column(String(60))
    stance: Mapped[str] = mapped_column(String(12))
    created_at: Mapped[str] = mapped_column(String(32))
    cloud_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    risk_level: Mapped[str | None] = mapped_column(String(8))
    risk_count: Mapped[int | None] = mapped_column(Integer)
    risk_coverage: Mapped[str | None] = mapped_column(String(8))
    score: Mapped[int | None] = mapped_column(Integer)
    pending_count: Mapped[int | None] = mapped_column(Integer)
    rerun_source_id: Mapped[str | None] = mapped_column(String(36))


class ReviewExtraction(Base):
    __tablename__ = "review_extractions"

    review_id: Mapped[str] = mapped_column(ForeignKey("reviews.id", ondelete="CASCADE"), primary_key=True)
    payload: Mapped[dict] = mapped_column(JSON)


class ReviewRuleRun(Base):
    __tablename__ = "review_rule_runs"

    review_id: Mapped[str] = mapped_column(ForeignKey("reviews.id", ondelete="CASCADE"), primary_key=True)
    payload: Mapped[dict] = mapped_column(JSON)


class ReviewRiskSnapshot(Base):
    __tablename__ = "review_risk_snapshots"
    review_id: Mapped[str] = mapped_column(ForeignKey("reviews.id", ondelete="CASCADE"), primary_key=True)
    payload: Mapped[dict] = mapped_column(JSON)
    decisions: Mapped[dict] = mapped_column(JSON)


class Workflow(Base):
    __tablename__ = "review_workflows"
    __table_args__ = (Index("ix_review_workflows_queue", "status", "queued_at"),)

    review_id: Mapped[str] = mapped_column(ForeignKey("reviews.id", ondelete="CASCADE"), primary_key=True)
    status: Mapped[str] = mapped_column(String(16))
    queued_at: Mapped[str] = mapped_column(String(32))
    snapshot: Mapped[dict] = mapped_column(JSON)


class WorkflowEvent(Base):
    __tablename__ = "review_workflow_events"

    review_id: Mapped[str] = mapped_column(ForeignKey("review_workflows.review_id", ondelete="CASCADE"), primary_key=True)
    sequence: Mapped[int] = mapped_column(primary_key=True)
    snapshot: Mapped[dict] = mapped_column(JSON)
