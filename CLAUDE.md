<!-- 작성: 2026-12-04 17:06 -->
# CLAUDE.md

일괄 이미지 리사이저: 여러 사진을 드래그앤드롭하면 지정한 픽셀 크기로 한 번에 변환하는 Windows 데스크톱 앱 (Python + PySide6 + Pillow).

## 실행·테스트

```powershell
.\.venv\Scripts\python.exe -m pytest          # 테스트
.\.venv\Scripts\python.exe -m batch_resizer.main   # 앱 실행
.\.venv\Scripts\python.exe scripts\verify.py  # PRD 수용 기준 7개 점검 (성능 포함)
.\build.bat                                    # 테스트 → 아이콘 → PyInstaller, 결과 dist\BatchResizer.exe
```

항상 `.venv`의 Python을 사용한다. 의존성은 `requirements.txt`.
`build.bat`은 cmd가 읽을 수 있도록 CP949 인코딩 + CRLF 줄바꿈으로 저장해야 한다 (UTF-8/LF면 한글 줄이 깨져 명령으로 실행됨).
exe에 넣을 리소스는 `main.resource_path()`로 읽고, `build.bat`의 `--add-data`에 추가한다.

## 구조

- `batch_resizer/core/` — 변환 로직. `models.py`(ResizeMode, ResizeOptions, ImageItem), `size_calc.py`(결과 크기 계산 순수 함수), `resizer.py`, `batch.py`, `settings.py`
- `batch_resizer/ui/` — PySide6 화면
- `tests/` — pytest

## 규칙

- UI 문구와 주석은 한국어.
- `core` 패키지는 Qt(PySide6)를 import하지 않는다. UI 없이 pytest로 테스트할 수 있어야 한다.
- 기본 설정에서는 원본 파일을 절대 수정·덮어쓰지 않는다. 출력은 기본적으로 `원본 폴더\resized`.
- 기본 크기 설정은 가로 고정 700px, 확대 방지 켜짐.
- 새 파일 첫 줄에 작성 일시 주석: Python은 `# 작성: YYYY-MM-DD HH:MM`, Markdown은 `<!-- 작성: … -->`. 실제 현재 시각(`Get-Date -Format "yyyy-MM-dd HH:mm"`)을 사용. JSON처럼 주석이 안 되는 파일은 생략.
- 테스트는 pytest. 기능을 추가하면 core 로직에 테스트를 함께 추가한다.
