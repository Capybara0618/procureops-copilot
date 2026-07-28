from __future__ import annotations

import json
import uuid
from datetime import datetime
from time import perf_counter

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.repositories.chat_repository import ChatRepository
from app.schemas.auth import UserProfileRead
from app.schemas.chat import ChatMessageRead, FeedbackCreate, FeedbackRead, QueryRequest, QueryResponse, SessionRead
from app.schemas.trace import TraceRead, TraceSearchResult
from app.services.agent.checkpoints import AgentCheckpointStore
from app.services.agent.llm import LLMClient
from app.services.agent.workflow import KnowledgeGraphBuilder
from app.services.retrieval.service import RetrievalService


class ProcureOpsAgentService:
    def __init__(
        self,
        *,
        chat_repository: ChatRepository,
        retrieval_service: RetrievalService,
        llm_client: LLMClient,
        checkpoint_store: AgentCheckpointStore,
    ) -> None:
        self.chat_repository = chat_repository
        self.retrieval_service = retrieval_service
        self.llm_client = llm_client
        self.checkpoint_store = checkpoint_store

    def setup_checkpoints(self) -> None:
        self.checkpoint_store.setup()

    def close(self) -> None:
        self.checkpoint_store.close()

    def query(self, db: Session, request: QueryRequest, *, current_user: UserProfileRead) -> QueryResponse:
        started = perf_counter()
        session = self.chat_repository.get_or_create_session(db, request.session_id, request.query, current_user.id)
        history_messages = self.chat_repository.list_messages(db, session.id)
        trace_id = str(uuid.uuid4())
        self.chat_repository.create_trace(
            db,
            trace_id=trace_id,
            session_id=session.id,
            user_id=current_user.id,
            user_role=current_user.role,
            query=request.query,
        )
        self.chat_repository.add_message(
            db, session_id=session.id, role="user", content=request.query, trace_id=trace_id
        )

        workflow = KnowledgeGraphBuilder(llm_client=self.llm_client, retrieval_service=self.retrieval_service).build(
            db,
            checkpointer=self.checkpoint_store.checkpointer,
        )
        retrieval_context = (
            request.retrieval_context.model_dump(exclude_none=True) if request.retrieval_context is not None else None
        )
        state = workflow.invoke(
            {
                "query": request.query,
                "session_id": session.id,
                "user_role": current_user.role,
                "top_k": request.top_k,
                "task_mode": request.task_mode,
                "retrieval_context": retrieval_context or {},
                "model_runtime": self.llm_client.runtime_info(),
                "history": [{"role": msg.role, "content": msg.content} for msg in history_messages[-6:]],
                "trace_id": trace_id,
                "trace_steps": [],
            },
            config=self.checkpoint_store.config(trace_id),
        )

        citations = list(state.get("citations", []))
        final_answer = str(state.get("final_answer", state.get("draft_answer", "")))
        debug_summary = dict(state.get("debug_summary", {}))
        debug_summary["checkpoint"] = {
            **self.checkpoint_store.runtime_info(),
            "thread_id": trace_id,
        }
        performance = dict(debug_summary.get("performance", {}))
        performance["agent_total_ms"] = round((perf_counter() - started) * 1000, 2)
        performance["retrieval_cache"] = self.retrieval_service.cache_stats()
        performance["embedding_cache"] = self.retrieval_service.embedding_service.cache_stats()
        debug_summary["performance"] = performance
        self.chat_repository.add_trace_steps(db, trace_id, list(state.get("trace_steps", [])))
        self.chat_repository.finalize_trace(
            db,
            trace_id=trace_id,
            intent=str(state.get("task_mode", request.task_mode)),
            next_action=str(state.get("next_action", "answer")),
            confidence=float(state.get("confidence", 0.0)),
            final_answer=final_answer,
            debug_summary=debug_summary,
        )
        self.chat_repository.add_message(
            db,
            session_id=session.id,
            role="assistant",
            content=final_answer,
            trace_id=trace_id,
            citations_json=json.dumps(citations),
        )
        db.commit()

        return QueryResponse(
            session_id=session.id,
            answer=final_answer,
            citations=list(state.get("citations", [])),
            confidence=float(state.get("confidence", 0.0)),
            trace_id=trace_id,
            next_action=str(state.get("next_action", "answer")),
            intent=str(state.get("task_mode", request.task_mode)),
            task_mode=str(state.get("task_mode", request.task_mode)),
            tool_calls=list(state.get("tool_calls", [])),
            debug_summary=debug_summary,
        )

    def synchronize_enriched_response(
        self,
        db: Session,
        response: QueryResponse,
        *,
        source: str,
    ) -> QueryResponse:
        """Keep the persisted audit record aligned with project-level response enrichment."""
        debug_summary = dict(response.debug_summary or {})
        debug_summary["response_enrichment"] = {
            "source": source,
            "synchronized": True,
            "citation_count": len(response.citations or []),
            "tool_names": [
                str(call.canonical_tool_name or call.tool_name)
                for call in list(response.tool_calls or [])
            ],
        }
        response.debug_summary = debug_summary
        self.chat_repository.finalize_trace(
            db,
            trace_id=response.trace_id,
            intent=response.task_mode,
            next_action=response.next_action,
            confidence=response.confidence,
            final_answer=response.answer,
            debug_summary=debug_summary,
        )
        self.chat_repository.synchronize_assistant_message(
            db,
            trace_id=response.trace_id,
            content=response.answer,
            citations_json=json.dumps(
                [citation.model_dump(mode="json") for citation in response.citations or []],
                ensure_ascii=False,
            ),
        )
        self.chat_repository.add_trace_steps(
            db,
            response.trace_id,
            [
                {
                    "node_name": "项目响应同步",
                    "input_summary": source,
                    "output_summary": {
                        "answer_synchronized": True,
                        "next_action": response.next_action,
                        "citation_count": len(response.citations or []),
                        "tool_call_count": len(response.tool_calls or []),
                    },
                    "latency_ms": 0.0,
                    "success": True,
                }
            ],
        )
        return response

    def persist_deterministic_response(
        self,
        db: Session,
        response: QueryResponse,
        *,
        query: str,
        current_user: UserProfileRead,
        source: str,
    ) -> QueryResponse:
        """Persist a non-Agent business gate as an explicitly deterministic audit run."""
        trace_id = str(uuid.uuid4())
        session = self.chat_repository.get_or_create_session(
            db,
            None,
            query,
            current_user.id,
        )
        self.chat_repository.create_trace(
            db,
            trace_id=trace_id,
            session_id=session.id,
            user_id=current_user.id,
            user_role=current_user.role,
            query=query,
        )
        self.chat_repository.add_message(
            db,
            session_id=session.id,
            role="user",
            content=query,
            trace_id=trace_id,
        )
        debug_summary = dict(response.debug_summary or {})
        debug_summary["execution_mode"] = {
            "kind": "deterministic_business_gate",
            "source": source,
            "agent_workflow_executed": False,
        }
        response.session_id = session.id
        response.trace_id = trace_id
        response.debug_summary = debug_summary
        self.chat_repository.add_trace_steps(
            db,
            trace_id,
            [
                {
                    "node_name": "确定性业务门禁",
                    "input_summary": source,
                    "output_summary": {
                        "next_action": response.next_action,
                        "citation_count": len(response.citations or []),
                        "tool_call_count": len(response.tool_calls or []),
                    },
                    "latency_ms": 0.0,
                    "success": True,
                }
            ],
        )
        self.chat_repository.finalize_trace(
            db,
            trace_id=trace_id,
            intent=response.task_mode,
            next_action=response.next_action,
            confidence=response.confidence,
            final_answer=response.answer,
            debug_summary=debug_summary,
        )
        self.chat_repository.add_message(
            db,
            session_id=session.id,
            role="assistant",
            content=response.answer,
            trace_id=trace_id,
            citations_json=json.dumps(
                [citation.model_dump(mode="json") for citation in response.citations or []],
                ensure_ascii=False,
            ),
        )
        return response

    def list_checkpoints(self, trace_id: str, *, limit: int = 100) -> list[dict[str, object]]:
        return self.checkpoint_store.list_history(trace_id, limit=limit)

    def get_session(self, db: Session, session_id: str, *, current_user: UserProfileRead) -> SessionRead:
        session = self.chat_repository.get_session(db, session_id)
        if session is None or (current_user.role != "admin" and session.user_id != current_user.id):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found.")
        messages = self.chat_repository.list_messages(db, session_id)
        return SessionRead(
            id=session_id,
            messages=[
                ChatMessageRead(
                    role=message.role,
                    content=message.content,
                    trace_id=message.trace_id,
                    citations=json.loads(message.citations_json or "[]"),
                    created_at=message.created_at,
                )
                for message in messages
            ],
        )

    def add_feedback(self, db: Session, payload: FeedbackCreate, *, current_user: UserProfileRead) -> FeedbackRead:
        session = self.chat_repository.get_session(db, payload.session_id)
        if session is None or (current_user.role != "admin" and session.user_id != current_user.id):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found.")
        feedback = self.chat_repository.add_feedback(
            db,
            session_id=payload.session_id,
            trace_id=payload.trace_id,
            rating=payload.rating,
            corrected_answer=payload.corrected_answer,
            comment=payload.comment,
            include_in_eval=payload.include_in_eval,
        )
        db.commit()
        return FeedbackRead.model_validate(feedback)

    def get_trace(self, db: Session, trace_id: str) -> TraceRead | None:
        trace, steps = self.chat_repository.get_trace(db, trace_id)
        if trace is None:
            return None
        return TraceRead(
            trace_id=trace.trace_id,
            session_id=trace.session_id,
            query=trace.query,
            intent=trace.intent,
            task_mode=trace.intent,
            next_action=trace.next_action,
            confidence=trace.confidence,
            final_answer=trace.final_answer,
            debug_summary=json.loads(trace.debug_summary_json or "{}"),
            created_at=trace.created_at,
            steps=steps,
        )

    def search_traces(
        self,
        db: Session,
        *,
        intent: str | None = None,
        next_action: str | None = None,
        user_role: str | None = None,
        failed_only: bool = False,
        created_after: datetime | None = None,
        created_before: datetime | None = None,
        limit: int = 50,
    ) -> list[TraceSearchResult]:
        return [
            TraceSearchResult(
                trace_id=trace.trace_id,
                session_id=trace.session_id,
                query=trace.query,
                user_role=trace.user_role,
                intent=trace.intent,
                task_mode=trace.intent,
                next_action=trace.next_action,
                confidence=trace.confidence,
                created_at=trace.created_at,
                has_failure=has_failure,
            )
            for trace, has_failure in self.chat_repository.search_traces(
                db,
                intent=intent,
                next_action=next_action,
                user_role=user_role,
                failed_only=failed_only,
                created_after=created_after,
                created_before=created_before,
                limit=limit,
            )
        ]
