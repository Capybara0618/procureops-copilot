from app.services.agent.tools import build_tool_call, build_tool_registry, get_tool_catalog, resolve_tool_invocation


def test_tool_registry_exposes_canonical_tools_only():
    registry = build_tool_registry()

    assert set(registry) == {"search_knowledge", "compare_evidence"}


def test_legacy_procurement_and_legal_tool_names_resolve_to_domain_invocations():
    procurement = resolve_tool_invocation(
        tool_name="retrieve_procurement_knowledge",
        task_mode="procurement_fit_review",
        retrieval_plan={"top_k": 5, "document_hints": ["policy"], "source_type_hints": ["markdown"]},
    )
    legal = resolve_tool_invocation(
        tool_name="compare_legal_clauses",
        task_mode="legal_contract_review",
        retrieval_plan={"top_k": 6},
    )

    assert procurement is not None
    assert procurement.canonical_name == "search_knowledge"
    assert procurement.domain == "procurement"
    assert procurement.input_args["top_k"] == 5

    assert legal is not None
    assert legal.canonical_name == "compare_evidence"
    assert legal.domain == "legal"
    assert legal.input_args["document_ids"] == "<from_retrieved_chunks>"


def test_tool_call_read_keeps_legacy_fields_and_structured_metadata():
    tool_call = build_tool_call(
        tool_name="retrieve_legal_redlines",
        canonical_tool_name="search_knowledge",
        tool_type="retrieval",
        domain="legal",
        purpose="test",
        status="success",
        input_summary="query=q top_k=5",
        output_summary="retrieved",
        input_args={"domain": "legal"},
        output={"retrieved_count": 2},
    )

    assert tool_call.tool_name == "retrieve_legal_redlines"
    assert tool_call.canonical_tool_name == "search_knowledge"
    assert tool_call.domain == "legal"
    assert tool_call.input_args["domain"] == "legal"
    assert tool_call.output["retrieved_count"] == 2


def test_tool_catalog_documents_aliases_and_schemas():
    catalog = get_tool_catalog()
    search_tool = next(item for item in catalog if item["name"] == "search_knowledge")

    assert "retrieve_procurement_knowledge" in search_tool["aliases"]
    assert "retrieve_legal_redlines" in search_tool["aliases"]
    assert "input_schema" in search_tool
    assert "output_schema" in search_tool
    assert search_tool["execution_policy"] == {
        "side_effects": "none",
        "requires_human_approval": False,
        "idempotent": True,
        "automatic_execution": True,
    }
