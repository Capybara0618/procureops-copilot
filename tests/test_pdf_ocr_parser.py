from __future__ import annotations

from app.services.ingestion.connectors import DocumentParser
from tests.test_project_flow import make_pdf_bytes


def make_blank_pdf_bytes() -> bytes:
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << >> >>",
    ]
    payload = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for index, obj in enumerate(objects, start=1):
        offsets.append(len(payload))
        payload.extend(f"{index} 0 obj\n".encode("ascii"))
        payload.extend(obj)
        payload.extend(b"\nendobj\n")
    xref_offset = len(payload)
    payload.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    payload.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        payload.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    payload.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_offset}\n%%EOF\n".encode("ascii")
    )
    return bytes(payload)


def test_pdf_parser_uses_ocr_when_pdf_text_is_empty(monkeypatch):
    parser = DocumentParser()

    def fake_ocr(_data: bytes, *, page_index: int, zoom: float = 2.0) -> str:
        assert page_index == 0
        return "合同审查测试\n责任上限为十二个月服务费"

    monkeypatch.setattr(parser, "_ocr_pdf_page", fake_ocr)
    _source_type, markdown = parser.parse_bytes_to_markdown(name="scan.pdf", data=make_blank_pdf_bytes())

    assert "合同审查测试" in markdown
    assert "责任上限为十二个月服务费" in markdown


def test_pdf_parser_skips_ocr_when_pdf_has_embedded_text(monkeypatch):
    parser = DocumentParser()

    def fail_ocr(*_args, **_kwargs) -> str:
        raise AssertionError("OCR should not run for embedded-text PDFs")

    monkeypatch.setattr(parser, "_ocr_pdf_page", fail_ocr)
    _source_type, markdown = parser.parse_bytes_to_markdown(
        name="text.pdf",
        data=make_pdf_bytes("Our Contract\nLiability cap is 12 months."),
    )

    assert "Liability cap is 12 months" in markdown
