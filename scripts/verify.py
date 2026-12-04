# 작성: 2026-12-04 17:35
"""PRD 수용 기준 점검 스크립트.

실행 (프로젝트 루트에서):
    .\\.venv\\Scripts\\python.exe scripts\\verify.py
결과를 표로 출력하고, 하나라도 실패하면 종료 코드 1을 돌려준다.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")  # 화면 없이 창 로직만 점검
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PIL import Image  # noqa: E402

from batch_resizer.core.batch import run_batch  # noqa: E402
from batch_resizer.core.models import ImageItem, ItemStatus, ResizeMode, ResizeOptions  # noqa: E402
from batch_resizer.core.resizer import resize_one  # noqa: E402

results: list[tuple[str, bool, str]] = []


def check(name: str):
    def wrap(fn):
        try:
            ok, note = fn()
        except Exception as e:  # 점검 자체가 터져도 표에 남김
            ok, note = False, f"예외: {e!r}"
        results.append((name, ok, note))
        return fn

    return wrap


def make_jpg(path: Path, size=(400, 300), orientation: int | None = None) -> Path:
    exif = Image.Exif()
    if orientation:
        exif[0x0112] = orientation
    Image.new("RGB", size, (180, 90, 60)).save(path, "JPEG", exif=exif.tobytes())
    return path


def fingerprint(paths) -> dict[Path, tuple[str, float]]:
    return {p: (hashlib.sha256(p.read_bytes()).hexdigest(), os.path.getmtime(p)) for p in paths}


def make_photo_like(path: Path, size=(4000, 3000)) -> None:
    """실제 사진에 가까운 용량이 나오도록 그라데이션 + 노이즈로 12MP JPG를 만든다."""
    w, h = size
    grad = Image.linear_gradient("L").resize((w, h))
    noise = Image.effect_noise((w, h), 60)
    img = Image.merge("RGB", (grad, noise, grad.transpose(Image.FLIP_LEFT_RIGHT)))
    img.save(path, "JPEG", quality=90)


def main() -> int:
    work = Path(tempfile.mkdtemp(prefix="batchresizer_verify_"))
    sources: list[Path] = []

    @check("1. 사진 50장 + 폴더 1개를 한 번에 추가하면 모두 목록에 표시")
    def _():
        from PySide6.QtWidgets import QApplication

        from batch_resizer.core.settings import SettingsStore
        from batch_resizer.ui.main_window import MainWindow

        loose = work / "loose"
        loose.mkdir()
        files = [make_jpg(loose / f"img_{i:02}.jpg", (120, 90)) for i in range(50)]
        folder = work / "folder" / "sub"
        folder.mkdir(parents=True)
        for i in range(5):
            make_jpg(folder / f"f_{i}.jpg", (120, 90))
        app = QApplication.instance() or QApplication([])
        window = MainWindow(SettingsStore(work / "cfg" / "settings.json"))
        window.add_paths([str(p) for p in files] + [str(work / "folder")])
        n = window.model.rowCount()
        window.close()
        app.processEvents()
        return n == 55, f"목록 {n}장 (기대 55장: 파일 50 + 폴더 안 5)"

    @check("2. 4000×3000 → 가로 고정 1200 → 1200×900")
    def _():
        src = make_jpg(work / "big.jpg", (4000, 3000))
        sources.append(src)
        out = resize_one(src, ResizeOptions(mode=ResizeMode.WIDTH, width=1200))
        with Image.open(out) as im:
            return im.size == (1200, 900), f"결과 {im.size[0]}×{im.size[1]}"

    @check("3. 확대 방지: 512px 사진은 700px 설정에도 512px 유지")
    def _():
        src = work / "small.png"
        Image.new("RGB", (512, 512), (20, 120, 200)).save(src)
        sources.append(src)
        out = resize_one(src, ResizeOptions(mode=ResizeMode.WIDTH, width=700, no_upscale=True))
        with Image.open(out) as im:
            return im.size == (512, 512), f"결과 {im.size[0]}×{im.size[1]}"

    @check("4. EXIF 회전 세로 사진이 변환 후에도 세로")
    def _():
        src = make_jpg(work / "phone.jpg", (4032, 3024), orientation=6)  # 화면상 3024×4032
        sources.append(src)
        out = resize_one(src, ResizeOptions(mode=ResizeMode.WIDTH, width=700))
        with Image.open(out) as im:
            orient = im.getexif().get(0x0112, 1)
            return im.size == (700, 933) and orient == 1, f"결과 {im.size[0]}×{im.size[1]}, 회전값 {orient}"

    @check("5. 손상 파일이 섞여도 나머지는 변환되고 실패 사유가 남음")
    def _():
        d = work / "mixed"
        d.mkdir()
        good = [make_jpg(d / f"ok_{i}.jpg", (1600, 1200)) for i in range(4)]
        bad = d / "broken.jpg"
        bad.write_bytes(b"\xff\xd8\xff not really a jpeg")
        sources.extend(good + [bad])
        items = [ImageItem(path=p) for p in good + [bad]]
        ok, failed = run_batch(items, ResizeOptions(width=700))
        reason = failed[0].error if failed else ""
        passed = ok == 4 and len(failed) == 1 and failed[0].path == bad and bool(reason)
        return passed, f"성공 {ok}장, 실패 {len(failed)}장 (사유: {reason})"

    @check("6. 원본 파일의 내용(해시)과 수정 시각이 변환 전후로 같음")
    def _():
        before = fingerprint(sources)
        items = [ImageItem(path=p) for p in sources]
        run_batch(items, ResizeOptions(width=300, output_dir=work / "again"))
        after = fingerprint(sources)
        changed = [p.name for p in sources if before[p] != after[p]]
        return not changed, f"원본 {len(sources)}개 확인" + (f", 바뀐 파일: {changed}" if changed else ", 변경 없음")

    @check("7. 12MP JPG 100장 → 700px 변환 30초 이내")
    def _():
        d = work / "perf"
        d.mkdir()
        sample = d / "sample.jpg"
        make_photo_like(sample)
        size_mb = sample.stat().st_size / 1024 / 1024
        paths = []
        for i in range(100):
            p = d / f"photo_{i:03}.jpg"
            shutil.copyfile(sample, p)
            paths.append(p)
        sample.unlink()
        items = [ImageItem(path=p) for p in paths]
        start = time.perf_counter()
        ok, failed = run_batch(items, ResizeOptions(mode=ResizeMode.WIDTH, width=700))
        elapsed = time.perf_counter() - start
        all_done = ok == 100 and all(it.status is ItemStatus.DONE for it in items)
        return all_done and elapsed < 30, (
            f"{elapsed:.1f}초 (장당 {elapsed / 100 * 1000:.0f}ms, 원본 1장 {size_mb:.1f}MB, "
            f"CPU 논리 코어 {os.cpu_count()}개, 성공 {ok}장)"
        )

    shutil.rmtree(work, ignore_errors=True)

    print("| 항목 | 결과 | 비고 |")
    print("| --- | --- | --- |")
    for name, ok, note in results:
        print(f"| {name} | {'통과' if ok else '실패'} | {note} |")
    passed = sum(ok for _, ok, _ in results)
    print(f"\n{passed} / {len(results)} 통과")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
