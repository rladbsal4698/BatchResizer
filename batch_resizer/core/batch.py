# 작성: 2026-12-04 17:06
"""병렬 일괄 처리, 진행률, 취소 (Qt 의존 없음)."""

from __future__ import annotations

import os
import threading
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed

import tempfile
from pathlib import Path

from .models import ImageItem, ItemStatus, ResizeOptions
from .resizer import DEFAULT_OUTPUT_DIR_NAME, ResizeError, resize_one

ProgressCallback = Callable[[int, int, ImageItem], None]


def output_dirs(items: Sequence[ImageItem], options: ResizeOptions) -> list[Path]:
    """이번 변환에서 결과가 저장될 폴더 목록 (중복 제거, 순서 유지)."""
    if options.output_dir:
        return [Path(options.output_dir)]
    seen: dict[str, Path] = {}
    for it in items:
        d = Path(it.path).parent / DEFAULT_OUTPUT_DIR_NAME
        seen.setdefault(os.path.normcase(str(d)), d)
    return list(seen.values())


def find_unwritable_dirs(dirs: Sequence[Path]) -> list[Path]:
    """쓸 수 없는 출력 폴더를 찾는다. 아직 없는 폴더는 존재하는 가장 가까운 상위 폴더로 확인한다.

    확인용 임시 파일만 만들었다 지우므로 폴더를 새로 만들지 않는다.
    """
    bad: list[Path] = []
    for d in dirs:
        probe = Path(d)
        while not probe.exists() and probe.parent != probe:
            probe = probe.parent
        try:
            with tempfile.TemporaryFile(dir=probe):
                pass
        except OSError:
            bad.append(Path(d))
    return bad


def run_batch(
    items: Sequence[ImageItem],
    options: ResizeOptions,
    on_progress: ProgressCallback | None = None,
    cancel_event: threading.Event | None = None,
    max_workers: int | None = None,
    on_start: Callable[[ImageItem], None] | None = None,
) -> tuple[int, list[ImageItem]]:
    """여러 사진을 병렬로 변환한다.

    - 파일 하나가 실패해도 나머지는 계속 처리한다.
    - on_start(item)는 파일 처리를 시작할 때 작업 스레드에서 호출된다.
    - on_progress(done, total, item)는 이 함수를 호출한 스레드에서 파일마다 호출된다.
    - cancel_event가 설정되면 새 파일은 시작하지 않고, 진행 중인 파일만 마친 뒤 끝낸다.
      시작하지 못한 파일은 '대기' 상태로 남는다.
    - 이름 충돌은 resizer가 배타적 파일 생성으로 막으므로 스레드끼리 겹치지 않는다.

    반환: (성공 수, 실패한 항목 목록)
    """
    cancel = cancel_event or threading.Event()
    total = len(items)
    workers = max_workers or os.cpu_count() or 4

    def work(index: int, item: ImageItem) -> ImageItem | None:
        if cancel.is_set():
            return None
        item.status = ItemStatus.RUNNING
        if on_start:
            on_start(item)
        try:
            item.output_path = resize_one(item.path, options, index)
            item.status = ItemStatus.DONE
            item.error = None
        except ResizeError as e:
            item.status = ItemStatus.FAILED
            item.error = str(e)
        except Exception as e:  # 예상하지 못한 오류도 해당 파일만 실패 처리
            item.status = ItemStatus.FAILED
            item.error = f"알 수 없는 오류: {e}"
        return item

    done = 0
    succeeded = 0
    failed: list[ImageItem] = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(work, i, it) for i, it in enumerate(items, start=1)]
        for fut in as_completed(futures):
            item = fut.result()
            if item is None:
                continue
            done += 1
            if item.status is ItemStatus.DONE:
                succeeded += 1
            else:
                failed.append(item)
            if on_progress:
                on_progress(done, total, item)
    return succeeded, failed
