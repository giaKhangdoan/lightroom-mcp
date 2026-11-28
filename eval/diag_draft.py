"""Real-LR diagnosis: which style_draft group (grading, curve, HSL) moves the render away from the target.

Run with the photo selected in Develop and LRSM_TEST_ALLOW_WRITES=1; reverts everything at the end.
"""
import asyncio
import json
import os
import sys
from pathlib import Path

import numpy as np

from lr_style_mcp import server as app, session, style, target
from lr_style_mcp.imaging import lab_to_srgb, load_image, srgb_to_lab

GROUPS = {
    'grading': {'SplitToningShadowSaturation': 8, 'SplitToningShadowHue': 40, 'ColorGradeMidtoneSat': 8,
                'ColorGradeMidtoneHue': 40, 'SplitToningHighlightSaturation': 3, 'SplitToningHighlightHue': 40},
    'curve': {'ToneCurvePV2012': [0, 3, 29, 31, 90, 83, 201, 210, 255, 255]},
    'hsl': {'SaturationAdjustmentRed': -8, 'SaturationAdjustmentOrange': -6, 'SaturationAdjustmentYellow': 5,
            'LuminanceAdjustmentYellow': 5, 'SaturationAdjustmentMagenta': -25, 'LuminanceAdjustmentMagenta': 4},
}


def report(name, lab, goal, alpha, goal_measure):
    def zone_measure(lab):
        lab = srgb_to_lab(lab_to_srgb(lab))
        weights = style.region_weights(alpha, lab.shape[:2])
        return style.zone_stats(lab[::2, ::2], {k: v[::2, ::2] for k, v in weights.items()}, 4)
    zones = zone_measure(lab)
    distance = app.style_differences({'zones': zones}, goal_measure)[1]
    de = target.chroma_delta_e(lab, goal, alpha)['all']
    q = np.percentile(lab[..., 0], [2, 25, 50, 75, 98]).round(1).tolist()
    ab = lab[..., 1:3].reshape(-1, 2).mean(0).round(2).tolist()
    print(f'{name:10s} zone={distance:.2f} chroma_de={de:.2f} L_q={q} mean_ab={ab}', flush=True)


async def main(reference):
    if os.environ.get('LRSM_TEST_ALLOW_WRITES') != '1':
        sys.exit('Set LRSM_TEST_ALLOW_WRITES=1')
    result = await app.style_compare(reference, restart=True)
    assert isinstance(result, list), result
    info = await app.bridge.call('ping')
    photo = await app.selected()
    path, data = session.latest_style_open(info['catalog_path'], photo['photo_id'])
    cur = np.load(path.with_suffix('.current.npy'))
    with np.load(path.with_suffix('.style.npz')) as archive:
        goal = archive['target']
    alpha = app.usable_regions(app.current_regions(data)['regions'], cur.shape[:2])
    weights = style.region_weights(alpha, goal.shape[:2])
    goal_measure = {'zones': style.zone_stats(srgb_to_lab(lab_to_srgb(goal))[::2, ::2],
                                              {k: v[::2, ::2] for k, v in weights.items()}, 4)}
    report('target', goal, goal, alpha, goal_measure)
    report('start', cur, goal, alpha, goal_measure)
    base = await app.bridge.call('get_settings', photo_id=photo['photo_id'])
    try:
        for name, values in [*GROUPS.items(), ('all', {k: v for g in GROUPS.values() for k, v in g.items()})]:
            previous = {k: base.get(k, app.bridge.keys['keys'][k]['default']) for k in values}
            await app.journaled_set(path, data, photo['photo_id'], values)
            render = await app.preview(photo)
            report(name, srgb_to_lab(load_image(render).rgb), goal, alpha, goal_measure)
            render.unlink(missing_ok=True)
            await app.journaled_set(path, data, photo['photo_id'], previous)
    finally:
        print('revert:', await app.revert_last(confirm=True), flush=True)
        await app.bridge.close()


if __name__ == '__main__':
    asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else str(Path(os.environ['LRSM_REF_DIR']) / '14.jpg')))
