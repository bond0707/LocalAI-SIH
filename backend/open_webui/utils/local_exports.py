"""Editable local exports. No disk writes, remote content, macros or model-supplied formulas."""

import io
import math
import re
import textwrap
from typing import Literal

from pydantic import BaseModel, Field

MEDIA = {
    'docx': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
    'xlsx': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    'pptx': 'application/vnd.openxmlformats-officedocument.presentationml.presentation',
}
NAVY, TEAL, PALE, INK = '172E48', '096C67', 'E7F2F1', '253A50'


class ExportForm(BaseModel):
    format: Literal['docx', 'xlsx', 'pptx']
    content: str = Field(min_length=1, max_length=100_000)


def plain(value):
    return re.sub(r'(\*\*|__|~~|\x60)(.+?)\1', r'\2', value.strip())


def cells(line):
    return [plain(part).replace(r'\|', '|') for part in re.split(r'(?<!\\)\|', line.strip().strip('|'))]


def parse(source):
    lines = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]', '', source).splitlines()
    if len(lines) > 2500:
        raise ValueError('Split the response into sections of up to 2,500 lines.')
    blocks = []
    title = None
    code = False
    i = 0
    while i < len(lines):
        line = lines[i]
        i += 1
        if line.strip().startswith(('~~~', chr(96) * 3)):
            code = not code
        elif code:
            blocks.append(('code', line))
        elif not line.strip():
            continue
        elif (
            '|' in line
            and i < len(lines)
            and '|' in lines[i]
            and all(re.fullmatch(r':?-{2,}:?', x) for x in cells(lines[i]))
        ):
            table = [cells(line)]
            i += 1
            while i < len(lines) and '|' in lines[i]:
                table.append(cells(lines[i]))
                i += 1
            columns = max(map(len, table))
            if columns > 30 or len(table) * columns > 5000:
                raise ValueError('Split the table into smaller sections before exporting.')
            blocks.append(('table', [row + [''] * (columns - len(row)) for row in table]))
        elif heading := re.match(r'^#{1,6}\s+(.+)', line.strip()):
            if not blocks and not title:
                title = plain(heading[1])
            else:
                blocks.append(('heading', plain(heading[1])))
        elif bullet := re.match(r'^[-+*]\s+(.+)', line.strip()):
            blocks.append(('bullet', plain(bullet[1])))
        else:
            blocks.append(('text', plain(line)))
    if not blocks and not title:
        raise ValueError('There is no visible text to export.')
    return title or 'LocalAI response', blocks


def word(title, blocks):
    from docx import Document
    from docx.oxml import OxmlElement
    from docx.shared import Inches, Pt, RGBColor

    doc = Document()
    doc.core_properties.title = title[:240]
    doc.core_properties.author = ''
    section = doc.sections[0]
    section.top_margin = section.bottom_margin = Inches(0.8)
    section.left_margin = section.right_margin = Inches(0.9)
    for name, size, color in [('Normal', 11, INK), ('Title', 25, NAVY), ('Heading 1', 15, TEAL)]:
        font = doc.styles[name].font
        font.name, font.size, font.color.rgb = 'Calibri', Pt(size), RGBColor.from_string(color)
    doc.add_heading(title, 0)
    for kind, value in blocks:
        if kind == 'table':
            if len(value[0]) > 10:
                raise ValueError('Choose Excel for a table with more than 10 columns.')
            table = doc.add_table(rows=0, cols=len(value[0]))
            table.style = 'Light Shading Accent 1'
            for i, row in enumerate(value):
                new = table.add_row()
                if not i:
                    new._tr.get_or_add_trPr().append(OxmlElement('w:tblHeader'))
                for cell, item in zip(new.cells, row):
                    run = cell.paragraphs[0].add_run(item)
                    run.font.size = Pt(10)
                    run.bold = i == 0
            doc.add_paragraph()
        elif kind == 'heading':
            doc.add_heading(value, 1)
        elif kind == 'code':
            p = doc.add_paragraph()
            p.paragraph_format.space_after = Pt(0)
            run = p.add_run(value)
            run.font.name, run.font.size = 'Consolas', Pt(9)
        else:
            doc.add_paragraph(value, style='List Bullet' if kind == 'bullet' else 'Normal')
    return doc


def spreadsheet(title, blocks):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    book = Workbook()
    book.properties.creator = ''
    summary = book.active
    summary.title = 'Response'
    summary.column_dimensions['A'].width = 98
    summary.freeze_panes = 'A2'

    def write(sheet, row, col, value, *, header=False, numeric=False):
        if len(value) > 32767:
            raise ValueError('A cell would exceed 32,767 characters.')
        cell = sheet.cell(row, col)
        if numeric and re.fullmatch(r'-?(?:0|[1-9]\d{0,13})(?:\.\d{1,10})?', value) and len(value) <= 15:
            cell.value = float(value) if '.' in value else int(value)
        else:
            cell.value = value
            cell.data_type = 's'  # Keep untrusted text starting with "=" literal.
        cell.font = Font(name='Calibri', size=11, bold=header, color='FFFFFF' if header else INK)
        cell.fill = PatternFill('solid', fgColor=NAVY if header else (PALE if row % 2 else 'FFFFFF'))
        cell.alignment = Alignment(vertical='center', wrap_text=True)

    write(summary, 1, 1, title, header=True)
    summary.row_dimensions[1].height = 28
    count = 0
    for idx, (kind, value) in enumerate(blocks, 2):
        if kind != 'table':
            write(summary, idx, 1, ('• ' if kind == 'bullet' else '') + value, header=kind == 'heading')
            summary.row_dimensions[idx].height = min(400, max(20, 18 * math.ceil(len(value) / 85)))
            continue
        count += 1
        if count > 50:
            raise ValueError('Split responses containing more than 50 tables.')
        sheet = book.create_sheet(f'Table {count}')
        write(summary, idx, 1, f'{sheet.title} · {len(value) - 1} rows')
        sheet.freeze_panes = 'A2'
        sheet.sheet_view.showGridLines = False
        last = len(value)
        for i, row in enumerate(value, 1):
            sheet.row_dimensions[i].height = min(400, 20 * max(1, max(math.ceil(len(x) / 24) for x in row)))
            for j, text in enumerate(row, 1):
                write(sheet, i, j, text, header=i == 1, numeric=i != 1)
        sheet.auto_filter.ref = sheet.dimensions
        for col in range(1, len(value[0]) + 1):
            letter = get_column_letter(col)
            sheet.column_dimensions[letter].width = min(60, max(24, max(len(row[col - 1]) for row in value) + 3))
            if last < 2 or not all(sheet.cell(n, col).data_type == 'n' for n in range(2, last + 1)):
                continue
            # Only fixed formulas generated from numeric cell addresses.
            write(sheet, last + 2, col, 'Sum', header=True)
            write(sheet, last + 4, col, 'Average', header=True)
            sheet.cell(last + 3, col, f'=SUM({letter}2:{letter}{last})')
            sheet.cell(last + 5, col, f'=AVERAGE({letter}2:{letter}{last})')
    return book


def presentation(title, blocks):
    from pptx import Presentation
    from pptx.dml.color import RGBColor
    from pptx.util import Inches, Pt

    deck = Presentation()
    deck.slide_width, deck.slide_height = Inches(13.33), Inches(7.5)
    deck.core_properties.author = ''
    deck.core_properties.title = title[:240]

    def label(slide, text, x, y, w, h, size, color, bold=False):
        frame = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h)).text_frame
        frame.word_wrap = True
        frame.margin_left = frame.margin_top = Pt(0)
        para = frame.paragraphs[0]
        para.text = text
        para.font.name = 'Calibri'
        para.font.size = Pt(size)
        para.font.bold = bold
        para.font.color.rgb = RGBColor.from_string(color)

    def slide_for(heading):
        if len(deck.slides) >= 80 or len(heading) > 100 or len(title) > 100:
            raise ValueError('Use headings up to 100 characters and split the response into up to 80 slides.')
        slide = deck.slides.add_slide(deck.slide_layouts[6])
        if title != heading:
            label(slide, title, 0.8, 0.27, 11.8, 0.35, 12, TEAL, True)
        label(slide, heading, 0.8, 0.65, 11.85, 1.2, 30 if len(heading) < 54 else 23, NAVY, True)
        label(slide, str(len(deck.slides)).zfill(2), 12, 6.9, 0.65, 0.36, 13, TEAL, True)
        return slide

    heading, pending = title, []

    def flush():
        if pending:
            slide = slide_for(heading)
            for n, line in enumerate(pending):
                label(slide, line, 0.85, 1.92 + n * 0.48, 11.65, 0.46, 18, INK)
            pending.clear()

    for kind, value in blocks:
        if kind == 'heading':
            flush()
            heading = value
        elif kind == 'table':
            flush()
            cols = len(value[0])
            if cols > 8 or any(len(x) > 92 // cols for row in value for x in row):
                raise ValueError('Choose Excel for a wide table or long cell text.')
            for offset in range(1, max(2, len(value)), 8):
                rows = [value[0], *value[offset : offset + 8]]
                slide = slide_for(heading)
                table = slide.shapes.add_table(
                    len(rows), cols, Inches(0.8), Inches(1.9), Inches(11.7), Inches(0.5 * len(rows))
                ).table
                for n, row in enumerate(rows):
                    for j, content in enumerate(row):
                        cell = table.cell(n, j)
                        cell.fill.solid()
                        cell.fill.fore_color.rgb = RGBColor.from_string(NAVY if n == 0 else PALE if n % 2 else 'FFFFFF')
                        cell.text = content
                        para = cell.text_frame.paragraphs[0]
                        para.font.size = Pt(14)
                        para.font.bold = not n
                        para.font.color.rgb = RGBColor.from_string('FFFFFF' if n == 0 else INK)
        else:
            for line in textwrap.wrap(('• ' if kind == 'bullet' else '') + value, width=73):
                if len(pending) == 10:
                    flush()
                pending.append(line)
    flush()
    if not deck.slides:
        slide_for(heading)
    return deck


def render_export(form: ExportForm):
    title, blocks = parse(form.content)
    document = {'docx': word, 'xlsx': spreadsheet, 'pptx': presentation}[form.format](title, blocks)
    output = io.BytesIO()
    document.save(output)
    return output.getvalue()
