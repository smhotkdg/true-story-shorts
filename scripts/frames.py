"""소재 영상의 정보(길이·해상도)를 보거나, 특정 시각의 프레임을 크게 뽑아 확인하는 도구.

사용:
  python scripts/frames.py <ep> <소재 키|assets 파일명|파일 경로> --info
  python scripts/frames.py <ep> <소재 키|...> --at 12.5 --at 30 [--width 960]
결과: episodes/<ep>/build/frames/<key>_<초>s.jpg
"""
import argparse

from common import episode_dir, probe, run
from scan_video import resolve_src


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("episode")
    ap.add_argument("key")
    ap.add_argument("--info", action="store_true")
    ap.add_argument("--at", type=float, action="append", default=[])
    ap.add_argument("--width", type=int, default=960)
    a = ap.parse_args()
    ep = episode_dir(a.episode)
    src, key = resolve_src(ep, a.key)
    info = probe(src)
    v = next((s for s in info["streams"] if s.get("codec_type") == "video"), {})
    print(f"[정보] {src.name}: {float(info['format'].get('duration', 0)):.1f}s, {v.get('width')}x{v.get('height')}, "
          f"{v.get('r_frame_rate', '')} fps, 오디오 {'있음' if any(s.get('codec_type') == 'audio' for s in info['streams']) else '없음'}")
    if a.info and not a.at:
        return
    out = ep / "build" / "frames"
    out.mkdir(parents=True, exist_ok=True)
    for t in a.at:
        dest = out / f"{key}_{t:07.2f}s.jpg"
        run(["ffmpeg", "-y", "-ss", f"{t:.3f}", "-i", src, "-frames:v", "1", "-vf", f"scale={a.width}:-2", "-q:v", "3", dest])
        print("  ", dest)


if __name__ == "__main__":
    main()
