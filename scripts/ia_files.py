"""Internet Archive 항목의 라이선스와 동영상 파일 목록을 확인한다 (받기 전에 쓸 수 있는 항목인지 점검).

사용: python scripts/ia_files.py <identifier> [<identifier> ...]
"""
import sys

import common  # noqa: F401  (콘솔 UTF-8 설정)
from fetch import ia_meta, IA_OK

VID = (".mp4", ".mpeg", ".mpg", ".ogv", ".m4v", ".mov", ".avi")


def main():
    for ident in sys.argv[1:]:
        try:
            md, files = ia_meta(ident)
        except Exception as e:
            print(f"== {ident}: 메타데이터 실패 {e}")
            continue
        lic = md.get("licenseurl", "")
        coll = md.get("collection", "")
        ok = bool(IA_OK.search(lic or "")) or "prelinger" in str(coll)
        vids = [(f.get("name"), f.get("format"), int(f.get("size", 0) or 0) // 2**20) for f in files
                if str(f.get("name", "")).lower().endswith(VID)]
        print(f"== {ident} | {md.get('title')} | {md.get('year') or md.get('date')} | license={lic or '-'} | "
              f"collection={coll} | {'OK' if ok else '⚠'} | 파일 {len(files)}개")
        for v in vids[:8]:
            print(f"     {v[0]}  [{v[1]}] {v[2]}MB")


if __name__ == "__main__":
    main()
