"""NASA Image and Video Library에서 장면별 소재를 찾아 내려받고 출처를 기록.

사용:
  python scripts/fetch_nasa.py 001-apollo13 --candidates   # 장면별 후보 5개 + 썸네일 (build/candidates/)
  python scripts/fetch_nasa.py 001-apollo13                # nasa_id(없으면 1순위)로 다운로드 + sources.json
  python scripts/fetch_nasa.py 001-apollo13 --scene 3      # 특정 장면만 다시
"""
import argparse
import json
import re
import sys
import urllib.parse
import urllib.request

from common import episode_dir, load_episode, write_json, read_json

API = "https://images-api.nasa.gov"
UA = {"User-Agent": "true-story-shorts/1.0"}
RISK = re.compile(r"©|copyright|courtesy of|getty|reuters|associated press|\bap photo\b|all rights reserved", re.I)


def get_json(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
        return json.loads(r.read().decode("utf-8"))


def download(url, dest):
    url = urllib.parse.quote(url, safe=":/?=&~%")
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=600) as r, open(dest, "wb") as f:
        while True:
            chunk = r.read(1 << 20)
            if not chunk:
                break
            f.write(chunk)


def search(query, media_type):
    q = urllib.parse.urlencode({"q": query, "media_type": media_type})
    items = get_json(f"{API}/search?{q}")["collection"]["items"]
    out = []
    for it in items:
        d = it["data"][0]
        thumb = next((l["href"] for l in it.get("links", []) if l.get("render") == "image" or "thumb" in l["href"]), None)
        out.append({"nasa_id": d["nasa_id"], "title": d.get("title", ""), "date": d.get("date_created", "")[:10],
                    "center": d.get("center", ""), "description": d.get("description", ""),
                    "credit": " ".join(str(d.get(k, "")) for k in ("photographer", "secondary_creator")).strip(),
                    "thumb": thumb})
    return out


def meta(nasa_id):
    q = urllib.parse.urlencode({"nasa_id": nasa_id})
    items = get_json(f"{API}/search?{q}")["collection"]["items"]
    if not items:
        sys.exit(f"[오류] nasa_id 없음: {nasa_id}")
    d = items[0]["data"][0]
    return d


def pick_file(nasa_id, media_type):
    files = [i["href"] for i in get_json(f"{API}/asset/{urllib.parse.quote(nasa_id)}")["collection"]["items"]]
    prefs = ["~orig.mp4", "~large.mp4", "~medium.mp4", "~mobile.mp4", ".mp4", ".mov"] if media_type == "video" \
        else ["~orig.jpg", "~large.jpg", "~orig.png", "~medium.jpg", ".jpg", ".png", ".tif"]
    for p in prefs:
        for f in files:
            if f.lower().endswith(p.lower()):
                return f
    sys.exit(f"[오류] {nasa_id}: 받을 파일을 못 찾음 ({files[:5]})")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("episode")
    ap.add_argument("--candidates", action="store_true")
    ap.add_argument("--scene", type=int)
    a = ap.parse_args()
    ep = episode_dir(a.episode)
    episode = load_episode(ep)
    scenes = list(enumerate(episode["scenes"], 1))
    if a.scene:
        scenes = [s for s in scenes if s[0] == a.scene]

    if a.candidates:
        cdir = ep / "build" / "candidates"
        cdir.mkdir(parents=True, exist_ok=True)
        lines = [f"# {ep.name} 소재 후보\n"]
        for i, s in scenes:
            v = s["visual"]
            lines.append(f"\n## 장면 {i} ({v['type']}) — 검색어: {v['query']}\n> {s['text']}\n")
            for k, c in enumerate(search(v["query"], v["type"])[:5], 1):
                flag = " ⚠권리확인" if RISK.search(c["description"] + " " + c["credit"]) else ""
                tname = f"s{i:02d}_c{k}.jpg"
                if c["thumb"]:
                    try:
                        download(c["thumb"], cdir / tname)
                    except Exception:
                        tname = "(썸네일 실패)"
                lines.append(f"- c{k} `{c['nasa_id']}` {c['title']} ({c['date']}, {c['center']}){flag} — {tname}")
        (cdir / "candidates.md").write_text("\n".join(lines), encoding="utf-8")
        print(f"[후보] {cdir / 'candidates.md'} (썸네일 포함)")
        return

    adir = ep / "assets"
    adir.mkdir(exist_ok=True)
    src_path = ep / "sources.json"
    sources = {s["scene"]: s for s in (read_json(src_path) if src_path.exists() else [])}
    for i, s in scenes:
        v = s["visual"]
        nid = v.get("nasa_id")
        if not nid:
            found = [c for c in search(v["query"], v["type"]) if not RISK.search(c["description"] + " " + c["credit"])]
            if not found:
                sys.exit(f"[오류] 장면 {i}: '{v['query']}' 결과 없음 — 검색어를 바꾸세요")
            nid = found[0]["nasa_id"]
            print(f"  (장면 {i}: nasa_id 미지정 → 1순위 {nid} 사용)")
        d = meta(nid)
        text = " ".join(str(d.get(k, "")) for k in ("description", "photographer", "secondary_creator"))
        warn = bool(RISK.search(text))
        url = pick_file(nid, v["type"])
        ext = "." + url.rsplit(".", 1)[-1].lower()
        for old in adir.glob(f"s{i:02d}.*"):
            old.unlink()
        dest = adir / f"s{i:02d}{ext}"
        print(f"[다운로드] 장면 {i}: {nid} → {dest.name}{'  ⚠권리확인 필요' if warn else ''}")
        download(url, dest)
        sources[i] = {"scene": i, "nasa_id": nid, "title": d.get("title"), "date_created": d.get("date_created"),
                      "center": d.get("center"), "credit": text.strip()[:300] if warn else "NASA",
                      "url": f"https://images.nasa.gov/details/{urllib.parse.quote(nid)}",
                      "file": url, "license": "NASA media — generally not subject to U.S. copyright",
                      "rights_warning": warn}
    write_json(src_path, [sources[k] for k in sorted(sources)])
    bad = [k for k, s in sources.items() if s["rights_warning"]]
    print(f"[완료] sources.json 기록. {'⚠ 권리 확인 필요 장면: ' + str(bad) if bad else '권리 경고 없음'}")


if __name__ == "__main__":
    main()
