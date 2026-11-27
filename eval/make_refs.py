"""Build graded reference images for the phase-10 eval from the user's own photos."""
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps

SRC = Path('D:/ảnh chỉnh')
OUT = Path('E:/lr-test/eval/mau')


def lin(x):
    return np.where(x <= 0.04045, x / 12.92, ((x + 0.055) / 1.055) ** 2.4)


def srgb(x):
    x = np.clip(x, 0, 1)
    return np.where(x <= 0.0031308, x * 12.92, 1.055 * x ** (1 / 2.4) - 0.055)


def luma(x):
    return x @ np.array([0.2126, 0.7152, 0.0722])


def look(img, ev=0.0, contrast=0.0, sat=1.0, fade=0.0, shadow=(0, 0, 0), high=(0, 0, 0), mid=(0, 0, 0),
         gamma=1.0):
    x = srgb(lin(img) * 2 ** ev)
    x = x ** gamma
    x = x + contrast * (x - 0.5) * (1 - np.abs(2 * x - 1))     # gentle S-curve
    y = luma(x)[..., None]
    x = y + (x - y) * sat
    w_s, w_h = (1 - y) ** 2, y ** 2
    w_m = 1 - w_s - w_h
    x = x + w_s * np.array(shadow) + w_h * np.array(high) + w_m * np.array(mid)
    x = fade + x * (1 - fade)
    return np.clip(x, 0, 1)


LOOKS = {   # name: (source photo, look kwargs)
    'golden':     ('9.jpg',        dict(ev=.15, contrast=.25, sat=1.0, shadow=(.11, .055, -.08),
                                        mid=(.025, .012, -.02), high=(0, 0, 0))),
    'highkey':    ('8.jpg',        dict(ev=1.9, contrast=-.25, sat=.7, fade=.06, high=(-.01, 0, .02),
                                        mid=(-.02, 0, .03))),
    'tealorange': ('IMG_0027.png', dict(contrast=.3, sat=1.05, shadow=(-.05, .02, .06), high=(.04, .01, -.03))),
    'coolblue':   ('10.jpg',       dict(ev=.2, contrast=.15, sat=.85, shadow=(-.05, 0, .08), mid=(-.045, .0, .06))),
    'warmfilm':   ('5.jpg',        dict(ev=.25, contrast=.1, sat=.9, fade=.08, shadow=(.045, .045, -.03),
                                        high=(.06, .03, -.045))),
    'magenta':    ('6.jpg',        dict(ev=.2, contrast=.1, sat=.95, fade=.05, shadow=(.06, -.03, .06),
                                        mid=(.045, -.025, .03))),
    'muted':      ('IMG_0386.png', dict(ev=.6, contrast=.2, sat=.55, fade=.04, mid=(.01, .01, -.01))),
    'portra':     ('IMG_9891.png', dict(ev=1.0, contrast=-.1, sat=.95, mid=(.035, .01, -.025),
                                        shadow=(.02, 0, -.01))),
    'moodygreen': ('IMG_9841.png',        dict(ev=.1, contrast=.3, sat=.8, shadow=(-.03, .03, .0), mid=(-.02, .02, -.01))),
    'pastel':     ('16.jpg',       dict(ev=.7, contrast=-.3, sat=.75, fade=.1, high=(.02, -.005, .03))),
    'beige':      ('IMG_6208.png', dict(ev=.1, contrast=.05, sat=1.0, mid=(.025, .015, -.01))),
}

if __name__ == '__main__':
    Image.MAX_IMAGE_PIXELS = None
    OUT.mkdir(parents=True, exist_ok=True)
    for name, (src, kwargs) in LOOKS.items():
        im = Image.open(SRC / src)
        im.draft('RGB', (2400, 2400))
        im = ImageOps.exif_transpose(im).convert('RGB')
        im.thumbnail((2048, 2048), Image.LANCZOS)
        x = look(np.asarray(im, dtype=np.float64) / 255, **kwargs)
        Image.fromarray((x * 255 + .5).astype(np.uint8)).save(OUT / f'mau_{name}.jpg', quality=93)
        print(name, src)
