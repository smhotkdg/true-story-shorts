"""여러 출처에서 소재를 찾고 내려받아 출처를 기록 (NASA · Internet Archive · Pexels).

출처(source):
  nasa     NASA Image and Video Library — 퍼블릭 도메인 (키 불필요)
  archive  Internet Archive — Prelinger 등 퍼블릭 도메인/CC0/CC BY만 허용 (키 불필요)
  commons  Wikimedia Commons — 퍼블릭 도메인·CC0·CC BY만 허용 (BY-SA·NC·ND는 사용 금지) (키 불필요)
  pexels   Pexels 스톡 영상·사진 — API 사용 시 .env에 PEXELS_API_KEY 필요
           키가 없으면 pexels.com에서 직접 내려받아 scripts/add_local.py로 등록
  local    직접 넣은 파일 — scripts/add_local.py로 등록하면 출처까지 기록됨

사용:
  python scripts/fetch.py --search "1950s kitchen" --source archive --type video
  python scripts/fetch.py --search "old man smiling" --source pexels --type video
  python scripts/fetch.py <ep> --candidates     # id가 빈 컷의 후보 + 썸네일 (컷의 source 기준)
  python scripts/fetch.py <ep>                  # 모든 컷 소재 다운로드 + sources.json

episode.json 컷 예: {"source": "archive", "type": "video", "id": "Duck_and_Cover", "start": 30, "query": "...", "note": "..."}
                    (NASA 컷은 예전처럼 "nasa_id"를 써도 됨)
"""
import argparse
import json
import os
import re
import sys
import urllib.parse
import urllib.request

from common import (ROOT, episode_dir, find_asset_file, load_env, load_episode, read_json, safe_name, scene_shots,
                    shot_id, shot_key, shot_source, write_json)
import fetch_nasa as nasa

UA = {"User-Agent": "true-story-shorts/1.0"}
RISK = nasa.RISK
IA_OK = re.compile(r"publicdomain|/zero/|cc0|/licenses/by/", re.I)  # PD, PD mark, CC0, CC BY(출처 표기)


def get_json(url, headers=None):
    req = urllib.request.Request(url, headers={**UA, **(headers or {})})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read().decode("utf-8"))


download = nasa.download


# ---------------- Internet Archive ----------------
def ia_search(query, media_type, n=12):
    mt = "movies" if media_type == "video" else "image"
    # licenseurl 앞쪽 와일드카드(*publicdomain*)는 archive.org 검색이 거부하므로, 라이선스는 받아 온 뒤 여기서 판정한다.
    q = f"({query}) AND mediatype:{mt}"
    params = urllib.parse.urlencode([("q", q), ("rows", str(n * 4)), ("output", "json"),
                                     ("fl[]", "identifier"), ("fl[]", "title"), ("fl[]", "year"),
                                     ("fl[]", "licenseurl"), ("fl[]", "collection")])
    data = get_json(f"https://archive.org/advancedsearch.php?{params}")
    if "response" not in data:
        sys.exit(f"[오류] Internet Archive 검색 실패: {str(data)[:300]}")
    docs = data["response"]["docs"]
    # 허용 라이선스(PD·CC0·CC BY·Prelinger)를 앞으로, 나머지(⚠)는 뒤로
    ok = lambda d: bool(IA_OK.search(d.get("licenseurl") or "")) or "prelinger" in str(d.get("collection", ""))
    docs = sorted(docs, key=lambda d: not ok(d))[:n]
    out = []
    for d in docs:
        lic = d.get("licenseurl") or ""
        out.append({"id": d["identifier"], "title": str(d.get("title", "")), "date": str(d.get("year", "")),
                    "center": "Internet Archive", "license": lic or "(라이선스 표기 없음)",
                    "risk": not IA_OK.search(lic) and "prelinger" not in str(d.get("collection", "")),
                    "thumb": f"https://archive.org/services/img/{d['identifier']}"})
    return out


def ia_meta(identifier):
    m = get_json(f"https://archive.org/metadata/{urllib.parse.quote(identifier)}")
    return m.get("metadata", {}), m.get("files", [])


def ia_pick(files, media_type):
    if media_type == "video":
        order = ["h.264 HD", "h.264", "MPEG4", "512Kb MPEG4"]
        cands = [f for f in files if f.get("name", "").lower().endswith(".mp4")]
        for fmt in order:
            hit = [f for f in cands if f.get("format") == fmt]
            if hit:
                return max(hit, key=lambda f: int(f.get("size", 0) or 0))["name"]
        if cands:
            return cands[0]["name"]
        # mp4가 없는 항목(오래된 업로드): 다른 동영상 형식 중 가장 큰 파일
        other = [f for f in files if f.get("name", "").lower().endswith((".mpeg", ".mpg", ".ogv", ".m4v", ".mov", ".avi"))]
        if other:
            return max(other, key=lambda f: int(f.get("size", 0) or 0))["name"]
    else:
        cands = [f for f in files if f.get("name", "").lower().endswith((".jpg", ".jpeg", ".png"))
                 and "thumb" not in f.get("name", "").lower()]
        if cands:
            return max(cands, key=lambda f: int(f.get("size", 0) or 0))["name"]
    return None


# ---------------- Wikimedia Commons ----------------
WM_API = "https://commons.wikimedia.org/w/api.php"
WM_UA = {"User-Agent": "true-story-shorts/1.0 (https://github.com/smhotkdg/true-story-shorts)"}
# 허용: 퍼블릭 도메인, CC0, CC BY(출처 표기). 불허: BY-SA(동일조건), NC, ND, GFDL 등
WM_OK = re.compile(r"^(public domain|pd\b|pd-|cc0|cc[- ]zero|cc by \d|cc-by-\d|cc by$)", re.I)


def _strip_html(x):
    return re.sub(r"<[^>]+>", "", x or "").strip()


def wm_license(ext):
    lic = (ext.get("LicenseShortName", {}) or {}).get("value", "")
    ok = bool(WM_OK.search(lic.strip())) and not re.search(r"sa|nc|nd", lic.replace("CC", "").replace("cc", ""), re.I)
    return lic, ok


def wm_query(params):
    q = urllib.parse.urlencode({"format": "json", "formatversion": "2", **params})
    return get_json(f"{WM_API}?{q}", WM_UA)


def wm_search(query, media_type, n=12):
    ft = "filetype:video" if media_type == "video" else "filetype:bitmap"
    data = wm_query({"action": "query", "generator": "search", "gsrsearch": f"{query} {ft}", "gsrnamespace": "6",
                     "gsrlimit": str(n), "prop": "imageinfo", "iiprop": "url|extmetadata|size|mime",
                     "iiurlwidth": "320"})
    out = []
    for pg in (data.get("query", {}) or {}).get("pages", []):
        ii = (pg.get("imageinfo") or [{}])[0]
        ext = ii.get("extmetadata", {}) or {}
        lic, ok = wm_license(ext)
        title = pg["title"].split(":", 1)[-1]
        out.append({"id": title, "title": title, "date": _strip_html((ext.get("DateTimeOriginal") or {}).get("value", ""))[:10],
                    "center": "Wikimedia Commons / " + _strip_html((ext.get("Artist") or {}).get("value", ""))[:40],
                    "license": lic or "(라이선스 표기 없음)", "risk": not ok, "thumb": ii.get("thumburl")})
    return out


def wm_download(url, dest, tries=6):
    """Commons 파일 받기: Wikimedia 정책대로 연락처가 있는 User-Agent를 쓰고, 429(요청 과다)면 기다렸다 다시."""
    import time
    import urllib.error
    url = urllib.parse.quote(url, safe=":/?=&~%")
    tmp = dest.with_suffix(dest.suffix + ".part")
    for k in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=WM_UA), timeout=900) as r, \
                    open(tmp, "wb") as f:
                while True:
                    chunk = r.read(1 << 20)
                    if not chunk:
                        break
                    f.write(chunk)
            tmp.replace(dest)
            time.sleep(1.0)  # 연속 요청 간격
            return
        except urllib.error.HTTPError as e:
            if e.code != 429 or k == tries - 1:
                raise
            wait = int(e.headers.get("Retry-After") or 0) or 5 * (2 ** k)
            print(f"  (429 요청 과다 — {wait}초 뒤 다시)")
            time.sleep(min(wait, 120))


def wm_item(title):
    data = wm_query({"action": "query", "titles": f"File:{title}", "prop": "imageinfo",
                     "iiprop": "url|extmetadata|mime"})
    pg = data["query"]["pages"][0]
    ii = (pg.get("imageinfo") or [{}])[0]
    ext = ii.get("extmetadata", {}) or {}
    lic, ok = wm_license(ext)
    return ii.get("url"), ii.get("descriptionurl"), lic, ok, _strip_html((ext.get("Artist") or {}).get("value", ""))


# ---------------- Pexels ----------------
def px_headers():
    load_env()
    key = os.environ.get("PEXELS_API_KEY")
    if not key:
        sys.exit("[오류] .env에 PEXELS_API_KEY가 없습니다 (pexels.com/api 에서 무료 발급).")
    return {"Authorization": key}


def px_search(query, media_type, n=12):
    q = urllib.parse.urlencode({"query": query, "per_page": n})
    if media_type == "video":
        items = get_json(f"https://api.pexels.com/videos/search?{q}", px_headers()).get("videos", [])
        return [{"id": str(v["id"]), "title": v.get("url", "").rstrip("/").split("/")[-1], "date": f"{v.get('duration', '')}s",
                 "center": f"Pexels / {v.get('user', {}).get('name', '')}", "license": "Pexels License",
                 "risk": False, "thumb": v.get("image")} for v in items]
    items = get_json(f"https://api.pexels.com/v1/search?{q}", px_headers()).get("photos", [])
    return [{"id": str(p["id"]), "title": p.get("alt") or p.get("url", ""), "date": "",
             "center": f"Pexels / {p.get('photographer', '')}", "license": "Pexels License", "risk": False,
             "thumb": p.get("src", {}).get("medium")} for p in items]


def px_item(pid, media_type):
    if media_type == "video":
        v = get_json(f"https://api.pexels.com/videos/videos/{pid}", px_headers())
        files = [f for f in v.get("video_files", []) if f.get("file_type") == "video/mp4" and f.get("width")]
        files = [f for f in files if f["width"] <= 2160] or files
        best = max(files, key=lambda f: f["width"] * f["height"])
        return best["link"], ".mp4", v.get("url"), v.get("user", {}).get("name", "")
    p = get_json(f"https://api.pexels.com/v1/photos/{pid}", px_headers())
    return p["src"]["original"], ".jpg", p.get("url"), p.get("photographer", "")


# ---------------- 공통 ----------------
def search(source, query, media_type, n=12):
    if source == "nasa":
        return [{**c, "id": c["nasa_id"]} for c in nasa.search(query, media_type, n)]
    if source == "archive":
        return ia_search(query, media_type, n)
    if source == "pexels":
        return px_search(query, media_type, n)
    if source == "commons":
        return wm_search(query, media_type, n)
    sys.exit(f"[오류] 검색할 수 없는 source: {source}")


def write_candidates(md, thumb_dir, header, results, prefix):
    thumb_dir.mkdir(parents=True, exist_ok=True)
    lines = [header]
    for k, c in enumerate(results, 1):
        tname = f"{prefix}_c{k:02d}.jpg"
        if c.get("thumb"):
            try:
                download(c["thumb"], thumb_dir / tname)
            except Exception:
                tname = "(썸네일 실패)"
        flag = " ⚠권리확인(사용 금지)" if c["risk"] else ""
        lic = f" [{c['license']}]" if c.get("license") else ""
        lines.append(f"- c{k:02d} `{c['id']}` {c['title']} ({c['date']}, {c['center']}){lic}{flag} — {tname}")
    with open(md, "a", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n\n")


def fetch_one(ep, source, sid, media_type, key):
    """다운로드 + 출처 기록 dict 반환."""
    adir = ep / "assets"
    if source == "nasa":
        d = nasa.meta(sid)
        text = " ".join(str(d.get(k, "")) for k in ("description", "photographer", "secondary_creator"))
        warn = bool(RISK.search(text))
        if not find_asset_file(ep, key):
            url = nasa.pick_file(sid, media_type)
            download(url, adir / f"{key}.{url.rsplit('.', 1)[-1].lower()}")
        return {"title": d.get("title"), "date": d.get("date_created"), "credit": text.strip()[:300] if warn else "NASA",
                "url": f"https://images.nasa.gov/details/{urllib.parse.quote(sid)}",
                "license": "NASA media — generally not subject to U.S. copyright", "rights_warning": warn}
    if source == "archive":
        md, files = ia_meta(sid)
        lic = md.get("licenseurl", "")
        coll = md.get("collection", "")
        ok = bool(IA_OK.search(lic)) or "prelinger" in str(coll)
        if not find_asset_file(ep, key):
            name = ia_pick(files, media_type)
            if not name:
                names = [(f.get("name"), f.get("format")) for f in files][:30]
                sys.exit(f"[오류] archive {sid}: 받을 파일 없음 — 파일 목록: {names}")
            download(f"https://archive.org/download/{urllib.parse.quote(sid)}/{urllib.parse.quote(name)}",
                     adir / f"{key}.{name.rsplit('.', 1)[-1].lower()}")
        by = "/licenses/by/" in lic
        return {"title": md.get("title"), "date": md.get("date") or md.get("year"),
                "credit": md.get("creator", "") if by else "Internet Archive",
                "url": f"https://archive.org/details/{sid}", "license": lic or "Prelinger Archives (public domain)",
                "attribution_required": by, "rights_warning": not ok}
    if source == "pexels":
        link, ext, page, author = px_item(sid, media_type)
        if not find_asset_file(ep, key):
            download(link, adir / f"{key}{ext}")
        return {"title": page.rstrip("/").split("/")[-1] if page else sid, "date": "", "credit": f"Pexels / {author}",
                "url": page, "license": "Pexels License (free to use, no attribution required)", "rights_warning": False}
    if source == "commons":
        url, page, lic, ok, artist = wm_item(sid)
        if not url:
            sys.exit(f"[오류] commons {sid}: 파일 URL 없음")
        if not find_asset_file(ep, key):
            # 파일 URL 뒤에 ?utm_... 쿼리가 붙어 오므로 확장자는 경로 부분에서만 뽑는다
            ext = urllib.parse.urlparse(url).path.rsplit(".", 1)[-1].lower()
            wm_download(url.split("?", 1)[0], adir / f"{key}.{ext}")
        by = ok and not re.match(r"(public domain|pd|cc0|cc[- ]zero)", lic, re.I)
        return {"title": sid, "date": "", "credit": artist or "Wikimedia Commons", "url": page, "license": lic,
                "attribution_required": by, "rights_warning": not ok}
    if source == "local":
        if not find_asset_file(ep, key):
            sys.exit(f"[오류] local 소재 없음: assets/{key}.* — 직접 넣고 sources.json에 출처를 기록하세요")
        return {"title": sid, "credit": "(직접 기록 필요 — scripts/add_local.py 사용)", "license": "(직접 기록 필요)",
                "rights_warning": True}
    sys.exit(f"[오류] 알 수 없는 source: {source}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("episode", nargs="?")
    ap.add_argument("--candidates", action="store_true")
    ap.add_argument("--search")
    ap.add_argument("--source", default="nasa", choices=["nasa", "archive", "commons", "pexels"])
    ap.add_argument("--type", default="video", choices=["video", "image"])
    ap.add_argument("--n", type=int, default=12)
    a = ap.parse_args()

    if a.search:
        out_dir = (episode_dir(a.episode) / "build" if a.episode else ROOT / "build") / "search"
        out_dir.mkdir(parents=True, exist_ok=True)
        slug = safe_name(f"{a.source}_{a.search}")[:50]
        md = out_dir / f"{slug}_{a.type}.md"
        md.write_text("", encoding="utf-8")
        res = search(a.source, a.search, a.type, a.n)
        write_candidates(md, out_dir, f"# [{a.source}] {a.search} ({a.type}) — {len(res)}건\n", res, f"{slug}_{a.type}")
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
        md.write_text(f"# {ep.name} 컷 후보 (id가 빈 컷만)\n\n", encoding="utf-8")
        cnt = 0
        for i, s in enumerate(episode["scenes"], 1):
            for k, sh in enumerate(scene_shots(s), 1):
                if shot_id(sh):
                    continue
                cnt += 1
                src = shot_source(sh)
                res = search(src, sh["query"], sh["type"], a.n)
                write_candidates(md, cdir, f"## 장면 {i} 컷 {k} [{src}/{sh['type']}] — 검색어: {sh['query']}\n"
                                           f"> {s['text']}\n> 의도: {sh.get('note', '')}\n", res, f"s{i:02d}_{k}")
        print(f"[후보] 빈 컷 {cnt}개 → {md}")
        return

    (ep / "assets").mkdir(exist_ok=True)
    src_path = ep / "sources.json"
    old = read_json(src_path) if src_path.exists() else []
    known = {}
    for s in old:
        sid = s.get("id") or s.get("nasa_id")
        if sid:
            known[(s.get("source", "nasa"), sid)] = s

    changed, used = False, {}
    for i, s in enumerate(episode["scenes"], 1):
        if "visual" in s and "shots" not in s:
            s["shots"] = [s.pop("visual")]
            changed = True
        for k, sh in enumerate(scene_shots(s), 1):
            src = shot_source(sh)
            if not shot_id(sh):
                if src == "local":
                    sys.exit(f"[오류] 장면 {i} 컷 {k}: local 컷은 id(파일 이름)가 필요합니다")
                found = [c for c in search(src, sh["query"], sh["type"]) if not c["risk"]]
                if not found:
                    sys.exit(f"[오류] 장면 {i} 컷 {k}: [{src}] '{sh['query']}' 결과 없음 — 검색어를 바꾸세요")
                if src == "nasa":
                    sh["nasa_id"] = found[0]["id"]
                else:
                    sh["id"] = found[0]["id"]
                changed = True
                print(f"  (장면 {i} 컷 {k}: id 미지정 → [{src}] 1순위 {found[0]['id']} 자동 선택)")
            u = used.setdefault((src, shot_id(sh)), {"type": sh["type"], "key": shot_key(i, k, sh), "shots": []})
            u["shots"].append(f"{i}-{k}")
    if changed:
        write_json(ep / "episode.json", episode)

    final = []
    for (src, sid), u in used.items():
        have = find_asset_file(ep, u["key"])
        print(f"[{'있음' if have else '다운로드'}] [{src}] {sid}")
        prev = known.get((src, sid))
        info = prev if (prev and "license" in prev and have) else fetch_one(ep, src, sid, u["type"], u["key"])
        entry = {"source": src, "id": sid, **{k: v for k, v in info.items() if k not in ("source", "id", "scene")}}
        if src == "nasa":
            entry["nasa_id"] = sid
        entry["used_in"] = u["shots"]
        final.append(entry)
    write_json(src_path, final)
    bad = [f"[{e['source']}] {e['id']}" for e in final if e.get("rights_warning")]
    by = [f"{e['id']} ({e.get('credit')})" for e in final if e.get("attribution_required")]
    print(f"[완료] 소재 {len(final)}개 → sources.json")
    if by:
        print("  · 출처 표기 필수(CC BY):", ", ".join(by))
    print("  ⚠ 권리 확인 필요: " + ", ".join(bad) if bad else "  권리 경고 없음")


if __name__ == "__main__":
    main()
