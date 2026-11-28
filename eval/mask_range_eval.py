"""Evaluate mask_range on the photo selected in Lightroom and export overlays for a human to judge.

Picks the photo's 5 dominant colours (k-means on the render) plus dark/mid/bright points, creates a Color /
Luminance Range mask for each and one colour mask limited to the lower part ("within"), saves every red
overlay and a contact sheet to eval/out/mask_range/<photo>/, then reverts everything.
Run with the photo selected in Develop: LRSM_TEST_ALLOW_WRITES=1 python eval/mask_range_eval.py
"""
import asyncio
import base64
import json
import os
import sys
from io import BytesIO
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw
from scipy.cluster.vq import kmeans2
from scipy.ndimage import uniform_filter

from lr_style_mcp import server as app
from lr_style_mcp.imaging import load_image, srgb_to_lab

OUT = Path(__file__).with_name('out') / 'mask_range'


def uniform_spot(score, member):
    """Normalised (x, y) of the best-scoring pixel whose neighbourhood mostly shares its label."""
    share = uniform_filter(member.astype(float), size=7)
    candidates = np.where(share > .9, score, -np.inf)
    if not np.isfinite(candidates).any():
        candidates = np.where(member, score, -np.inf)
    y, x = np.unravel_index(np.argmax(candidates), candidates.shape)
    return round((x + .5) / member.shape[1], 3), round((y + .5) / member.shape[0], 3)


def cases(rgb):
    small = Image.fromarray(np.uint8(rgb * 255))
    small.thumbnail((200, 200))
    lab = srgb_to_lab(np.asarray(small) / 255.0)
    flat = lab.reshape(-1, 3)
    centres, labels = kmeans2(flat, 5, minit='++', rng=np.random.default_rng(0))
    labels = labels.reshape(lab.shape[:2])
    out = []
    for k in np.argsort(-np.bincount(labels.ravel(), minlength=5)):
        distance = np.linalg.norm(lab - centres[k], axis=-1)
        x, y = uniform_spot(-distance, labels == k)
        share = round(float((labels == k).mean()) * 100)
        out.append((f'colour {k} ({share}% of image)', 'color', x, y, None))
    light = lab[..., 0]
    for name, q in (('dark', 10), ('mid', 50), ('bright', 90)):
        level = np.percentile(light, q)
        x, y = uniform_spot(-abs(light - level), abs(light - level) < 4)
        out.append((f'luminance {name} (L{level:.0f})', 'luminance', x, y, None))
    lower = labels[int(.6 * labels.shape[0]):]
    k = np.bincount(lower.ravel(), minlength=5).argmax()
    member = np.zeros_like(labels, dtype=bool)
    member[int(.6 * labels.shape[0]):] = lower == k
    x, y = uniform_spot(-np.linalg.norm(lab - centres[k], axis=-1), member)
    out.append((f'colour {k} within lower 40%', 'color', x, y,
                {'kind': 'linear', 'x': .5, 'y': .6, 'size': .2, 'angle': -90, 'feather': 50}))
    return out


async def main():
    if os.environ.get('LRSM_TEST_ALLOW_WRITES') != '1':
        sys.exit('Set LRSM_TEST_ALLOW_WRITES=1')
    photo = await app.selected()
    folder = OUT / Path(photo.get('file_name', 'photo')).stem
    folder.mkdir(parents=True, exist_ok=True)
    path = await app.preview(photo)
    try:
        base = load_image(path).rgb
    finally:
        path.unlink(missing_ok=True)
    Image.fromarray(np.uint8(base * 255)).save(folder / '00_original.jpg', quality=85)
    tiles, report, made = [], [], False
    try:
        for i, (label, kind, x, y, within) in enumerate(cases(base), 1):
            result = await app.mask_range(kind, x, y, within=within)
            if not isinstance(result, list):
                print(label, 'ERROR', result, flush=True)
                report.append({'label': label, 'x': x, 'y': y, **result})
                continue
            made = True
            info = json.loads(result[1].text)
            tile = Image.open(BytesIO(base64.b64decode(result[0].data))).convert('RGB')
            draw = ImageDraw.Draw(tile)
            px, py = x * tile.width, y * tile.height
            draw.ellipse((px - 6, py - 6, px + 6, py + 6), outline=(255, 255, 0), width=3)
            caption = f"{i}. {label}  at_point {info['at_point']}  chọn {info['selected_pct']}%"
            draw.rectangle((0, 0, tile.width, 22), fill=(0, 0, 0))
            draw.text((6, 4), caption, fill=(255, 255, 255))
            tile.save(folder / f'{i:02d}_{kind}.jpg', quality=85)
            tiles.append(tile)
            report.append({'label': label, 'x': x, 'y': y, 'within': within, **info})
            print(caption, flush=True)
    finally:
        if made:
            print('revert:', await app.revert_last(confirm=True), flush=True)
        await app.bridge.close()
    if tiles:
        w, h = max(t.width for t in tiles), max(t.height for t in tiles)
        cols = 3
        sheet = Image.new('RGB', (cols * w, -(-len(tiles) // cols) * h), (30, 30, 30))
        for i, tile in enumerate(tiles):
            sheet.paste(tile, ((i % cols) * w, (i // cols) * h))
        sheet.save(folder / 'sheet.jpg', quality=85)
    (folder / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding='utf-8')
    print('→', folder / 'sheet.jpg', flush=True)


if __name__ == '__main__':
    asyncio.run(main())
