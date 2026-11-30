"""작업 중 생긴 임시 파일 정리 (셸에서 rm 대신 사용).

사용:
  python scripts/clean.py <ep>            # build/ 안의 임시 폴더(tmp, scan, frames, candidates, search, calib, check, segments)
  python scripts/clean.py <ep> --all      # build/ 전체 (렌더 중간 결과 포함, output/·assets/·audio/는 유지)
  python scripts/clean.py --root          # 레포 최상위 build/ (에피소드 없이 검색한 결과)
  python scripts/clean.py <ep> --bad-assets   # assets/ 안의 확장자가 잘못된 파일·받다 만 .part 파일만 삭제
"""
import argparse
import shutil

from common import ASSET_EXT, ROOT, episode_dir

TEMP_DIRS = ("tmp", "scan", "frames", "candidates", "search", "calib", "check", "segments")


def rm(p):
    if p.exists():
        shutil.rmtree(p) if p.is_dir() else p.unlink()
        print("  삭제:", p.relative_to(ROOT))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("episode", nargs="?")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--root", action="store_true")
    ap.add_argument("--bad-assets", action="store_true")
    a = ap.parse_args()
    if a.root:
        rm(ROOT / "build")
        return
    if a.bad_assets:
        for f in sorted((episode_dir(a.episode) / "assets").glob("*")):
            if f.is_file() and (f.suffix.lower() not in ASSET_EXT or f.name.endswith(".part")):
                rm(f)
        print("[정리 완료]")
        return
    build = episode_dir(a.episode) / "build"
    if a.all:
        rm(build)
    else:
        for d in TEMP_DIRS:
            rm(build / d)
    print("[정리 완료]")


if __name__ == "__main__":
    main()
