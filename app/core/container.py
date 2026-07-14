from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.orm import sessionmaker

from app.core.config import Settings
from app.services.agent.service import ProcureOpsAgentService
from app.services.auth_service import AuthService
from app.services.evaluation.service import EvaluationService
from app.services.evaluation.procurement_benchmark import ProcurementBenchmarkService
from app.services.ingestion.service import IngestionService
from app.services.project_service import ProjectService
from app.services.retrieval.embeddings import EmbeddingService
from app.services.retrieval.service import RetrievalService
from app.services.task_queue import TaskDispatcher


@dataclass
class AppContainer:
    settings: Settings
    session_factory: sessionmaker
    embedding_service: EmbeddingService
    retrieval_service: RetrievalService
    ingestion_service: IngestionService
    task_dispatcher: TaskDispatcher
    agent_service: ProcureOpsAgentService
    auth_service: AuthService
    evaluation_service: EvaluationService
    procurement_benchmark_service: ProcurementBenchmarkService
    project_service: ProjectService
