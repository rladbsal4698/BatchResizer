# 작성: 2026-12-04 17:25
import json
from pathlib import Path

import pytest

from batch_resizer.core.batch import find_unwritable_dirs, output_dirs
from batch_resizer.core.models import ImageItem, ResizeMode, ResizeOptions
from batch_resizer.core.settings import (
    BUILTIN_PRESETS,
    SettingsStore,
    apply_preset,
    options_from_dict,
    preset_matches,
)


def test_save_and_load_roundtrip(tmp_path):
    path = tmp_path / "sub" / "settings.json"
    store = SettingsStore(path)
    store.last = ResizeOptions(
        mode=ResizeMode.FIT, width=1000, height=800, no_upscale=False, output_dir=tmp_path / "out",
        name_pattern="{n}_{name}", output_format="WEBP", quality=75, keep_metadata=True,
    )
    store.save_preset("내 설정", store.last)
    store.save()

    loaded = SettingsStore(path)
    loaded.load()
    assert loaded.last == store.last
    assert loaded.presets["내 설정"]["mode"] == "FIT"
    assert "output_dir" not in loaded.presets["내 설정"]


def test_missing_file_gives_defaults(tmp_path):
    store = SettingsStore(tmp_path / "none.json")
    store.load()
    assert store.last == ResizeOptions()
    assert store.last.width == 700 and store.last.mode is ResizeMode.WIDTH
    assert store.presets == {}


@pytest.mark.parametrize("content", ["{broken json", "[1, 2, 3]", "", "null"])
def test_corrupt_file_gives_defaults(tmp_path, content):
    path = tmp_path / "settings.json"
    path.write_text(content, encoding="utf-8")
    store = SettingsStore(path)
    store.load()
    assert store.last == ResizeOptions()


def test_invalid_fields_fall_back_individually():
    o = options_from_dict({"mode": "NOPE", "width": 99999, "quality": 500, "no_upscale": "yes", "height": 300})
    assert o.mode is ResizeMode.WIDTH
    assert o.width == 700
    assert o.quality == 90
    assert o.no_upscale is True
    assert o.height == 300


def test_saved_file_is_readable_json_without_tmp(tmp_path):
    path = tmp_path / "settings.json"
    store = SettingsStore(path)
    store.save()
    assert json.loads(path.read_text(encoding="utf-8"))["version"] == 1
    assert not (tmp_path / "settings.json.tmp").exists()


def test_builtin_presets_protected(tmp_path):
    store = SettingsStore(tmp_path / "s.json")
    with pytest.raises(ValueError):
        store.save_preset("기본 700px", ResizeOptions())
    with pytest.raises(ValueError):
        store.delete_preset("블로그 1200px")
    assert list(store.all_presets())[:3] == list(BUILTIN_PRESETS)


def test_builtin_preset_changes_only_size():
    current = ResizeOptions(quality=70, output_format="PNG")
    o = apply_preset(current, BUILTIN_PRESETS["썸네일 300×300"])
    assert (o.mode, o.width, o.height) == (ResizeMode.FILL_CROP, 300, 300)
    assert o.quality == 70 and o.output_format == "PNG"
    assert preset_matches(o, BUILTIN_PRESETS["썸네일 300×300"])
    assert not preset_matches(o, BUILTIN_PRESETS["기본 700px"])


def test_output_dirs_and_writable_check(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir(); b.mkdir()
    items = [ImageItem(path=a / "1.jpg"), ImageItem(path=a / "2.jpg"), ImageItem(path=b / "3.jpg")]
    dirs = output_dirs(items, ResizeOptions())
    assert dirs == [a / "resized", b / "resized"]
    assert find_unwritable_dirs(dirs) == []
    assert not (a / "resized").exists()  # 확인만 하고 폴더를 만들지 않음
    assert output_dirs(items, ResizeOptions(output_dir=tmp_path / "out")) == [tmp_path / "out"]
