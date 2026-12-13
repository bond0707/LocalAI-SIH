"""Flat, private storage for local uploads. File IDs come from the server."""

import hashlib
import os
import re
import stat
from pathlib import Path
from typing import BinaryIO

MAX_FILE_BYTES = 20 * 1024 * 1024


class FileTooLarge(ValueError):
    pass


def display_name(name: str) -> str:
    # Browsers may include a fake Windows directory. Only keep a printable basename.
    name = (name or '').replace('\\', '/').rsplit('/', 1)[-1].strip()
    if not name or name in {'.', '..'} or not name.isprintable() or len(name.encode('utf-8')) > 512:
        raise ValueError('Choose a file with a valid name.')
    return name


class LocalStorage:
    def __init__(self, root: Path):
        self.root = root.absolute()
        self._check_root()

    def _check_root(self):
        if not self.root.is_dir() or self.root.is_symlink() or getattr(self.root, 'is_junction', lambda: False)():
            raise ValueError('The uploads folder must be a local directory, not a link.')

    def _path(self, key: str, file_id: str) -> Path:
        """Accept new keys and original absolute paths for this record only."""
        if not key or not re.fullmatch(r'[a-zA-Z0-9_-]{1,128}', file_id):
            raise ValueError('Invalid upload reference.')
        # Never resolve or open a path supplied by an imported database. Compare
        # the parent lexically, then build a direct child of the controlled root.
        path = Path(key)
        name = path.name
        direct_child = str(path) == name or path.parent == self.root
        belongs_to_record = name == file_id or name.startswith((file_id + '.', file_id + '_'))
        if not direct_child or not belongs_to_record or any(c in name for c in ('/', '\\', ':', '\x00')):
            raise ValueError('This upload is outside local storage.')
        self._check_root()
        return self.root / name

    def upload_file(
        self, source: BinaryIO, file_id: str, name: str, limit: int = MAX_FILE_BYTES
    ) -> tuple[str, int, str]:
        """Stream once to a new owner-only file, hashing the bytes actually stored."""
        suffix = Path(display_name(name)).suffix.lower()
        key = file_id + (suffix if re.fullmatch(r'\.[a-z0-9]{1,16}', suffix) else '')
        path = self._path(key, file_id)
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_BINARY', 0)
        digest = hashlib.sha256()
        count = 0
        fd = os.open(path, flags, 0o600)
        try:
            with os.fdopen(fd, 'wb') as out:
                while chunk := source.read(64 * 1024):
                    count += len(chunk)
                    if count > min(limit, MAX_FILE_BYTES):
                        raise FileTooLarge('File is too large.')
                    digest.update(chunk)
                    out.write(chunk)
                if not count:
                    raise ValueError('Choose a non-empty file.')
        except BaseException:
            path.unlink(missing_ok=True)
            raise
        return key, count, digest.hexdigest()

    def get_file(self, key: str, file_id: str) -> str:
        path = self._path(key, file_id)
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > MAX_FILE_BYTES:
            raise ValueError('This file is not an ordinary local upload within the size limit.')
        return str(path)

    def delete_file(self, key: str | None, file_id: str) -> None:
        if key:
            # unlink never follows a final symlink. Missing data is already gone.
            self._path(key, file_id).unlink(missing_ok=True)
