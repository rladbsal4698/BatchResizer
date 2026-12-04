# 작성: 2026-12-04 17:06
"""설정·프리셋 저장 (%APPDATA%/BatchResizer/settings.json, Qt 의존 없음).

파일 구조:
    {"version": 1,
     "last": {마지막 설정 + output_dir},
     "presets": {"이름": {설정}}}
"""

from __future__ import annotations

import json
import os
from dataclasses import replace
from pathlib import Path

from .models import ResizeMode, ResizeOptions
from .size_calc import MAX_PX, MIN_PX

VERSION = 1
OUTPUT_FORMATS = (None, "JPEG", "PNG", "WEBP")

# 프리셋에 담는 항목 (저장 위치는 컴퓨터·작업마다 달라서 제외)
RECIPE_KEYS = ("mode", "width", "height", "no_upscale", "output_format", "quality", "name_pattern", "keep_metadata")
SIZE_KEYS = ("mode", "width", "height")

# 기본 제공 프리셋: 크기 관련 값(방식·가로·세로)만 바꾸고 나머지 설정은 그대로 둔다
BUILTIN_PRESETS: dict[str, dict] = {
    "기본 700px": {"mode": "WIDTH", "width": 700, "height": None},
    "블로그 1200px": {"mode": "WIDTH", "width": 1200, "height": None},
    "썸네일 300×300": {"mode": "FILL_CROP", "width": 300, "height": 300},
}


def default_settings_path() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home())
    return Path(base) / "BatchResizer" / "settings.json"


def _valid_px(v) -> bool:
    return v is None or (isinstance(v, int) and not isinstance(v, bool) and MIN_PX <= v <= MAX_PX)


def options_to_dict(options: ResizeOptions, include_output_dir: bool = True) -> dict:
    d = {
        "mode": options.mode.name,
        "width": options.width,
        "height": options.height,
        "no_upscale": options.no_upscale,
        "output_format": options.output_format,
        "quality": options.quality,
        "name_pattern": options.name_pattern,
        "keep_metadata": options.keep_metadata,
    }
    if include_output_dir:
        d["output_dir"] = str(options.output_dir) if options.output_dir else None
    return d


def options_from_dict(data, base: ResizeOptions | None = None) -> ResizeOptions:
    """dict의 값 중 올바른 것만 반영한다. 잘못되거나 없는 값은 base(기본값) 그대로."""
    o = replace(base) if base else ResizeOptions()
    if not isinstance(data, dict):
        return o
    mode = data.get("mode")
    if isinstance(mode, str) and mode in ResizeMode.__members__:
        o.mode = ResizeMode[mode]
    for key in ("width", "height"):
        if key in data and _valid_px(data[key]):
            setattr(o, key, data[key])
    for key in ("no_upscale", "keep_metadata"):
        if isinstance(data.get(key), bool):
            setattr(o, key, data[key])
    if "output_format" in data and data["output_format"] in OUTPUT_FORMATS:
        o.output_format = data["output_format"]
    q = data.get("quality")
    if isinstance(q, int) and not isinstance(q, bool) and 1 <= q <= 100:
        o.quality = q
    pattern = data.get("name_pattern")
    if isinstance(pattern, str) and pattern.strip():
        o.name_pattern = pattern
    if "output_dir" in data:
        od = data["output_dir"]
        if od is None:
            o.output_dir = None
        elif isinstance(od, str) and od.strip():
            o.output_dir = Path(od)
    return o


def apply_preset(current: ResizeOptions, preset: dict) -> ResizeOptions:
    """현재 설정에 프리셋을 덮어쓴 새 설정 (프리셋에 있는 항목만 바뀜)."""
    return options_from_dict(preset, base=current)


def preset_matches(current: ResizeOptions, preset: dict) -> bool:
    """현재 설정이 프리셋과 같은지 (프리셋에 담긴 항목만 비교)."""
    cur = options_to_dict(current, include_output_dir=False)
    return all(cur.get(k) == v for k, v in preset.items() if k in RECIPE_KEYS)


class SettingsStore:
    """마지막 설정과 사용자 프리셋을 JSON 파일에 저장·복원한다."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = Path(path) if path else default_settings_path()
        self.last = ResizeOptions()
        self.presets: dict[str, dict] = {}

    def load(self) -> None:
        """파일이 없거나 손상되었으면 기본값으로 시작한다."""
        self.last = ResizeOptions()
        self.presets = {}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(data, dict):
            return
        self.last = options_from_dict(data.get("last"))
        presets = data.get("presets")
        if isinstance(presets, dict):
            for name, recipe in presets.items():
                if isinstance(name, str) and name.strip() and name not in BUILTIN_PRESETS and isinstance(recipe, dict):
                    clean = options_to_dict(options_from_dict(recipe), include_output_dir=False)
                    self.presets[name] = clean

    def save(self) -> None:
        """임시 파일에 쓴 뒤 바꿔치기해 저장 중 꺼져도 파일이 깨지지 않게 한다."""
        data = {
            "version": VERSION,
            "last": options_to_dict(self.last),
            "presets": self.presets,
        }
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(self.path.name + ".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, self.path)

    # ---- 프리셋 ----
    def all_presets(self) -> dict[str, dict]:
        """기본 제공 프리셋 다음에 사용자 프리셋."""
        return {**BUILTIN_PRESETS, **self.presets}

    def save_preset(self, name: str, options: ResizeOptions) -> None:
        name = name.strip()
        if not name:
            raise ValueError("프리셋 이름을 입력해야 합니다.")
        if name in BUILTIN_PRESETS:
            raise ValueError("기본 제공 프리셋과 같은 이름은 쓸 수 없습니다.")
        self.presets[name] = options_to_dict(options, include_output_dir=False)

    def delete_preset(self, name: str) -> None:
        if name in BUILTIN_PRESETS:
            raise ValueError("기본 제공 프리셋은 삭제할 수 없습니다.")
        self.presets.pop(name, None)
