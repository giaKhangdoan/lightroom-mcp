"""Phase 11 reference-style probes; use only a disposable Lightroom catalog."""

import hashlib
import os
import shutil
from pathlib import Path

import numpy as np
from PIL import Image
from scipy.ndimage import distance_transform_edt

from run_spike import ask, diff, lab, result, summary

PARAMS = ['local_Hue', 'local_ToningHue', 'local_ToningSaturation', 'local_Whites',
          'local_Blacks', 'local_Texture', 'local_Amount', 'local_RefineSaturation']


def references(directory):
    path = Path(directory)
    files = sorted(p for p in path.iterdir() if p.is_file() and p.suffix.lower() in ('.jpg', '.jpeg'))
    if not files:
        raise ValueError('Không tìm thấy ảnh JPEG trong --refs')
    return files


def copy_reference(source, out):
    data = source.read_bytes()
    name = hashlib.sha1(data).hexdigest() + '.jpg'
    directory = Path(os.environ['LOCALAPPDATA']) / 'lr-style-mcp' / 'refs'
    directory.mkdir(parents=True, exist_ok=True)
    destination = (directory / name).resolve()
    if destination.exists() and destination.read_bytes() != data:
        raise ValueError('Bản sao hash đã tồn tại nhưng có nội dung khác')
    if not destination.exists():
        destination.write_bytes(data)
    return destination


def alpha_map(baseline, dark):
    base, edited = lab(baseline)[..., 0], lab(dark)[..., 0]
    if base.shape != edited.shape:
        raise ValueError('Hai ảnh render không cùng kích thước')
    delta = np.maximum(base - edited, 0)
    known = base >= 3
    alpha = np.zeros_like(base)
    global_p95 = np.percentile(delta[known], 95) if known.any() else 0
    for index in range(10):
        zone = known & (base >= index * 10) & (base < (index + 1) * 10 if index < 9 else base <= 100)
        if not zone.any():
            continue
        scale = np.percentile(delta[zone], 95) if zone.sum() >= 100 else global_p95
        if scale > 1e-9:
            alpha[zone] = np.clip(delta[zone] / scale, 0, 1)
    if known.any() and not known.all():
        nearest = distance_transform_edt(~known, return_distances=False, return_indices=True)
        alpha[~known] = alpha[tuple(nearest[:, ~known])]
    return alpha, {'area': float(alpha.mean()), 'ambiguous': float(((alpha >= .2) & (alpha <= .8)).mean()),
                   'filled': float((~known).mean())}


def run(bridge, args, out):
    info = result(bridge, 'ping')
    import run_spike
    run_spike.CATALOG_PATH = info['catalog_path']
    data = {'experiment': args.experiment, 'catalog_path': info['catalog_path'], 'ping': info}
    if args.experiment == 'r1':
        selected = result(bridge, 'get_selected_photo')
        photo = selected['photo_id']
        before = result(bridge, 'get_settings', photo_id=photo)
        data['probe'] = result(bridge, 'probe_subject', photo_id=photo, params=PARAMS)
        if data['probe'].get('cleaned') is False or data['probe'].get('cleanup_error'):
            print(f"!!! D?N MASK TH? C?NG: {selected.get('file_name')} mask {data['probe'].get('mask_id')} !!!")
        for item in data['probe'].get('values', {}).values():
            numeric = sorted({row['actual'] for row in item['readbacks']
                              if isinstance(row.get('actual'), (int, float))})
            item['observed_step'] = min((b - a for a, b in zip(numeric, numeric[1:]) if b > a), default=None)
            for row in item['readbacks']:
                row['stored_diff'] = diff(item['original_corrections'], row.get('corrections') or [])
        after = result(bridge, 'get_settings', photo_id=photo)
        data['cleanup_diff'] = diff(before, after)
        data['panel'] = ask('Ghi nhận xét panel Masking (hoặc không quan sát được)')
    elif args.experiment == 'r2':
        source = references(args.refs)[0]
        (out / 'refs').mkdir(parents=True, exist_ok=True)
        original = out / 'refs' / ('source-' + source.name)
        shutil.copyfile(source, original)
        copy = copy_reference(original, out)
        if args.guard:
            data['reply'] = bridge.call('ref_import', path=str(copy))
            data['catalog_count'] = ask('Ghi số ảnh catalog trước và sau')
        else:
            data['before'] = result(bridge, 'selection_state')
            data['first'] = result(bridge, 'ref_import', path=str(copy))
            data['second'] = result(bridge, 'ref_import', path=str(copy))
            renamed = out / 'refs' / ('renamed-' + source.name)
            original.replace(renamed)
            data['renamed'] = result(bridge, 'ref_import', path=str(copy_reference(renamed, out)))
            data['after'] = result(bridge, 'selection_state')
            data['xmp'] = copy.with_suffix('.xmp').exists()
            data['observations'] = ask('Ghi collection, Previous Import, hộp thoại và số ảnh catalog')
    elif args.experiment == 'r3':
        if args.resume:
            data['restore'] = result(bridge, 'selection_restore')
            data['after'] = result(bridge, 'selection_state')
            return data
        copy = copy_reference(references(args.refs)[0], out)
        photo = result(bridge, 'ref_import', path=str(copy))['photo_id']
        data['before'] = result(bridge, 'selection_state')
        data['samples'] = []
        for _ in range(1 if args.kill or args.click else 10):
            if args.kill:
                selected = result(bridge, 'select_photo', photo_id=photo)
                data['selection'] = selected
                data['instruction'] = 'Ghi ảnh đang chọn; chạy r3 --resume để khôi phục.'
                return data
            selected = None
            try:
                selected = result(bridge, 'select_photo', photo_id=photo)
                if args.click and selected.get('selected'):
                    data['click'] = ask('Bấm một ảnh khác trong Lightroom và ghi ảnh đã bấm')
            finally:
                restored = (selected if selected is not None and not selected.get('selected')
                            else result(bridge, 'selection_restore'))
            data['samples'].append({'selection': selected, 'restore': restored,
                                    'after': result(bridge, 'selection_state')})
            matches = data['samples'][-1]['after'] == data['before']
            data['samples'][-1]['selection_matches'] = matches
            if not selected.get('selected') or not restored.get('restored') or not matches:
                break
        if data['samples'] and all('restore' in item for item in data['samples']):
            data['selection_timing'] = summary([item['selection']['ms'] for item in data['samples']])
            data['restore_timing'] = summary([item['restore']['ms'] for item in data['samples']])
            data['total_timing'] = summary([item['selection']['ms'] + item['restore']['ms']
                                            for item in data['samples']])
            data['restored_count'] = sum(item['selection_matches'] for item in data['samples'])
    elif args.experiment == 'r4':
        user = result(bridge, 'get_selected_photo')
        photos = [(user['photo_id'], user['file_name'], False)]
        for source in references(args.refs):
            copy = copy_reference(source, out)
            photos.append((result(bridge, 'ref_import', path=str(copy))['photo_id'], source.name, True))
        directory = (out / 'r4').resolve()
        directory.mkdir(parents=True, exist_ok=True)
        data['photos'] = []
        for photo, name, reference in photos:
            item = {'photo_id': photo, 'name': name, 'reference': reference, 'regions': []}
            data['photos'].append(item)
            for kind in ('subject', 'sky'):
                region = result(bridge, 'region_probe', photo_id=photo, reference=reference,
                                kind=kind, out_dir=str(directory))
                if region.get('baseline') and region.get('dark'):
                    alpha, measurements = alpha_map(region['baseline']['path'], region['dark']['path'])
                    path = directory / f'{Path(name).stem}-{photo}-{kind}.png'
                    Image.fromarray(np.uint8(np.round(alpha * 255))).save(path)
                    region.update(alpha_path=str(path), **measurements)
                if region.get('before') is not None and region.get('after') is not None:
                    region['settings_diff'] = diff(region['before'], region['after'])
                item['regions'].append(region)
                if region.get('cleaned') is False or region.get('cleanup_error'):
                    print(f"!!! D?N MASK TH? C?NG: {name} mask {region.get('mask_id')} !!!")
                if not region.get('restored') or region.get('cleaned') is False or region.get('cleanup_error'):
                    return data
            item['total_ms'] = sum(region.get('timings', {}).get('total_ms', 0) for region in item['regions'])
            item['history'] = ask(f'Ghi số bước History và hộp thoại cho {name} (hoặc không đếm)')
    return data
