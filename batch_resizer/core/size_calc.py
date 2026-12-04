# 작성: 2026-12-04 17:06
"""모드별 결과 크기 계산 (순수 함수, Qt 의존 없음)."""

from __future__ import annotations

from .models import ResizeMode, ResizeOptions

MIN_PX = 1
MAX_PX = 20000


def _check(name: str, value: int | None) -> int:
    if value is None:
        raise ValueError(f"{name} 값을 입력해야 합니다.")
    if not (MIN_PX <= value <= MAX_PX):
        raise ValueError(f"{name}는 {MIN_PX}~{MAX_PX}px 사이여야 합니다. (입력: {value})")
    return value


def _r(v: float) -> int:
    """반올림하되 최소 1px."""
    return max(MIN_PX, int(round(v)))


def calc_target_size(orig_w: int, orig_h: int, options: ResizeOptions) -> tuple[int, int]:
    """원본 크기와 설정으로 결과 크기 (w, h)를 계산한다."""
    if orig_w < 1 or orig_h < 1:
        raise ValueError("원본 크기가 올바르지 않습니다.")

    mode = options.mode
    up = not options.no_upscale

    if mode is ResizeMode.WIDTH:
        w = _check("가로", options.width)
        if not up and w >= orig_w:
            return orig_w, orig_h
        return w, _r(orig_h * w / orig_w)

    if mode is ResizeMode.HEIGHT:
        h = _check("세로", options.height)
        if not up and h >= orig_h:
            return orig_w, orig_h
        return _r(orig_w * h / orig_h), h

    if mode is ResizeMode.FIT:
        bw = _check("가로", options.width)
        bh = _check("세로", options.height)
        scale = min(bw / orig_w, bh / orig_h)
        if not up and scale >= 1:
            return orig_w, orig_h
        return _r(orig_w * scale), _r(orig_h * scale)

    if mode in (ResizeMode.STRETCH, ResizeMode.FILL_CROP):
        bw = _check("가로", options.width)
        bh = _check("세로", options.height)
        if not up and (bw > orig_w or bh > orig_h):
            # 목표 상자 비율을 유지한 채 원본 안에 들어가도록 축소
            scale = min(orig_w / bw, orig_h / bh)
            return _r(bw * scale), _r(bh * scale)
        return bw, bh

    raise ValueError(f"알 수 없는 크기 조정 방식: {mode}")
