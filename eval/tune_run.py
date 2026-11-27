"""Phase 10 step 2: run match_style on the 5 tune pairs on real Lightroom, record reports, revert.

Usage (Codex closed, test catalog open, Develop module):
    .venv\\Scripts\\python eval/tune_run.py [label]
Prompts for each tune pair; the human selects the pair's photo, then presses Enter.
"""
import asyncio
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'server' / 'src'))
sys.path.insert(0, str(ROOT / 'eval'))
from lr_style_mcp import server as app  # noqa: E402
from lr_style_mcp.bridge import Bridge  # noqa: E402
from run_eval import report_distance  # noqa: E402

OUT = ROOT / 'eval' / 'out'


async def run(label):
    OUT.mkdir(parents=True, exist_ok=True)
    pairs = [p for p in json.loads((ROOT / 'eval' / 'pairs.json').read_text(encoding='utf-8'))
             if p['split'] == 'tune' and not p['excluded_from_score']]
    app.bridge = Bridge()
    rows = []
    for pair in pairs:
        input(f"\nPair {pair['id']}: select {pair['photo']} in Develop, then press Enter: ")
        photo = await app.selected()
        if photo['file_name'].casefold() != pair['photo'].casefold():
            print(f"  skipped: selected {photo['file_name']}")
            continue
        started = time.monotonic()
        report = await app.match_style(pair['reference'], brightness=pair['brightness'])
        elapsed = time.monotonic() - started
        (OUT / f"tune-{label}-{pair['id']}.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2, default=str), encoding='utf-8')
        revert = await app.revert_last()
        before, after = (report_distance(report[k]) if report.get(k) is not None else None
                         for k in ('before', 'after'))
        row = {'id': pair['id'], 'elapsed': round(elapsed, 1), 'stop': report.get('stop_reason'),
               'error': report.get('error'), 'sliders': report.get('slider_count'),
               'bounds': report.get('bounds_hit'), 'before': before, 'after': after,
               'revert': revert.get('restored') or revert.get('error')}
        rows.append(row)
        print('  ' + json.dumps(row, ensure_ascii=False, default=str))
    await app.bridge.close()
    (OUT / f'tune-{label}-summary.json').write_text(json.dumps(rows, ensure_ascii=False, indent=2,
                                                               default=str), encoding='utf-8')


if __name__ == '__main__':
    asyncio.run(run(sys.argv[1] if len(sys.argv) > 1 else 'baseline'))
