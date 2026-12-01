from __future__ import annotations

import argparse
import asyncio
import json
import math
import secrets
import shutil
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'server' / 'src'))
from lr_style_mcp import session, style
from lr_style_mcp.bridge import Bridge, BridgeError
from lr_style_mcp.imaging import _as_srgb, delta_e2000, srgb_to_lab

EVAL = ROOT / 'eval'
sys.path.insert(0, str(EVAL))
import make_refs


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def write(path, data):
    Path(path).write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def reference_path(pair):
    return ROOT / pair['reference']


def check(pairs):
    errors = []
    if not isinstance(pairs, list):
        return ['pairs must be a list']
    ids = set()
    counted = {'tune': 0, 'score': 0}
    tags = set()
    for index, pair in enumerate(pairs):
        if not isinstance(pair, dict):
            errors.append(f'entry {index + 1}: must be an object')
            continue
        label = str(pair.get('id', index + 1))
        required = {'id', 'reference', 'photo', 'split', 'tags', 'neutral_roi', 'brightness',
                    'excluded_from_score'}
        missing = required - pair.keys()
        if missing:
            errors.append(f'{label}: missing fields: {sorted(missing)}')
        if 'TODO' in json.dumps(pair, ensure_ascii=False):
            errors.append(f'{label}: TODO remains')
        ident = pair.get('id')
        if not isinstance(ident, str) or not ident or ident in ids or Path(ident).name != ident:
            errors.append(f'{label}: invalid or duplicate id')
        else:
            ids.add(ident)
        excluded = pair.get('excluded_from_score')
        if not isinstance(excluded, bool):
            errors.append(f'{label}: excluded_from_score must be boolean')
        split = pair.get('split')
        if not isinstance(split, str) or split not in counted:
            errors.append(f'{label}: invalid split')
        elif excluded is False:
            counted[split] += 1
        pair_tags = pair.get('tags')
        if (not isinstance(pair_tags, list) or
                any(not isinstance(t, str) or not t or 'TODO' in t for t in pair_tags)):
            errors.append(f'{label}: invalid tags')
            pair_tags = []
        if split == 'score' and excluded is False:
            tags.update(pair_tags)
        for field in ('reference', 'photo'):
            value = pair.get(field)
            if not isinstance(value, str) or not value or 'TODO' in value:
                errors.append(f'{label}: {field} is missing or TODO')
            elif field == 'reference' and not reference_path(pair).is_file():
                errors.append(f'{label}: reference file does not exist: {value}')
            elif field == 'photo' and (Path(value).name != value or '/' in value or '\\' in value):
                errors.append(f'{label}: photo must be a file name')
        if pair.get('brightness') not in ('keep', 'match'):
            errors.append(f'{label}: invalid brightness')
        if 'tuyet_rung' in pair_tags and pair.get('brightness') != 'keep':
            errors.append(f'{label}: tuyet_rung requires brightness=keep')
        roi = pair.get('neutral_roi')
        if roi is not None or 'nang_vang' in pair_tags:
            if not isinstance(roi, dict):
                errors.append(f'{label}: neutral_roi required for reference and photo')
            else:
                for side in ('reference', 'photo'):
                    box = roi.get(side)
                    if (not isinstance(box, list) or len(box) != 4 or
                        any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v)
                            or not 0 <= v <= 1 for v in box) or
                        not (box[0] < box[2] and box[1] < box[3])):
                        errors.append(f'{label}: invalid neutral_roi {side}')
    if counted != {'tune': 5, 'score': 5}:
        errors.append(f'expected 5 tune and 5 score pairs; got {counted}')
    if (len(pairs) != 11 or
            sum(p.get('excluded_from_score') is True for p in pairs if isinstance(p, dict)) != 1):
        errors.append('expected 10 scored/tune pairs and one excluded pair')
    for tag in ('nang_vang', 'tuyet_rung'):
        if tag not in tags:
            errors.append(f'missing score tag: {tag}')
    if any({'nang_vang', 'tuyet_rung'} <= set(p.get('tags', [])) for p in pairs
           if isinstance(p, dict) and isinstance(p.get('tags'), list)
           and all(isinstance(t, str) for t in p['tags'])):
        errors.append('nang_vang and tuyet_rung must be on two different pairs')
    return errors


def score_pairs(pairs):
    return [p for p in pairs if p['split'] == 'score' and not p['excluded_from_score']]


async def capture(pair, method, root=EVAL):
    bridge = Bridge()
    try:
        photo = await bridge.call('get_selected_photo')
        if photo['file_name'].casefold() != pair['photo'].casefold():
            raise ValueError(f"selected photo is {photo['file_name']!r}, expected {pair['photo']!r}")
        report = None
        if method == 'new':
            info = await bridge.call('ping')
            found = session.latest(info['catalog_path'], photo['photo_id'])
            if not found or not found[1].get('report'):
                raise ValueError('no match_style session report for selected photo')
            report = found[1]['report']
        out = root / 'out'
        out.mkdir(parents=True, exist_ok=True)
        rendered = await bridge.call('render_preview', photo_id=photo['photo_id'], long_edge=1024,
                                     out_dir=str(out))
        source = Path(rendered['path'])
        target = out / f"{pair['id']}-{method}.jpg"
        if source.resolve() != target.resolve():
            shutil.move(str(source), target)
        if report is not None:
            write(out / f"{pair['id']}-new.json", report)
    finally:
        await bridge.close()


def blind(pairs, root=EVAL):
    out, dest, key_path = root / 'out', root / 'blind', root / 'blind-key.json'
    if key_path.exists() or dest.exists():
        raise ValueError('blind set already exists; preserve it until scoring is complete')
    entries = [(p, method, out / f"{p['id']}-{method}.jpg")
               for p in score_pairs(pairs) for method in ('old', 'new')]
    for pair, _, image in entries:
        if not image.is_file() or not reference_path(pair).is_file():
            raise ValueError(f'missing image or reference for {pair["id"]}: {image}')
    secrets.SystemRandom().shuffle(entries)
    scores = root / 'scores.json'
    if scores.exists():
        raise ValueError('scores.json already exists; preserve previous scoring')
    dest.mkdir(parents=True)
    key, sheet = {}, {}
    for pair, method, image in entries:
        name = secrets.token_hex(12) + '.jpg'
        shutil.copyfile(image, dest / name)
        key[name] = {'pair': pair['id'], 'method': method}
        sheet[name] = {'pair': pair['id'], 'pass': None}
    for pair in score_pairs(pairs):
        shutil.copyfile(reference_path(pair), dest / f"reference-{pair['id']}{reference_path(pair).suffix}")
    write(key_path, key)
    write(scores, {'blind': sheet, 'us3': {p['id']: None for p in score_pairs(pairs)},
                   'revert': {p['id']: None for p in score_pairs(pairs)},
                   'descriptions': {p['id']: 'TODO' for p in score_pairs(pairs)}})
    return scores


def rgb_image(path):
    with Image.open(path) as source:
        rgb, _ = _as_srgb(ImageOps.exif_transpose(source))
        return rgb.copy()



def ideal(pair, before_jpg):
    name = Path(pair['reference']).stem
    if not name.startswith('mau_') or name[4:] not in make_refs.LOOKS:
        raise ValueError(f'unknown reference look: {name}')
    image = np.asarray(rgb_image(before_jpg), dtype=np.float64) / 255
    return make_refs.look(image, **make_refs.LOOKS[name[4:]][1])


def ideal_delta(pair, before_jpg, result_jpg):
    before, result = rgb_image(before_jpg), rgb_image(result_jpg)
    if result.size != before.size:
        if any(abs(a - b) > 1 for a, b in zip(before.size, result.size)):
            raise ValueError('before and result image sizes differ by more than one pixel')
        result = result.resize(before.size, Image.Resampling.LANCZOS)
    answer = srgb_to_lab(ideal(pair, before_jpg))
    first = float(np.mean(delta_e2000(srgb_to_lab(np.asarray(before) / 255), answer)))
    last = float(np.mean(delta_e2000(srgb_to_lab(np.asarray(result) / 255), answer)))
    reduction = 100 * (first - last) / first if first > 1e-12 else 0.0
    return first, last, reduction


def roi_b(path, box):
    image = rgb_image(path)
    w, h = image.size
    x0, y0, x1, y1 = box
    region = image.crop((int(x0*w), int(y0*h), max(int(x0*w)+1, math.ceil(x1*w)),
                         max(int(y0*h)+1, math.ceil(y1*h))))
    return float(np.mean(srgb_to_lab(np.asarray(region, dtype=np.float32) / 255.0)[..., 2]))


def median_l(path):
    image = rgb_image(path)
    w, h = image.size
    luminance = np.empty((h, w), dtype=np.float32)
    for y in range(0, h, 256):
        bottom = min(y + 256, h)
        rgb = np.asarray(image.crop((0, y, w, bottom)), dtype=np.float32) / 255.0
        luminance[y:bottom] = srgb_to_lab(rgb)[..., 0]
    return float(np.median(luminance))


def report_distance(value):
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, dict):
        return math.sqrt(sum(float(v)**2 for v in value.values()))
    raise ValueError('missing report distance')


def summary(pairs, root=EVAL):
    scores, key = read(root / 'scores.json'), read(root / 'blind-key.json')
    selected = score_pairs(pairs)
    rows, elapsed, sliders, bounds, revert = [], [], [], [], []
    descriptions, ideal_reductions, missing = [], [], []
    verdicts = {'old': [], 'new': []}
    pair_verdicts = {}
    for name, entry in key.items():
        entry_score = scores['blind'].get(name, {})
        result = entry_score.get('pass') if isinstance(entry_score, dict) else None
        if (not isinstance(entry_score, dict) or entry_score.get('pair') != entry['pair']
                or type(result) is not bool):
            raise ValueError(f'blind verdict missing or not boolean: {name}')
        verdicts[entry['method']].append(result)
        pair_verdicts[(entry['pair'], entry['method'])] = result
    expected = {(p['id'], method) for p in selected for method in ('old', 'new')}
    if len(key) != 10 or {(v['pair'], v['method']) for v in key.values()} != expected:
        raise ValueError('blind key does not cover each score pair and method exactly once')
    us3 = []
    for pair in selected:
        ident = pair['id']
        report = read(root / 'out' / f'{ident}-new.json')
        before, after = report_distance(report['before']), report_distance(report['after'])
        reduction = 100 * (before - after) / before if before > 0 else 0
        reduction_text = f'{reduction:.1f}%' if before > 0 else 'n/a'
        paths = [root / 'out' / f'{ident}-{kind}.jpg' for kind in ('before', 'new')]
        if all(path.is_file() for path in paths):
            ideal_before, ideal_after, ideal_reduction = ideal_delta(pair, *paths)
            ideal_reductions.append(ideal_reduction)
            ideal_text = f'{ideal_before:.3f} | {ideal_after:.3f} | {ideal_reduction:.1f}%'
        else:
            missing.append(ident)
            ideal_text = 'missing | missing | missing'
        count, hits, seconds = len(report['changed']), report['bounds_hit'], report['elapsed']
        rv = scores['revert'].get(ident)
        description, right = scores['descriptions'].get(ident), scores['us3'].get(ident)
        if (type(right) is not bool or type(rv) is not bool
                or not isinstance(description, str) or description == 'TODO'):
            raise ValueError(f'{ident}: fill us3, revert and descriptions in scores.json')
        descriptions.extend([f'### {ident}', '', description, ''])
        us3.append(right); revert.append(rv); elapsed.append(seconds)
        sliders.append(count); bounds.append(len(hits))
        rows.append(f'| {ident} | {seconds:.2f} | {before:.3f} | {after:.3f} | {reduction_text} | '
                    f'{ideal_text} | {count} | {", ".join(hits) or "-"} | {rv} | {right} | '
                    f'{pair_verdicts[(ident, "old")]} | {pair_verdicts[(ident, "new")]} | '
                    f'{description.replace(chr(10), " ").replace("|", "/")} |')

    special = []
    for pair in selected:
        ident = pair['id']
        if 'nang_vang' in pair['tags'] and (root / 'out' / f'{ident}-new.jpg').is_file():
            ref = roi_b(reference_path(pair), pair['neutral_roi']['reference'])
            result = roi_b(root / 'out' / f'{ident}-new.jpg', pair['neutral_roi']['photo'])
            special.append((f'{ident} b* reference {ref:.2f}, result {result:.2f}, Δ {result-ref:.2f}',
                            abs(result-ref) <= 3))
        elif 'nang_vang' in pair['tags']:
            special.append((f'{ident} b* unavailable: missing new capture', False))
        if 'tuyet_rung' in pair['tags'] and all(
                (root / 'out' / f'{ident}-{kind}.jpg').is_file() for kind in ('before', 'new')):
            before = median_l(root / 'out' / f'{ident}-before.jpg')
            after = median_l(root / 'out' / f'{ident}-new.jpg')
            special.append((f'{ident} median L before {before:.2f}, after {after:.2f}, Δ {after-before:.2f}',
                            abs(after-before) <= 5))
        elif 'tuyet_rung' in pair['tags']:
            special.append((f'{ident} median L unavailable: missing before/new capture', False))
    old, new = sum(verdicts['old']), sum(verdicts['new'])
    criteria = [(f'Old blind pass rate: {old}/5', True), (f'US3: {sum(us3)}/5', sum(us3) >= 4),
                (f'New blind: {new}/5 and > old', new >= 4 and new > old)] + special + [
                ('≤25 sliders and zero bounds, 5/5', max(sliders) <= 25 and not any(bounds)),
                ((f'Mean ideal-ΔE reduction {np.mean(ideal_reductions):.1f}%, positive '
                  f'{sum(v > 0 for v in ideal_reductions)}/5' if len(ideal_reductions) == 5
                  else f'Mean ideal-ΔE reduction unavailable; missing captures: {", ".join(missing)}'),
                 len(ideal_reductions) == 5 and np.mean(ideal_reductions) >= 30 and
                 sum(v > 0 for v in ideal_reductions) >= 4),
                ('≤45 seconds, 5/5', max(elapsed) <= 45), ('Revert 100%, 5/5', all(revert))]
    text = ['<!-- phase10-summary:start -->', '', 'Codex only; Gemini is not used (D4).', '',
            '| Pair | Seconds | Distance before | Distance after | Reduction | Ideal ΔE before | Ideal ΔE after | '
            'Ideal reduction | Sliders | Bounds | Revert | '
            'US3 | Old | New | AI description |',
            '| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- | --- | --- | --- | --- |',
            *rows, '',
            '| Criterion | Result |', '| --- | --- |']
    text += [f'| {label} | {"PASS" if passed else "FAIL"} |' for label, passed in criteria]
    text += ['', '### Compare descriptions', '', *descriptions, '<!-- phase10-summary:end -->', '']
    path = root / 'results.md'
    previous = path.read_text(encoding='utf-8') if path.exists() else ''
    start_marker, end_marker = '<!-- phase10-summary:start -->', '<!-- phase10-summary:end -->'
    if start_marker in previous and end_marker in previous:
        start = previous.index(start_marker)
        end = previous.index(end_marker, start) + len(end_marker)
        previous = previous[:start] + '\n'.join(text).rstrip() + previous[end:]
    else:
        if '# Phase 10' not in previous:
            previous = previous.rstrip() + '\n\n# Phase 10\n'
        previous = previous.rstrip() + '\n\n' + '\n'.join(text)
    path.write_text(previous, encoding='utf-8')
    return criteria


async def draft(pairs, root=EVAL):
    from lr_style_mcp import server as app
    lines = []
    try:
        for pair in pairs:
            input(f"Select {pair['photo']} in Develop, then press Enter: ")
            photo = await app.selected()
            if photo['file_name'].casefold() != pair['photo'].casefold():
                raise ValueError(f"selected photo is {photo['file_name']!r}, expected {pair['photo']!r}")
            try:
                result = await app.style_compare(str(reference_path(pair)), restart=True,
                                                 brightness=pair['brightness'])
                if not isinstance(result, list):
                    raise ValueError(str(result))
                result = await app.style_draft()
                if 'error' in result:
                    raise ValueError(str(result))
                distance = result['zone_distance']
                lines.append(f"| {pair['id']} | {distance['before']:.3f} | {distance['after']:.3f} | "
                             f"{result['kept']} |")
                with (root / 'results.md').open('a', encoding='utf-8') as stream:
                    if len(lines) == 1:
                        stream.write('\n### draft\n\n| Pair | Before | After | Kept |\n|---|---:|---:|---|\n')
                    stream.write(lines[-1] + '\n')
            finally:
                reverted = await app.revert_last(confirm=True)
                if reverted.get('restored') != '100%':
                    raise ValueError(f'revert failed: {reverted}')
    finally:
        await app.bridge.close()


def ref_style_summary(root=EVAL, sessions=None):
    """Phase 22: per-pair table from the style sessions (rounds, minutes, chroma_de, skin, masks); no LR needed."""
    import hashlib
    pairs = read(root / 'ref_pairs.json')
    folder = Path(sessions) if sessions else session.directory()
    found = []
    for path in folder.glob('*.json'):
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        if data.get('style'):
            found.append(data)
    lines = ['', '### ref-style (phase 22)', '',
             '| cặp | split | vòng | phút | chroma_de mỗi vòng | hue da đầu→cuối | da đạt | slider | mask | góp ý | trạng thái |',
             '|---|---|---|---|---|---|---|---|---|---|---|']
    for pair in pairs:
        with open(pair['reference'], 'rb') as stream:
            sha = hashlib.file_digest(stream, 'sha1').hexdigest()
        runs = [d for d in found if d['style'].get('ref_sha1') == sha
                and d.get('file_name') == Path(pair['photo']).name]
        if not runs:
            lines.append(f"| {pair['id']} | {pair['split']} | chưa chạy | | | | | | | | |")
            continue
        data = max(runs, key=lambda d: d['style'].get('started_at', 0))
        style, rounds = data['style'], data['style'].get('rounds') or []
        minutes = (rounds[-1]['t'] - style['started_at']) / 60 if rounds else 0
        de = ' '.join(f"{r['chroma_de']['all']:.1f}" for r in rounds if isinstance(r.get('chroma_de'), dict))
        hues = [r.get('skin_hue') for r in rounds if r.get('skin_hue') is not None]
        hue = f'{hues[0]:.0f}→{hues[-1]:.0f}' if hues else '–'
        skin = '–' if not rounds or rounds[-1].get('skin_ok') is None else ('đạt' if rounds[-1]['skin_ok'] else 'KHÔNG')
        lines.append(f"| {pair['id']} | {pair['split']} | {len(rounds)} | {minutes:.1f} | {de} | {hue} | {skin} | "
                     f"{len(data.get('written_keys', []))} | {len(data.get('tool_masks', []))} | "
                     f"{'có' if style.get('stage', 1) > 1 else 'không'} | {data.get('status')} |")
    path = root / 'results.md'
    text = path.read_text(encoding='utf-8') if path.exists() else ''
    marker = '\n### ref-style (phase 22)\n'
    if marker in text:  # replace the previous table, keep whatever follows it
        head, rest = text.split(marker, 1)
        tail = rest.split('\n### ', 1)
        text = head.rstrip('\n') + ('\n### ' + tail[1] if len(tail) > 1 else '')
    path.write_text(text.rstrip('\n') + '\n' + '\n'.join(lines) + '\n', encoding='utf-8')
    return lines


def qc_replay(folder=None, root=EVAL):
    """Replay saved Lab arrays without Lightroom or changes to tuning thresholds."""
    folder = Path(folder) if folder is not None else ROOT / 'spike/out/lr-color/s7'
    root = Path(root)
    rows = []
    for path in sorted(folder.glob('*.npz')):
        with np.load(path, allow_pickle=False) as archive:
            start, final = archive['start_lab'], archive['final_lab']
            if start.shape != final.shape or start.ndim != 3 or start.shape[-1] != 3:
                raise ValueError(f'invalid Lab image shapes in {path.name}')
            if not np.isfinite(start).all() or not np.isfinite(final).all():
                raise ValueError(f'nonfinite Lab pixels in {path.name}')
            subject = archive['subject_alpha'] if 'subject_alpha' in archive else None
            masks = style.qc_masks(start, subject)
            measured = style.qc_flags(start, final, masks)
        rows.append({'pair': path.stem, 'skin_source': measured['skin_source'],
                     'qc_blocking': measured['blocking'], 'qc_advisory': measured['advisory'],
                     'skin': {key: measured['skin'][key] for key in ('start', 'now')}})
    lines = ['', '### Phase 25a — QC replay S7', '',
             '| cặp | nguồn da | L đầu→cuối | C đầu→cuối | h đầu→cuối | chặn | tham khảo |',
             '|---|---|---|---|---|---|---|']
    for row in rows:
        skin = row['skin']
        values = ([f"{skin['start'][key]:.2f}→{skin['now'][key]:.2f}" for key in ('L', 'C', 'h')]
                  if skin['start'] is not None else ['—'] * 3)
        lines.append(f"| {row['pair']} | {row['skin_source']} | " + ' | '.join(values)
                     + ' | ' + (', '.join(row['qc_blocking']) or '—')
                     + ' | ' + (', '.join(row['qc_advisory']) or '—') + ' |')
    if not rows:
        lines.append('| không có dữ liệu | — | — | — | — | — | — |')
    root.mkdir(parents=True, exist_ok=True)
    path = root / 'results.md'
    text = path.read_text(encoding='utf-8') if path.exists() else ''
    marker = '\n### Phase 25a — QC replay S7\n'
    if marker in text:
        head, rest = text.split(marker, 1)
        tail = rest.split('\n### ', 1)
        text = head.rstrip('\n') + ('\n### ' + tail[1] if len(tail) > 1 else '')
    path.write_text(text.rstrip('\n') + '\n' + '\n'.join(lines) + '\n', encoding='utf-8')
    return rows


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('check'); cap = sub.add_parser('capture')
    cap.add_argument('pair'); cap.add_argument('method', choices=('before', 'old', 'new'))
    sub.add_parser('blind'); sub.add_parser('summary'); sub.add_parser('draft')
    sub.add_parser('ref-style-summary')
    qc = sub.add_parser('qc-replay')
    qc.add_argument('--input-dir', type=Path, default=ROOT / 'spike/out/lr-color/s7')
    qc.add_argument('--output-dir', type=Path, default=EVAL)
    args = parser.parse_args()
    try:
        if args.command == 'qc-replay':
            print(json.dumps(qc_replay(args.input_dir, args.output_dir), ensure_ascii=False, indent=2))
            return 0
        if args.command == 'ref-style-summary':  # phase 22 pairs live in ref_pairs.json
            print('\n'.join(ref_style_summary()))
            return 0
        pairs = read(EVAL / 'pairs.json')
        errors = check(pairs)
        if errors:
            raise ValueError('\n'.join(errors))
        if args.command == 'capture':
            pair = next((p for p in pairs if p['id'] == args.pair), None)
            if pair is None:
                raise ValueError(f'unknown pair: {args.pair}')
            asyncio.run(capture(pair, args.method))
        elif args.command == 'draft':
            asyncio.run(draft(pairs))
        elif args.command == 'blind':
            print(f'Scoring sheet: {blind(pairs)}')
        elif args.command == 'summary':
            summary(pairs)
            print(f'Updated {EVAL / "results.md"}')
        else:
            print('pairs.json is valid')
    except (BridgeError, OSError, ValueError, KeyError, TypeError) as exc:
        print(f'Error: {exc}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
