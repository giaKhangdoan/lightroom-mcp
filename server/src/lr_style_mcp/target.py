from __future__ import annotations

import numpy as np
from scipy.ndimage import gaussian_filter, zoom

from .fingerprint import HSL_BANDS, _band_weights, _hue_degrees
from .imaging import _lab_to_srgb_unclipped, delta_e2000, lab_to_srgb, srgb_to_lab
from .style import MIN_AREA, MIN_PIXELS, ZONES, _skin, region_weights, zone_weights

STRENGTH = 1.0
BAND_CAP = 0.3
COV_REGULARIZATION = 4.0


def _sqrt(matrix, inverse=False):
    values, vectors = np.linalg.eigh(matrix)
    values = np.maximum(values, 1e-9)
    return (vectors * (1 / np.sqrt(values) if inverse else np.sqrt(values))) @ vectors.T


def _bands(lab):
    hue = _hue_degrees(lab_to_srgb(lab).reshape(-1, 3))
    return np.stack([_band_weights(hue, i) for i in range(len(HSL_BANDS))], axis=1)


def _stats(ab, weights, bands):
    weights = weights.ravel().astype(float)
    positive = weights > 0
    weights, ab, bands = weights[positive], ab[positive], bands[positive]
    total = weights.sum()
    if total < 1e-10:
        return np.zeros(2), np.eye(2) * COV_REGULARIZATION
    # shortcut: a 30% cap is infeasible with too few hue bands; stop when weights cannot improve.
    previous = 1.0
    for _ in range(20):
        shares = (bands * weights[:, None]).sum(axis=0)
        largest = float(shares.max() / total)
        if largest <= BAND_CAP + 1e-4 or previous - largest < 1e-5:
            break
        previous = largest
        factors = np.minimum(1, BAND_CAP * total / np.maximum(shares, 1e-10))
        weights *= bands @ factors
        total = weights.sum()
    mean = (ab * weights[:, None]).sum(axis=0) / total
    diff = ab - mean
    cov = (diff * weights[:, None]).T @ diff / total + np.eye(2) * COV_REGULARIZATION
    return mean, cov


def build_target(cur_lab, ref_lab, cur_regions, ref_regions, strength=STRENGTH, brightness="keep"):
    cur_lab, ref_lab = np.asarray(cur_lab), np.asarray(ref_lab)
    cr = region_weights(cur_regions, cur_lab.shape[:2])
    rr = region_weights(ref_regions, ref_lab.shape[:2])
    cz, rz = zone_weights(cur_lab[..., 0]), zone_weights(ref_lab[..., 0])
    cs = 2 if min(cur_lab.shape[:2]) >= 256 else 1
    rs = 2 if min(ref_lab.shape[:2]) >= 256 else 1
    cb, rb = _bands(cur_lab[::cs, ::cs]), _bands(ref_lab[::rs, ::rs])
    ca = cur_lab[..., 1:3].reshape(-1, 2)
    sampled_ca = cur_lab[::cs, ::cs, 1:3].reshape(-1, 2)
    ra = ref_lab[::rs, ::rs, 1:3].reshape(-1, 2)
    mapped = np.zeros_like(ca, dtype=float)
    skin = _skin(cur_lab).ravel()
    skipped, singular_values = [], {}
    all_ref = [_stats(ra, rz[::rs, ::rs, i], rb) for i in range(3)] if ref_regions is None else None
    for name, region in cr.items():
        for i, zone in enumerate(ZONES):
            weight = region * cz[..., i]
            if float(weight.sum()) < 1e-10:
                continue
            ref_weight = rr.get(name, np.zeros(ref_lab.shape[:2])) * rz[..., i]
            minimum = max(MIN_PIXELS, MIN_AREA * ref_lab.shape[0] * ref_lab.shape[1])
            if ref_regions is None:
                mr, rc = all_ref[i]
            elif ref_weight.sum() < minimum:
                skipped.append(f'{name}:{zone}')
                continue
            else:
                mr, rc = _stats(ra, ref_weight[::rs, ::rs], rb)
            mc, cc = _stats(sampled_ca, weight[::cs, ::cs], cb)
            delta = mr - mc
            length = np.linalg.norm(delta)
            if length > 25:
                delta *= 25 / length
            root, inv = _sqrt(cc), _sqrt(cc, inverse=True)
            matrix = inv @ _sqrt(root @ rc @ root) @ inv
            u, values, vt = np.linalg.svd(matrix)
            values = np.clip(values, .6, 1.5)
            matrix = (u * values) @ vt
            singular_values[f'{name}:{zone}'] = values.tolist()
            active = np.flatnonzero(weight.ravel() > 0)
            change = ca[active] - mc
            change = delta + change @ (matrix - np.eye(2)).T
            s = strength * (.6 if name == 'subject' else 1)
            scale = np.full(active.size, s, dtype=float)
            scale[skin[active]] = min(s, .3)
            scale *= np.clip(cur_lab[..., 0].ravel()[active] / 10, 0, 1)
            mapped[active] += change * (weight.ravel()[active] * scale)[:, None]
    new_ab = ca + mapped
    old_h = np.arctan2(ca[:, 1], ca[:, 0])
    new_h = np.arctan2(new_ab[:, 1], new_ab[:, 0])
    difference = (new_h - old_h + np.pi) % (2 * np.pi) - np.pi
    guarded_h = old_h + np.clip(difference, -np.radians(4), np.radians(4))
    c = np.hypot(new_ab[:, 0], new_ab[:, 1])
    new_ab[skin, 0] = c[skin] * np.cos(guarded_h[skin])
    new_ab[skin, 1] = c[skin] * np.sin(guarded_h[skin])
    target = np.array(cur_lab, copy=True)
    target[..., 1:3] = new_ab.reshape(cur_lab.shape[:2] + (2,))
    light_delta = np.zeros(cur_lab.shape[:2], dtype=float)
    quantiles = {}
    probs = np.linspace(0, 1, 101)
    cur_order = np.argsort(cur_lab[..., 0].ravel())
    ref_order = np.argsort(ref_lab[..., 0].ravel())

    def distribution(light, weights, order):
        values, w = light.ravel()[order], weights.ravel()[order]
        active = w > 0
        values, w = values[active], w[active]
        ranks = (np.cumsum(w) - .5 * w) / w.sum()
        return np.interp(probs, ranks, values)
    same_light = cur_lab.shape == ref_lab.shape and np.array_equal(cur_lab[..., 0], ref_lab[..., 0])
    for name, weight in cr.items():
        if weight.sum() < 1e-10:
            continue
        rw = rr.get(name, np.zeros(ref_lab.shape[:2]))
        if ref_regions is None:
            rw = np.ones(ref_lab.shape[:2])
        elif rw.sum() < max(MIN_PIXELS, MIN_AREA * ref_lab.shape[0] * ref_lab.shape[1]):
            continue
        before = distribution(cur_lab[..., 0], weight, cur_order)
        if same_light and np.array_equal(weight, rw):
            quantiles[name] = {'before': before[[2, 25, 50, 75, 98]].tolist()}
            continue
        reference = distribution(ref_lab[..., 0], rw, ref_order)
        mapped_l = np.interp(cur_lab[..., 0], before, reference)
        changed = cur_lab[..., 0] + .7 * (mapped_l - cur_lab[..., 0])
        median = distribution(changed, weight, cur_order)[50]  # the L mapping is monotone, so the order holds
        limit = 3 if brightness == 'keep' or name == 'subject' else float('inf')
        desired = np.clip(median, before[50] - limit, before[50] + limit)
        changed += desired - median
        light_delta += weight * (changed - cur_lab[..., 0])
        quantiles[name] = {'before': before[[2, 25, 50, 75, 98]].tolist()}
    target[..., 0] = np.clip(cur_lab[..., 0] + light_delta, 0, 100)
    target[..., 0].flat[skin] = np.clip(target[..., 0].flat[skin],
                                        cur_lab[..., 0].flat[skin] - 3, cur_lab[..., 0].flat[skin] + 3)
    target_order = np.argsort(target[..., 0].ravel())
    for name, values in quantiles.items():
        values['after'] = distribution(target[..., 0], cr[name], target_order)[[2, 25, 50, 75, 98]].tolist()
    raw = _lab_to_srgb_unclipped(target)
    candidates = np.any((raw < 0) | (raw > 1), axis=-1)
    clipped = np.zeros(candidates.shape, dtype=bool)
    if candidates.any():
        clipped[candidates] = delta_e2000(target[candidates],
                                          srgb_to_lab(np.clip(raw[candidates], 0, 1))) > 2
    return target, {'l_quantiles': quantiles,
                    'chroma_strength': {k: strength * (.6 if k == 'subject' else 1) for k in cr},
                    'clipped_pct': float(clipped.mean() * 100), 'skipped': skipped,
                    'singular_values': singular_values,
                    'skin_hue_before': float(np.degrees(old_h[skin]).mean() % 360) if skin.any() else None,
                    'skin_hue_after': (float(np.degrees(guarded_h[skin]).mean() % 360)
                                       if skin.any() else None)}


def chroma_delta_e(cur_lab, target_lab, regions):
    shape = cur_lab.shape[:2]
    scale = min(1, 128 / max(shape))
    def shrink(data):
        blurred = gaussian_filter(data, sigma=(1, 1, 0))
        return zoom(blurred, (scale, scale, 1), order=1)
    difference = delta_e2000(shrink(cur_lab), shrink(target_lab), chroma_only=True)
    weights = region_weights(regions, shape)
    result = {'all': float(difference.mean())}
    for name, weight in weights.items():
        w = zoom(gaussian_filter(weight.astype(float), 1), scale, order=1)
        result[name] = float((difference * w).sum() / w.sum()) if w.sum() else 0.0
    return result
