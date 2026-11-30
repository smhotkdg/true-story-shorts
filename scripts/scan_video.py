"""긴 기록 필름을 훑어보는 도구: 일정 간격 프레임을 타임스탬프와 함께 격자 이미지로 저장.
여기서 좋은 순간을 골라 episode.json 컷의 start(초)로 지정한다.

사용:
  python scripts/scan_video.py <ep> <소재 키|assets 파일명|영상 파일 경로> [--every 4] [--from 0] [--to 0]
                               [--cols 4] [--rows 6] [--width 360]
  예) 촘촘히 1초 간격으로 작게:  --every 1 --cols 10 --rows 8 --width 192
결과: episodes/<ep>/build/scan/<key>_p01.jpg ... (각 칸에 시작 초 표시)
임시 파일은 스크립트가 알아서 만들고 지운다 (셸에서 rm 불필요).
"""
import argparse
import shutil

from PIL import Image, ImageDraw, ImageFont

from pathlib import Path

from common import ROOT, duration, episode_dir, find_asset_file, run, safe_name


def resolve_src(ep, key):
    """소재 키(nasa_id, ia_xxx, px_123), assets 파일명, 또는 실제 파일 경로를 받아 파일 경로 반환."""
    p = Path(key)
    if p.is_file():
        return p.resolve(), safe_name(p.stem)
    if (ep / "assets" / key).is_file():
        return (ep / "assets" / key).resolve(), safe_name(Path(key).stem)
    k = safe_name(key)
    f = find_asset_file(ep, k)
    if not f:
        raise SystemExit(f"[오류] '{key}' 소재 없음 — fetch.py로 먼저 받거나 파일 경로를 주세요")
    return f, k


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("episode")
    ap.add_argument("key")
    ap.add_argument("--every", type=float, default=4.0)
    ap.add_argument("--from", dest="t0", type=float, default=0.0)
    ap.add_argument("--to", dest="t1", type=float, default=0.0)
    ap.add_argument("--cols", type=int, default=4)
    ap.add_argument("--rows", type=int, default=6)
    ap.add_argument("--width", type=int, default=360)
    a = ap.parse_args()
    COLS, ROWS, TW = a.cols, a.rows, a.width
    ep = episode_dir(a.episode)
    src, key = resolve_src(ep, a.key)
    total = duration(src)
    t1 = a.t1 or total
    tmp = ep / "build" / "scan" / f"_{key}"
    if tmp.exists():
        shutil.rmtree(tmp)
    tmp.mkdir(parents=True)
    run(["ffmpeg", "-y", "-ss", f"{a.t0:.2f}", "-i", src, "-t", f"{t1 - a.t0:.2f}",
         "-vf", f"fps=1/{a.every},scale={TW}:-2", "-q:v", "4", tmp / "f_%05d.jpg"])
    frames = sorted(tmp.glob("f_*.jpg"))
    font = ImageFont.truetype(str(ROOT / "fonts" / "Pretendard-ExtraBold.otf"), max(14, TW // 14))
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
            d.rectangle([x, y, x + int(TW * 0.6), y + max(16, TW // 11)], fill=(0, 0, 0))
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
