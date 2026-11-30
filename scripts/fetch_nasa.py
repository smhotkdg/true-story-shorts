"""NASA Image and Video Library에서 소재를 찾고 내려받아 출처를 기록.

사용:
  python scripts/fetch_nasa.py --search "Apollo 13 mission control" --type video   # 자유 검색 + 썸네일
  python scripts/fetch_nasa.py 001-apollo13 --candidates                          # nasa_id 빈 컷의 후보
  python scripts/fetch_nasa.py 001-apollo13                                       # 모든 컷 소재 다운로드 + sources.json

episode.json 의 각 장면은 shots(컷 목록)를 가짐:
  {"type": "video", "nasa_id": "...", "start": 1173, "query": "..."}  ← 같은 nasa_id 필름을 여러 컷에서 start만 바꿔 재사용 가능
소재 파일은 assets/<nasa_id>.<확장자> 로 한 번만 저장됨.
"""
import argparse
import json
import re
import sys
import urllib.parse
import urllib.request

from common import (ROOT, episode_dir, find_asset_file, load_episode, read_json, safe_name, scene_shots,
                    write_json)

API = "https://images-api.nasa.gov"
UA = {"User-Agent": "true-story-shorts/1.0"}
RISK = re.compile(r"©|copyright|courtesy of|getty|reuters|associated press|\bap photo\b|all rights reserved", re.I)


def get_json(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
        return json.loads(r.read().decode("utf-8"))


def download(url, dest):
    url = urllib.parse.quote(url, safe=":/?=&~%")
    tmp = dest.with_suffix(dest.suffix + ".part")
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=900) as r, open(tmp, "wb") as f:
        while True:
            chunk = r.read(1 << 20)
            if not chunk:
                break
            f.write(chunk)
    tmp.replace(dest)


def search(query, media_type, n=10):
    q = urllib.parse.urlencode({"q": query, "media_type": media_type})
    items = get_json(f"{API}/search?{q}")["collection"]["items"]
    out = []
    for it in items[:n]:
        d = it["data"][0]
        thumb = next((l["href"] for l in it.get("links", []) if l.get("render") == "image" or "thumb" in l["href"]), None)
        credit = " ".join(str(d.get(k, "")) for k in ("photographer", "secondary_creator")).strip()
        out.append({"nasa_id": d["nasa_id"], "title": d.get("title", ""), "date": d.get("date_created", "")[:10],
                    "center": d.get("center", ""), "description": d.get("description", ""), "credit": credit,
                    "risk": bool(RISK.search(d.get("description", "") + " " + credit)), "thumb": thumb})
    return out


def meta(nasa_id):
    items = get_json(f"{API}/search?{urllib.parse.urlencode({'nasa_id': nasa_id})}")["collection"]["items"]
    if not items:
        sys.exit(f"[오류] nasa_id 없음: {nasa_id}")
    return items[0]["data"][0]


def pick_file(nasa_id, media_type):
    files = [i["href"] for i in get_json(f"{API}/asset/{urllib.parse.quote(nasa_id)}")["collection"]["items"]]
    prefs = ["~orig.mp4", "~large.mp4", "~medium.mp4", "~mobile.mp4", ".mp4", ".mov"] if media_type == "video" \
        else ["~orig.jpg", "~large.jpg", "~orig.png", "~medium.jpg", ".jpg", ".png", ".tif"]
    for p in prefs:
        for f in files:
            if f.lower().endswith(p.lower()):
                return f
    sys.exit(f"[오류] {nasa_id}: 받을 파일을 못 찾음 ({files[:5]})")


def write_candidates(path_md, thumb_dir, header, results, prefix):
    thumb_dir.mkdir(parents=True, exist_ok=True)
    lines = [header]
    for k, c in enumerate(results, 1):
        tname = f"{prefix}_c{k:02d}.jpg"
        if c["thumb"]:
            try:
                download(c["thumb"], thumb_dir / tname)
            except Exception:
                tname = "(썸네일 실패)"
        flag = " ⚠권리확인(사용 금지)" if c["risk"] else ""
        lines.append(f"- c{k:02d} `{c['nasa_id']}` {c['title']} ({c['date']}, {c['center']}){flag} — {tname}")
    with open(path_md, "a", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("episode", nargs="?")
    ap.add_argument("--candidates", action="store_true")
    ap.add_argument("--search")
    ap.add_argument("--type", default="video", choices=["video", "image"])
    ap.add_argument("--n", type=int, default=12)
    a = ap.parse_args()

    if a.search:
        out_dir = (episode_dir(a.episode) / "build" if a.episode else ROOT / "build") / "search"
        slug = safe_name(a.search)[:40]
        md = out_dir / f"{slug}_{a.type}.md"
        out_dir.mkdir(parents=True, exist_ok=True)
        md.write_text("", encoding="utf-8")
        res = search(a.search, a.type, a.n)
        write_candidates(md, out_dir, f"# 검색: {a.search} ({a.type}) — {len(res)}건\n", res, f"{slug}_{a.type}")
        print(md.read_text(encoding="utf-8"))
        print(f"[썸네일] {out_dir}")
        return

    if not a.episode:
        sys.exit("에피소드를 지정하세요")
    ep = episode_dir(a.episode)
    episode = load_episode(ep)

    if a.candidates:
        cdir = ep / "build" / "candidates"
        cdir.mkdir(parents=True, exist_ok=True)
        md = cdir / "candidates.md"
        md.write_text(f"# {ep.name} 컷 후보 (nasa_id가 빈 컷만)\n\n", encoding="utf-8")
        cnt = 0
        for i, s in enumerate(episode["scenes"], 1):
            for k, sh in enumerate(scene_shots(s), 1):
                if sh.get("nasa_id"):
                    continue
                cnt += 1
                res = search(sh["query"], sh["type"], a.n)
                write_candidates(md, cdir, f"## 장면 {i} 컷 {k} ({sh['type']}) — 검색어: {sh['query']}\n> {s['text']}\n",
                                 res, f"s{i:02d}_{k}")
        print(f"[후보] 빈 컷 {cnt}개 → {md}")
        return

    # 다운로드
    adir = ep / "assets"
    adir.mkdir(exist_ok=True)
    src_path = ep / "sources.json"
    old = read_json(src_path) if src_path.exists() else []
    sources = {s["nasa_id"]: s for s in old if "nasa_id" in s}
    # 예전 방식(assets/sNN.ext) 파일 재활용
    old_scene_map = {s.get("scene"): s["nasa_id"] for s in old if s.get("scene")}
    for scene_no, nid in old_scene_map.items():
        for p in adir.glob(f"s{scene_no:02d}.*"):
            target = adir / f"{safe_name(nid)}{p.suffix}"
            if not target.exists():
                p.rename(target)
                print(f"  (기존 파일 재사용: {p.name} → {target.name})")

    changed = False
    used = {}
    for i, s in enumerate(episode["scenes"], 1):
        shots = scene_shots(s)
        for k, sh in enumerate(shots, 1):
            if not sh.get("nasa_id"):
                found = [c for c in search(sh["query"], sh["type"]) if not c["risk"]]
                if not found:
                    sys.exit(f"[오류] 장면 {i} 컷 {k}: '{sh['query']}' 결과 없음 — 검색어를 바꾸세요")
                sh["nasa_id"] = found[0]["nasa_id"]
                changed = True
                print(f"  (장면 {i} 컷 {k}: nasa_id 미지정 → 1순위 {sh['nasa_id']} 자동 선택)")
            used.setdefault(sh["nasa_id"], {"type": sh["type"], "shots": []})["shots"].append(f"{i}-{k}")
        if "visual" in s and "shots" not in s:
            s["shots"] = [s.pop("visual")]
            changed = True
    if changed:
        write_json(ep / "episode.json", episode)

    for nid, u in used.items():
        key = safe_name(nid)
        if not find_asset_file(ep, key):
            url = pick_file(nid, u["type"])
            ext = "." + url.rsplit(".", 1)[-1].lower()
            print(f"[다운로드] {nid} ({u['type']}) → {key}{ext}")
            download(url, adir / f"{key}{ext}")
        else:
            print(f"[있음] {nid}")
        if nid not in sources or "credit" not in sources[nid]:
            d = meta(nid)
            text = " ".join(str(d.get(k, "")) for k in ("description", "photographer", "secondary_creator"))
            warn = bool(RISK.search(text))
            sources[nid] = {"nasa_id": nid, "title": d.get("title"), "date_created": d.get("date_created"),
                            "center": d.get("center"), "credit": text.strip()[:300] if warn else "NASA",
                            "url": f"https://images.nasa.gov/details/{urllib.parse.quote(nid)}",
                            "license": "NASA media — generally not subject to U.S. copyright",
                            "rights_warning": warn}
        sources[nid]["used_in"] = u["shots"]
        sources[nid].pop("scene", None)
    final = [sources[n] for n in used]
    write_json(src_path, final)
    bad = [s["nasa_id"] for s in final if s["rights_warning"]]
    print(f"[완료] 소재 {len(final)}개, sources.json 기록. {'⚠ 권리 확인 필요: ' + str(bad) if bad else '권리 경고 없음'}")


if __name__ == "__main__":
    main()
