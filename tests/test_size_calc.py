# 작성: 2026-12-04 17:06
import pytest

from batch_resizer.core.models import ResizeMode, ResizeOptions
from batch_resizer.core.size_calc import calc_target_size


def opts(mode, w=None, h=None, no_upscale=True):
    return ResizeOptions(mode=mode, width=w, height=h, no_upscale=no_upscale)


@pytest.mark.parametrize(
    "orig, options, expected",
    [
        ((4000, 3000), opts(ResizeMode.WIDTH, w=1200), (1200, 900)),
        ((4000, 3000), opts(ResizeMode.HEIGHT, h=600), (800, 600)),
        ((4000, 3000), opts(ResizeMode.FIT, 1000, 1000), (1000, 750)),
        ((4000, 3000), opts(ResizeMode.STRETCH, 800, 800), (800, 800)),
        ((4000, 3000), opts(ResizeMode.FILL_CROP, 800, 800), (800, 800)),
        ((3024, 4032), opts(ResizeMode.WIDTH, w=700), (700, 933)),
        ((512, 512), opts(ResizeMode.WIDTH, w=700, no_upscale=True), (512, 512)),
        ((512, 512), opts(ResizeMode.WIDTH, w=700, no_upscale=False), (700, 700)),
    ],
)
def test_calc_target_size(orig, options, expected):
    assert calc_target_size(*orig, options) == expected


def test_fit_no_upscale_keeps_small_image():
    assert calc_target_size(300, 200, opts(ResizeMode.FIT, 1000, 1000)) == (300, 200)


def test_fill_crop_no_upscale_shrinks_box_inside_original():
    # 600x400 원본, 800x800 상자 → 비율 1:1 유지, 원본 안에 들어가는 400x400
    assert calc_target_size(600, 400, opts(ResizeMode.FILL_CROP, 800, 800)) == (400, 400)


def test_minimum_one_pixel():
    assert calc_target_size(10000, 10, opts(ResizeMode.WIDTH, w=100)) == (100, 1)


@pytest.mark.parametrize("bad", [0, 20001])
def test_out_of_range_raises(bad):
    with pytest.raises(ValueError):
        calc_target_size(4000, 3000, opts(ResizeMode.WIDTH, w=bad))
