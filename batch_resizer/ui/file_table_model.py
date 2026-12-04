# 작성: 2026-12-04 17:06
"""파일 목록 모델 (QAbstractTableModel)."""

from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt
from PySide6.QtGui import QColor, QPixmap

from ..core.models import ImageItem, ItemStatus, ResizeOptions
from ..core.size_calc import calc_target_size

COL_THUMB, COL_NAME, COL_ORIG, COL_TARGET, COL_STATUS = range(5)
HEADERS = ["", "파일명", "원본 크기", "결과 크기", "상태"]

STATUS_COLORS = {
    ItemStatus.DONE: QColor("#1a7f37"),
    ItemStatus.FAILED: QColor("#cf222e"),
    ItemStatus.RUNNING: QColor("#2f6fde"),
}


def path_key(path: str | os.PathLike) -> str:
    """같은 파일인지 비교하기 위한 정규화 키 (대소문자·구분자 무시)."""
    return os.path.normcase(os.path.abspath(path))


def size_text(size: tuple[int, int] | None) -> str:
    return f"{size[0]}×{size[1]}" if size else ""


class FileTableModel(QAbstractTableModel):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._items: list[ImageItem] = []
        self._keys: set[str] = set()
        self._thumbs: dict[str, QPixmap] = {}
        self._loaded: set[str] = set()
        self._options = ResizeOptions()

    # ---- Qt 모델 인터페이스 ----
    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._items)

    def columnCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(HEADERS)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if orientation == Qt.Horizontal and role == Qt.DisplayRole:
            return HEADERS[section]
        return None

    def data(self, index: QModelIndex, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        item = self._items[index.row()]
        key = path_key(item.path)
        col = index.column()

        if role == Qt.DisplayRole:
            if col == COL_NAME:
                return item.path.name
            if col == COL_ORIG:
                if item.orig_size:
                    return size_text(item.orig_size)
                return "" if key in self._loaded else "읽는 중…"
            if col == COL_TARGET:
                if not item.orig_size:
                    return ""
                if not item.target_size:
                    return "—"
                text = size_text(item.target_size)
                if item.target_size == item.orig_size:
                    text += " (원본 유지)"
                return text
            if col == COL_STATUS:
                return item.status.value
        elif role == Qt.DecorationRole and col == COL_THUMB:
            return self._thumbs.get(key)
        elif role == Qt.ToolTipRole:
            if col == COL_NAME:
                return str(item.path)
            if col == COL_STATUS and item.error:
                return item.error
            if col == COL_TARGET and item.target_size and item.target_size == item.orig_size:
                return "원본이 목표보다 작아 확대하지 않고 원본 크기를 유지합니다."
        elif role == Qt.ForegroundRole and col == COL_STATUS:
            return STATUS_COLORS.get(item.status)
        elif role == Qt.TextAlignmentRole and col in (COL_ORIG, COL_TARGET, COL_STATUS):
            return int(Qt.AlignVCenter | Qt.AlignLeft)
        return None

    # ---- 목록 조작 ----
    @property
    def items(self) -> list[ImageItem]:
        return self._items

    def add_paths(self, paths: list[Path]) -> tuple[list[ImageItem], int]:
        """새 파일만 추가한다. 반환: (추가된 항목, 중복으로 제외한 수)."""
        new_items: list[ImageItem] = []
        dup = 0
        for p in paths:
            key = path_key(p)
            if key in self._keys:
                dup += 1
                continue
            self._keys.add(key)
            new_items.append(ImageItem(path=Path(p)))
        if new_items:
            start = len(self._items)
            self.beginInsertRows(QModelIndex(), start, start + len(new_items) - 1)
            self._items.extend(new_items)
            self.endInsertRows()
        return new_items, dup

    def remove_rows(self, rows: list[int]) -> None:
        for row in sorted(set(rows), reverse=True):
            if 0 <= row < len(self._items):
                self.beginRemoveRows(QModelIndex(), row, row)
                item = self._items.pop(row)
                key = path_key(item.path)
                self._keys.discard(key)
                self._thumbs.pop(key, None)
                self._loaded.discard(key)
                self.endRemoveRows()

    def clear(self) -> None:
        self.beginResetModel()
        self._items.clear()
        self._keys.clear()
        self._thumbs.clear()
        self._loaded.clear()
        self.endResetModel()

    # ---- 크기 정보 ----
    def set_options(self, options: ResizeOptions) -> None:
        """설정이 바뀌면 모든 항목의 결과 크기를 다시 계산한다."""
        self._options = options
        for item in self._items:
            self._recalc(item)
        if self._items:
            self.dataChanged.emit(self.index(0, COL_TARGET), self.index(len(self._items) - 1, COL_TARGET))

    def _recalc(self, item: ImageItem) -> None:
        if not item.orig_size:
            item.target_size = None
            return
        try:
            item.target_size = calc_target_size(*item.orig_size, self._options)
        except ValueError:
            item.target_size = None

    def set_info(self, path: str, size, pixmap: QPixmap | None, error: str) -> None:
        """백그라운드에서 읽은 원본 크기·썸네일을 반영한다."""
        key = path_key(path)
        if key not in self._keys:
            return  # 그사이 목록에서 지워진 파일
        row = next(i for i, it in enumerate(self._items) if path_key(it.path) == key)
        item = self._items[row]
        self._loaded.add(key)
        item.orig_size = tuple(size) if size else None
        if error:
            item.status = ItemStatus.FAILED
            item.error = error
        if pixmap is not None:
            self._thumbs[key] = pixmap
        self._recalc(item)
        self.dataChanged.emit(self.index(row, 0), self.index(row, len(HEADERS) - 1))

    def refresh_row(self, item: ImageItem) -> None:
        try:
            row = self._items.index(item)
        except ValueError:
            return
        self.dataChanged.emit(self.index(row, 0), self.index(row, len(HEADERS) - 1))
