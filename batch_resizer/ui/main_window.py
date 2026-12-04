# 작성: 2026-12-04 17:06
"""메인 창: 드롭 영역, 파일 목록, 변환 설정 패널, 진행률, 변환 실행."""

from __future__ import annotations

import os
import threading
from pathlib import Path

from PIL import Image, ImageOps
from PySide6.QtCore import QObject, QRunnable, QSize, Qt, QThread, QThreadPool, Signal
from PySide6.QtGui import QImage, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSlider,
    QSpinBox,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from ..core.batch import find_unwritable_dirs, output_dirs, run_batch
from ..core.models import ImageItem, ItemStatus, ResizeMode, ResizeOptions
from ..core.resizer import (
    DEFAULT_OUTPUT_DIR_NAME,
    FORMAT_EXT,
    SUPPORTED_EXTS,
    ResizeError,
    build_file_name,
    collect_image_paths,
    read_size,
)
from ..core.settings import BUILTIN_PRESETS, SettingsStore, apply_preset, preset_matches
from ..core.size_calc import MAX_PX
from .file_table_model import COL_NAME, COL_ORIG, COL_STATUS, COL_TARGET, COL_THUMB, FileTableModel

THUMB_PX = 48
QUICK_WIDTH = 700

FORMAT_CHOICES = [("원본 유지", None), ("JPG", "JPEG"), ("PNG", "PNG"), ("WebP", "WEBP")]

STYLE = """
#dropArea { border: 2px dashed palette(mid); border-radius: 8px; background: palette(alternate-base); }
#dropArea[active="true"] { border-color: #2f6fde; background: rgba(47, 111, 222, 0.10); }
#dropArea:disabled { color: palette(placeholder-text); }
#dropTitle { font-size: 15px; font-weight: 600; }
#hint { color: palette(placeholder-text); }
#error { color: #cf222e; }
#startButton { font-weight: 600; padding: 8px 20px; }
"""


# ---------------- 백그라운드 썸네일·크기 읽기 ----------------
class LoaderSignals(QObject):
    loaded = Signal(str, object, object, str)  # 경로, (w, h) 또는 None, QImage 또는 None, 오류


def make_thumbnail(path: Path, px: int) -> QImage:
    with Image.open(path) as im:
        im.draft(None, (px * 2, px * 2))  # JPEG은 작게 디코딩해 빠르게
        im = ImageOps.exif_transpose(im)
        im.thumbnail((px, px))
        rgba = im.convert("RGBA")
    data = rgba.tobytes("raw", "RGBA")
    return QImage(data, rgba.width, rgba.height, rgba.width * 4, QImage.Format_RGBA8888).copy()


class InfoLoader(QRunnable):
    def __init__(self, path: Path, thumb_px: int, signals: LoaderSignals) -> None:
        super().__init__()
        self.path, self.thumb_px, self.signals = path, thumb_px, signals

    def run(self) -> None:
        size, image, error = None, None, ""
        try:
            size = read_size(self.path)
        except ResizeError as e:
            error = str(e)
        else:
            try:
                image = make_thumbnail(self.path, self.thumb_px)
            except Exception:
                image = None  # 썸네일이 없어도 변환에는 지장 없음
        self.signals.loaded.emit(str(self.path), size, image, error)


# ---------------- 변환 작업 스레드 ----------------
class ConvertWorker(QThread):
    """UI 스레드 밖에서 core.batch.run_batch를 실행한다."""

    progress = Signal(int, int, object)  # 완료 수, 전체 수, ImageItem
    item_started = Signal(object)  # ImageItem

    def __init__(self, items: list[ImageItem], options: ResizeOptions, parent=None) -> None:
        super().__init__(parent)
        self.items, self.options = items, options
        self.cancel_event = threading.Event()
        self.result: tuple[int, list[ImageItem]] = (0, [])

    def run(self) -> None:
        self.result = run_batch(
            self.items,
            self.options,
            on_progress=lambda done, total, item: self.progress.emit(done, total, item),
            cancel_event=self.cancel_event,
            on_start=self.item_started.emit,
        )


# ---------------- 결과 요약 ----------------
class SummaryDialog(QDialog):
    def __init__(self, parent, total: int, ok: int, failed: list[ImageItem], cancelled: bool, open_dir: Path | None):
        super().__init__(parent)
        self.setWindowTitle("변환 취소됨" if cancelled else "변환 완료")
        self.setMinimumWidth(460)
        layout = QVBoxLayout(self)

        if cancelled:
            text = f"변환을 취소했습니다. {total}장 중 {ok + len(failed)}장 처리 ({ok}장 성공, {len(failed)}장 실패)"
        else:
            text = f"{total}장 중 {ok}장 성공, {len(failed)}장 실패"
        title = QLabel(text)
        title.setObjectName("dropTitle")
        title.setWordWrap(True)
        layout.addWidget(title)

        if failed:
            layout.addWidget(QLabel("실패한 파일"))
            details = QPlainTextEdit("\n".join(f"{it.path.name} — {it.error}" for it in failed))
            details.setReadOnly(True)
            details.setMinimumHeight(140)
            layout.addWidget(details)

        buttons = QDialogButtonBox()
        if open_dir and open_dir.exists():
            open_button = buttons.addButton("출력 폴더 열기", QDialogButtonBox.ActionRole)
            open_button.clicked.connect(lambda: os.startfile(str(open_dir)))
        close_button = buttons.addButton("닫기", QDialogButtonBox.AcceptRole)
        close_button.setDefault(True)
        buttons.accepted.connect(self.accept)
        layout.addWidget(buttons)


# ---------------- 드롭 영역 ----------------
class DropArea(QFrame):
    add_clicked = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("dropArea")
        self.setMinimumHeight(110)
        title = QLabel("여기에 사진이나 폴더를 끌어다 놓으세요")
        title.setObjectName("dropTitle")
        hint = QLabel("폴더는 하위 폴더까지 포함 · JPG, PNG, BMP, GIF, TIFF, WebP")
        hint.setObjectName("hint")
        button = QPushButton("파일 추가…")
        button.clicked.connect(self.add_clicked)
        layout = QVBoxLayout(self)
        layout.addStretch()
        for w in (title, hint):
            layout.addWidget(w, alignment=Qt.AlignHCenter)
        layout.addSpacing(4)
        layout.addWidget(button, alignment=Qt.AlignHCenter)
        layout.addStretch()
        self.set_active(False)

    def set_active(self, on: bool) -> None:
        self.setProperty("active", on)
        self.style().unpolish(self)
        self.style().polish(self)


# ---------------- 메인 창 ----------------
class MainWindow(QMainWindow):
    def __init__(self, store: SettingsStore | None = None) -> None:
        super().__init__()
        self.setWindowTitle("일괄 이미지 리사이저")
        self.setMinimumSize(960, 640)
        self.setAcceptDrops(True)
        self.setStyleSheet(STYLE)

        self.model = FileTableModel(self)
        self._ready = False  # 위젯을 다 만들기 전에는 설정 변경 처리를 하지 않음
        self._running = False
        self._closing = False
        self._worker: ConvertWorker | None = None
        self._output_dir: Path | None = None
        self._remembered = {"w": QUICK_WIDTH, "h": QUICK_WIDTH}  # 비활성화된 칸의 마지막 값
        self._signals = LoaderSignals()
        self._signals.loaded.connect(self._on_info_loaded)

        self._store = store or SettingsStore()
        self._store.load()

        central = QWidget()
        root = QVBoxLayout(central)
        top = QHBoxLayout()
        top.addLayout(self._build_left(), stretch=1)
        top.addWidget(self._build_settings())
        root.addLayout(top, stretch=1)
        root.addLayout(self._build_bottom())
        self.setCentralWidget(central)
        self.statusBar()

        self._refresh_presets()
        self.apply_options(self._store.last)  # 지난번 설정 복원
        self._update_counts()

    # ================= 화면 구성 =================
    def _build_left(self) -> QVBoxLayout:
        self.drop_area = DropArea()
        self.drop_area.add_clicked.connect(self._choose_files)

        self.table = QTableView()
        self.table.setModel(self.model)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(True)
        self.table.setIconSize(QSize(THUMB_PX, THUMB_PX))
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(THUMB_PX + 8)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(COL_THUMB, QHeaderView.Fixed)
        self.table.setColumnWidth(COL_THUMB, THUMB_PX + 16)
        header.setSectionResizeMode(COL_NAME, QHeaderView.Stretch)
        for col, width in ((COL_ORIG, 110), (COL_TARGET, 160), (COL_STATUS, 80)):
            header.setSectionResizeMode(col, QHeaderView.Interactive)
            self.table.setColumnWidth(col, width)
        self.table.selectionModel().selectionChanged.connect(self._update_counts)
        QShortcut(QKeySequence.Delete, self.table, activated=self._remove_selected)

        self.count_label = QLabel()
        self.retry_button = QPushButton("실패 항목 다시 변환")
        self.retry_button.clicked.connect(lambda: self._start(only_failed=True))
        self.remove_button = QPushButton("선택 삭제")
        self.remove_button.clicked.connect(self._remove_selected)
        self.clear_button = QPushButton("전체 비우기")
        self.clear_button.clicked.connect(self._clear_all)
        footer = QHBoxLayout()
        footer.addWidget(self.count_label)
        footer.addStretch()
        footer.addWidget(self.retry_button)
        footer.addWidget(self.remove_button)
        footer.addWidget(self.clear_button)

        layout = QVBoxLayout()
        layout.addWidget(self.drop_area)
        layout.addWidget(self.table, stretch=1)
        layout.addLayout(footer)
        return layout

    def _build_settings(self) -> QGroupBox:
        box = QGroupBox("변환 설정")
        box.setFixedWidth(320)
        self.settings_box = box
        layout = QVBoxLayout(box)

        layout.addWidget(QLabel("프리셋"))
        preset_row = QHBoxLayout()
        self.preset_combo = QComboBox()
        self.preset_combo.activated.connect(self._on_preset_chosen)
        self.preset_save_button = QPushButton("저장")
        self.preset_save_button.setToolTip("현재 설정을 프리셋으로 저장")
        self.preset_save_button.clicked.connect(self._save_preset)
        self.preset_delete_button = QPushButton("삭제")
        self.preset_delete_button.clicked.connect(self._delete_preset)
        preset_row.addWidget(self.preset_combo, stretch=1)
        preset_row.addWidget(self.preset_save_button)
        preset_row.addWidget(self.preset_delete_button)
        layout.addLayout(preset_row)

        layout.addSpacing(8)
        layout.addWidget(QLabel("크기 조정 방식"))
        self.mode_combo = QComboBox()
        for mode in ResizeMode:
            self.mode_combo.addItem(mode.label, mode)
        self.mode_combo.currentIndexChanged.connect(self._on_mode_changed)
        layout.addWidget(self.mode_combo)

        grid = QGridLayout()
        self.width_spin = self._make_spin()
        self.height_spin = self._make_spin()
        self.quick_button = QPushButton(f"{QUICK_WIDTH}px")
        self.quick_button.setToolTip(f"가로 고정 {QUICK_WIDTH}px로 설정")
        self.quick_button.clicked.connect(self._apply_quick_width)
        grid.addWidget(QLabel("가로"), 0, 0)
        grid.addWidget(self.width_spin, 0, 1)
        grid.addWidget(QLabel("px"), 0, 2)
        grid.addWidget(self.quick_button, 0, 3)
        grid.addWidget(QLabel("세로"), 1, 0)
        grid.addWidget(self.height_spin, 1, 1)
        grid.addWidget(QLabel("px"), 1, 2)
        grid.setColumnStretch(1, 1)
        layout.addLayout(grid)

        self.no_upscale_check = QCheckBox("원본보다 크게 만들지 않음")
        self.no_upscale_check.setChecked(True)
        self.no_upscale_check.toggled.connect(self._on_options_changed)
        layout.addWidget(self.no_upscale_check)

        layout.addSpacing(8)
        layout.addWidget(QLabel("저장 위치"))
        self.output_label = QLabel()
        self.output_label.setWordWrap(True)
        layout.addWidget(self.output_label)
        out_buttons = QHBoxLayout()
        change = QPushButton("변경…")
        change.clicked.connect(self._choose_output_dir)
        reset = QPushButton("기본값")
        reset.clicked.connect(self._reset_output_dir)
        out_buttons.addWidget(change)
        out_buttons.addWidget(reset)
        out_buttons.addStretch()
        layout.addLayout(out_buttons)

        layout.addSpacing(8)
        layout.addWidget(QLabel("출력 형식"))
        self.format_combo = QComboBox()
        for label, fmt in FORMAT_CHOICES:
            self.format_combo.addItem(label, fmt)
        self.format_combo.currentIndexChanged.connect(self._on_options_changed)
        layout.addWidget(self.format_combo)

        quality_row = QHBoxLayout()
        self.quality_title = QLabel("품질")
        self.quality_slider = QSlider(Qt.Horizontal)
        self.quality_slider.setRange(1, 100)
        self.quality_slider.setValue(90)
        self.quality_value = QLabel("90")
        self.quality_value.setMinimumWidth(28)
        self.quality_slider.valueChanged.connect(lambda v: self.quality_value.setText(str(v)))
        self.quality_slider.valueChanged.connect(self._on_options_changed)
        quality_row.addWidget(self.quality_title)
        quality_row.addWidget(self.quality_slider, stretch=1)
        quality_row.addWidget(self.quality_value)
        layout.addLayout(quality_row)

        layout.addSpacing(8)
        layout.addWidget(QLabel("파일명 규칙  ({name} {w} {h} {n})"))
        self.pattern_edit = QLineEdit("{name}_{w}x{h}")
        self.pattern_edit.textChanged.connect(self._on_options_changed)
        layout.addWidget(self.pattern_edit)
        self.pattern_preview = QLabel()
        self.pattern_preview.setObjectName("hint")
        layout.addWidget(self.pattern_preview)

        layout.addSpacing(8)
        self.metadata_check = QCheckBox("메타데이터(EXIF) 유지")
        self.metadata_check.setToolTip("끄면 촬영 정보·위치 정보를 지웁니다. 회전은 항상 반영됩니다.")
        self.metadata_check.toggled.connect(self._on_options_changed)
        layout.addWidget(self.metadata_check)

        layout.addStretch()
        return box

    def _make_spin(self) -> QSpinBox:
        spin = QSpinBox()
        spin.setRange(0, MAX_PX)
        spin.setSpecialValueText("자동")  # 0 = 이 모드에서 쓰지 않음
        spin.setAccelerated(True)
        spin.valueChanged.connect(self._on_options_changed)
        return spin

    def _build_bottom(self) -> QHBoxLayout:
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress_label = QLabel("0 / 0장")
        self.cancel_button = QPushButton("취소")
        self.cancel_button.setEnabled(False)
        self.cancel_button.clicked.connect(self._cancel)
        self.start_button = QPushButton("변환 시작")
        self.start_button.setObjectName("startButton")
        self.start_button.clicked.connect(lambda: self._start())
        layout = QHBoxLayout()
        layout.addWidget(self.progress, stretch=1)
        layout.addWidget(self.progress_label)
        layout.addWidget(self.cancel_button)
        layout.addSpacing(12)
        layout.addWidget(self.start_button)
        return layout

    # ================= 설정 =================
    def current_options(self) -> ResizeOptions:
        return ResizeOptions(
            mode=self.mode_combo.currentData(),
            width=self.width_spin.value() or None,
            height=self.height_spin.value() or None,
            no_upscale=self.no_upscale_check.isChecked(),
            output_dir=self._output_dir,
            name_pattern=self.pattern_edit.text(),
            output_format=self.format_combo.currentData(),
            quality=self.quality_slider.value(),
            keep_metadata=self.metadata_check.isChecked(),
        )

    def apply_options(self, o: ResizeOptions) -> None:
        """설정을 화면 위젯에 반영한다 (설정 복원·프리셋 적용)."""
        self._ready = False
        self.mode_combo.setCurrentIndex(self.mode_combo.findData(o.mode))
        if o.width:
            self._remembered["w"] = o.width
        if o.height:
            self._remembered["h"] = o.height
        for spin, value in ((self.width_spin, o.width), (self.height_spin, o.height)):
            spin.setMinimum(0)
            spin.setValue(value or 0)
        self._apply_mode_state()
        self.no_upscale_check.setChecked(o.no_upscale)
        self._output_dir = Path(o.output_dir) if o.output_dir else None
        self.format_combo.setCurrentIndex(max(0, self.format_combo.findData(o.output_format)))
        self.quality_slider.setValue(o.quality)
        self.pattern_edit.setText(o.name_pattern)
        self.metadata_check.setChecked(o.keep_metadata)
        self._ready = True
        self._on_options_changed()

    def _on_mode_changed(self) -> None:
        if not self._ready:
            return
        self._apply_mode_state()
        self._on_options_changed()

    def _apply_mode_state(self) -> None:
        """모드에서 쓰지 않는 칸은 비활성화하고 '자동'으로 표시한다."""
        mode = self.mode_combo.currentData()
        use_w = mode is not ResizeMode.HEIGHT
        use_h = mode is not ResizeMode.WIDTH
        for spin, used, key in ((self.width_spin, use_w, "w"), (self.height_spin, use_h, "h")):
            spin.blockSignals(True)
            if used:
                restore = spin.value() or self._remembered[key]
                spin.setMinimum(1)
                spin.setValue(restore)
                spin.setEnabled(True)
            else:
                if spin.value() > 0:
                    self._remembered[key] = spin.value()
                spin.setMinimum(0)
                spin.setValue(0)
                spin.setEnabled(False)
            spin.blockSignals(False)

    def _apply_quick_width(self) -> None:
        self.mode_combo.setCurrentIndex(self.mode_combo.findData(ResizeMode.WIDTH))
        self.width_spin.setValue(QUICK_WIDTH)

    def _choose_output_dir(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "저장 위치 선택", str(self._output_dir or Path.home()))
        if folder:
            self._output_dir = Path(folder)
            self._on_options_changed()

    def _reset_output_dir(self) -> None:
        self._output_dir = None
        self._on_options_changed()

    def _on_options_changed(self, *_) -> None:
        if not self._ready:
            return
        options = self.current_options()
        fmt = options.output_format
        quality_used = fmt in (None, "JPEG", "WEBP")
        for w in (self.quality_title, self.quality_slider, self.quality_value):
            w.setEnabled(quality_used)
        self.quality_slider.setToolTip(
            "원본이 JPG·WebP인 파일에 적용됩니다." if fmt is None else "JPG·WebP 저장 품질 (높을수록 용량이 커짐)"
        )
        self.output_label.setText(
            str(self._output_dir) if self._output_dir else f"원본 폴더 › {DEFAULT_OUTPUT_DIR_NAME}"
        )
        self._update_pattern_preview(options)
        self._sync_preset_combo(options)
        self.model.set_options(options)

    def _update_pattern_preview(self, options: ResizeOptions) -> None:
        first = next((it for it in self.model.items if it.target_size), None)
        src = first.path if first else Path("IMG_0412.jpg")
        size = first.target_size if first else (QUICK_WIDTH, 525)
        ext = FORMAT_EXT[options.output_format] if options.output_format else src.suffix.lower()
        try:
            name = build_file_name(options.name_pattern, src, size, 1)
        except ResizeError:
            self.pattern_preview.setObjectName("error")
            self.pattern_preview.setText("파일명 규칙이 올바르지 않습니다")
        else:
            self.pattern_preview.setObjectName("hint")
            self.pattern_preview.setText(f"예: {name}{ext}")
        self.pattern_preview.style().unpolish(self.pattern_preview)
        self.pattern_preview.style().polish(self.pattern_preview)

    # ================= 프리셋 =================
    def _refresh_presets(self, select: str | None = None) -> None:
        self.preset_combo.blockSignals(True)
        self.preset_combo.clear()
        self.preset_combo.addItem("직접 설정", None)
        for name in self._store.all_presets():
            self.preset_combo.addItem(name, name)
        self.preset_combo.blockSignals(False)
        if select:
            self.preset_combo.setCurrentIndex(max(0, self.preset_combo.findData(select)))
        elif self._ready:
            self._sync_preset_combo(self.current_options())
        self._update_preset_buttons()

    def _sync_preset_combo(self, options: ResizeOptions) -> None:
        """현재 설정과 일치하는 프리셋을 표시한다 (선택 중인 프리셋을 우선)."""
        presets = self._store.all_presets()
        selected = self.preset_combo.currentData()
        if selected in presets and preset_matches(options, presets[selected]):
            match = selected
        else:
            match = next((n for n, p in presets.items() if preset_matches(options, p)), None)
        self.preset_combo.setCurrentIndex(max(0, self.preset_combo.findData(match)) if match else 0)
        self._update_preset_buttons()

    def _update_preset_buttons(self) -> None:
        name = self.preset_combo.currentData()
        self.preset_delete_button.setEnabled(bool(name) and name not in BUILTIN_PRESETS)

    def _on_preset_chosen(self, index: int) -> None:
        name = self.preset_combo.itemData(index)
        if name:
            preset = self._store.all_presets()[name]
            self.apply_options(apply_preset(self.current_options(), preset))
            self.preset_combo.setCurrentIndex(self.preset_combo.findData(name))
            self._update_preset_buttons()

    def _save_preset(self) -> None:
        current = self.preset_combo.currentData()
        default = current if current and current not in BUILTIN_PRESETS else ""
        name, ok = QInputDialog.getText(self, "프리셋 저장", "프리셋 이름:", text=default)
        name = name.strip()
        if not ok or not name:
            return
        if name in BUILTIN_PRESETS:
            QMessageBox.warning(self, "프리셋 저장", "기본 제공 프리셋과 같은 이름은 쓸 수 없습니다.")
            return
        if name in self._store.presets:
            answer = QMessageBox.question(self, "프리셋 저장", f"'{name}' 프리셋이 이미 있습니다. 덮어쓸까요?")
            if answer != QMessageBox.Yes:
                return
        self._store.save_preset(name, self.current_options())
        self._persist()
        self._refresh_presets(select=name)
        self.statusBar().showMessage(f"'{name}' 프리셋을 저장했습니다", 5000)

    def _delete_preset(self) -> None:
        name = self.preset_combo.currentData()
        if not name or name in BUILTIN_PRESETS:
            return
        if QMessageBox.question(self, "프리셋 삭제", f"'{name}' 프리셋을 삭제할까요?") != QMessageBox.Yes:
            return
        self._store.delete_preset(name)
        self._persist()
        self._refresh_presets()
        self.statusBar().showMessage(f"'{name}' 프리셋을 삭제했습니다", 5000)

    def _persist(self) -> None:
        """현재 설정과 프리셋을 파일에 저장한다."""
        self._store.last = self.current_options()
        try:
            self._store.save()
        except OSError as e:
            self.statusBar().showMessage(f"설정을 저장하지 못했습니다: {e}", 8000)

    # ================= 파일 추가·삭제 =================
    def _choose_files(self) -> None:
        patterns = " ".join(f"*{ext}" for ext in sorted(SUPPORTED_EXTS))
        files, _ = QFileDialog.getOpenFileNames(self, "사진 추가", "", f"이미지 ({patterns});;모든 파일 (*)")
        if files:
            self.add_paths(files)

    def add_paths(self, raw_paths) -> None:
        if self._running:
            return
        files, skipped = collect_image_paths(raw_paths)
        new_items, dup = self.model.add_paths(files)
        thumb_px = round(THUMB_PX * self.devicePixelRatioF())
        for item in new_items:
            QThreadPool.globalInstance().start(InfoLoader(item.path, thumb_px, self._signals))

        parts = [f"{len(new_items)}장을 추가했습니다"]
        if skipped:
            parts.append(f"지원하지 않는 파일 {skipped}개를 건너뛰었습니다")
        if dup:
            parts.append(f"이미 목록에 있는 파일 {dup}개는 제외했습니다")
        self.statusBar().showMessage(" · ".join(parts), 8000)
        self._reset_progress()
        self._update_counts()

    def _on_info_loaded(self, path: str, size, image: QImage | None, error: str) -> None:
        pixmap = None
        if image is not None:
            pixmap = QPixmap.fromImage(image)
            pixmap.setDevicePixelRatio(self.devicePixelRatioF())
        self.model.set_info(path, size, pixmap, error)
        if self.model.items and self.model.items[0].path == Path(path):
            self._update_pattern_preview(self.current_options())
        self._update_counts()

    def _remove_selected(self) -> None:
        if self._running:
            return
        rows = [i.row() for i in self.table.selectionModel().selectedRows()]
        self.model.remove_rows(rows)
        self._reset_progress()
        self._update_counts()

    def _clear_all(self) -> None:
        if self._running:
            return
        self.model.clear()
        self._reset_progress()
        self._update_counts()

    def _reset_progress(self) -> None:
        self.progress.setRange(0, 1)
        self.progress.setValue(0)
        self.progress_label.setText(f"0 / {self.model.rowCount()}장")

    def _update_counts(self, *_) -> None:
        n = self.model.rowCount()
        idle = not self._running
        has_failed = any(it.status is ItemStatus.FAILED for it in self.model.items)
        self.count_label.setText(f"총 {n}장")
        self.remove_button.setEnabled(idle and self.table.selectionModel().hasSelection())
        self.clear_button.setEnabled(idle and n > 0)
        self.retry_button.setEnabled(idle and has_failed)
        self.start_button.setEnabled(idle and n > 0)

    # ================= 변환 실행 =================
    def _start(self, only_failed: bool = False) -> None:
        if self._running:
            return
        items = [it for it in self.model.items if not only_failed or it.status is ItemStatus.FAILED]
        if not items:
            return
        options = self.current_options()

        try:
            build_file_name(options.name_pattern, Path("a.jpg"), (1, 1), 1)
        except ResizeError:
            QMessageBox.warning(self, "변환 시작", "파일명 규칙이 올바르지 않습니다. {name} {w} {h} {n}만 쓸 수 있습니다.")
            return

        bad = find_unwritable_dirs(output_dirs(items, options))
        if bad:
            listing = "\n".join(str(d) for d in bad[:10])
            QMessageBox.warning(
                self, "저장할 수 없음", f"다음 폴더에 저장할 권한이 없습니다. 저장 위치를 바꿔 주세요.\n\n{listing}"
            )
            return

        if self._reuses_source_names(items, options):
            answer = QMessageBox.warning(
                self,
                "원본과 같은 이름",
                "저장 위치가 원본 폴더이고, 파일명 규칙 때문에 결과 파일이 원본과 같은 이름이 됩니다.\n"
                "원본은 덮어쓰지 않고 이름 뒤에 ' (1)'을 붙여 저장합니다.\n\n계속할까요?",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if answer != QMessageBox.Yes:
                return

        for it in items:
            it.status = ItemStatus.WAITING
            it.error = None
            it.output_path = None
            self.model.refresh_row(it)

        self._persist()
        self._run_options = options
        self.progress.setRange(0, len(items))
        self.progress.setValue(0)
        self.progress_label.setText(f"0 / {len(items)}장")
        self._set_running(True)

        worker = ConvertWorker(items, options, self)
        worker.progress.connect(self._on_progress)
        worker.item_started.connect(self.model.refresh_row)
        worker.finished.connect(self._on_finished)
        self._worker = worker
        worker.start()

    @staticmethod
    def _reuses_source_names(items: list[ImageItem], options: ResizeOptions) -> bool:
        """결과 파일이 원본 폴더에 원본과 같은 이름으로 저장되려 하는지."""
        for i, it in enumerate(items, start=1):
            out_dir = Path(options.output_dir) if options.output_dir else it.path.parent / DEFAULT_OUTPUT_DIR_NAME
            if os.path.normcase(os.path.abspath(out_dir)) != os.path.normcase(os.path.abspath(it.path.parent)):
                continue
            size = it.target_size or (0, 0)
            ext = FORMAT_EXT[options.output_format] if options.output_format else it.path.suffix.lower()
            try:
                name = build_file_name(options.name_pattern, it.path, size, i) + ext
            except ResizeError:
                continue
            if name.lower() == it.path.name.lower():
                return True
        return False

    def _set_running(self, on: bool) -> None:
        self._running = on
        self.settings_box.setEnabled(not on)
        self.drop_area.setEnabled(not on)
        self.setAcceptDrops(not on)
        self.cancel_button.setEnabled(on)
        self.cancel_button.setText("취소")
        self.start_button.setText("변환 중…" if on else "변환 시작")
        self._update_counts()

    def _on_progress(self, done: int, total: int, item: ImageItem) -> None:
        self.progress.setValue(done)
        self.progress_label.setText(f"{done} / {total}장")
        self.model.refresh_row(item)

    def _cancel(self) -> None:
        if self._worker:
            self._worker.cancel_event.set()
            self.cancel_button.setEnabled(False)
            self.cancel_button.setText("취소 중…")
            self.statusBar().showMessage("진행 중인 파일을 마치고 멈춥니다…")

    def _on_finished(self) -> None:
        worker = self._worker
        if worker is None:
            return
        self._worker = None
        ok, failed = worker.result
        cancelled = worker.cancel_event.is_set()
        total = len(worker.items)
        worker.deleteLater()
        self._set_running(False)
        for it in worker.items:
            self.model.refresh_row(it)
        if self._closing:
            return

        options = self._run_options
        open_dir = Path(options.output_dir) if options.output_dir else None
        if open_dir is None:
            first_ok = next((it for it in worker.items if it.output_path), None)
            open_dir = first_ok.output_path.parent if first_ok else None
        self.statusBar().showMessage(
            f"{'취소됨 · ' if cancelled else ''}{ok}장 성공, {len(failed)}장 실패", 10000
        )
        SummaryDialog(self, total, ok, failed, cancelled, open_dir).exec()

    # ================= 드래그앤드롭 =================
    def dragEnterEvent(self, event) -> None:
        if not self._running and event.mimeData().hasUrls():
            event.acceptProposedAction()
            self.drop_area.set_active(True)

    def dragLeaveEvent(self, event) -> None:
        self.drop_area.set_active(False)

    def dropEvent(self, event) -> None:
        self.drop_area.set_active(False)
        paths = [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]
        if paths:
            event.acceptProposedAction()
            self.add_paths(paths)

    # ================= 종료 =================
    def closeEvent(self, event) -> None:
        if self._running and self._worker:
            answer = QMessageBox.question(
                self, "종료", "변환이 진행 중입니다. 변환을 중단하고 종료할까요?", QMessageBox.Yes | QMessageBox.No
            )
            if answer != QMessageBox.Yes:
                event.ignore()
                return
            self._closing = True
            self._worker.cancel_event.set()
            self._worker.wait()  # 진행 중인 파일만 마치고 끝남
        self._closing = True
        self._persist()
        pool = QThreadPool.globalInstance()
        pool.clear()  # 아직 시작하지 않은 썸네일 작업 취소
        pool.waitForDone(3000)
        super().closeEvent(event)
