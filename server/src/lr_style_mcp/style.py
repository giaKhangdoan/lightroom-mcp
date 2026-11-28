from __future__ import annotations

import warnings

import numpy as np
from PIL import Image
from scipy.cluster.vq import kmeans2
from scipy.ndimage import binary_opening, distance_transform_edt, label, maximum_filter1d

from .fingerprint import HSL_BANDS, SKIN_CHROMA, SKIN_HUE, SKIN_LIGHTNESS, _band_weights, _hue_degrees
from .imaging import ImageData, LOW_CONFIDENCE_WARNING, delta_e2000, is_grayscale, srgb_to_lab

ZONES = ('shadow', 'mid', 'highlight')
MIN_AREA = 0.02
MIN_PIXELS = 2000
GAMUT_FLOOR = 6.0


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
