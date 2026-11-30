"""긴 기록 필름을 훑어보는 도구: 일정 간격 프레임을 타임스탬프와 함께 격자 이미지로 저장.
여기서 좋은 순간을 골라 episode.json 컷의 start(초)로 지정한다.

사용:
  python scripts/scan_video.py 001-apollo13 <nasa_id 또는 assets 파일명> [--every 4] [--from 0] [--to 0]
결과: episodes/<ep>/build/scan/<key>_p01.jpg ... (한 장에 24프레임, 각 칸에 시작 초 표시)
"""
import argparse
import shutil

from PIL import Image, ImageDraw, ImageFont

from common import ROOT, duration, episode_dir, find_asset_file, run, safe_name

COLS, ROWS, TW = 4, 6, 360


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("episode")
    ap.add_argument("key")
    ap.add_argument("--every", type=float, default=4.0)
    ap.add_argument("--from", dest="t0", type=float, default=0.0)
    ap.add_argument("--to", dest="t1", type=float, default=0.0)
    a = ap.parse_args()
    ep = episode_dir(a.episode)
    key = safe_name(a.key.rsplit(".", 1)[0] if (ep / "assets" / a.key).exists() else a.key)
    src = find_asset_file(ep, key)
    if not src:
        raise SystemExit(f"[오류] assets/{key}.* 없음 — fetch_nasa.py로 먼저 받으세요")
    total = duration(src)
    t1 = a.t1 or total
    tmp = ep / "build" / "scan" / f"_{key}"
    if tmp.exists():
        shutil.rmtree(tmp)
    tmp.mkdir(parents=True)
    run(["ffmpeg", "-y", "-ss", f"{a.t0:.2f}", "-i", src, "-t", f"{t1 - a.t0:.2f}",
         "-vf", f"fps=1/{a.every},scale={TW}:-2", "-q:v", "4", tmp / "f_%05d.jpg"])
    frames = sorted(tmp.glob("f_*.jpg"))
    font = ImageFont.truetype(str(ROOT / "fonts" / "Pretendard-ExtraBold.otf"), 26)
    per = COLS * ROWS
    pages = []
    for p in range(0, len(frames), per):
        chunk = frames[p:p + per]
        th = Image.open(chunk[0]).height
        sheet = Image.new("RGB", (COLS * TW, ROWS * (th + 4)), "black")
        d = ImageDraw.Draw(sheet)
        for j, f in enumerate(chunk):
            t = a.t0 + (p + j) * a.every
            x, y = (j % COLS) * TW, (j // COLS) * (th + 4)
            sheet.paste(Image.open(f), (x, y))
            label = f"{int(t // 60)}:{t % 60:04.1f} ({t:.0f}s)"
            d.rectangle([x, y, x + 200, y + 34], fill=(0, 0, 0))
            d.text((x + 6, y + 2), label, font=font, fill=(255, 212, 0))
        out = ep / "build" / "scan" / f"{key}_p{p // per + 1:02d}.jpg"
        sheet.save(out, quality=85)
        pages.append(out)
    shutil.rmtree(tmp)
    print(f"[훑어보기] {src.name} 길이 {total:.0f}s, {len(frames)}프레임(간격 {a.every}s) → {len(pages)}장")
    for p in pages:
        print("  ", p)


if __name__ == "__main__":
    main()
