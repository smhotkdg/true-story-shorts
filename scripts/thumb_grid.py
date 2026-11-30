"""후보 썸네일 여러 장을 파일명 라벨과 함께 한 장의 격자 이미지로 모은다 (후보를 한눈에 비교할 때).

사용:
  python scripts/thumb_grid.py <폴더> [--glob "s02_*.jpg"] [--cols 6] [--width 260] [--out 경로.jpg]
결과: 기본은 <폴더>/_grid.jpg
"""
import argparse
from pathlib import Path

from PIL import Image, ImageDraw

import common  # noqa: F401  (콘솔 UTF-8 설정)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("folder")
    ap.add_argument("--glob", default="*.jpg")
    ap.add_argument("--cols", type=int, default=6)
    ap.add_argument("--width", type=int, default=260)
    ap.add_argument("--out")
    a = ap.parse_args()
    folder = Path(a.folder)
    files = sorted(p for p in folder.glob(a.glob) if not p.name.startswith("_grid"))
    if not files:
        raise SystemExit(f"[오류] 이미지 없음: {folder}/{a.glob}")
    W = a.width
    H = int(W * 0.75) + 16
    rows = (len(files) + a.cols - 1) // a.cols
    sheet = Image.new("RGB", (W * a.cols, H * rows), "white")
    d = ImageDraw.Draw(sheet)
    for i, f in enumerate(files):
        x, y = (i % a.cols) * W, (i // a.cols) * H
        try:
            im = Image.open(f).convert("RGB")
            im.thumbnail((W - 4, H - 18))
            sheet.paste(im, (x + 2, y + 16))
        except Exception:
            pass
        d.text((x + 2, y + 2), f.stem[:40], fill="red")
    out = Path(a.out) if a.out else folder / "_grid.jpg"
    sheet.save(out, quality=88)
    print(f"[격자] {len(files)}장 → {out}")


if __name__ == "__main__":
    main()
