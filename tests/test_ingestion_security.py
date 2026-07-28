from io import BytesIO
from zipfile import ZIP_DEFLATED, ZipFile

import pytest
from pypdf import PdfWriter

from app.services.ingestion.connectors import DocumentParser


def test_parser_rejects_excessive_parsed_text():
    parser = DocumentParser(max_parsed_characters=10)
    with pytest.raises(ValueError, match="character limit"):
        parser.parse_bytes(name="oversized.txt", data=b"a" * 11)


def test_parser_rejects_pdf_page_bomb_before_ocr():
    buffer = BytesIO()
    writer = PdfWriter()
    writer.add_blank_page(width=100, height=100)
    writer.add_blank_page(width=100, height=100)
    writer.write(buffer)

    parser = DocumentParser(max_pdf_pages=1)
    with pytest.raises(ValueError, match="1-page"):
        parser.parse_bytes(name="too-many-pages.pdf", data=buffer.getvalue())


def test_parser_rejects_docx_zip_bomb_before_office_parsing():
    buffer = BytesIO()
    with ZipFile(buffer, "w", compression=ZIP_DEFLATED) as archive:
        archive.writestr("word/document.xml", "x" * 1024)

    parser = DocumentParser(max_docx_uncompressed_bytes=100)
    with pytest.raises(ValueError, match="uncompressed-size"):
        parser.parse_bytes(name="oversized.docx", data=buffer.getvalue())


def test_remote_url_credentials_and_private_networks_are_rejected():
    parser = DocumentParser()
    with pytest.raises(ValueError, match="credentials"):
        parser.validate_remote_url("https://user:password@example.com/page")
    with pytest.raises(ValueError, match="private or non-public"):
        parser.validate_remote_url("http://127.0.0.1/internal")


def test_remote_ingestion_endpoint_is_default_deny(client, auth_headers):
    response = client.post(
        "/knowledge/upload",
        headers=auth_headers("admin"),
        data={"remote_url": "https://example.com/policy"},
    )
    assert response.status_code == 400
    assert "disabled" in response.text
