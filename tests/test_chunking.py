from app.services.ingestion.chunking import semantic_chunk_sections
from app.services.ingestion.connectors import DocumentParser, SourceSection


def test_semantic_chunk_sections_splits_long_paragraphs_with_limit():
    long_paragraph = "责任上限条款。" + "供应商责任范围、例外情形、服务费计算口径、间接损失排除等内容。" * 20
    sections = [
        SourceSection(
            heading="责任上限",
            content=long_paragraph,
            location="section 1",
            metadata={},
        )
    ]

    chunks = semantic_chunk_sections(sections, max_chars=450, overlap_chars=80)

    assert len(chunks) >= 2
    assert max(len(chunk["content"]) for chunk in chunks) <= 450


def test_markdown_parser_preserves_heading_path_for_chunks():
    parser = DocumentParser()
    _source_type, sections = parser.parse_bytes(
        name="policy.md",
        data=(
            "# 采购制度\n\n"
            "## 供应商准入\n\n"
            "### 必备材料\n\n"
            "供应商需要提供主体信息、官网来源和联系人信息。"
        ).encode("utf-8"),
    )

    chunks = semantic_chunk_sections(sections)

    assert chunks[0]["heading"] == "必备材料"
    assert chunks[0]["metadata"]["heading_path"] == "采购制度 > 供应商准入 > 必备材料"


def test_semantic_chunk_sections_prefers_sentence_boundaries():
    sections = [
        SourceSection(
            heading="安全评审",
            location="section 1",
            content="第一句说明供应商准入要求。第二句说明数据处理边界。第三句说明系统接入要求。",
            metadata={"heading_path": "采购制度 > 安全评审"},
        )
    ]

    chunks = semantic_chunk_sections(sections, max_chars=24, overlap_chars=0)

    assert len(chunks) >= 2
    assert all(chunk["content"].endswith("。") for chunk in chunks)
    assert chunks[0]["metadata"]["heading_path"] == "采购制度 > 安全评审"
