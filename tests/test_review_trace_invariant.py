from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.entities import AgentReview, ProcurementProject, TraceRecord
from app.repositories.project_repository import ProjectRepository
from app.services.project_review_support import ProjectReviewSupport


@pytest.fixture()
def review_db():
    engine = create_engine("sqlite://")
    ProcurementProject.__table__.create(engine)
    TraceRecord.__table__.create(engine)
    AgentReview.__table__.create(engine)
    with Session(engine) as db:
        yield db
    engine.dispose()


@pytest.mark.parametrize("trace_id", ["", "not-a-persisted-trace"])
def test_review_support_rejects_missing_or_unpersisted_trace(review_db, trace_id):
    support = ProjectReviewSupport(repository=ProjectRepository())
    review = SimpleNamespace(trace_id=trace_id)

    with pytest.raises(RuntimeError, match="Agent review invariant violated"):
        support._require_review_trace(review_db, review)

    assert review.trace_id == trace_id


def test_agent_review_references_a_persisted_trace(review_db):
    repository = ProjectRepository()
    project = ProcurementProject(title="Trace invariant test")
    trace = TraceRecord(
        trace_id="persisted-trace",
        session_id="session-1",
        user_id="user-1",
        user_role="procurement",
        query="Review supplier",
    )
    review_db.add_all([project, trace])
    review_db.flush()

    review = repository.create_agent_review(
        review_db,
        project_id=project.id,
        subject_id="vendor-1",
        domain="procurement",
        input_fingerprint="fingerprint",
        recommendation="needs_required_info",
        status="completed",
        trace_id=trace.trace_id,
        result_json="{}",
    )

    assert review.trace_id == trace.trace_id
    assert review_db.get(TraceRecord, review.trace_id) is trace
