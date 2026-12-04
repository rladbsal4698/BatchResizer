@echo off
rem 작성: 2026-12-04 17:35
rem 일괄 이미지 리사이저 exe 빌드: 결과는 dist\BatchResizer.exe
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo [오류] .venv 가상환경이 없습니다. README의 "개발 환경" 항목을 먼저 진행하세요.
    exit /b 1
)

echo [1/3] 테스트 실행
.venv\Scripts\python.exe -m pytest -q || exit /b 1

echo [2/3] 아이콘 생성
.venv\Scripts\python.exe scripts\make_icon.py || exit /b 1

echo [3/3] exe 빌드
.venv\Scripts\pyinstaller.exe --noconfirm --clean --onefile --windowed ^
    --name BatchResizer ^
    --icon assets\icon.ico ^
    --add-data "assets\icon.png;assets" ^
    --paths . ^
    --exclude-module tkinter ^
    --exclude-module pytest ^
    batch_resizer\main.py || exit /b 1

echo.
echo 완료: dist\BatchResizer.exe
