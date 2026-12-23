"""Validate offline attachment references before writing chat history or queuing inference."""

import base64
import binascii
import io
import re

from fastapi import HTTPException
from PIL import Image

MAX_ATTACHMENTS = 5
MAX_PIXELS = 24_000_000
MAX_IMAGE_BYTES = 20 * 1024 * 1024
IMAGE_PREFIX = re.compile(r'data:image/(?:png|jpe?g|webp|bmp|tiff|gif);base64,', re.I)
LOCAL_ID = re.compile(r'[a-zA-Z0-9_-]{1,128}')
ITEM_TYPES = {'image', 'file', 'text', 'doc', 'folder', 'note', 'chat', 'collection'}


def check_image(data: str):
    """Validate dimensions before decoding pixels in the model process."""
    if not isinstance(data, str) or not (prefix := IMAGE_PREFIX.match(data)):
        raise HTTPException(400, 'Use an uploaded image or an inline raster image.')
    if len(data) - prefix.end() > 4 * ((MAX_IMAGE_BYTES + 2) // 3):
        raise HTTPException(413, 'Image exceeds the 20 MiB limit.')
    try:
        raw = base64.b64decode(data[prefix.end() :], validate=True)
        if len(raw) > MAX_IMAGE_BYTES:
            raise HTTPException(413, 'Image exceeds the 20 MiB limit.')
        with Image.open(io.BytesIO(raw), formats=['PNG', 'JPEG', 'WEBP', 'BMP', 'TIFF', 'GIF']) as image:
            if image.width * image.height > MAX_PIXELS:
                raise HTTPException(413, 'Resize the image to 24 megapixels or less.')
            image.verify()
    except (binascii.Error, OSError, ValueError, SyntaxError, Image.DecompressionBombError) as error:
        raise HTTPException(400, 'Invalid image. Use a local raster image or Scan text.') from error


def _objects(value):
    if value is None:
        return []
    if not isinstance(value, list) or not all(isinstance(item, dict) for item in value):
        raise HTTPException(400, 'Malformed chat input.')
    return value


def chat_file_references(data: dict) -> set[str]:
    """Extract only canonical IDs. Zero URL resolution, including on pasted references."""
    ids = set()
    checked_images = set()

    def reference(value, *, image=False):
        if not isinstance(value, str):
            raise HTTPException(400, 'Missing attachment identifier.')
        if image and IMAGE_PREFIX.match(value):
            if value not in checked_images:
                check_image(value)
                checked_images.add(value)
            return
        if not LOCAL_ID.fullmatch(value):
            raise HTTPException(400, 'Upload the file directly. External URLs and paths are disabled.')
        ids.add(value)

    messages = _objects(data.get('messages'))
    for message in [data, *messages, data.get('parent_message') or {}, data.get('user_message') or {}]:
        if not isinstance(message, dict):
            raise HTTPException(400, 'Invalid chat message.')
        files = _objects(message.get('files'))
        if len(files) > MAX_ATTACHMENTS:
            raise HTTPException(400, 'Attach at most five items per message.')
        # Browsers can send the same image as a file and a content part.
        images = set()
        for item in files:
            kind = item.get('type')
            if not isinstance(kind, str) or kind not in ITEM_TYPES:
                raise HTTPException(400, 'Only local chat attachments are available.')
            if kind == 'file':
                reference(item.get('id'))
            if kind == 'image' or str(item.get('content_type', '')).startswith('image/'):
                value = item.get('url') or item.get('id')
                reference(value, image=True)
                images.add(value)
            if kind in {'text', 'doc'} and (item.get('collection_name') or item.get('collection_names')):
                raise HTTPException(400, 'Text attachments cannot select an index.')
            if kind in {'note', 'chat', 'folder', 'collection'} and not isinstance(item.get('id'), str):
                raise HTTPException(400, 'Missing local resource ID.')
        parts = message.get('content')
        if isinstance(parts, list):
            inline = 0
            extra = 0
            for part in _objects(parts):
                if part.get('type') == 'image_url':
                    image = part.get('image_url')
                    value = image.get('url') if isinstance(image, dict) else image
                    inline += 1
                    if not isinstance(value, str) or value not in images:
                        extra += 1
                    else:
                        images.remove(value)
                    if inline > MAX_ATTACHMENTS or len(files) + extra > MAX_ATTACHMENTS:
                        raise HTTPException(400, 'Attach at most five items per message.')
                    reference(value, image=True)
                elif part.get('type') in ('image', 'input_image', 'input_file', 'file_url', 'audio_url', 'video_url'):
                    raise HTTPException(400, 'Use an image_url attachment or Scan text.')
        if message.get('images'):
            raise HTTPException(400, 'Use image_url for vision inputs.')
    return ids
