from __future__ import annotations

import hashlib
import os
import re
import tempfile
import unicodedata
from pathlib import Path

from PIL import Image

from .imaging import ReferenceImageError, open_srgb


def normalized(path):
    value = str(path).replace('\\', os.sep).replace('/', os.sep)
    return unicodedata.normalize('NFC', os.path.realpath(value)).casefold()


def refs_dir():
    return Path(os.path.realpath(Path(os.environ['LOCALAPPDATA']) / 'lr-style-mcp' / 'refs'))


def is_reference(path):
    if not path:
        return False
    value = normalized(path)
    root = normalized(refs_dir())
    parent, name = os.path.split(value)
    return (value.startswith(root.rstrip(os.sep) + os.sep) or
            (parent.endswith(os.sep + 'lr-style-mcp' + os.sep + 'refs') and
             bool(re.fullmatch(r'[0-9a-f]{40}\.jpg', name))))


def ref_copy(path):
    source = Path(path)
    if not source.exists():
        raise ReferenceImageError('REF_NOT_FOUND', path)
    if source.is_dir():
        raise ReferenceImageError('REF_IS_DIRECTORY', path)
    try:
        with source.open('rb') as stream:
            digest = hashlib.file_digest(stream, 'sha1').hexdigest()
    except (OSError, MemoryError) as exc:
        raise ReferenceImageError('REF_NOT_IMAGE', path) from exc
    try:
        destination = refs_dir() / (digest + '.jpg')
        exists = destination.exists()
    except MemoryError as exc:
        raise ReferenceImageError('REF_NOT_IMAGE', path) from exc
    if not exists:
        image, *_ = open_srgb(source)
        name = None
        try:
            destination.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=destination.parent, suffix='.tmp', delete=False) as stream:
                name = stream.name
                image.save(stream, format='JPEG', quality=95, subsampling=0)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(name, destination)
        except (OSError, MemoryError, Image.DecompressionBombError) as exc:
            raise ReferenceImageError('REF_NOT_IMAGE', path) from exc
        finally:
            if name:
                Path(name).unlink(missing_ok=True)
    return digest, destination
