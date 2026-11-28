from __future__ import annotations

import copy
import hashlib
import json
import os
import tempfile
import time
import uuid
from pathlib import Path


def directory():
    return Path(os.environ.get('LOCALAPPDATA', Path.home())) / 'lr-style-mcp' / 'sessions'


def save(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    name = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent,
                                         prefix='.session-', suffix='.tmp', delete=False) as stream:
            name = stream.name
            json.dump(data, stream, ensure_ascii=False, allow_nan=False)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
    finally:
        if name:
            Path(name).unlink(missing_ok=True)


def create(catalog_path, photo, settings):
    started = time.time()
    data = {'catalog_path': catalog_path, 'photo_id': photo['photo_id'],
            'file_name': photo['file_name'], 'started_at': started, 'start_settings': copy.deepcopy(settings),
            'snapshot_id': None, 'written_keys': [], 'tool_masks': [], 'last_written_settings': copy.deepcopy(settings),
            'status': 'open', 'report': None}
    catalog_hash = hashlib.sha1(catalog_path.encode('utf-8')).hexdigest()[:8]
    # UUID is encoded to keep catalog-provided identifiers within the session directory.
    photo_id = photo['photo_id']
    safe_id = photo_id if photo_id and all(c.isalnum() or c in '-_' for c in photo_id) else (
        uuid.uuid5(uuid.NAMESPACE_URL, photo_id).hex)
    path = directory() / f'{catalog_hash}-{safe_id}-{time.time_ns()}-{uuid.uuid4().hex[:8]}.json'
    save(path, data)
    return path, data


def latest(catalog_path, photo_id):
    root = directory()
    if not root.exists():
        return None
    candidates = []
    for path in root.glob('*.json'):
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
            if data['catalog_path'] == catalog_path and data['photo_id'] == photo_id:
                candidates.append((data['started_at'], path, data))
        except (OSError, ValueError, KeyError, TypeError):
            continue
    if not candidates:
        return None
    _, path, data = max(candidates, key=lambda item: item[0])
    return (path, data) if data['status'] in ('open', 'done') else None



def latest_in_catalog(catalog_path):
    root = directory()
    if not root.exists():
        return None
    candidates = []
    for path in root.glob('*.json'):
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
            if data['catalog_path'] == catalog_path:
                candidates.append(data)
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return max(candidates, key=lambda item: item['started_at']) if candidates else None


def open_styles(catalog_path, photo_id=None):
    found = []
    for path in directory().glob('*.json'):
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
            if (data['catalog_path'] == catalog_path and data.get('style') is not None
                    and data.get('status') == 'open' and (photo_id is None or data['photo_id'] == photo_id)):
                found.append((path, data))
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return found


def latest_style_open(catalog_path, photo_id=None):
    candidates = open_styles(catalog_path, photo_id)
    return max(candidates, key=lambda item: item[1]['started_at']) if candidates else None


def live_style(data, now):
    return (data.get('style') is not None and data.get('status') == 'open'
            and now - data['style'].get('last_compare_at', 0) < 30 * 60)


def sessions_after(catalog_path, photo_id, started_at):
    found = []
    for path in directory().glob('*.json'):
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
            if (data['catalog_path'] == catalog_path and data['photo_id'] == photo_id
                    and data['started_at'] > started_at and data.get('status') in ('open', 'done')):
                found.append((path, data))
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return found


def latest_style_revert(catalog_path, photo_id):
    candidates = []
    for path in directory().glob('*.json'):
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
            if (data['catalog_path'] == catalog_path and data['photo_id'] == photo_id
                    and data.get('style') is not None and data.get('status') in ('open', 'done')):
                activity = data['style'].get('last_activity_at', data['style'].get('last_compare_at', 0))
                candidates.append((activity, path, data))
        except (OSError, ValueError, KeyError, TypeError):
            continue
    if not candidates:
        return None
    _, path, data = max(candidates, key=lambda item: item[0])
    return path, data


def differences(actual, expected, keys):
    table = keys.get('keys', keys)
    changed = []
    for key in actual.keys() | expected.keys():
        left, right = actual.get(key), expected.get(key)
        step = table.get(key, {}).get('step', 0)
        if key not in actual or key not in expected:
            equal = False
        elif left == right:
            equal = True
        elif isinstance(left, (int, float)) and isinstance(right, (int, float)):
            equal = abs(left - right) <= step / 2 + 1e-9
        elif isinstance(left, list) and isinstance(right, list) and len(left) == len(right):
            equal = all(isinstance(a, (int, float)) and isinstance(b, (int, float))
                        and abs(a - b) <= step / 2 + 1e-9 for a, b in zip(left, right))
        else:
            equal = left == right
        if not equal:
            changed.append(key)
    return sorted(changed)


def cleanup():
    root = directory()
    if root.exists():
        for path in root.glob('*.json'):
            try:
                if path.stat().st_mtime < time.time() - 30 * 86400:
                    for suffix in ('.style.npz', '.regions.npz', '.current.npy'):
                        path.with_suffix(suffix).unlink(missing_ok=True)
                    path.unlink()
            except OSError:
                pass
        for path in [*root.glob('*.npz'), *root.glob('*.current.npy')]:
            try:
                stem = (path.name.removesuffix('.npz').removesuffix('.npy').removesuffix('.style')
                        .removesuffix('.regions').removesuffix('.current'))
                if (not (root / (stem + '.json')).exists()
                        and path.stat().st_mtime < time.time() - 30 * 86400):
                    path.unlink()
            except OSError:
                pass
