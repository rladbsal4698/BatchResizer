# 작성: 2026-12-04 17:06
"""앱 시작점. 실행: python -m batch_resizer.main"""

import sys
from pathlib import Path

from PySide6.QtCore import QLibraryInfo, QLocale, Qt, QTranslator
from PySide6.QtGui import QGuiApplication, QIcon
from PySide6.QtWidgets import QApplication

from batch_resizer.ui.main_window import MainWindow


def resource_path(relative: str) -> Path:
    """개발 중에는 프로젝트 루트, exe(PyInstaller)에서는 압축이 풀린 임시 폴더 기준 경로."""
    base = getattr(sys, "_MEIPASS", None)
    root = Path(base) if base else Path(__file__).resolve().parents[1]
    return root / relative


def main() -> None:
    if sys.platform == "win32":
        # 작업 표시줄에 python 아이콘 대신 앱 아이콘이 보이도록 별도 앱으로 등록
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("BatchResizer.App")

    # 125%·150% 배율에서도 선명하게 (배율을 반올림하지 않음)
    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv)
    app.setApplicationName("일괄 이미지 리사이저")
    icon = resource_path("assets/icon.png")
    if icon.exists():
        app.setWindowIcon(QIcon(str(icon)))

    # 파일 선택 창, 예/아니요 버튼 같은 Qt 기본 문구를 한국어로
    translator = QTranslator(app)
    if translator.load(QLocale(QLocale.Korean), "qtbase", "_", QLibraryInfo.path(QLibraryInfo.TranslationsPath)):
        app.installTranslator(translator)

    window = MainWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
