from __future__ import annotations

from app.core.config import Settings
from app.core.container import AppContainer
from app.db.session import create_session_factory
from app.repositories.auth_repository import AuthRepository
from app.repositories.chat_repository import ChatRepository
from app.repositories.document_repository import DocumentRepository
from app.repositories.evaluation_repository import EvaluationRepository
from app.repositories.project_repository import ProjectRepository
from app.services.agent.llm import LLMClient
from app.services.agent.checkpoints import AgentCheckpointStore
from app.services.agent.service import ProcureOpsAgentService
from app.services.auth_service import AuthService
from app.services.cache_backend import RedisJsonCacheBackend
from app.services.evaluation.procurement_benchmark import ProcurementBenchmarkService
from app.services.evaluation.service import EvaluationService
from app.services.ingestion.connectors import DocumentParser
from app.services.ingestion.service import IngestionService
from app.services.login_rate_limiter import LoginRateLimiter
from app.services.project_service import ProjectService
from app.services.retrieval.embeddings import EmbeddingService
from app.services.retrieval.service import RetrievalService
from app.services.task_queue import build_task_dispatcher


def create_container(settings: Settings) -> AppContainer:
    session_factory = create_session_factory(settings)
    embedding_service = EmbeddingService(
        backend=settings.embedding_backend,
        model_name=settings.embedding_model,
        model_revision=settings.embedding_model_revision,
        device=settings.embedding_device,
        fallback_dimensions=settings.embedding_dimensions,
    )
    document_repository = DocumentRepository()
    retrieval_service = RetrievalService(
        document_repository,
        embedding_service,
        cache_backend=RedisJsonCacheBackend(
            redis_url=settings.redis_url,
            key_prefix=settings.redis_key_prefix,
        ),
        cache_ttl_seconds=float(settings.retrieval_cache_ttl_seconds),
        reranker_model=settings.reranker_model,
        reranker_device=settings.reranker_device,
        reranker_enabled=settings.reranker_enabled,
        reranker_max_length=settings.reranker_max_length,
    )
    ingestion_service = IngestionService(
        settings=settings,
        repository=document_repository,
        parser=DocumentParser(
            max_pdf_pages=settings.max_pdf_pages,
            max_docx_uncompressed_bytes=settings.max_docx_uncompressed_bytes,
            max_parsed_characters=settings.max_parsed_characters,
            remote_allowed_hosts=settings.remote_ingestion_allowed_hosts,
        ),
        embedding_service=embedding_service,
        session_factory=session_factory,
    )
    task_dispatcher = build_task_dispatcher(
        mode=settings.task_queue_mode,
        redis_url=settings.redis_url,
        queue_name=settings.task_queue_name,
        ingestion_service=ingestion_service,
    )
    llm_client = LLMClient(
        api_base=settings.openai_api_base,
        api_key=settings.openai_api_key,
        model=settings.openai_model,
        timeout_seconds=settings.openai_timeout_seconds,
        max_retries=settings.openai_max_retries,
        max_concurrency=settings.openai_max_concurrency,
        max_output_tokens=settings.openai_max_output_tokens,
        circuit_failure_threshold=settings.openai_circuit_failure_threshold,
        circuit_cooldown_seconds=settings.openai_circuit_cooldown_seconds,
        input_cost_per_million=settings.openai_input_cost_per_million,
        output_cost_per_million=settings.openai_output_cost_per_million,
    )
    agent_service = ProcureOpsAgentService(
        chat_repository=ChatRepository(),
        retrieval_service=retrieval_service,
        llm_client=llm_client,
        checkpoint_store=AgentCheckpointStore(settings.database_url),
    )
    evaluation_service = EvaluationService(
        repository=EvaluationRepository(),
        agent_service=agent_service,
    )
    auth_service = AuthService(
        repository=AuthRepository(),
        session_ttl_hours=settings.auth_session_ttl_hours,
        demo_mode=settings.demo_mode,
        rate_limiter=LoginRateLimiter(
            redis_url=settings.redis_url,
            max_attempts=settings.auth_max_failed_attempts,
            window_seconds=settings.auth_failure_window_seconds,
        ),
    )
    project_service = ProjectService(
        repository=ProjectRepository(),
        agent_service=agent_service,
        storage_dir=settings.storage_dir,
    )
    return AppContainer(
        settings=settings,
        session_factory=session_factory,
        embedding_service=embedding_service,
        retrieval_service=retrieval_service,
        ingestion_service=ingestion_service,
        task_dispatcher=task_dispatcher,
        agent_service=agent_service,
        auth_service=auth_service,
        evaluation_service=evaluation_service,
        procurement_benchmark_service=ProcurementBenchmarkService(project_service),
        project_service=project_service,
    )
