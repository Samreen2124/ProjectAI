from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from typing import Any, BinaryIO
import zipfile

import pymupdf
from docx import Document
from docx.opc.exceptions import PackageNotFoundError
from lxml.etree import XMLSyntaxError


MAX_DOCUMENT_SIZE_BYTES = 10 * 1024 * 1024
DEFAULT_CHUNK_SIZE = 1000
DEFAULT_CHUNK_OVERLAP = 150


class DocumentProcessingError(ValueError):
    """Raised when a supported document cannot be read safely."""


@dataclass(frozen=True)
class DocumentChunk:
    text: str
    metadata: dict[str, Any]


def split_text(
    text: str,
    *,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    chunk_overlap: int = DEFAULT_CHUNK_OVERLAP,
) -> list[str]:
    if not isinstance(text, str):
        raise TypeError('Document text must be a string.')
    if chunk_size <= 0 or chunk_overlap < 0 or chunk_overlap >= chunk_size:
        raise ValueError('Chunk overlap must be non-negative and smaller than chunk size.')

    text = text.strip()
    chunks = []
    start = 0
    while start < len(text):
        end = min(start + chunk_size, len(text))
        if end < len(text):
            boundary = text.rfind(' ', start + chunk_size // 2, end)
            if boundary > start:
                end = boundary
        chunk = text[start:end].strip()
        if chunk:
            chunks.append(chunk)
        if end >= len(text):
            break
        start = max(start + 1, end - chunk_overlap)
        while start < len(text) and text[start].isspace():
            start += 1
    return chunks


def _check_size(content: bytes) -> None:
    if len(content) > MAX_DOCUMENT_SIZE_BYTES:
        raise DocumentProcessingError(
            f'Document exceeds the {MAX_DOCUMENT_SIZE_BYTES}-byte size limit.'
        )


def _base_metadata(
    document_name: str,
    source: str | None,
    metadata: dict[str, Any] | None,
) -> dict[str, Any]:
    if not isinstance(document_name, str) or not document_name.strip():
        raise DocumentProcessingError('A document name is required.')
    if metadata is not None and not isinstance(metadata, dict):
        raise TypeError('Document metadata must be a dictionary.')
    result = dict(metadata or {})
    result['document_name'] = document_name.strip()
    result['source'] = (source or document_name).strip()
    if not result['source']:
        raise DocumentProcessingError('A document source is required.')
    return result


def _make_chunks(
    text: str,
    *,
    base_metadata: dict[str, Any],
    page_number: int | None = None,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    chunk_overlap: int = DEFAULT_CHUNK_OVERLAP,
) -> list[DocumentChunk]:
    chunks = []
    for index, chunk in enumerate(
        split_text(text, chunk_size=chunk_size, chunk_overlap=chunk_overlap)
    ):
        chunk_metadata = {**base_metadata, 'chunk_index': index}
        if page_number is not None:
            chunk_metadata['page_number'] = page_number
        chunks.append(DocumentChunk(text=chunk, metadata=chunk_metadata))
    return chunks


def process_text_document(
    text: str,
    *,
    document_name: str,
    source: str | None = None,
    metadata: dict[str, Any] | None = None,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    chunk_overlap: int = DEFAULT_CHUNK_OVERLAP,
) -> list[DocumentChunk]:
    if not isinstance(text, str):
        raise TypeError('Document text must be a string.')
    _check_size(text.encode('utf-8'))
    return _make_chunks(
        text,
        base_metadata=_base_metadata(document_name, source, metadata),
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
    )


def _read_document(file: bytes | bytearray | BinaryIO | str | Path) -> bytes:
    if isinstance(file, (bytes, bytearray)):
        content = bytes(file)
    elif isinstance(file, (str, Path)):
        path = Path(file)
        if path.stat().st_size > MAX_DOCUMENT_SIZE_BYTES:
            raise DocumentProcessingError(
                f'Document exceeds the {MAX_DOCUMENT_SIZE_BYTES}-byte size limit.'
            )
        content = path.read_bytes()
    elif hasattr(file, 'read'):
        content = file.read(MAX_DOCUMENT_SIZE_BYTES + 1)
        if isinstance(content, str):
            raise DocumentProcessingError('Document files must be opened in binary mode.')
    else:
        raise TypeError('Document must be bytes, a path, or a binary file.')
    _check_size(content)
    return content


def process_pdf_document(
    pdf_file: bytes | bytearray | BinaryIO | str | Path,
    *,
    document_name: str,
    source: str | None = None,
    metadata: dict[str, Any] | None = None,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    chunk_overlap: int = DEFAULT_CHUNK_OVERLAP,
) -> list[DocumentChunk]:
    content = _read_document(pdf_file)
    if not content:
        return []
    base_metadata = _base_metadata(document_name, source, metadata)
    chunks = []
    for page_index, page_text in enumerate(_extract_pdf_pages(content)):
        chunks.extend(
            _make_chunks(
                page_text,
                base_metadata=base_metadata,
                page_number=page_index + 1,
                chunk_size=chunk_size,
                chunk_overlap=chunk_overlap,
            )
        )
    return chunks


def _extract_pdf_pages(content: bytes) -> list[str]:
    try:
        document = pymupdf.open(stream=content, filetype='pdf')
    except (pymupdf.FileDataError, ValueError) as error:
        raise DocumentProcessingError('PDF could not be read.') from error

    if document.needs_pass:
        document.close()
        raise DocumentProcessingError('Password-protected PDFs are not supported.')

    try:
        return [page.get_text() for page in document]
    except (pymupdf.FileDataError, RuntimeError, ValueError) as error:
        raise DocumentProcessingError('PDF could not be read.') from error
    finally:
        document.close()


def _normalize_extracted_text(text: str) -> str:
    return ' '.join(text.split())


def _extract_docx_text(content: bytes) -> str:
    try:
        with zipfile.ZipFile(BytesIO(content)) as package:
            required_parts = {'[Content_Types].xml', 'word/document.xml'}
            if not required_parts.issubset(package.namelist()):
                raise DocumentProcessingError('DOCX file could not be read.')
        document = Document(BytesIO(content))
    except (
        zipfile.BadZipFile,
        OSError,
        PackageNotFoundError,
        XMLSyntaxError,
        KeyError,
        ValueError,
    ) as error:
        raise DocumentProcessingError('DOCX file could not be read.') from error

    text_parts = [
        _normalize_extracted_text(paragraph.text)
        for paragraph in document.paragraphs
    ]
    for table in document.tables:
        for row in table.rows:
            cells = [
                _normalize_extracted_text(cell.text)
                for cell in row.cells
            ]
            row_text = ' | '.join(cell for cell in cells if cell)
            if row_text:
                text_parts.append(row_text)
    return '\n'.join(part for part in text_parts if part)


def process_resume_document(
    resume_file: bytes | bytearray | BinaryIO | str | Path,
    *,
    filename: str,
) -> str:
    if not isinstance(filename, str) or not filename.strip():
        raise DocumentProcessingError('A resume filename is required.')

    suffix = Path(filename).suffix.lower()
    if suffix not in {'.pdf', '.docx'}:
        raise DocumentProcessingError('Only PDF and DOCX resumes are supported.')

    content = _read_document(resume_file)
    if suffix == '.pdf':
        if b'%PDF-' not in content[:1024]:
            raise DocumentProcessingError('File content does not match a PDF.')
        pages = _extract_pdf_pages(content)
        text = '\n\n'.join(
            page_text
            for page_text in (
                _normalize_extracted_text(page)
                for page in pages
            )
            if page_text
        )
    else:
        text = _extract_docx_text(content)

    if not text:
        raise DocumentProcessingError('Resume contains no extractable text.')
    return text


def process_uploaded_document(
    uploaded_file: bytes | bytearray | BinaryIO,
    *,
    filename: str,
    source: str | None = None,
    metadata: dict[str, Any] | None = None,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    chunk_overlap: int = DEFAULT_CHUNK_OVERLAP,
) -> list[DocumentChunk]:
    suffix = Path(filename).suffix.lower()
    if suffix not in {'.txt', '.pdf'}:
        raise DocumentProcessingError('Only plain text and PDF files are supported.')

    content = _read_document(uploaded_file)
    if suffix == '.pdf':
        return process_pdf_document(
            content,
            document_name=filename,
            source=source,
            metadata=metadata,
            chunk_size=chunk_size,
            chunk_overlap=chunk_overlap,
        )

    try:
        text = content.decode('utf-8')
    except UnicodeDecodeError as error:
        raise DocumentProcessingError('Text documents must use UTF-8 encoding.') from error
    return process_text_document(
        text,
        document_name=filename,
        source=source,
        metadata=metadata,
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
    )
