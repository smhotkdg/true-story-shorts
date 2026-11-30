"""공통 유틸: 경로, 설정, 대본 토큰화, ffmpeg 호출."""
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass


def load_env():
    p = ROOT / ".env"
    if not p.exists():
        return
    for line in p.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k = k.strip().lstrip("\ufeff")
        v = v.strip().strip('"').strip("'")
        if v:
            os.environ.setdefault(k, v)


def load_config():
    return json.loads((ROOT / "config.json").read_text(encoding="utf-8"))


def episode_dir(arg):
    p = Path(arg)
    if not (p / "episode.json").exists():
        p = ROOT / "episodes" / arg
    if not (p / "episode.json").exists():
        sys.exit(f"[오류] episode.json을 찾을 수 없음: {arg}")
    return p.resolve()


def load_episode(ep):
    return json.loads((ep / "episode.json").read_text(encoding="utf-8"))


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write_json(path, data):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


_VARIANT = None


def variant(text, mode="show"):
    """[표시|발음] 표기: 자막(show)에는 앞쪽, TTS(say)에는 뒤쪽을 사용. 예: [SCE를|에스씨이를]
    두 쪽의 띄어쓰기 개수는 같아야 함 (자막·음성 단어 싱크 유지)."""
    import re
    global _VARIANT
    _VARIANT = _VARIANT or re.compile(r"\[([^\[\]|]+)\|([^\[\]|]+)\]")
    return _VARIANT.sub(lambda m: m.group(1) if mode == "show" else m.group(2), text)


def tokenize(text, mode="show"):
    """공백 기준 토큰화. *강조* 표시를 떼고 (토큰, 강조여부) 목록 반환."""
    text = variant(text, mode)
    toks, cur, cur_e, flag = [], "", False, False
    for ch in text:
        if ch == "*":
            flag = not flag
            continue
        if ch.isspace():
            if cur:
                toks.append((cur, cur_e))
            cur, cur_e = "", False
            continue
        cur += ch
        cur_e = cur_e or flag
    if cur:
        toks.append((cur, cur_e))
    return toks


def plain(text, mode="say"):
    return " ".join(t for t, _ in tokenize(text, mode))


def narration_text(episode):
    """TTS에 보낼 대본 (강조 표시 제거, [표시|발음]은 발음 쪽)."""
    return " ".join(plain(s["text"], "say") for s in episode["scenes"])


def run(cmd, cwd=None, quiet=True):
    cmd = [str(c) for c in cmd]
    if quiet and cmd[0] == "ffmpeg":
        cmd = [cmd[0], "-hide_banner", "-loglevel", "error"] + cmd[1:]
    r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        print("[명령 실패]", " ".join(cmd))
        print(r.stderr[-3000:])
        sys.exit(1)
    return r.stdout


def probe(path):
    out = run(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", path])
    return json.loads(out)


def video_dims(path):
    for s in probe(path)["streams"]:
        if s.get("codec_type") == "video":
            w, h = int(s["width"]), int(s["height"])
            rot = 0
            for sd in s.get("side_data_list", []) or []:
                if "rotation" in sd:
                    rot = abs(int(float(sd["rotation"])))
            if rot in (90, 270):
                w, h = h, w
            return w, h
    sys.exit(f"[오류] 영상 스트림 없음: {path}")


def duration(path):
    return float(probe(path)["format"]["duration"])


def even(x):
    return int(round(x / 2.0)) * 2


def ink_bbox_x(img, y0, y1, thr=60):
    """y0~y1 구간에서 밝은 픽셀(글자)의 가로 범위 (min_x, max_x)."""
    g = img.convert("L").crop((0, max(0, y0), img.width, min(img.height, y1)))
    w, h = g.size
    px = g.load()
    cols = [x for x in range(w) if any(px[x, y] > thr for y in range(0, h, 2))]
    return (cols[0], cols[-1]) if cols else None


VIDEO_EXT = (".mp4", ".mov", ".webm", ".ogv", ".mpeg", ".mpg", ".m4v", ".avi")
ASSET_EXT = VIDEO_EXT + (".jpg", ".jpeg", ".png", ".tif")


def scene_shots(scene):
    """장면의 컷 목록. 예전 형식(visual 하나)도 컷 1개로 취급."""
    return scene.get("shots") or [scene["visual"]]


def safe_name(key):
    import re
    return re.sub(r"[^A-Za-z0-9._-]", "_", str(key))


def shot_source(shot):
    return shot.get("source") or "nasa"


def shot_id(shot):
    return shot.get("id") or shot.get("nasa_id")


SOURCE_PREFIX = {"nasa": "", "archive": "ia_", "commons": "wm_", "pexels": "px_", "local": ""}


def shot_key(scene_no, k, shot):
    """소재 파일 이름 키: 출처 id가 있으면 그 id(같은 필름을 여러 컷에서 재사용), 없으면 sNN_K."""
    sid = shot_id(shot)
    if not sid:
        return safe_name(f"s{scene_no:02d}_{k}")
    return safe_name(SOURCE_PREFIX.get(shot_source(shot), "") + str(sid))


def find_asset_file(ep, key):
    for ext in ASSET_EXT:
        p = ep / "assets" / f"{key}{ext}"
        if p.exists():
            return p
    return None
