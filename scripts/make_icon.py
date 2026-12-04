# 작성: 2026-12-04 17:35
"""앱 아이콘(assets/icon.ico)을 Pillow로 그린다. 16/32/48/256px 포함.

실행: .\\.venv\\Scripts\\python.exe scripts\\make_icon.py
"""

from pathlib import Path

from PIL import Image, ImageDraw

SIZE = 256
BLUE = (47, 111, 222, 255)
WHITE = (255, 255, 255, 255)
LIGHT = (255, 255, 255, 110)


def draw_icon() -> Image.Image:
    img = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((8, 8, SIZE - 8, SIZE - 8), radius=48, fill=BLUE)
    # 큰 사진(반투명) 위에 작은 사진(흰색): "크기 줄이기"
    d.rounded_rectangle((44, 44, 212, 172), radius=14, outline=LIGHT, width=10)
    d.rounded_rectangle((44, 120, 150, 212), radius=12, fill=WHITE)
    d.polygon([(58, 198), (88, 160), (108, 182), (124, 166), (138, 198)], fill=BLUE)  # 산 모양
    d.ellipse((118, 132, 136, 150), fill=BLUE)  # 해
    # 대각선 축소 화살표
    d.line((200, 56, 160, 96), fill=WHITE, width=12)
    d.polygon([(150, 106), (150, 70), (186, 106)], fill=WHITE)
    return img


def main() -> None:
    out = Path(__file__).resolve().parents[1] / "assets" / "icon.ico"
    out.parent.mkdir(exist_ok=True)
    draw_icon().save(out, sizes=[(16, 16), (32, 32), (48, 48), (256, 256)])
    draw_icon().save(out.with_suffix(".png"))  # 창 아이콘·README용
    print(f"아이콘 저장: {out}")


if __name__ == "__main__":
    main()
