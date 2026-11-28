from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import unicodedata
import zipfile
from pathlib import Path

import numpy as np
from PIL import Image

from . import style
from .bridge import BridgeError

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


def save_regions(path, result):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    name = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, suffix='.tmp', delete=False) as stream:
            name = stream.name
            metadata = {key: value for key, value in result.items() if key != 'regions'}
            np.savez_compressed(stream, metadata=json.dumps(metadata), **(result['regions'] or {}))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
    finally:
        if name:
            Path(name).unlink(missing_ok=True)


def load_regions(path):
    with np.load(path, allow_pickle=False) as archive:
        result = json.loads(str(archive['metadata']))
        result['regions'] = {key: archive[key] for key in archive.files if key != 'metadata'} or None
    return result


def regions_from_render(result, regions):
    renders = result['renders']
    try:
        with Image.open(renders['base']) as image:
            base = np.asarray(image.convert('RGB'), dtype=np.float32) / 255
        alphas, confidence = {}, {}
        for kind in regions:
            if result['detected'].get(kind):
                with Image.open(renders[kind]) as image:
                    masked = np.asarray(image.convert('RGB'), dtype=np.float32) / 255
                alphas[kind], confidence[kind] = style.region_alpha(base, masked)
                if os.environ.get('LRSM_DEBUG_REGIONS') == '1':
                    debug = Path(tempfile.gettempdir()) / 'lr-style-mcp' / 'debug'
                    debug.mkdir(parents=True, exist_ok=True)
                    Image.fromarray((alphas[kind] * 255).astype('uint8')).save(
                        debug / (Path(renders[kind]).stem + '-alpha.png'))
            else:
                confidence[kind] = 'none'
        return {'regions': alphas or None, 'confidence': confidence, 'detected': result['detected']}
    finally:
        for path in renders.values():
            Path(path).unlink(missing_ok=True)


async def reference_regions(sha1, ref_photo_id, user_photo_id, regions, render_regions):
    """Caller holds operation_lock; user_photo_id comes from selected()."""
    if (not re.fullmatch(r'[0-9a-f]{40}', sha1) or not regions or len(set(regions)) != len(regions)
            or any(k not in ('subject', 'sky') for k in regions)):
        raise ValueError('Invalid reference hash or region')
    path = refs_dir() / (sha1 + '-' + '-'.join(sorted(regions)) + '.npz')
    if path.exists():
        try:
            cached = load_regions(path)
            if cached['detected'].get('subject'):
                return cached
            path.unlink(missing_ok=True)
        except (OSError, ValueError, KeyError, EOFError, zipfile.BadZipFile):
            path.unlink(missing_ok=True)
    if not ref_photo_id:
        return {'regions': None, 'confidence': {kind: 'none' for kind in regions},
                'reason': 'REF_IMPORT_FAILED'}
    try:
        rendered = await render_regions(ref_photo_id, user_photo_id, regions, keep_masks=False)
    except BridgeError as exc:
        if exc.code not in ('UNSUPPORTED', 'REF_IMPORT_FAILED'):
            raise
        return {'regions': None, 'confidence': {kind: 'none' for kind in regions}, 'reason': exc.code}
    result = regions_from_render(rendered, regions)
    if result['detected'].get('subject'):
        save_regions(path, result)
    return result
