from __future__ import annotations

import csv
import io
import ipaddress
import re
import socket
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlparse

import httpx
from bs4 import BeautifulSoup


OCR_ASSET_DIR = Path(__file__).resolve().parent / "assets"
PPOCR_KEYS_PATH = OCR_ASSET_DIR / "ppocr_keys_v1.txt"


@dataclass
class SourceSection:
    heading: str
    location: str
    content: str
    metadata: dict[str, str]


class DocumentParser:
    _ocr_engine: Any | None = None

    def __init__(
        self,
        *,
        max_pdf_pages: int = 100,
        max_docx_uncompressed_bytes: int = 50 * 1024 * 1024,
        max_parsed_characters: int = 2_000_000,
        remote_allowed_hosts: tuple[str, ...] = (),
    ) -> None:
        self.max_pdf_pages = max_pdf_pages
        self.max_docx_uncompressed_bytes = max_docx_uncompressed_bytes
        self.max_parsed_characters = max_parsed_characters
        self.remote_allowed_hosts = {host.lower() for host in remote_allowed_hosts}

    def detect_source_type(self, name: str, remote_url: str | None = None) -> str:
        if remote_url:
            return "html"
        suffix = Path(name).suffix.lower()
        if suffix == ".pdf":
            return "pdf"
        if suffix == ".docx":
            return "docx"
        if suffix in {".md", ".markdown"}:
            return "markdown"
        if suffix == ".csv":
            return "faq_csv"
        return "text"

    def parse_bytes(self, *, name: str, data: bytes, remote_url: str | None = None) -> tuple[str, list[SourceSection]]:
        source_type = self.detect_source_type(name, remote_url)
        if remote_url:
            text = self._fetch_remote_text(remote_url)
            return "html", self._validate_sections(self._split_markdown_like(remote_url, text))
        if source_type == "pdf":
            return source_type, self._validate_sections(self._parse_pdf(data))
        if source_type == "docx":
            return source_type, self._validate_sections(self._parse_docx(data))
        if source_type == "faq_csv":
            return source_type, self._validate_sections(self._parse_faq_csv(data))

        text = data.decode("utf-8", errors="ignore")
        return source_type, self._validate_sections(self._split_markdown_like(name, text))

    def parse_bytes_to_markdown(self, *, name: str, data: bytes, remote_url: str | None = None) -> tuple[str, str]:
        source_type, sections = self.parse_bytes(name=name, data=data, remote_url=remote_url)
        markdown = self.sections_to_markdown(title=Path(name).stem or name, sections=sections)
        return source_type, markdown

    def sections_to_markdown(self, *, title: str, sections: list[SourceSection]) -> str:
        lines = [f"# {title.strip() or 'Document'}"]
        current_heading = ""
        for section in sections:
            heading = (section.heading or "").strip()
            if heading and heading != current_heading and not heading.startswith("Page "):
                lines.extend(["", f"## {heading}"])
                current_heading = heading
            location = (section.location or "").strip()
            if location:
                lines.extend(["", f"<!-- source: {location} -->"])
            content = section.content.strip()
            if content:
                lines.extend(["", content])
        markdown = "\n".join(lines).strip()
        return markdown if markdown != lines[0] else ""

    def _fetch_remote_text(self, url: str) -> str:
        current_url = url
        with httpx.Client(timeout=8.0, follow_redirects=False, trust_env=False) as client:
            for _redirect in range(4):
                self.validate_remote_url(current_url)
                with client.stream("GET", current_url, headers={"User-Agent": "ProcureOpsCopilot/1.0"}) as response:
                    if response.status_code in {301, 302, 303, 307, 308}:
                        location = response.headers.get("location", "")
                        if not location:
                            raise ValueError("Remote source redirect is missing a Location header.")
                        current_url = urljoin(current_url, location)
                        continue
                    response.raise_for_status()
                    content_type = response.headers.get("content-type", "").split(";", 1)[0].strip().lower()
                    if content_type not in {"text/html", "text/plain", "application/xhtml+xml"}:
                        raise ValueError(f"Remote source content type is not supported: {content_type or 'missing'}.")
                    declared_size = int(response.headers.get("content-length", "0") or 0)
                    if declared_size > 5 * 1024 * 1024:
                        raise ValueError("Remote source exceeds the 5 MB ingestion limit.")
                    content = bytearray()
                    for block in response.iter_bytes():
                        content.extend(block)
                        if len(content) > 5 * 1024 * 1024:
                            raise ValueError("Remote source exceeds the 5 MB ingestion limit.")
                    html = bytes(content).decode("utf-8", errors="ignore")
                    break
            else:
                raise ValueError("Remote source has too many redirects.")
        soup = BeautifulSoup(html, "html.parser")
        title = soup.title.text.strip() if soup.title and soup.title.text else url
        blocks = [title]
        for tag in soup.find_all(["h1", "h2", "h3", "p", "li"]):
            text = tag.get_text(" ", strip=True)
            if text:
                blocks.append(text)
        return "\n\n".join(blocks)

    def validate_remote_url(self, url: str) -> None:
        parsed = urlparse(url.strip())
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise ValueError("Remote source must use a valid http or https URL.")
        if parsed.username or parsed.password:
            raise ValueError("Remote source URLs must not contain credentials.")
        if self.remote_allowed_hosts and parsed.hostname.lower() not in self.remote_allowed_hosts:
            raise ValueError("Remote source hostname is not in REMOTE_INGESTION_ALLOWED_HOSTS.")
        try:
            addresses = {
                item[4][0]
                for item in socket.getaddrinfo(
                    parsed.hostname, parsed.port or (443 if parsed.scheme == "https" else 80)
                )
            }
        except socket.gaierror as exc:
            raise ValueError("Remote source hostname could not be resolved.") from exc
        if not addresses:
            raise ValueError("Remote source hostname did not resolve to an address.")
        for raw_address in addresses:
            if not ipaddress.ip_address(raw_address).is_global:
                raise ValueError("Remote source resolves to a private or non-public network address.")

    def _parse_pdf(self, data: bytes) -> list[SourceSection]:
        try:
            from pypdf import PdfReader
        except ImportError as exc:
            raise RuntimeError("pypdf is required to parse PDF files.") from exc

        reader = PdfReader(io.BytesIO(data))
        if len(reader.pages) > self.max_pdf_pages:
            raise ValueError(f"PDF exceeds the {self.max_pdf_pages}-page parsing limit.")
        sections: list[SourceSection] = []
        for index, page in enumerate(reader.pages, start=1):
            text = page.extract_text() or ""
            if not text.strip():
                text = self._ocr_pdf_page(data, page_index=index - 1)
            if text.strip():
                sections.extend(self._split_markdown_like(f"Page {index}", text, location_prefix=f"page {index}"))
        return sections

    def _ocr_pdf_page(self, data: bytes, *, page_index: int, zoom: float = 2.0) -> str:
        try:
            import fitz
            import numpy as np
        except ImportError as exc:
            raise RuntimeError("PyMuPDF and numpy are required to OCR scanned PDF pages.") from exc

        document = None
        try:
            document = fitz.open(stream=data, filetype="pdf")
            page = document.load_page(page_index)
            pixmap = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
            image = np.frombuffer(pixmap.samples, dtype=np.uint8).reshape(pixmap.height, pixmap.width, pixmap.n)
        finally:
            if document is not None:
                document.close()

        result, _elapsed = self._get_ocr_engine()(image)
        if not result:
            return ""
        lines: list[tuple[float, float, str]] = []
        for item in result:
            if not item or len(item) < 2:
                continue
            box, text = item[0], str(item[1]).strip()
            confidence = float(item[2]) if len(item) > 2 else 0.0
            if not text or confidence < 0.35:
                continue
            xs = [float(point[0]) for point in box] if box else [0.0]
            ys = [float(point[1]) for point in box] if box else [0.0]
            lines.append((min(ys), min(xs), text))
        lines.sort(key=lambda item: (round(item[0] / 12), item[1]))
        return "\n".join(text for _y, _x, text in lines)

    @classmethod
    def _get_ocr_engine(cls):
        if cls._ocr_engine is not None:
            return cls._ocr_engine
        try:
            from rapidocr_onnxruntime import RapidOCR
        except ImportError as exc:
            raise RuntimeError("rapidocr-onnxruntime is required to OCR scanned PDF pages.") from exc
        kwargs = {"rec_rec_keys_path": str(PPOCR_KEYS_PATH)} if PPOCR_KEYS_PATH.exists() else {}
        cls._ocr_engine = RapidOCR(**kwargs)
        return cls._ocr_engine

    def _parse_docx(self, data: bytes) -> list[SourceSection]:
        try:
            from docx import Document as DocxDocument
        except ImportError as exc:
            raise RuntimeError("python-docx is required to parse DOCX files.") from exc

        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                entries = archive.infolist()
                if len(entries) > 10_000:
                    raise ValueError("DOCX archive contains too many entries.")
                total_size = sum(item.file_size for item in entries)
                if total_size > self.max_docx_uncompressed_bytes:
                    raise ValueError("DOCX archive exceeds the uncompressed-size limit.")
                if any(item.flag_bits & 0x1 for item in entries):
                    raise ValueError("Encrypted DOCX archives are not supported.")
                if any(".." in Path(item.filename).parts or Path(item.filename).is_absolute() for item in entries):
                    raise ValueError("DOCX archive contains an unsafe path.")
        except zipfile.BadZipFile as exc:
            raise ValueError("DOCX file is not a valid Office archive.") from exc

        doc = DocxDocument(io.BytesIO(data))
        lines = [paragraph.text.strip() for paragraph in doc.paragraphs if paragraph.text.strip()]
        return self._split_markdown_like("DOCX", "\n\n".join(lines))

    def _validate_sections(self, sections: list[SourceSection]) -> list[SourceSection]:
        character_count = sum(len(section.content) for section in sections)
        if character_count > self.max_parsed_characters:
            raise ValueError(f"Parsed text exceeds the {self.max_parsed_characters}-character limit.")
        return sections

    def _parse_faq_csv(self, data: bytes) -> list[SourceSection]:
        text_stream = io.StringIO(data.decode("utf-8", errors="ignore"))
        reader = csv.DictReader(text_stream)
        sections: list[SourceSection] = []
        for index, row in enumerate(reader, start=1):
            question = row.get("question", "").strip()
            answer = row.get("answer", "").strip()
            category = row.get("category", "").strip()
            if not question and not answer:
                continue
            sections.append(
                SourceSection(
                    heading=category or "常见问题",
                    location=f"row {index}",
                    content=f"问题：{question}\n回答：{answer}",
                    metadata={"category": category},
                )
            )
        return sections

    def _split_markdown_like(self, title: str, text: str, location_prefix: str = "section") -> list[SourceSection]:
        lines = text.splitlines()
        heading_stack: list[tuple[int, str]] = [(1, title)]
        buffer: list[str] = []
        sections: list[SourceSection] = []
        section_index = 1

        def flush() -> None:
            nonlocal buffer, section_index
            content = "\n".join(buffer).strip()
            if content:
                heading_path = " > ".join(item[1] for item in heading_stack if item[1].strip())
                heading_level, heading = heading_stack[-1] if heading_stack else (1, title)
                sections.append(
                    SourceSection(
                        heading=heading,
                        location=f"{location_prefix} {section_index}",
                        content=content,
                        metadata={
                            "heading_path": heading_path or heading,
                            "heading_level": str(heading_level),
                        },
                    )
                )
                section_index += 1
            buffer = []

        for raw_line in lines:
            line = raw_line.strip()
            if not line:
                if buffer:
                    buffer.append("")
                continue
            heading_match = re.match(r"^(#{1,6})\s*(.+)$", line)
            if heading_match:
                flush()
                level = len(heading_match.group(1))
                heading = heading_match.group(2).strip() or title
                heading_stack = [item for item in heading_stack if item[0] < level]
                heading_stack.append((level, heading))
                continue
            buffer.append(line)
        flush()

        if not sections:
            normalized = re.sub(r"\s+", " ", text).strip()
            if normalized:
                sections.append(
                    SourceSection(
                        heading=title,
                        location=f"{location_prefix} 1",
                        content=normalized,
                        metadata={"heading_path": title, "heading_level": "1"},
                    )
                )
        return sections
