"""Local text extraction for mixed PDFs and raster scans. No model downloads."""

import hashlib
import importlib.util
import math
import os
import threading
from contextlib import closing
from functools import lru_cache
from pathlib import Path

from langchain_core.documents import Document
from PIL import Image, ImageOps

IMAGE_EXTENSIONS = {'png', 'jpg', 'jpeg', 'webp', 'tif', 'tiff', 'bmp'}
MAX_PAGES = 500
MAX_SCANS = 40
MAX_PIXELS = 24_000_000
MAX_TEXT = 2_000_000
# PDFium is not thread safe. RapidOCR also mutates its settings during inference.
_processing = threading.Lock()
# rapidocr 3.9.2's default ONNX models, including the embedded recognition dictionary.
WEIGHTS = {
    'Det': ('PP-OCRv6_det_small.onnx', '090f04abcd9d9a7498bc4ebf677e4cb9bdce1fe4197ddb7e529f1ef44e1ff94f'),
    'Cls': ('ch_ppocr_mobile_v2.0_cls_mobile.onnx', 'e47acedf663230f8863ff1ab0e64dd2d82b838fceb5957146dab185a89d6215c'),
    'Rec': ('PP-OCRv6_rec_small.onnx', '6f327246b50388f3c176ae304bd95767ea6dc0c9ae92153ef8cbe210b3c14884'),
}


def weight_paths() -> dict[str, Path]:
    spec = importlib.util.find_spec('rapidocr')
    if not spec:
        raise ValueError('RapidOCR is missing. Install the offline dependencies first.')
    root = Path(os.getenv('LOCALAI_OCR_DIR') or Path(spec.origin).parent / 'models')
    return {stage: root / filename for stage, (filename, _) in WEIGHTS.items()}


@lru_cache(maxsize=6)
def _valid_weight(path: Path, digest: str, modified_ns: int, size: int) -> bool:
    # Cache by file identity and metadata for the polling dashboard.
    with path.open('rb') as file:
        return hashlib.file_digest(file, 'sha256').hexdigest() == digest


def verified_weights() -> dict[str, Path]:
    files = weight_paths()
    for stage, path in files.items():
        if not path.is_file():
            raise ValueError(f'OCR weights missing. Stage {path.name} locally before scanning.')
        info = path.stat()
        if not _valid_weight(path, WEIGHTS[stage][1], info.st_mtime_ns, info.st_size):
            raise ValueError(f'Unexpected OCR weights for {path.name}. Restore the verified file.')
    return files


@lru_cache(maxsize=1)
def _engine():
    params = {
        'Global.log_level': 'error',
        'EngineConfig.onnxruntime.intra_op_num_threads': 2,
        'EngineConfig.onnxruntime.inter_op_num_threads': 1,
    }
    for stage, path in verified_weights().items():
        params[f'{stage}.model_path'] = str(path)

    from rapidocr import RapidOCR

    return RapidOCR(params=params)


def _read_image(image: Image.Image) -> str:
    import numpy as np

    if image.width * image.height > MAX_PIXELS:
        raise ValueError('This scan exceeds 24 megapixels. Resize it before uploading.')
    image = ImageOps.exif_transpose(image)
    image.thumbnail((2400, 2400))
    if image.mode in {'RGBA', 'LA', 'P'}:
        rgba = image.convert('RGBA')
        image = Image.new('RGB', rgba.size, 'white')
        image.paste(rgba, mask=rgba.getchannel('A'))
    # RapidOCR expects BGR arrays. Never hand it a user-supplied path or URL.
    output = _engine()(np.asarray(image.convert('RGB'))[:, :, ::-1].copy())
    return '\n'.join(output.txts or ()).strip()


def _pdf_pages(source):
    import pypdfium2 as pdfium

    scans = 0
    with closing(pdfium.PdfDocument(source)) as pdf:
        if len(pdf) > MAX_PAGES:
            raise ValueError(f'Split the PDF into documents of at most {MAX_PAGES} pages.')
        for index in range(len(pdf)):
            with closing(pdf[index]) as page:
                with closing(page.get_textpage()) as text_page:
                    if text_page.count_chars() > MAX_TEXT:
                        raise ValueError('This PDF page contains too much text.')
                    text = text_page.get_text_bounded().strip()
                # Keep the text layer intact. A short page number or footer
                # alongside a large scanned image is not a usable text layer.
                has_scan = False
                if not text:
                    has_scan = True
                elif len(text) < 48:
                    has_scan = any(page.get_objects(filter=[pdfium.raw.FPDF_PAGEOBJ_IMAGE]))
                if not has_scan:
                    yield text, False
                    continue
                scans += 1
                if scans > MAX_SCANS:
                    raise ValueError(f'Split the PDF into documents with at most {MAX_SCANS} scanned pages.')
                width, height = page.get_size()
                if not all(math.isfinite(n) and n > 0 for n in (width, height)):
                    raise ValueError('Invalid PDF page dimensions.')
                scale = min(2.5, 2400 / max(width, height))
                with closing(page.render(scale=scale)) as bitmap:
                    with bitmap.to_pil() as image:
                        scan = _read_image(image)
                if text and text not in scan:
                    scan = f'{text}\n{scan}'
                yield scan, True


def _image_pages(source):
    with Image.open(source, formats=['JPEG', 'PNG', 'WEBP', 'TIFF', 'BMP']) as image:
        frames = getattr(image, 'n_frames', 1)
        if frames > MAX_SCANS:
            raise ValueError('Too many images. Split the scan into smaller files.')
        for index in range(frames):
            image.seek(index)
            yield _read_image(image), True


class LocalScanLoader:
    def __init__(self, source, *, pdf: bool):
        self.source = source
        self.pdf = pdf

    def load(self) -> list[Document]:
        if not _processing.acquire(timeout=30):
            raise ValueError('The local scanner is busy. Try again shortly.')
        try:
            pages = _pdf_pages(self.source) if self.pdf else _image_pages(self.source)
            documents, size = [], 0
            with closing(pages):
                for index, (text, ocr) in enumerate(pages):
                    size += len(text)
                    if size > MAX_TEXT:
                        raise ValueError('Too much text. Split the file before uploading.')
                    if text.strip():
                        documents.append(
                            Document(
                                page_content=text.strip(),
                                metadata={'page': index, 'page_label': str(index + 1), 'ocr': ocr},
                            )
                        )
            if not documents:
                raise ValueError('No readable text found. Try a clearer scan or a local vision model.')
            return documents
        finally:
            _processing.release()
