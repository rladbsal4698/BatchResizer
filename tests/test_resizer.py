# 작성: 2026-12-04 17:11
import hashlib
import os
import threading

import pytest
from PIL import Image

from batch_resizer.core.batch import run_batch
from batch_resizer.core.models import ImageItem, ItemStatus, ResizeMode, ResizeOptions
from batch_resizer.core.resizer import ResizeError, read_size, resize_one


def make_jpg(path, size=(400, 300), color=(200, 50, 50), orientation=None, make=None):
    img = Image.new("RGB", size, color)
    exif = Image.Exif()
    if orientation:
        exif[0x0112] = orientation
    if make:
        exif[0x010F] = make
    img.save(path, "JPEG", exif=exif.tobytes())
    return path


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_width_1200_from_4000x3000(tmp_path):
    src = make_jpg(tmp_path / "a.jpg", (4000, 3000))
    out = resize_one(src, ResizeOptions(mode=ResizeMode.WIDTH, width=1200))
    assert out == tmp_path / "resized" / "a_1200x900.jpg"
    with Image.open(out) as im:
        assert im.size == (1200, 900)


def test_exif_orientation_6_saved_upright(tmp_path):
    # 저장은 가로(400x300)지만 회전값 6 → 화면에는 세로(300x400)
    src = make_jpg(tmp_path / "phone.jpg", (400, 300), orientation=6)
    assert read_size(src) == (300, 400)
    out = resize_one(src, ResizeOptions(mode=ResizeMode.WIDTH, width=150))
    with Image.open(out) as im:
        assert im.size == (150, 200)
        assert im.getexif().get(0x0112, 1) == 1


def test_transparent_png_to_jpg_white_background(tmp_path):
    src = tmp_path / "logo.png"
    Image.new("RGBA", (100, 100), (0, 0, 0, 0)).save(src)
    out = resize_one(src, ResizeOptions(width=50, output_format="JPEG"))
    assert out.suffix == ".jpg"
    with Image.open(out) as im:
        assert im.mode == "RGB"
        r, g, b = im.getpixel((25, 25))
        assert min(r, g, b) > 245


def test_fill_crop(tmp_path):
    src = make_jpg(tmp_path / "wide.jpg", (4000, 3000))
    out = resize_one(src, ResizeOptions(mode=ResizeMode.FILL_CROP, width=800, height=800))
    with Image.open(out) as im:
        assert im.size == (800, 800)


def test_original_unchanged(tmp_path):
    src = make_jpg(tmp_path / "keep.jpg", (2000, 1500))
    before_hash, before_mtime = sha(src), os.path.getmtime(src)
    resize_one(src, ResizeOptions(width=700))
    assert sha(src) == before_hash
    assert os.path.getmtime(src) == before_mtime


def test_output_into_same_folder_never_overwrites_original(tmp_path):
    src = make_jpg(tmp_path / "same.jpg", (800, 600))
    before = sha(src)
    # 출력 폴더=원본 폴더, 파일명 규칙={name} → 원본과 같은 이름이 되지만 덮어쓰지 않아야 함
    out = resize_one(src, ResizeOptions(width=400, output_dir=tmp_path, name_pattern="{name}"))
    assert out.name == "same (1).jpg"
    assert sha(src) == before


def test_name_conflict_adds_number(tmp_path):
    src = make_jpg(tmp_path / "dup.jpg", (1000, 1000))
    first = resize_one(src, ResizeOptions(width=500))
    second = resize_one(src, ResizeOptions(width=500))
    assert first.name == "dup_500x500.jpg"
    assert second.name == "dup_500x500 (1).jpg"


def test_metadata_removed_by_default_and_kept_on_request(tmp_path):
    src = make_jpg(tmp_path / "meta.jpg", (800, 600), orientation=6, make="TestCam")
    plain = resize_one(src, ResizeOptions(width=300))
    with Image.open(plain) as im:
        assert 0x010F not in im.getexif()
    kept = resize_one(src, ResizeOptions(width=300, keep_metadata=True))
    with Image.open(kept) as im:
        exif = im.getexif()
        assert exif.get(0x010F) == "TestCam"
        assert exif.get(0x0112) == 1


def test_collect_image_paths_recurses_and_skips(tmp_path):
    from batch_resizer.core.resizer import collect_image_paths

    top = make_jpg(tmp_path / "a.jpg")
    sub = tmp_path / "sub" / "deep"
    sub.mkdir(parents=True)
    deep = make_jpg(sub / "b.JPG")
    (tmp_path / "readme.txt").write_text("x")
    (tmp_path / "resized").mkdir()
    make_jpg(tmp_path / "resized" / "old.jpg")  # 이전 결과물은 제외

    found, skipped = collect_image_paths([tmp_path])
    assert sorted(found) == sorted([top, deep])
    assert skipped == 1


def test_unsupported_extension(tmp_path):
    p = tmp_path / "note.txt"
    p.write_text("hello")
    with pytest.raises(ResizeError, match="지원하지 않는 형식"):
        resize_one(p, ResizeOptions())


def test_batch_continues_after_corrupt_file(tmp_path):
    good1 = make_jpg(tmp_path / "g1.jpg", (1000, 800))
    bad = tmp_path / "bad.jpg"
    bad.write_bytes(b"this is not an image")
    good2 = make_jpg(tmp_path / "g2.jpg", (1000, 800))
    items = [ImageItem(path=p) for p in (good1, bad, good2)]

    progress = []
    ok, failed = run_batch(items, ResizeOptions(width=500), on_progress=lambda d, t, it: progress.append((d, t)))

    assert ok == 2
    assert [it.path for it in failed] == [bad]
    assert "손상" in failed[0].error
    assert items[0].status is ItemStatus.DONE and items[2].status is ItemStatus.DONE
    assert sorted(progress) == [(1, 3), (2, 3), (3, 3)]
    # 실패한 파일의 자리 잡기용 빈 파일이나 임시 파일이 남지 않아야 함
    assert sorted(p.name for p in (tmp_path / "resized").iterdir()) == ["g1_500x400.jpg", "g2_500x400.jpg"]


def test_cancel_stops_remaining_files(tmp_path):
    items = [ImageItem(path=make_jpg(tmp_path / f"c{i}.jpg", (600, 400))) for i in range(6)]
    cancel = threading.Event()

    def on_progress(done, total, item):
        cancel.set()  # 첫 파일이 끝나면 취소

    ok, failed = run_batch(items, ResizeOptions(width=300), on_progress=on_progress, cancel_event=cancel, max_workers=1)
    assert 1 <= ok <= 2  # 취소 시점에 이미 시작된 파일까지만 처리
    assert not failed
    assert sum(it.status is ItemStatus.WAITING for it in items) >= 4


def test_parallel_same_names_do_not_collide(tmp_path):
    # 서로 다른 폴더의 같은 이름 사진을 한 출력 폴더로 동시에 변환
    out_dir = tmp_path / "out"
    items = []
    for i in range(8):
        d = tmp_path / f"d{i}"
        d.mkdir()
        items.append(ImageItem(path=make_jpg(d / "same.jpg", (800, 600))))
    ok, failed = run_batch(items, ResizeOptions(width=400, output_dir=out_dir), max_workers=8)
    assert ok == 8 and not failed
    assert len(list(out_dir.iterdir())) == 8
