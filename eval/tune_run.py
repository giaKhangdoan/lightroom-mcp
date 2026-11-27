"""Phase 10 step 2: run match_style on the 5 tune pairs on real Lightroom, record reports, revert.

Usage (Codex closed, test catalog open, Develop module):
    .venv\\Scripts\\python eval/tune_run.py [label]
Prompts for each tune pair; the human selects the pair's photo, then presses Enter.
"""
import asyncio
import json
import os
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'server' / 'src'))
sys.path.insert(0, str(ROOT / 'eval'))
from lr_style_mcp import server as app  # noqa: E402
from lr_style_mcp.bridge import Bridge  # noqa: E402
from run_eval import ideal_delta, report_distance  # noqa: E402

OUT = ROOT / 'eval' / 'out'


async def run(label):
    OUT.mkdir(parents=True, exist_ok=True)
    print(f"LRSM_MATCH_PARAMS={os.environ.get('LRSM_MATCH_PARAMS', '{}')}")
    pairs = [p for p in json.loads((ROOT / 'eval' / 'pairs.json').read_text(encoding='utf-8'))
             if p['split'] == 'tune' and not p['excluded_from_score']]
    app.bridge = Bridge()
    rows = []
    try:
        for pair in pairs:
            input(f"\nPair {pair['id']}: select {pair['photo']} in Develop, then press Enter: ")
            photo = await app.selected()
            if photo['file_name'].casefold() != pair['photo'].casefold():
                print(f"  skipped: selected {photo['file_name']}")
                continue
            async def capture(kind):
                rendered = await app.bridge.call('render_preview', photo_id=photo['photo_id'], long_edge=1024,
                                                 out_dir=str(OUT))
                target = OUT / f"tune-{label}-{pair['id']}-{kind}.jpg"
                if Path(rendered['path']).resolve() != target.resolve():
                    shutil.move(rendered['path'], target)
                return target
            before_image = await capture('before')
            started = time.monotonic()
            report = await app.match_style(pair['reference'], brightness=pair['brightness'])
            elapsed = time.monotonic() - started
            capture_error = None
            try:
                (OUT / f"tune-{label}-{pair['id']}.json").write_text(
                    json.dumps(report, ensure_ascii=False, indent=2, default=str), encoding='utf-8')
                try:
                    new_image = await capture('new')
                except Exception as exc:
                    capture_error = str(exc)
                    new_image = None
            finally:
                revert = await app.revert_last()
            ideal_before, ideal_after, ideal_reduction = (ideal_delta(pair, before_image, new_image)
                                                            if new_image else (None, None, None))
            before, after = (report_distance(report[k]) if report.get(k) is not None else None
                             for k in ('before', 'after'))
            row = {'id': pair['id'], 'elapsed': round(elapsed, 1), 'stop': report.get('stop_reason'),
                   'error': report.get('error'), 'sliders': report.get('slider_count'),
                   'bounds': report.get('bounds_hit'), 'before': before, 'after': after,
                   'revert': revert.get('restored') or revert.get('error'), 'ideal_before': ideal_before,
                   'ideal_after': ideal_after, 'ideal_reduction': ideal_reduction, 'capture_error': capture_error}
            rows.append(row)
            print('  ' + json.dumps(row, ensure_ascii=False, default=str))
    finally:
        try:
            await app.bridge.close()
        finally:
            reductions = [row['ideal_reduction'] for row in rows if row['ideal_reduction'] is not None]
            mean = sum(reductions) / len(reductions) if reductions else None
            if mean is not None:
                print(f'Mean ideal-ΔE reduction: {mean:.1f}%')
            summary = {'pairs': rows, 'mean_ideal_reduction': mean}
            (OUT / f'tune-{label}-summary.json').write_text(
                json.dumps(summary, ensure_ascii=False, indent=2, default=str), encoding='utf-8')


if __name__ == '__main__':
    asyncio.run(run(sys.argv[1] if len(sys.argv) > 1 else 'baseline'))
