from __future__ import annotations

import asyncio
import json
import tempfile
import time
from dataclasses import asdict
from io import BytesIO
from pathlib import Path

import numpy as np
from mcp.server.mcpserver import MCPServer, Image
from mcp.types import TextContent
from PIL import Image as PILImage, ImageOps

from .bridge import Bridge, BridgeError
from .fingerprint import analyze, hints
from .imaging import compose_side_by_side, load_image

TEMP = Path(tempfile.gettempdir()) / 'lr-style-mcp'
TEMP.mkdir(parents=True, exist_ok=True)
for old in TEMP.iterdir():
    try:
        if old.is_file() and old.stat().st_mtime < time.time() - 3600:
            old.unlink()
    except OSError:
        pass

server = MCPServer('lightroom-style-match')
bridge = Bridge()
operation_lock = asyncio.Lock()
pending_render = None


def report(fp):
    result = asdict(fp)
    for key, value in result.items():
        if isinstance(value, np.ndarray):
            result[key] = value.tolist()
    result['tint_zones'] = {
        name: {'L': int(level), 'ab': fp.tint[index].tolist(),
               'valid': bool(fp.tint_valid[index]), 'neutral_support': float(fp.neutral_support[index])}
        for index, (name, level) in enumerate((('dark_15', 15), ('dark_30', 30), ('mid_45', 45),
                                                ('mid_60', 60), ('highlight_75', 75), ('highlight_90', 90)))
    }
    result['hints'] = {'note': 'Content-dependent hints for reference only', 'tone': fp.tone,
                       'chroma_mean': fp.chroma_mean, 'chroma_p90': fp.chroma_p90,
                       'bands': {key: asdict(value) for key, value in fp.bands.items()}}
    return result


def error(exc):
    if isinstance(exc, BridgeError):
        return {'error': exc.as_dict()}
    return {'error': {'code': getattr(exc, 'code', 'INTERNAL_ERROR'), 'message': str(exc)}}


async def selected():
    return await bridge.call('get_selected_photo')


async def preview(photo):
    global pending_render
    task = asyncio.create_task(bridge.call('render_preview', photo_id=photo['photo_id'],
                                           long_edge=1024, out_dir=str(TEMP)))
    try:
        result = await asyncio.shield(task)
    except asyncio.CancelledError:
        pending_render = task

        def remove_when_finished(render):
            global pending_render
            pending_render = None
            try:
                Path(render.result()['path']).unlink(missing_ok=True)
            except (Exception, asyncio.CancelledError):
                pass
        task.add_done_callback(remove_when_finished)
        raise
    return Path(result['path'])


def jpeg(path):
    with PILImage.open(path) as image:
        image = ImageOps.exif_transpose(image).convert('RGB')
        image.thumbnail((1024, 1024), PILImage.Resampling.LANCZOS)
        output = BytesIO()
        image.save(output, 'JPEG', quality=80, optimize=True)
        return output.getvalue()


@server.tool()
async def lr_status() -> dict:
    """Report Lightroom connection, catalog and selected photo."""
    try:
        info = await bridge.call('ping')
        info.pop('keys', None)
        try:
            info['selected_photo'] = await selected()
        except BridgeError as exc:
            if exc.code in ('LR_NOT_CONNECTED', 'LR_BUSY', 'LR_BLOCKED'):
                raise
            info['selected_photo'] = None
            info['selection_error'] = exc.as_dict()
        info['connected'] = True
        info['latest_session'] = None
        return info
    except BridgeError as exc:
        return error(exc)


@server.tool()
async def lr_get_settings() -> dict:
    """Read develop settings for the selected photo."""
    try:
        photo = await selected()
        return {'photo': photo, 'settings': await bridge.call('get_settings', photo_id=photo['photo_id'])}
    except BridgeError as exc:
        return error(exc)


@server.tool()
async def lr_set_settings(settings: dict) -> dict:
    """Apply supported global develop settings and return the actual readback."""
    if 'MaskGroupBasedCorrections' in settings:
        return error(BridgeError('UNKNOWN_KEY', 'MaskGroupBasedCorrections'))
    if operation_lock.locked() or pending_render is not None:
        return error(BridgeError('BUSY'))
    async with operation_lock:
        try:
            if not bridge.keys:
                await bridge.call('ping')
            photo = await selected()
            if photo.get('process_version') not in bridge.keys['process_versions_accepted']:
                raise BridgeError('OLD_PROCESS_VERSION', hint='Nâng cấp Process Version trong Lightroom.')
            return await bridge.set_settings(photo['photo_id'], settings)
        except BridgeError as exc:
            return error(exc)


@server.tool()
async def analyze_image(path: str) -> dict:
    """Analyze a reference image; tone and HSL hints depend on image content."""
    try:
        return report(analyze(load_image(path)))
    except (ValueError, OSError) as exc:
        return error(exc)


@server.tool()
async def analyze_current() -> dict:
    """Analyze the currently selected Lightroom photo."""
    if operation_lock.locked() or pending_render is not None:
        return error(BridgeError('BUSY'))
    async with operation_lock:
        path = None
        try:
            path = await preview(await selected())
            return report(analyze(load_image(path)))
        except (BridgeError, ValueError, OSError) as exc:
            return error(exc)
        finally:
            if path:
                path.unlink(missing_ok=True)


@server.tool()
async def view_current() -> Image | dict:
    """Render the current photo as a JPEG."""
    if operation_lock.locked() or pending_render is not None:
        return error(BridgeError('BUSY'))
    async with operation_lock:
        path = None
        try:
            path = await preview(await selected())
            return Image(data=jpeg(path), format='jpeg')
        except (BridgeError, ValueError, OSError) as exc:
            return error(exc)
        finally:
            if path:
                path.unlink(missing_ok=True)


@server.tool()
async def compare(reference_path: str):
    """Compare reference (left) and current photo; hints depend on image content."""
    if operation_lock.locked() or pending_render is not None:
        return error(BridgeError('BUSY'))
    async with operation_lock:
        path = None
        try:
            ref = analyze(load_image(reference_path))
            path = await preview(await selected())
            cur = analyze(load_image(path))
            data = {'reference': report(ref), 'current': report(cur), 'hints': hints(ref, cur),
                    'tint_delta': (cur.tint - ref.tint).tolist(), 'median_l_delta': cur.median_l - ref.median_l}
            return [Image(data=compose_side_by_side(reference_path, path), format='jpeg').to_image_content(),
                    TextContent(type='text', text=json.dumps(data, ensure_ascii=False))]
        except (BridgeError, ValueError, OSError) as exc:
            return error(exc)
        finally:
            if path:
                path.unlink(missing_ok=True)

