"""직접 내려받은 영상·사진을 에피소드 소재로 등록 (파일 복사 + sources.json 출처 기록).
예: API 키 없이 pexels.com 웹사이트에서 받은 스톡 영상.

사용:
  python scripts/add_local.py <ep> <내려받은 파일 경로> --id emu_run_01 \
      --url https://www.pexels.com/video/xxxx/ --license "Pexels License" --credit "Pexels / 작가 이름"
그다음 episode.json 컷에 {"source": "local", "type": "video", "id": "emu_run_01", "start": 0} 로 쓴다.

허용 라이선스만 등록할 것: 퍼블릭 도메인, CC0, CC BY(출처 표기), Pexels License, Pixabay Content License, Mixkit Free License.
"""
import argparse
import shutil
import sys
from pathlib import Path

from common import episode_dir, read_json, safe_name, write_json

OK = ("public domain", "cc0", "cc by", "pexels", "pixabay", "mixkit")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("episode")
    ap.add_argument("file")
    ap.add_argument("--id", required=True)
    ap.add_argument("--url", required=True, help="소재를 받은 원본 페이지 주소")
    ap.add_argument("--license", required=True)
    ap.add_argument("--credit", default="")
    a = ap.parse_args()
    lic = a.license.lower()
    if not any(k in lic for k in OK) or any(k in lic for k in ("by-sa", "by sa", "nc", "nd")):
        sys.exit(f"[오류] 허용되지 않는 라이선스: {a.license} (퍼블릭 도메인·CC0·CC BY·Pexels·Pixabay·Mixkit만)")
    src = Path(a.file)
    if not src.is_file():
        sys.exit(f"[오류] 파일 없음: {src}")
    ep = episode_dir(a.episode)
    key = safe_name(a.id)
    (ep / "assets").mkdir(exist_ok=True)
    dest = ep / "assets" / f"{key}{src.suffix.lower()}"
    shutil.copy2(src, dest)
    path = ep / "sources.json"
    data = read_json(path) if path.exists() else []
    data = [d for d in data if not (d.get("source") == "local" and d.get("id") == a.id)]
    data.append({"source": "local", "id": a.id, "title": src.name, "credit": a.credit or a.url, "url": a.url,
                 "license": a.license, "attribution_required": "cc by" in lic, "rights_warning": False, "used_in": []})
    write_json(path, data)
    print(f"[등록] {dest.name} ← {src.name} ({a.license})")


if __name__ == "__main__":
    main()
