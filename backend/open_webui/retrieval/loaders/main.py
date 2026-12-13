"""Read staged files locally. No service endpoints, shell commands or fallback downloads."""

import asyncio
import csv
import io
import re
import threading
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZIP_STORED, BadZipFile, ZipFile

import ftfy
from defusedxml import ElementTree as SafeXML
from langchain_core.documents import Document

from open_webui.retrieval.loaders.local_ocr import IMAGE_EXTENSIONS, MAX_TEXT, LocalScanLoader

MAX_BYTES = 20 * 1024 * 1024
MAX_ARCHIVE_MEMBERS = 2_000
MAX_SHEETS = 50
MAX_ROWS = 25_000
MAX_COLUMNS = 256
MAX_CELLS = 250_000
MAX_SLIDES = 500
_parsers = threading.BoundedSemaphore(2)
OFFICE_MIME = {
    'application/vnd.openxmlformats-officedocument.presentationml.presentation': 'pptx',
    'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet': 'xlsx',
    'application/vnd.openxmlformats-officedocument.wordprocessingml.document': 'docx',
    'application/vnd.oasis.opendocument.text': 'odt',
    'application/epub+zip': 'epub',
    'application/vnd.ms-excel': 'xls',
}


def _check_archive(archive: ZipFile, compressed: int) -> None:
    """Read package members in memory only. Never follow linked files or unpack paths."""
    entries = archive.infolist()
    if not entries or len(entries) > MAX_ARCHIVE_MEMBERS:
        raise ValueError('Empty document or too many archive entries.')
    expanded_limit = min(MAX_BYTES, max(10 * 1024 * 1024, compressed * 100))
    if sum(entry.file_size for entry in entries) > expanded_limit:
        raise ValueError('Document exceeds the decompressed size limit. Split it into smaller files.')
    names = set()
    for entry in entries:
        name = entry.filename
        if (
            name in names
            or name.startswith('/')
            or '..' in name.split('/')
            or '\\' in name
            or entry.flag_bits & 1
            or entry.compress_type not in (ZIP_STORED, ZIP_DEFLATED)
        ):
            raise ValueError('Invalid or encrypted document package.')
        names.add(name)


def _paragraphs(archive: ZipFile, name: str, *, odt=False):
    # Read only text nodes. Skip macros, thumbnails, link targets, comments and
    # metadata. Disable DTDs and external resources even for internal XML parts.
    parts, size = [], 0
    with archive.open(name) as xml:
        for _, node in SafeXML.iterparse(xml, events=('end',), forbid_dtd=True):
            kind = node.tag.rsplit('}', 1)[-1]
            if odt:
                if kind not in {'p', 'h'}:
                    continue
                text = ''.join(node.itertext()) + '\n'
            elif kind == 't':
                text = node.text or ''
            elif kind in {'p', 'br'}:
                text = '\n'
            elif kind == 'tab':
                text = '\t'
            else:
                text = ''
            node.clear()
            size += len(text)
            if size > MAX_TEXT:
                raise ValueError('Document has too much text. Split it into smaller files.')
            if text:
                parts.append(text)
    return ''.join(parts).strip()


def _read_text(raw: bytes) -> str:
    if raw.startswith((b'\xff\xfe', b'\xfe\xff')):
        return raw.decode('utf-16')
    if b'\x00' in raw:
        raise ValueError('Unsupported binary file. Upload plain text, PDF, an image or a modern Office file.')
    try:
        return raw.decode('utf-8-sig')
    except UnicodeDecodeError:
        import chardet

        encoding = chardet.detect(raw[:65536]).get('encoding') or 'latin-1'
        for name in [encoding, 'gb18030', 'big5', 'shift_jis', 'cp1252', 'latin-1']:
            try:
                return raw.decode(name)
            except (UnicodeDecodeError, LookupError):
                continue
        raise ValueError('Save this text as UTF-8 before uploading.') from None


def _html_text(text):
    from bs4 import BeautifulSoup

    return BeautifulSoup(text, 'html.parser').get_text(separator='\n', strip=True)


def _table(rows):
    """Preserve row and column context without creating one vector per cell."""
    lines, size, cells = [], 0, 0
    for index, row in enumerate(rows, start=1):
        cells += len(row)
        if index > MAX_ROWS or len(row) > MAX_COLUMNS or cells > MAX_CELLS:
            raise ValueError('Split the spreadsheet or CSV into smaller tables.')
        values = [str(cell).strip() if cell is not None else '' for cell in row]
        if any(values):
            line = ' | '.join(values)
            size += len(line) + 1
            if size > MAX_TEXT:
                raise ValueError('Spreadsheet has too much text. Split it into smaller files.')
            lines.append(line)
    return '\n'.join(lines)


def _check_sheet(rows, columns):
    if (rows or 0) > MAX_ROWS or (columns or 0) > MAX_COLUMNS or (rows or 0) * (columns or 0) > MAX_CELLS:
        raise ValueError('Spreadsheet dimensions exceed the local limits. Split or trim the sheet.')


def _sheets(path, ext):
    if ext == 'xlsx':
        from openpyxl import load_workbook

        # No formulas are evaluated and external workbook links are ignored.
        with path.open('rb') as stream:
            book = load_workbook(stream, read_only=True, data_only=True, keep_links=False)
            try:
                if len(book.worksheets) > MAX_SHEETS:
                    raise ValueError('Split the workbook into at most 50 sheets.')
                for sheet in book.worksheets:
                    if sheet.sheet_state == 'visible':
                        _check_sheet(sheet.max_row, sheet.max_column)
                        yield sheet.title, _table(sheet.iter_rows(values_only=True))
            finally:
                book.close()
    else:
        import xlrd

        if xlrd.inspect_format(path=str(path)) != 'xls':
            raise ValueError('Save this file as an XLSX workbook or CSV.')
        with xlrd.open_workbook(str(path), on_demand=True) as book:
            if book.nsheets > MAX_SHEETS:
                raise ValueError('Split the workbook into at most 50 sheets.')
            for n in range(book.nsheets):
                sheet = book.sheet_by_index(n)
                if sheet.visibility == 0:
                    _check_sheet(sheet.nrows, sheet.ncols)
                    yield sheet.name, _table(sheet.row_values(i) for i in range(sheet.nrows))
                book.unload_sheet(n)


def _parts(path: Path, ext: str):
    if ext in {'docx', 'pptx', 'xlsx', 'odt', 'epub'}:
        with ZipFile(path) as archive:
            _check_archive(archive, path.stat().st_size)
            if ext == 'docx':
                yield _paragraphs(archive, 'word/document.xml'), {}
                return
            if ext == 'odt':
                yield _paragraphs(archive, 'content.xml', odt=True), {}
                return
            if ext == 'pptx':
                slides = [n for n in archive.namelist() if re.fullmatch(r'ppt/slides/slide[0-9]{1,8}\.xml', n)]
                if len(slides) > MAX_SLIDES:
                    raise ValueError('Split the presentation into at most 500 slides.')
                for i, name in enumerate(sorted(slides, key=lambda n: int(Path(n).stem[5:]))):
                    yield _paragraphs(archive, name), {'page': i, 'page_label': str(i + 1)}
                return
            if ext == 'epub':
                for name in archive.namelist():
                    if name.lower().endswith(('.html', '.htm', '.xhtml')):
                        yield _html_text(_read_text(archive.read(name))), {}
                return

    if ext in {'xlsx', 'xls'}:
        for label, table in _sheets(path, ext):
            if table:
                yield f'Sheet: {label}\n{table}', {'sheet': label}
    elif ext == 'msg':
        from oxmsg import Message

        message = Message.load(str(path))
        yield (message.subject or '') + '\n' + (message.body or _html_text(message.html_body or '')), {}
    elif ext in {'doc', 'ppt', 'docm', 'xlsm', 'pptm', 'xlsb'}:
        raise ValueError('Convert this file locally to PDF, DOCX, XLSX or PPTX without macros.')
    else:
        text = _read_text(path.read_bytes())
        if len(text) > MAX_TEXT:
            raise ValueError('File has too much text. Split it into smaller files.')
        if ext in {'html', 'htm'}:
            text = _html_text(text)
        elif ext in {'csv', 'tsv'}:
            delimiter = '\t' if ext == 'tsv' else ','
            if ext == 'csv':
                try:
                    delimiter = csv.Sniffer().sniff(text[:4096], delimiters=',;\t|').delimiter
                except csv.Error:
                    pass
            text = _table(csv.reader(io.StringIO(text, newline=''), delimiter=delimiter))
        yield text, {}


class Loader:
    """Per-file loader for local uploads and knowledge base ingestion."""

    def load(self, filename: str, file_content_type: str | None, file_path: str) -> list[Document]:
        path = Path(file_path)
        if not path.is_file() or path.stat().st_size > MAX_BYTES:
            raise ValueError('Use a local file of at most 20 MiB.')
        mime = (file_content_type or '').split(';', 1)[0].strip().lower()
        ext = OFFICE_MIME.get(mime, Path(filename).suffix.lower().lstrip('.'))
        if ext == 'pdf' or mime == 'application/pdf':
            return LocalScanLoader(str(path), pdf=True).load()
        if ext in IMAGE_EXTENSIONS or mime.startswith('image/'):
            return LocalScanLoader(str(path), pdf=False).load()
        if not _parsers.acquire(timeout=30):
            raise ValueError('Document processing is busy. Try again shortly.')
        try:
            documents, size = [], 0
            for text, metadata in _parts(path, ext):
                size += len(text)
                if size > MAX_TEXT:
                    raise ValueError('Split documents larger than two million characters before indexing.')
                if text.strip():
                    documents.append(
                        Document(page_content=ftfy.fix_text(text), metadata={'source': Path(filename).name, **metadata})
                    )
            if not documents:
                raise ValueError('No readable text. Try a text export or Scan text for scanned documents.')
            return documents
        except (BadZipFile, SafeXML.ParseError, KeyError, OSError, csv.Error) as exc:
            raise ValueError('Unreadable document. Check the file format or save a new local copy.') from exc
        finally:
            _parsers.release()

    async def aload(self, filename: str, file_content_type: str | None, file_path: str) -> list[Document]:
        return await asyncio.to_thread(self.load, filename, file_content_type, file_path)
