"""작업 중 생긴 임시 파일 정리 (셸에서 rm 대신 사용).

사용:
  python scripts/clean.py <ep>            # build/ 안의 임시 폴더(tmp, scan, frames, candidates, search, calib, check, segments)
  python scripts/clean.py <ep> --all      # build/ 전체 (렌더 중간 결과 포함, output/·assets/·audio/는 유지)
  python scripts/clean.py --root          # 레포 최상위 build/ (에피소드 없이 검색한 결과)
"""
import argparse
import shutil

from common import ROOT, episode_dir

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
    a = ap.parse_args()
    if a.root:
        rm(ROOT / "build")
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
