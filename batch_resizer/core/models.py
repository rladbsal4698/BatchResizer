# 작성: 2026-12-04 17:06
"""변환에 쓰이는 데이터 모델 (Qt 의존 없음)."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from pathlib import Path


class ResizeMode(Enum):
    """크기 조정 방식."""

    WIDTH = "가로 고정"
    HEIGHT = "세로 고정"
    FIT = "최대 크기 안에 맞춤"
    STRETCH = "정확한 크기(늘이기)"
    FILL_CROP = "채운 뒤 자르기"

    @property
    def label(self) -> str:
        return self.value


class ItemStatus(Enum):
    """파일 하나의 처리 상태."""

    WAITING = "대기"
    RUNNING = "변환 중"
    DONE = "완료"
    FAILED = "실패"


@dataclass
class ResizeOptions:
    """일괄 변환 설정."""

    mode: ResizeMode = ResizeMode.WIDTH
    width: int | None = 700
    height: int | None = None
    no_upscale: bool = True
    output_dir: Path | None = None  # None이면 원본 폴더\resized
    name_pattern: str = "{name}_{w}x{h}"
    output_format: str | None = None  # None이면 원본 포맷 유지 ("JPEG", "PNG", "WEBP")
    quality: int = 90
    keep_metadata: bool = False


@dataclass
class ImageItem:
    """목록에 올라온 사진 한 장."""

    path: Path
    orig_size: tuple[int, int] | None = None
    target_size: tuple[int, int] | None = None
    status: ItemStatus = ItemStatus.WAITING
    error: str | None = None
    output_path: Path | None = None
