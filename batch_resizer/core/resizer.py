# 작성: 2026-12-04 17:06
"""Pillow 기반 단일 이미지 변환 (Qt 의존 없음)."""

from __future__ import annotations

import math
import os
from pathlib import Path

from PIL import Image, ImageOps, UnidentifiedImageError

from .models import ResizeMode, ResizeOptions
from .size_calc import calc_target_size

SUPPORTED_EXTS = {".jpg", ".jpeg", ".png", ".bmp", ".gif", ".tif", ".tiff", ".webp"}

ORIENTATION_TAG = 0x0112
ROTATED_ORIENTATIONS = {5, 6, 7, 8}  # 가로·세로가 뒤바뀌는 EXIF 회전값

# 저장 포맷별 확장자와 그대로 저장 가능한 색상 모드
FORMAT_EXT = {"JPEG": ".jpg", "PNG": ".png", "WEBP": ".webp", "BMP": ".bmp", "GIF": ".gif", "TIFF": ".tif"}
FORMAT_MODES = {
    "JPEG": {"RGB", "L", "CMYK"},
    "PNG": {"RGB", "RGBA", "L", "LA", "P", "I", "I;16", "1"},
    "WEBP": {"RGB", "RGBA"},
    "BMP": {"RGB", "RGBA", "L", "P", "1"},
    "GIF": {"RGB", "RGBA", "L", "LA", "P", "1"},
    "TIFF": {"RGB", "RGBA", "L", "LA", "CMYK", "P", "I", "I;16", "1"},
}
# Pillow가 읽은 포맷 이름 → 저장 포맷 (휴대폰 JPEG은 MPO로 읽히기도 함)
FORMAT_ALIAS = {"MPO": "JPEG"}

INVALID_NAME_CHARS = '\\/:*?"<>|'


class ResizeError(Exception):
    """사용자에게 그대로 보여 줄 한국어 사유를 담은 변환 오류."""


def _orientation(im: Image.Image) -> int:
    try:
        return int(im.getexif().get(ORIENTATION_TAG, 1))
    except Exception:
        return 1


def read_size(path: str | os.PathLike) -> tuple[int, int]:
    """헤더만 읽어 화면에 보이는 방향 기준의 (가로, 세로)를 반환한다."""
    try:
        with Image.open(path) as im:
            w, h = im.size
            if _orientation(im) in ROTATED_ORIENTATIONS:
                w, h = h, w
            return w, h
    except FileNotFoundError:
        raise ResizeError("파일을 찾을 수 없음") from None
    except (UnidentifiedImageError, OSError, SyntaxError):
        raise ResizeError("파일이 손상되었거나 이미지가 아님") from None


DEFAULT_OUTPUT_DIR_NAME = "resized"


def collect_image_paths(paths) -> tuple[list[Path], int]:
    """드롭·선택된 파일과 폴더(하위 폴더 포함)에서 지원 형식 사진만 모은다.

    이전 변환 결과가 다시 들어가지 않도록 기본 출력 폴더(resized)는 건너뛴다.
    반환: (사진 경로 목록, 건너뛴 파일 수)
    """
    found: list[Path] = []
    skipped = 0

    def consider(p: Path) -> None:
        nonlocal skipped
        if p.suffix.lower() in SUPPORTED_EXTS:
            found.append(p)
        else:
            skipped += 1

    for raw in paths:
        p = Path(raw)
        if p.is_dir():
            for root, dirs, files in os.walk(p):
                dirs[:] = sorted(d for d in dirs if d.lower() != DEFAULT_OUTPUT_DIR_NAME)
                for name in sorted(files):
                    consider(Path(root) / name)
        elif p.is_file():
            consider(p)
    return found, skipped


def build_file_name(pattern: str, src: Path, size: tuple[int, int], index: int) -> str:
    """파일명 규칙의 {name} {w} {h} {n}을 치환한다 (확장자 제외)."""
    try:
        name = pattern.format_map({"name": src.stem, "w": size[0], "h": size[1], "n": index})
    except (KeyError, ValueError, IndexError, AttributeError):
        raise ResizeError("파일명 규칙이 올바르지 않음") from None
    for ch in INVALID_NAME_CHARS:
        name = name.replace(ch, "_")
    name = name.strip().rstrip(".")
    return name or src.stem


def _reserve_output_path(out_dir: Path, base: str, ext: str) -> Path:
    """같은 이름이 있으면 ' (1)', ' (2)'…를 붙여 빈 자리를 만든다.

    빈 파일을 배타적으로 생성(open 'x')해 자리를 잡는다. 생성 자체가 원자적이라
    여러 스레드가 동시에 같은 이름을 고르거나 기존 파일(원본 포함)을 덮어쓰는 일이 없다.
    """
    for i in range(10000):
        candidate = out_dir / (f"{base}{ext}" if i == 0 else f"{base} ({i}){ext}")
        try:
            with open(candidate, "x"):
                return candidate
        except FileExistsError:
            continue
    raise ResizeError("저장할 파일 이름을 정할 수 없음")


def _prepare_for_format(img: Image.Image, fmt: str) -> Image.Image:
    """저장 포맷이 받지 못하는 색상 모드를 변환한다."""
    if img.mode in FORMAT_MODES.get(fmt, {"RGB"}):
        return img
    has_alpha = img.mode in ("RGBA", "LA", "PA") or (img.mode == "P" and "transparency" in img.info)
    if fmt == "JPEG":
        if has_alpha:
            rgba = img.convert("RGBA")
            bg = Image.new("RGB", rgba.size, (255, 255, 255))
            bg.paste(rgba, mask=rgba.getchannel("A"))
            return bg
        return img.convert("RGB")
    return img.convert("RGBA" if has_alpha else "RGB")


def _open(path: Path) -> Image.Image:
    if path.suffix.lower() not in SUPPORTED_EXTS:
        raise ResizeError("지원하지 않는 형식")
    try:
        return Image.open(path)
    except FileNotFoundError:
        raise ResizeError("파일을 찾을 수 없음") from None
    except Image.DecompressionBombError:
        raise ResizeError("이미지가 너무 큼") from None
    except (UnidentifiedImageError, OSError, SyntaxError):
        raise ResizeError("파일이 손상되었거나 이미지가 아님") from None


def resize_one(path: str | os.PathLike, options: ResizeOptions, index: int = 1) -> Path:
    """사진 한 장을 변환해 저장하고 출력 경로를 반환한다. 실패하면 ResizeError."""
    src = Path(path)
    im = _open(src)
    with im:
        src_format = FORMAT_ALIAS.get(im.format, im.format)
        exif = im.getexif()
        orient = int(exif.get(ORIENTATION_TAG, 1))
        icc = im.info.get("icc_profile")

        w, h = im.size
        if orient in ROTATED_ORIENTATIONS:
            w, h = h, w
        try:
            tw, th = calc_target_size(w, h, options)
        except ValueError as e:
            raise ResizeError(str(e)) from None

        # JPEG은 목표 크기를 덮는 최소 크기로 축소 디코딩해 속도를 높인다
        if src_format == "JPEG":
            scale = max(tw / w, th / h)
            if scale < 1:
                req = (math.ceil(w * scale), math.ceil(h * scale))
                if orient in ROTATED_ORIENTATIONS:
                    req = (req[1], req[0])
                im.draft(None, req)
        try:
            im.load()
        except Image.DecompressionBombError:
            raise ResizeError("이미지가 너무 큼") from None
        except (OSError, SyntaxError):
            raise ResizeError("파일이 손상되었거나 이미지가 아님") from None

        img = ImageOps.exif_transpose(im)

    if img.mode in ("P", "1"):
        img = img.convert("RGBA" if "transparency" in img.info else "RGB")

    if options.mode is ResizeMode.FILL_CROP:
        img = ImageOps.fit(img, (tw, th), Image.LANCZOS, centering=(0.5, 0.5))
    elif img.size != (tw, th):
        img = img.resize((tw, th), Image.LANCZOS)

    fmt = (options.output_format or src_format or "PNG").upper()
    fmt = FORMAT_ALIAS.get(fmt, fmt)
    if fmt not in FORMAT_EXT:
        fmt = "PNG"
    img = _prepare_for_format(img, fmt)

    save_kwargs: dict = {}
    if fmt in ("JPEG", "WEBP"):
        save_kwargs["quality"] = max(1, min(100, int(options.quality)))
    if fmt == "JPEG":
        save_kwargs["optimize"] = True
    if icc and fmt in ("JPEG", "PNG", "WEBP", "TIFF"):
        save_kwargs["icc_profile"] = icc  # 색 정확도를 위해 색상 프로필은 항상 유지
    if options.keep_metadata and fmt in ("JPEG", "PNG", "WEBP", "TIFF"):
        exif[ORIENTATION_TAG] = 1  # 회전은 이미 픽셀에 반영됨
        save_kwargs["exif"] = exif.tobytes()

    ext = src.suffix.lower() if fmt == src_format else FORMAT_EXT[fmt]
    out_dir = Path(options.output_dir) if options.output_dir else src.parent / DEFAULT_OUTPUT_DIR_NAME
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
        final = _reserve_output_path(out_dir, build_file_name(options.name_pattern, src, (tw, th), index), ext)
    except PermissionError:
        raise ResizeError("저장 권한 없음") from None

    tmp = final.with_name(final.name + ".tmp")
    try:
        img.save(tmp, format=fmt, **save_kwargs)
        os.replace(tmp, final)
    except BaseException as e:
        for p in (tmp, final):  # 임시 파일과 자리 잡기용 빈 파일 정리
            try:
                p.unlink()
            except OSError:
                pass
        if isinstance(e, PermissionError):
            raise ResizeError("저장 권한 없음") from None
        if isinstance(e, OSError):
            raise ResizeError(f"저장 실패: {e.strerror or e}") from None
        raise
    return final
