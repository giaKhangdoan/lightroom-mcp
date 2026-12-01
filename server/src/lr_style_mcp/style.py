from __future__ import annotations

import warnings

import numpy as np
from PIL import Image
from scipy.cluster.vq import kmeans2
from scipy.ndimage import (binary_erosion, binary_opening, center_of_mass, distance_transform_edt,
                           label, laplace, maximum_filter1d)

from .fingerprint import HSL_BANDS, SKIN_CHROMA, SKIN_HUE, SKIN_LIGHTNESS, _band_weights, _hue_degrees
from .imaging import ImageData, LOW_CONFIDENCE_WARNING, delta_e2000, is_grayscale, srgb_to_lab

ZONES = ('shadow', 'mid', 'highlight')
MIN_AREA = 0.02
MIN_PIXELS = 2000
GAMUT_FLOOR = 6.0

SKIN_YELLOW_HUE = 60.0
SKIN_PINK_HUE = 42.0
SKIN_RELATIVE_HUE = 3.0
SKIN_YELLOW_SHIFT = 6.0
SKIN_PALE_LIGHTNESS = 4.0
SKIN_PALE_CHROMA = .9
SKIN_DESATURATED_CHROMA = .8
SKIN_FLAT_CONTRAST = .85
SKIN_FLAT_RANGE = .8
SKIN_CLIP_LIGHTNESS = 97.0
SKIN_CLIP_INCREASE = .005
SKIN_SMOOTH_LIMIT = -30.0
SKIN_WARMTH_RANGE = (.1, .45)
QC_SCENE_SHIFT = 2.0
NEUTRAL_CAST_LIMIT = 6.0
SUBJECT_DARKER_L = 3.0
SUBJECT_CONTRAST_MIN = .85
QC_BLOCKING_FLAGS = frozenset(('skin_yellow', 'skin_pink', 'skin_pale', 'subject_offtone',
                               'subject_darker', 'skin_qc_unavailable'))


def zone_weights(lightness):
    lightness = np.asarray(lightness)
    flat = lightness.ravel()
    order = np.argsort(flat)
    ordered = flat[order]
    edges = np.r_[0, np.flatnonzero(ordered[1:] != ordered[:-1]) + 1, flat.size]
    ranks = np.empty(flat.size, dtype=float)
    ranks[order] = np.repeat((edges[:-1] + edges[1:]) / (2 * flat.size), np.diff(edges))
    ranks = ranks.reshape(lightness.shape)
    weights = np.maximum(0, 1 - np.abs(ranks[..., None] - np.array([1/6, 1/2, 5/6])) * 3)
    return weights / weights.sum(axis=-1, keepdims=True)


def region_weights(alpha, shape):
    if not alpha:
        return {'all': np.ones(shape, dtype=np.float32)}
    def fit(mask):
        mask = np.clip(np.asarray(mask, dtype=np.float32), 0, 1)
        if mask.shape == tuple(shape):
            return mask
        # LR's 512 px export and a downscaled 1024 px render can differ by a pixel (341 vs 342 rows).
        if mask.ndim != 2 or abs(mask.shape[0] / mask.shape[1] - shape[0] / shape[1]) > 0.02:
            raise ValueError('region masks must match image shape')
        resized = Image.fromarray(mask, mode='F').resize((shape[1], shape[0]), Image.BILINEAR)
        return np.clip(np.asarray(resized, dtype=np.float32), 0, 1)
    subject = fit(alpha.get('subject', np.zeros(shape)))
    sky = fit(alpha.get('sky', np.zeros(shape)))
    return {'subject': subject, 'sky': sky * (1 - subject), 'background': (1 - subject) * (1 - sky)}


def _skin(lab):
    c = np.hypot(lab[..., 1], lab[..., 2])
    h = np.degrees(np.arctan2(lab[..., 2], lab[..., 1])) % 360
    return ((c >= SKIN_CHROMA[0]) & (c <= SKIN_CHROMA[1]) &
            (lab[..., 0] >= SKIN_LIGHTNESS[0]) & (lab[..., 0] <= SKIN_LIGHTNESS[1]) &
            (h >= SKIN_HUE[0]) & (h <= SKIN_HUE[1]))


def qc_masks(start_lab, subject_alpha):
    """Freeze measurement pixels before edits can move them outside the skin detector."""
    start_lab = np.asarray(start_lab)
    shape = start_lab.shape[:2]
    candidates = _skin(start_lab)
    subject = None
    if subject_alpha is not None and np.asarray(subject_alpha).size:
        alpha = np.asarray(subject_alpha)
        if alpha.shape != shape:
            raise ValueError('subject alpha must match the image')
        if np.any(alpha > .5):
            subject = alpha > .5
    source = 'subject' if subject is not None else 'none'
    if subject is not None:
        skin = candidates & subject
    else:
        components, count = label(candidates)
        skin = np.zeros(shape, dtype=bool)
        if count:
            sizes = np.bincount(components.ravel())
            centres = center_of_mass(candidates, components, np.arange(1, count + 1))
            central = [i for i, (y, x) in enumerate(centres, 1)
                       if .2 * shape[0] <= y < .8 * shape[0] and .2 * shape[1] <= x < .8 * shape[1]]
            if central:
                skin = components == max(central, key=lambda i: sizes[i])
                source = 'fallback'
    skin = binary_erosion(skin, iterations=2)
    background = ~subject if subject is not None else ~skin
    chroma = np.hypot(start_lab[..., 1], start_lab[..., 2])
    return {'skin': skin if skin.any() else None, 'skin_source': source,
            'subject': subject, 'neutral': (chroma < 8) & (start_lab[..., 0] > 20)
            & (start_lab[..., 0] < 90) & ~candidates & background,
            'scene': (chroma < 15) & background & ~skin}


def _qc_stats(lab, mask, anchor=None):
    values = np.asarray(lab)[mask]
    if not np.isfinite(values).all():
        raise ValueError('QC pixels must be finite')
    medians = np.median(values, axis=0)
    hue = np.degrees(np.arctan2(values[:, 2], values[:, 1]))
    if anchor is None:
        hue %= 360
    else:
        hue = anchor + (hue - anchor + 180) % 360 - 180
    return {'L': float(medians[0]), 'a': float(medians[1]), 'b': float(medians[2]),
            'C': float(np.median(np.hypot(values[:, 1], values[:, 2]))), 'h': float(np.median(hue))}


def _skin_smoothing(settings, skin):
    if not settings:
        return False
    if any(settings.get(key, 0) < SKIN_SMOOTH_LIMIT for key in ('Texture', 'Clarity2012', 'Clarity')):
        return True
    for entry in settings.get('MaskGroupBasedCorrections') or []:
        if entry.get('CorrectionActive') is False or entry.get('CorrectionAmount', 1) == 0:
            continue
        params = entry.get('params') or {}
        texture = params.get('local_Texture', entry.get('Texture', entry.get('LocalTexture', 0) * 100))
        clarity = params.get('local_Clarity', entry.get('Clarity', entry.get('LocalClarity2012', 0) * 100))
        if min(texture, clarity) >= SKIN_SMOOTH_LIMIT:
            continue
        if entry.get('mask') is not None:
            mask = np.asarray(entry['mask'])
            if mask.shape != skin.shape:
                raise ValueError('smoothing mask must match skin pixels')
            if np.any((mask > .5) & skin):
                return True
            continue
        if entry.get('skin_overlap') is True or entry.get('kind') in ('subject', 'facial_skin', 'body_skin'):
            return True
        for part in entry.get('CorrectionMasks') or []:
            if (part.get('What') == 'Mask/Image' and not part.get('MaskInverted')
                    and part.get('MaskValue', 1) > 0 and part.get('MaskBlendMode', 0) == 0
                    and (part.get('MaskSubCategoryID') in (2, 3)
                         or ('MaskSubCategoryID' not in part and part.get('MaskSubType') == 1))):
                return True
    return False


def skin_flags(start, now, skin, settings=None, scene=None):
    if skin is None or not np.any(skin):
        return {'start': None, 'now': None, 'flags': []}
    skin = np.asarray(skin, dtype=bool)
    before = _qc_stats(start, skin)
    after = _qc_stats(now, skin, before['h'])
    dh, db = after['h'] - before['h'], after['b'] - before['b']
    before_l, after_l = np.asarray(start)[..., 0], np.asarray(now)[..., 0]
    contrast_before = float(np.mean(np.abs(laplace(before_l))[skin]))
    contrast_after = float(np.mean(np.abs(laplace(after_l))[skin]))
    contrast = contrast_after / contrast_before if contrast_before > 1e-9 else 1.0
    spread_before = float(np.diff(np.percentile(before_l[skin], [10, 90]))[0])
    spread_after = float(np.diff(np.percentile(after_l[skin], [10, 90]))[0])
    spread = spread_after / spread_before if spread_before > 1e-9 else 1.0
    clipped = float(np.mean(after_l[skin] > SKIN_CLIP_LIGHTNESS)
                    - np.mean(before_l[skin] > SKIN_CLIP_LIGHTNESS))
    checks = {'skin_yellow': after['h'] > SKIN_YELLOW_HUE and dh > SKIN_RELATIVE_HUE
              and (dh > SKIN_YELLOW_SHIFT or db > SKIN_YELLOW_SHIFT),
              'skin_pink': after['h'] < SKIN_PINK_HUE and dh < -SKIN_RELATIVE_HUE,
              'skin_pale': after['L'] - before['L'] > SKIN_PALE_LIGHTNESS
              and after['C'] < SKIN_PALE_CHROMA * before['C'],
              'skin_desaturated': after['C'] < SKIN_DESATURATED_CHROMA * before['C'],
              'skin_flat': contrast < SKIN_FLAT_CONTRAST or spread < SKIN_FLAT_RANGE,
              'skin_clipped': clipped > SKIN_CLIP_INCREASE,
              'skin_smooth': _skin_smoothing(settings, skin)}
    warmth = None
    if scene is not None and np.any(scene):
        scene_db = float(np.mean((np.asarray(now)[..., 2] - np.asarray(start)[..., 2])[scene]))
        if abs(scene_db) >= QC_SCENE_SHIFT:
            warmth = db / scene_db
            checks['skin_warmth'] = not SKIN_WARMTH_RANGE[0] <= warmth <= SKIN_WARMTH_RANGE[1]
    return {'start': before, 'now': after, 'flags': sorted(k for k, enabled in checks.items() if enabled),
            'contrast_ratio': contrast, 'range_ratio': spread, 'clipped_increase': clipped,
            'warmth_ratio': warmth}


def _qc_shift(start, now, mask):
    if mask is None or not np.any(mask):
        return np.zeros(2)
    count = float(np.count_nonzero(mask))
    delta = np.array([(np.sum(now[..., i], where=mask, dtype=float)
                       - np.sum(start[..., i], where=mask, dtype=float)) / count for i in (1, 2)])
    if not np.isfinite(delta).all():
        raise ValueError('QC pixels must be finite')
    return delta


def neutral_cast(start, now, neutral, exclude=None):
    mask = np.asarray(neutral, dtype=bool)
    if exclude is not None:
        mask = mask & ~np.asarray(exclude, dtype=bool)
    delta = _qc_shift(start, now, mask)
    magnitude = float(np.linalg.norm(delta))
    return {'delta_ab': delta.tolist(), 'magnitude': magnitude, 'flag': magnitude > NEUTRAL_CAST_LIMIT}


def subject_offtone(start, now, subject, scene):
    subject = np.asarray(subject) > .5 if subject is not None else None
    delta_subject, delta_scene = _qc_shift(start, now, subject), _qc_shift(start, now, scene)
    dot = float(delta_subject @ delta_scene)
    return {'subject_delta': delta_subject.tolist(), 'scene_delta': delta_scene.tolist(), 'dot': dot,
            'flag': dot < 0 and float(np.linalg.norm(delta_scene)) >= QC_SCENE_SHIFT}


def subject_qc(start, now, subject_alpha):
    if subject_alpha is None or not np.any(np.asarray(subject_alpha) > .5):
        return None
    mask = np.asarray(subject_alpha) > .5
    shift = float(np.median(now[..., 0][mask]) - np.median(start[..., 0][mask]))
    before = float(np.mean(np.abs(laplace(start[..., 0]))[mask]))
    after = float(np.mean(np.abs(laplace(now[..., 0]))[mask]))
    ratio = after / before if before > 1e-9 else 1.0
    return {'median_l_shift': round(shift, 2), 'local_contrast_ratio': round(ratio, 3),
            'darker': shift < -SUBJECT_DARKER_L, 'softer': ratio < SUBJECT_CONTRAST_MIN}


def qc_flags(start, now, masks, settings=None):
    skin = skin_flags(start, now, masks['skin'], settings, masks['scene'])
    neutral = neutral_cast(start, now, masks['neutral'])
    offtone = subject_offtone(start, now, masks['subject'], masks['scene'])
    subject = subject_qc(start, now, masks['subject'])
    flags = set(skin['flags'])
    if masks['skin'] is None or masks['skin_source'] == 'fallback':
        flags.add('skin_qc_unavailable')
    if neutral['flag']:
        flags.add('neutral_cast')
    if offtone['flag']:
        flags.add('subject_offtone')
    if subject and subject['darker']:
        flags.add('subject_darker')
    if subject and subject['softer']:
        flags.add('subject_softer')
    return {'skin': skin, 'skin_source': masks['skin_source'], 'neutral_cast': neutral,
            'subject_offtone': offtone, 'subject': subject,
            'blocking': sorted(flags & QC_BLOCKING_FLAGS), 'advisory': sorted(flags - QC_BLOCKING_FLAGS)}


def zone_stats(lab, regions, pixel_scale=1):
    lab = np.asarray(lab)
    zones = zone_weights(lab[..., 0])
    ab = lab[..., 1:3].reshape(-1, 2)
    chroma = np.hypot(ab[:, 0], ab[:, 1])
    lightness = lab[..., 0].ravel()
    n = lightness.size

    c_order = np.argsort(chroma)
    l_order = np.argsort(lightness)
    sorted_c, sorted_l = chroma[c_order], lightness[l_order]
    sorted_ab = ab[c_order]

    def stats(weight):
        w = weight.ravel()
        total = float(w.sum())
        if total <= 1e-10:
            return {'area_pct': 0.0, 'mean_ab': [0.0, 0.0], 'low_chroma_ab': [0.0, 0.0],
                    'chroma_median': 0.0, 'chroma_p90': 0.0, 'valid': False,
                    'lightness': {'median': 0.0, 'p5': 0.0, 'p95': 0.0}}
        cw = w[c_order]
        cactive = cw > 0
        cw = cw[cactive]
        active_c, active_ab = sorted_c[cactive], sorted_ab[cactive]
        cumulative = np.cumsum(cw)
        low_weights = np.minimum(cw, np.maximum(0, total * .15 - (cumulative - cw)))
        lw = w[l_order]
        lactive = lw > 0
        lcumulative = np.cumsum(lw[lactive])
        def quantile(values, cumulative_weights, q):
            return float(values[min(np.searchsorted(cumulative_weights, q * total), len(values) - 1)])
        return {'area_pct': total / n * 100, 'mean_ab': [float(np.sum(ab[:, i] * w) / total) for i in range(2)],
                'low_chroma_ab': [float(np.sum(active_ab[:, i] * low_weights) / low_weights.sum()) for i in range(2)],
                'chroma_median': quantile(active_c, cumulative, .5),
                'chroma_p90': quantile(active_c, cumulative, .9),
                'valid': bool(total * pixel_scale >= MIN_PIXELS and total >= MIN_AREA * n),
                'lightness': {'median': quantile(sorted_l[lactive], lcumulative, .5),
                              'p5': quantile(sorted_l[lactive], lcumulative, .05),
                              'p95': quantile(sorted_l[lactive], lcumulative, .95)}}

    result = {}
    for name, region in regions.items():
        cells = {z: stats(region * zones[..., i]) for i, z in enumerate(ZONES)}
        result[name] = {'overall': stats(region), 'zones': cells,
                        'split': (np.array(cells['highlight']['low_chroma_ab']) -
                                  cells['shadow']['low_chroma_ab']).tolist()}
    return result


def palette(lab, rgb, regions, k=8):
    n = lab.shape[0] * lab.shape[1]
    indices = np.linspace(0, n - 1, min(n, 20000), dtype=int)
    samples = lab.reshape(-1, 3)[indices].astype(float)
    unique = np.unique(samples, axis=0)
    k = min(k, len(unique))
    with warnings.catch_warnings():
        warnings.simplefilter('ignore', UserWarning)
        centres, labels = kmeans2(samples, k, minit='++', rng=np.random.default_rng(0))
    groups = []
    for i in np.argsort(-np.bincount(labels, minlength=k)):
        mask = labels == i
        if not mask.any():
            continue
        match = next ( (g for g in groups if delta_e2000(centres[i], g['centre']) < 5), None)
        if match is None:
            groups.append({'centre': centres[i].copy(), 'mask': mask})
        else:
            count, added = match['mask'].sum(), mask.sum()
            match['centre'] = (match['centre'] * count + centres[i] * added) / (count + added)
            match['mask'] |= mask
    flat_rgb = rgb.reshape(-1, 3)[indices]
    hues = _hue_degrees(flat_rgb)
    output = []
    for group in groups:
        centre, mask = group['centre'], group['mask']
        band = np.argmax([_band_weights(hues[mask], i).sum() for i in range(len(HSL_BANDS))])
        output.append({'lab': centre.tolist(), 'lch': [float(centre[0]), float(np.hypot(*centre[1:])),
                       float(np.degrees(np.arctan2(centre[2], centre[1])) % 360)],
                       'area_pct': float(mask.mean() * 100),
                       'regions': {name: float(np.mean(value.ravel()[indices][mask]) * 100)
                                   for name, value in regions.items()}, 'band': HSL_BANDS[band][0]})
    return sorted(output, key=lambda item: -item['area_pct'])


def gamut(lab):
    chroma = np.hypot(lab[..., 1], lab[..., 2]).ravel()
    hue = np.degrees(np.arctan2(lab[..., 2], lab[..., 1])).ravel() % 360
    sectors = (hue / 15).astype(int) % 24
    result = np.full(24, GAMUT_FLOOR)
    for i in range(24):
        values = chroma[sectors == i]
        if len(values) >= .005 * chroma.size:
            result[i] = max(GAMUT_FLOOR, float(np.percentile(values, 95)))
    return maximum_filter1d(result, size=3, mode='wrap').tolist()


def out_of_gamut(lab, rgb, regions, envelope):
    c = np.hypot(lab[..., 1], lab[..., 2])
    sectors = ((np.degrees(np.arctan2(lab[..., 2], lab[..., 1])) % 360) / 15).astype(int) % 24
    excess = c - np.asarray(envelope)[sectors] - 4
    objects, count = label(binary_opening(excess > 0, structure=np.ones((3, 3))))
    sizes = np.bincount(objects.ravel())
    good = sizes >= .005 * c.size
    good[0] = False
    mask = good[objects]
    hue = _hue_degrees(rgb.reshape(-1, 3)).reshape(c.shape)
    bands = np.stack([_band_weights(hue, i) for i in range(len(HSL_BANDS))], axis=-1).argmax(axis=-1)
    skin = _skin(lab)
    rows = []
    yy, xx = np.indices(c.shape)
    for index, (band, _) in enumerate(HSL_BANDS):
        for name, region in regions.items():
            w = region * mask * (bands == index)
            total = float(w.sum())
            if total <= 0:
                continue
            rows.append({'band': band, 'region': name, 'area_pct': total / c.size * 100,
                         'mean_excess_C': float((excess * w).sum() / total),
                         'max_C': float(c[w > 0].max()),
                         'centroid_xy': [float((xx*w).sum()/total), float((yy*w).sum()/total)],
                         'skin_overlap_pct': float((w * skin).sum() / total * 100)})
    return sorted(rows, key=lambda row: -row['area_pct'] * row['mean_excess_C'])[:6]


def region_alpha(base_rgb, masked_rgb):
    base = srgb_to_lab(base_rgb)[..., 0]
    d = np.maximum(0, base - srgb_to_lab(masked_rgb)[..., 0] - 1.0)
    known = base >= 3
    global_p95 = np.percentile(d[known], 95) if known.any() else 0
    alpha = np.zeros_like(base)
    bins = np.minimum((base / 10).astype(int), 9)
    for i in range(10):
        mask = (bins == i) & known
        p95 = np.percentile(d[mask], 95) if mask.sum() >= 100 else global_p95
        alpha[mask] = np.clip(d[mask] / max(p95, 1.0), 0, 1)
    dark = base < 3
    if dark.any() and not dark.all():
        indices = distance_transform_edt(dark, return_distances=False, return_indices=True)
        alpha[dark] = alpha[tuple(indices[:, dark])]
    return alpha, {'area': float(alpha.mean()),
                   'ambiguous_pct': float(((alpha >= .2) & (alpha <= .8)).mean() * 100),
                   'filled_pct': float(dark.mean()*100)}


def measure(image, regions=None):
    rgb = np.asarray(image.rgb if isinstance(image, ImageData) else image)
    lab = srgb_to_lab(rgb)
    weights = region_weights(regions, lab.shape[:2])
    skin = _skin(lab)
    subject = weights.get('subject', weights.get('all', np.zeros(lab.shape[:2])))
    skin_weight = skin * subject
    hue = np.degrees(np.arctan2(lab[..., 2], lab[..., 1])) % 360
    total = float(skin_weight.sum())
    step = 2 if min(rgb.shape[:2]) >= 256 else 1
    sampled_regions = {name: value[::step, ::step] for name, value in weights.items()}
    sampled_lab, sampled_rgb = lab[::step, ::step], rgb[::step, ::step]
    return {'zones': zone_stats(sampled_lab, sampled_regions, step * step),
            'palette': palette(sampled_lab, sampled_rgb, sampled_regions), 'gamut': gamut(sampled_lab),
            'grayscale': is_grayscale(lab),
            'low_confidence': (LOW_CONFIDENCE_WARNING in image.warnings if isinstance(image, ImageData)
                               else max(rgb.shape[:2]) < 256),
            'skin': {'hue': float((hue * skin_weight).sum() / total) if total else None,
                     'share': total / max(float(subject.sum()), 1e-10)}}
