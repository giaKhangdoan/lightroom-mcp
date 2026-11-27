"""Match several catalog photos to one reference on real Lightroom and keep the result (no revert).

Usage (Codex closed, test catalog open, Develop):
    .venv\\Scripts\\python eval/demo_ref.py <label> <reference> <photo file name> [...]
Saves before/after renders and a contact sheet to eval/out/demo-<label>*.  Undo per photo with
revert_last (or Lightroom History).
"""
import asyncio
import json
import shutil
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageOps

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'server' / 'src'))
from lr_style_mcp import server as app  # noqa: E402
from lr_style_mcp.bridge import Bridge  # noqa: E402

OUT = ROOT / 'eval' / 'out'


async def render(photo_id, target):
    rendered = await app.bridge.call('render_preview', photo_id=photo_id, long_edge=1024, out_dir=str(OUT))
    shutil.move(rendered['path'], target)
    return target


def sheet(reference, rows, target, size=360):
    canvas = Image.new('RGB', (3 * size, len(rows) * (size + 22)), 'white')
    draw = ImageDraw.Draw(canvas)
    ref = Image.open(reference)
    ref.draft('RGB', (size * 2, size * 2))
    ref = ImageOps.exif_transpose(ref).convert('RGB')
    for row, (name, before, after, note) in enumerate(rows):
        y = row * (size + 22)
        for col, path in enumerate((None, before, after)):
            image = ref.copy() if path is None else Image.open(path).convert('RGB')
            image.thumbnail((size - 6, size - 6))
            canvas.paste(image, (col * size + (size - image.width) // 2, y + (size - image.height) // 2))
        draw.text((4, y + size + 4), f'mau | truoc | sau  -  {name}: {note}', fill='black')
    canvas.save(target, quality=88)


async def run(label, reference, photos):
    OUT.mkdir(parents=True, exist_ok=True)
    app.bridge = Bridge()
    rows = []
    try:
        for name in photos:
            input(f'\nSelect {name} in Develop, then press Enter: ')
            photo = await app.selected()
            if photo['file_name'].casefold() != name.casefold():
                print(f"  skipped: selected {photo['file_name']}")
                continue
            stem = OUT / f'demo-{label}-{Path(name).stem}'
            before = await render(photo['photo_id'], stem.with_name(stem.name + '-before.jpg'))
            report = await app.match_style(reference)
            stem.with_name(stem.name + '.json').write_text(json.dumps(report, ensure_ascii=False, indent=2,
                                                                     default=str), encoding='utf-8')
            after = await render(photo['photo_id'], stem.with_name(stem.name + '-after.jpg'))
            note = (f"{report['error']['code']}" if isinstance(report.get('error'), dict) else
                    f"stop={report.get('stop_reason')} sliders={report.get('slider_count')} "
                    f"warn={'; '.join(report.get('warnings') or [])}")
            print('  ' + note)
            rows.append((name, before, after, note))
    finally:
        await app.bridge.close()
    if rows:
        target = OUT / f'demo-{label}.jpg'
        sheet(reference, rows, target)
        print(f'\nContact sheet: {target}')


if __name__ == '__main__':
    asyncio.run(run(sys.argv[1], sys.argv[2], sys.argv[3:]))
