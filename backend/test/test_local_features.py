"""Offline boundaries and document round trips using only synthetic files."""

import base64
import io
import os
import sys
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

import docx
import openpyxl
import pptx
from fastapi import HTTPException
from fpdf import FPDF
from PIL import Image, ImageDraw, ImageFont
from pydantic import ValidationError

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from open_webui.local_sessions import LoginSessions, cookie_for_hint, session_hint
from open_webui.retrieval.loaders import local_ocr
from open_webui.retrieval.loaders.main import Loader
from open_webui.utils.local_exports import ExportForm, render_export
from open_webui.utils.local_inputs import chat_file_references, check_image


class LoginTests(unittest.TestCase):
    def test_login_records(self):
        store = LoginSessions()
        expires = int(time.time()) + 3600
        a = {'id': 'a', 'jti': 'first', 'exp': expires}
        b = {**a, 'jti': 'second'}
        c = {**a, 'jti': 'third', 'id': 'c'}
        self.assertFalse(store.active(a))
        for entry in (a, b, c):
            store.register(entry['id'], entry['jti'], expires)
        self.assertTrue(store.active(a))
        self.assertFalse(store.active({**a, 'id': 'c'}))
        self.assertFalse(store.active({**a, 'exp': expires + 1}))
        store.revoke('a', 'first')
        self.assertFalse(store.active(a))
        self.assertTrue(store.active(b))
        store.revoke('a')
        self.assertFalse(store.active(b))
        self.assertTrue(store.active(c))
        with patch('open_webui.local_sessions.time.time', return_value=expires):
            self.assertFalse(store.active(c))
        self.assertFalse(LoginSessions().active(c))

    def test_cookie_binding(self):
        scope = {'type': 'http', 'headers': [(b'cookie', b'token=example')]}
        self.assertEqual(cookie_for_hint(scope, session_hint('example')), 'example')
        for hint in ('example', None, '\u2603', '', session_hint('other')):
            self.assertIsNone(cookie_for_hint(scope, hint))
        self.assertIsNone(cookie_for_hint({'type': 'websocket', 'headers': []}, session_hint('example')))


class AttachmentTests(unittest.TestCase):
    def test_local_attachments(self):
        data = {
            'files': [{'type': 'file', 'id': 'one'}, {'type': 'text', 'content': 'example'}],
            'messages': [{'role': 'user', 'content': [{'type': 'image_url', 'image_url': {'url': 'two'}}]}],
            'user_message': {'files': [{'type': 'image', 'url': 'three'}]},
        }
        self.assertEqual(chat_file_references(data), {'one', 'two', 'three'})

    def test_invalid_inputs(self):
        for invalid in [
            {'messages': 'invalid'},
            {'files': [{'type': 'image', 'url': 'data:image/png;base64,broken'}]},
            {'messages': [{'content': [{'type': 'image_url', 'image_url': 'example'}] * 6}]},
            {'messages': [{
                'files': [{'type': 'text', 'content': 'note'}],
                'content': [{'type': 'image_url', 'image_url': 'example'}] * 5,
            }]},
            {'messages': [{'content': [None]}]},
            {'files': [{'type': 'text', 'collection_name': 'file-private'}]},
            {'files': [{'type': 'file', 'id': 'example'}] * 6},
            {'files': [{'type': 'image', 'url': '/other/file'}]},
            {'files': [{'type': 'url', 'url': 'https://outside.invalid/'}]},
            {'files': [{'type': 'filesystem', 'url': '/other/file'}]},
            {'user_message': {'files': [{'type': 'file', 'id': '../private'}]}},
            {'messages': [{'content': [{'type': 'image_url', 'image_url': {'url': 'https://remote.invalid/'}}]}]},
        ]:
            with self.subTest(invalid=invalid), self.assertRaises(HTTPException):
                chat_file_references(invalid)

    def test_inline_images(self):
        raw = io.BytesIO()
        Image.new('RGB', (80, 40)).save(raw, 'PNG')
        data = 'data:image/png;base64,' + base64.b64encode(raw.getvalue()).decode('ascii')
        check_image(data)
        with patch('open_webui.utils.local_inputs.check_image', wraps=check_image) as verify:
            message = {
                'files': [{'type': 'image', 'url': data}],
                'content': [{'type': 'image_url', 'image_url': {'url': data}}],
            }
            self.assertEqual(chat_file_references({'messages': [message], 'user_message': message}), set())
            verify.assert_called_once_with(data)
        with patch('open_webui.utils.local_inputs.MAX_IMAGE_BYTES', 5), self.assertRaises(HTTPException) as error:
            check_image(data)
        self.assertEqual(error.exception.status_code, 413)
        for value in ['data:image/png;base64,!', 'data:image/svg+xml;base64,AA==', 'data:image/jpg;base64,AA==']:
            with self.assertRaises(HTTPException):
                check_image(value)
        with patch('open_webui.utils.local_inputs.MAX_PIXELS', 10), self.assertRaises(HTTPException) as error:
            check_image(data)
        self.assertEqual(error.exception.status_code, 413)


class OcrTests(unittest.TestCase):
    def test_unverified_weights(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {'LOCALAI_OCR_DIR': folder}):
            with self.assertRaisesRegex(ValueError, 'missing'):
                local_ocr.verified_weights()
            for name, _ in local_ocr.WEIGHTS.values():
                Path(folder, name).write_bytes(b'not an authorized model')
            with self.assertRaisesRegex(ValueError, 'Unexpected'):
                local_ocr.verified_weights()

    def test_mixed_pdf(self):
        image = Image.new('RGB', (900, 260), 'white')
        font = Path(__file__).resolve().parents[1] / 'open_webui/static/fonts/NotoSans-Regular.ttf'
        ImageDraw.Draw(image).text((40, 50), 'Pump 402', font=ImageFont.truetype(str(font), 64), fill='black')
        pdf = FPDF()
        pdf.add_page()
        pdf.set_font('helvetica', size=14)
        pdf.text(20, 30, 'Synthetic inspection')
        pdf.add_page()
        pdf.image(image, x=15, y=30, w=175)
        pdf.text(20, 240, '2')
        data = bytes(pdf.output())
        docs = local_ocr.LocalScanLoader(io.BytesIO(data), pdf=True).load()
        self.assertEqual([doc.metadata['ocr'] for doc in docs], [False, True])
        self.assertEqual(docs[0].page_content, 'Synthetic inspection')
        self.assertIn('402', docs[1].page_content)
        with patch.object(local_ocr, 'MAX_PAGES', 1), self.assertRaisesRegex(ValueError, 'Split the PDF'):
            local_ocr.LocalScanLoader(io.BytesIO(data), pdf=True).load()


class ExportTests(unittest.TestCase):
    sample = '# Field summary\n## Observations\n- Pump 402\n| Name | Count |\n|---|---|\n|=1+2|5|\n|Normal|7|\n- Test complete'

    def render(self, fmt):
        return io.BytesIO(render_export(ExportForm(format=fmt, content=self.sample)))

    def test_word(self):
        document = docx.Document(self.render('docx'))
        self.assertEqual(document.tables[0].cell(1, 0).text, '=1+2')
        self.assertIn('Pump 402', '\n'.join(p.text for p in document.paragraphs))

    def test_numeric_spreadsheet(self):
        book = openpyxl.load_workbook(self.render('xlsx'))
        table = book['Table 1']
        self.assertEqual(table['A2'].data_type, 's')
        self.assertEqual(table['A2'].value, '=1+2')
        self.assertEqual(table['B2'].value, 5)
        formulas = [cell.value for row in table for cell in row if cell.data_type == 'f']
        self.assertEqual(formulas, ['=SUM(B2:B3)', '=AVERAGE(B2:B3)'])

    def test_slides(self):
        deck = pptx.Presentation(self.render('pptx'))
        self.assertEqual(len(deck.slides), 3)
        self.assertEqual(deck.slides[1].shapes[-1].table.cell(1, 1).text, '5')

    def test_limits(self):
        for fmt, text in [('other', 'ok'), ('docx', ''), ('xlsx', 'a' * 100001)]:
            with self.assertRaises(ValidationError):
                ExportForm(format=fmt, content=text)


class DocumentReaderTests(unittest.TestCase):
    def read(self, name, content):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root, name)
            path.write_bytes(content)
            return Loader().load(name, None, str(path))

    def test_export_round_trip(self):
        for ext in ('docx', 'xlsx', 'pptx'):
            with self.subTest(ext=ext):
                raw = render_export(ExportForm(format=ext, content=ExportTests.sample))
                docs = self.read('sample.' + ext, raw)
                text = '\n'.join(doc.page_content for doc in docs)
                self.assertIn('Normal', text)
                self.assertIn('5', text)
                self.assertIn('7', text)
                self.assertNotIn('=SUM(', text)
                self.assertEqual(docs[0].metadata['source'], 'sample.' + ext)

    def test_spreadsheet_uses_cached_values_only(self):
        book = openpyxl.Workbook()
        book.active.append(['Asset', 'Inspection', 'Calculation'])
        book.active.append(['Pump', '402', '=2+2'])
        book.active['A2'].hyperlink = 'https://outside.invalid/file'
        book.create_sheet('hidden').sheet_state = 'hidden'
        book['hidden']['A1'] = 'Do not index this test value'
        file = io.BytesIO()
        book.save(file)
        text = self.read('input.xlsx', file.getvalue())[0].page_content
        self.assertIn('Pump | 402', text)
        self.assertNotIn('=2+2', text)
        self.assertNotIn('outside.invalid', text)
        self.assertNotIn('Do not index', text)

    def test_csv_and_unicode(self):
        self.assertIn('402 | hello', self.read('input.csv', b'id;name\n402;hello')[0].page_content)
        for enc in ('utf-8-sig', 'utf-16'):
            text = 'निरीक्षण 402'
            self.assertEqual(text, self.read('note.txt', text.encode(enc))[0].page_content)
        self.assertEqual('Text', self.read('note.html', b'<p>Text</p><script>ignored()</script>')[0].page_content)

    def test_document_limits(self):
        with self.assertRaisesRegex(ValueError, 'spreadsheet or CSV'):
            self.read('note.csv', b'column,' * 260)
        with self.assertRaisesRegex(ValueError, 'Unsupported binary'):
            self.read('note.bin', b'\x00\x01')
        with self.assertRaisesRegex(ValueError, 'Unreadable'):
            self.read('note.docx', b'broken')
        with self.assertRaisesRegex(ValueError, 'locally'):
            self.read('legacy.doc', b'old')
        for name, data in [
            ('word/document.xml', b'<!DOCTYPE a><a/>'),
            ('../part', b'x'),
            ('word/document.xml', b'x' * 51),
        ]:
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
                archive.writestr(name, data)
            with self.assertRaises(ValueError):
                self.read('note.docx', buf.getvalue())

    def test_expansion_limit(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr('word/document.xml', b'x' * (10 * 1024 * 1024 + 1))
        with self.assertRaisesRegex(ValueError, 'decompressed size'):
            self.read('note.docx', buf.getvalue())
