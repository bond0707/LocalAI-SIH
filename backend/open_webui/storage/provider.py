"""The offline deployment has a single file store."""

from open_webui.config import UPLOAD_DIR
from open_webui.storage.local import LocalStorage

Storage = LocalStorage(UPLOAD_DIR)
