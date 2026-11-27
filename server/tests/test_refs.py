import asyncio
import os
import shutil
import struct
import time
import unicodedata
from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image, ImageCms

from lr_style_mcp import imaging, refs, server as app
from lr_style_mcp.bridge import Bridge, BridgeError


def run(coro):
    return asyncio.run(coro)


def display_p3_profile():
    # Display P3 uses the sRGB transfer curve with these D50-adapted primary coordinates.
    data = bytearray(ImageCms.ImageCmsProfile(ImageCms.createProfile('sRGB')).tobytes())
    primaries = {b'rXYZ': (.5151, .2412, -.00105), b'gXYZ': (.29198, .69224, .04188),
                 b'bXYZ': (.1571, .06658, .78438)}
    for index in range(struct.unpack_from('>I', data, 128)[0]):
        tag, offset, _ = struct.unpack_from('>4sII', data, 132 + index * 12)
        if tag in primaries:
            struct.pack_into('>iii', data, offset + 8, *(round(x * 65536) for x in primaries[tag]))
    return bytes(data)


def test_copy_reuse_and_guard(backend, monkeypatch, tmp_path):
    async def check():
        monkeypatch.setattr(app, 'bridge', Bridge(backend.path))
        source = tmp_path / 'ảnh.png'
        profile = display_p3_profile()
        exif = Image.Exif()
        exif[274] = 6
        pixel = (190, 90, 50)
        Image.new('RGB', (700, 300), pixel).save(source, icc_profile=profile, exif=exif)
        renamed = tmp_path / 'đổi tên.png'
        shutil.copyfile(source, renamed)
        first, photo = await app.ensure_reference(source)
        second, again = await app.ensure_reference(renamed)
        assert (first, photo) == (second, again)
        assert len(backend.references) == len(backend.ref_collection) == 1
        assert len(list(refs.refs_dir().glob('*.jpg'))) == 1
        with Image.open(refs.refs_dir() / (first + '.jpg')) as result:
            assert result.format == 'JPEG' and result.size == (300, 700) and 274 not in result.getexif()
            expected = ImageCms.profileToProfile(Image.new('RGB', (1, 1), pixel),
                                                 ImageCms.ImageCmsProfile(BytesIO(profile)),
                                                 ImageCms.createProfile('sRGB'),
                                                 outputMode='RGB').getpixel((0, 0))
            assert expected != pixel
            assert all(abs(a - b) <= 2 for a, b in zip(result.getpixel((0, 0)), expected))
        imports = [args for cmd, args in backend.commands if cmd == 'ref_import']
        result = await app.bridge.call('ref_import', **imports[-1])
        assert result['reused']
        backend.ref_collection.clear()
        await app.ensure_reference(source)
        assert backend.ref_collection == {photo}
        backend.catalog_not_allowed = True
        other = tmp_path / 'other.png'
        Image.new('RGB', (3, 4)).save(other)
        with pytest.raises(BridgeError, match='CATALOG_NOT_ALLOWED'):
            await app.ensure_reference(other)
        assert len(backend.references) == len(backend.ref_collection) == 1
        with pytest.raises(BridgeError) as exc:
            backend.catalog_not_allowed = False
            await app.bridge.call('ref_import', path=str(source), refs_dir=str(refs.refs_dir()))
        assert exc.value.code == 'INVALID_ARGUMENT'
        await app.bridge.close()
    run(check())


def test_reference_paths_and_write_guard(backend, monkeypatch):
    async def check():
        monkeypatch.setattr(app, 'bridge', Bridge(backend.path))
        path = refs.refs_dir() / ('a' * 40 + '.jpg')
        assert refs.is_reference(str(path).upper().replace('\\', '/'))
        assert not refs.is_reference(None) and not refs.is_reference('')
        assert not refs.is_reference(str(refs.refs_dir()) + '-other/file.jpg')
        backend.photo_path = str(path)
        results = [await app.lr_set_settings({'Exposure2012': 1}), await app.mask_create('subject'),
                   await app.match_style('unused.jpg'), await app.add_light('radial', .5, .5),
                   await app.mask_set('x', {'Hue': 1}), await app.mask_delete('x'), await app.revert_last()]
        assert all(result['error']['code'] == 'REFERENCE_PHOTO' for result in results)
        assert not any(cmd in ('set_settings', 'snapshot_create', 'mask_create', 'mask_set', 'mask_delete',
                               'masks_write', 'snapshot_restore') for cmd, _ in backend.commands)
        backend.photo_path = None
        assert 'settings' in await app.lr_get_settings()
        await app.bridge.close()
    run(check())


@pytest.mark.lr
def test_real_reference_import(monkeypatch, tmp_path):
    source = os.environ.get('LRSM_TEST_REFERENCE')
    if os.environ.get('LRSM_TEST_ALLOW_WRITES') != '1' or not source:
        pytest.skip('Set LRSM_TEST_ALLOW_WRITES=1 and LRSM_TEST_REFERENCE')
    async def check():
        monkeypatch.setattr(app, 'bridge', Bridge())
        before = await app.selected()
        renamed = tmp_path / 'renamed.jpg'
        shutil.copyfile(source, renamed)
        async with app.operation_lock:
            first = await app.ensure_reference(source)
            second = await app.ensure_reference(renamed)
        assert first == second and (await app.selected())['photo_id'] == before['photo_id']
        duplicate = await app.bridge.call('ref_import', path=str(refs.refs_dir() / (first[0] + '.jpg')),
                                          refs_dir=str(refs.refs_dir()))
        assert duplicate['reused'] and duplicate['photo_id'] == first[1]
        print('Kiểm tra collection Style Match – references chỉ có một ảnh cho mẫu này.')
        await app.bridge.close()
        input('Mở catalog ngoài allowlist rồi nhấn Enter: ')
        async with app.operation_lock:
            with pytest.raises(BridgeError) as exc:
                await app.ensure_reference(source)
        assert exc.value.code == 'CATALOG_NOT_ALLOWED'
        await app.bridge.close()
        input('Mở lại catalog thử, chọn ảnh mẫu trong collection rồi nhấn Enter: ')
        assert (await app.lr_set_settings({'Exposure2012': 1}))['error']['code'] == 'REFERENCE_PHOTO'
        await app.bridge.close()
        input('Chọn lại ảnh của bạn rồi nhấn Enter: ')
        assert (await app.selected())['photo_id'] == before['photo_id']
        await app.bridge.close()
    run(check())


def test_large_copy_avoids_float_analysis(monkeypatch, tmp_path):
    source = tmp_path / 'large.png'
    Image.new('RGB', (6000, 4000), (25, 80, 120)).save(source)
    def forbidden(*args, **kwargs):
        raise AssertionError('full-sized float analysis used')
    monkeypatch.setattr(imaging.np, 'asarray', forbidden)
    started = time.monotonic()
    _, output = refs.ref_copy(source)
    elapsed = time.monotonic() - started
    with Image.open(output) as image:
        assert image.size == (6000, 4000)
    assert elapsed < 10.2, f'copy took {elapsed:.2f}s'


def test_reference_copy_memory_and_bomb_errors(monkeypatch, tmp_path):
    source = tmp_path / 'source.png'
    Image.new('RGB', (2, 2)).save(source)
    for failure in (MemoryError, Image.DecompressionBombError):
        def fail(*args, **kwargs):
            raise failure('test')
        monkeypatch.setattr(imaging.Image, 'open', fail)
        with pytest.raises(imaging.ReferenceImageError) as exc:
            refs.ref_copy(source)
        assert exc.value.code == 'REF_NOT_IMAGE'


def test_reference_normalization(monkeypatch, tmp_path):
    root = tmp_path / 'Café'
    monkeypatch.setenv('LOCALAPPDATA', str(root))
    path = str(root / 'lr-style-mcp' / 'refs' / ('a' * 40 + '.jpg'))
    assert refs.is_reference(unicodedata.normalize('NFD', path).upper())
    assert refs.is_reference(str(root / 'lr-style-mcp' / 'refs' / '..' / 'refs' / 'file.jpg'))
    assert refs.is_reference(str(tmp_path / 'other' / 'lr-style-mcp' / 'refs' / ('b' * 40 + '.jpg')))
    assert not refs.is_reference(str(tmp_path / 'other' / 'lr-style-mcp' / 'refs' / 'file.jpg'))
    original = refs.os.path.realpath
    def realpath(value):
        return original(str(value).replace('SHORT~1', 'Café'))
    monkeypatch.setattr(refs.os.path, 'realpath', realpath)
    assert refs.is_reference(path.replace('Café', 'SHORT~1'))
    monkeypatch.delenv('LOCALAPPDATA')
    with pytest.raises(KeyError):
        refs.refs_dir()


def test_photo_paths_are_private_and_error_hint_survives(backend, monkeypatch):
    async def check():
        monkeypatch.setattr(app, 'bridge', Bridge(backend.path))
        backend.photo_path = str(refs.refs_dir() / ('a' * 40 + '.jpg'))
        status = await app.lr_status()
        assert status['selection_error']['code'] == 'REFERENCE_PHOTO'
        assert status['selection_error']['hint']
        assert (await app.lr_get_settings())['error']['hint']
        backend.photo_path = str(refs.refs_dir().parent / 'user.jpg')
        assert 'path' not in (await app.lr_status())['selected_photo']
        assert 'path' not in (await app.lr_get_settings())['photo']
        await app.bridge.close()
    run(check())


def test_windows_short_path_when_available(monkeypatch, tmp_path):
    if os.name != 'nt':
        pytest.skip('Windows short paths only')
    import ctypes
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path))
    directory = refs.refs_dir()
    directory.mkdir(parents=True)
    short = ctypes.create_unicode_buffer(32768)
    size = ctypes.windll.kernel32.GetShortPathNameW(str(directory), short, len(short))
    if not size or size >= len(short) or short.value.casefold() == str(directory).casefold():
        pytest.skip('No distinct 8.3 path available')
    assert refs.is_reference(str(Path(short.value) / ('c' * 40 + '.jpg')))


def test_refs_directory_preserves_unicode_spelling(monkeypatch, tmp_path):
    root = tmp_path / 'Straße' / unicodedata.normalize('NFD', 'Café')
    monkeypatch.setenv('LOCALAPPDATA', str(root))
    source = tmp_path / 'original.png'
    Image.new('RGB', (3, 3)).save(source)
    _, copied = refs.ref_copy(source)
    assert copied.parent == root / 'lr-style-mcp' / 'refs'
    assert copied.exists() and refs.is_reference(copied)
