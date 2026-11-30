"""Typecast로 대본 전체를 하나의 음성 파일로 생성 (단어 타임스탬프 포함).

사용:
  python scripts/tts_typecast.py 001-apollo13            # 나레이션 생성
  python scripts/tts_typecast.py --check                 # 키·연결·캐릭터 찾기 진단
  python scripts/tts_typecast.py --list-voices 모건       # 이름으로 캐릭터 검색 (빈칸이면 전체)
필요: .env 의 TYPECAST_API_KEY (선택: TYPECAST_VOICE_ID)
결과: episodes/<ep>/audio/narration.wav, timestamps.json
"""
import base64
import json
import os
import ssl
import sys
import urllib.error
import urllib.request

from common import ROOT, episode_dir, load_config, load_env, load_episode, narration_text, read_json, write_json

API = "https://api.typecast.ai"
HINT = {
    401: "API 키가 틀렸거나 만료됨 → .env의 TYPECAST_API_KEY 확인 (앞뒤 공백·따옴표 없이)",
    402: "크레딧 부족 → Typecast API 콘솔에서 크레딧 확인",
    404: "voice_id를 찾을 수 없음 → --list-voices 로 정확한 voice_id 확인",
    422: "합성할 수 없는 텍스트 또는 모델 미지원",
    429: "요청 한도 초과 → 잠시 후 재시도",
}


def ssl_ctx():
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()


def http(method, path, body=None, timeout=300):
    req = urllib.request.Request(
        API + path,
        method=method,
        data=json.dumps(body).encode("utf-8") if body is not None else None,
        headers={"X-API-KEY": os.environ["TYPECAST_API_KEY"], "Content-Type": "application/json",
                 "User-Agent": "true-story-shorts/1.0"},
    )
    with urllib.request.urlopen(req, timeout=timeout, context=ssl_ctx()) as r:
        return json.loads(r.read().decode("utf-8"))


def explain(e):
    if isinstance(e, urllib.error.HTTPError):
        body = e.read().decode("utf-8", "replace")[:400]
        return f"HTTP {e.code} {body}\n  → {HINT.get(e.code, '')}"
    if isinstance(e, urllib.error.URLError) and "CERTIFICATE" in str(e.reason).upper():
        return f"SSL 인증서 오류 ({e.reason})\n  → pip install certifi 후 다시 실행"
    return f"{type(e).__name__}: {e}"


def all_voices():
    errors = []
    for path in ("/v2/voices", "/v1/voices"):
        try:
            data = http("GET", path, timeout=60)
        except Exception as e:
            errors.append(f"{path}: {explain(e)}")
            continue
        items = data if isinstance(data, list) else (data.get("voices") or data.get("items") or data.get("data") or [])
        if items:
            return items, path, errors
        errors.append(f"{path}: 빈 목록")
    return [], None, errors


def vname(v):
    return str(v.get("voice_name") or v.get("name") or "")


def model_names(models):
    out = []
    for m in models or []:
        out.append((m.get("version") or m.get("model") or m.get("name")) if isinstance(m, dict) else m)
    return [x for x in out if x]


def find_voice(names):
    names = [names] if isinstance(names, str) else list(names)
    cache = ROOT / ".voice_cache.json"
    if cache.exists():
        c = read_json(cache)
        if c.get("names") == names:
            return c["voice_id"], c.get("models")
    items, path, errors = all_voices()
    if not items:
        sys.exit("[오류] 캐릭터 목록 조회 실패\n  " + "\n  ".join(errors))
    exact = [v for v in items if vname(v).strip().lower() in [n.lower() for n in names]]
    part = [v for v in items if any(n.lower() in vname(v).lower() for n in names)]
    hit = (exact or part or [None])[0]
    if not hit:
        sys.exit(f"[오류] {names} 캐릭터를 {path} 목록({len(items)}개)에서 못 찾음.\n"
                 f"  → python scripts/tts_typecast.py --list-voices 로 이름을 확인해 config.json의 tts.voice_name을 고치거나,\n"
                 f"    Typecast 웹에서 캐릭터의 voice_id(tc_...)를 확인해 .env의 TYPECAST_VOICE_ID에 넣으세요.")
    vid = hit.get("voice_id") or hit.get("id")
    write_json(cache, {"names": names, "voice_id": vid, "voice_name": vname(hit), "models": hit.get("models")})
    print(f"[음성] '{vname(hit)}' → {vid} (지원 모델: {model_names(hit.get('models')) or '정보 없음'})")
    return vid, hit.get("models")


def check():
    key = os.environ.get("TYPECAST_API_KEY", "")
    print(f"[키] {'있음 (' + str(len(key)) + '자)' if key else '없음 → .env에 TYPECAST_API_KEY=... 추가'}")
    if not key:
        sys.exit(1)
    items, path, errors = all_voices()
    for e in errors:
        print("  ", e)
    if not items:
        sys.exit("[연결] 캐릭터 목록을 못 받음 — 위 오류 확인")
    print(f"[연결] OK — {path} 에서 캐릭터 {len(items)}개")
    find_voice(load_config()["tts"]["voice_name"])


def list_voices(q):
    items, path, errors = all_voices()
    if not items:
        sys.exit("\n".join(errors))
    for v in items:
        if not q or q.lower() in vname(v).lower():
            print(f"{v.get('voice_id')}\t{vname(v)}\t{v.get('gender', '')}\t{v.get('age', '')}\t"
                  f"{','.join(model_names(v.get('models')))}")


def main():
    load_env()
    args = sys.argv[1:]
    if not args:
        sys.exit(__doc__)
    if not os.environ.get("TYPECAST_API_KEY"):
        sys.exit("[오류] .env에 TYPECAST_API_KEY가 없습니다.")
    if args[0] == "--check":
        return check()
    if args[0] == "--list-voices":
        return list_voices(args[1] if len(args) > 1 else "")

    cfg = load_config()["tts"]
    ep = episode_dir(args[0])
    text = narration_text(load_episode(ep))
    if len(text) > 2000:
        sys.exit(f"[오류] 대본 {len(text)}자 — Typecast 1회 최대 2000자")
    print(f"[대본] {len(text)}자")

    vid = os.environ.get("TYPECAST_VOICE_ID")
    supported = None
    if not vid:
        vid, supported = find_voice(cfg["voice_name"])
    supported = model_names(supported)
    order = [m for m in cfg["models"] if not supported or m in supported] or cfg["models"]

    output = {"audio_format": "wav", "audio_tempo": cfg.get("tempo", 1.0)}
    if cfg.get("target_lufs") is not None:
        output["target_lufs"] = cfg["target_lufs"]

    errs = []
    for model in order:
        body = {"voice_id": vid, "text": text, "model": model, "language": cfg.get("language", "kor"), "output": output}
        preset = cfg.get("emotion_preset", "normal")
        if preset and preset != "normal":
            body["prompt"] = ({"emotion_preset": preset, "emotion_intensity": 1} if model == "ssfm-v21"
                              else {"emotion_type": "preset", "emotion_preset": preset, "emotion_intensity": 1})
        print(f"[생성] model={model} ...")
        try:
            data = http("POST", "/v1/text-to-speech/with-timestamps", body)
        except Exception as e:
            msg = explain(e)
            errs.append(f"{model}: {msg}")
            print("  실패:", msg)
            if isinstance(e, urllib.error.HTTPError) and e.code in (400, 422):
                continue
            break
        audio_dir = ep / "audio"
        audio_dir.mkdir(exist_ok=True)
        (audio_dir / "narration.wav").write_bytes(base64.b64decode(data["audio"]))
        write_json(audio_dir / "timestamps.json", {
            "voice_id": vid, "model": model, "text": text,
            "audio_duration": data.get("audio_duration"),
            "words": data.get("words"), "characters": data.get("characters"),
        })
        print(f"[완료] {data.get('audio_duration')}초, 단어 {len(data.get('words') or [])}개 → {audio_dir}")
        return
    sys.exit("[오류] 음성 생성 실패\n  " + "\n  ".join(errs))


if __name__ == "__main__":
    main()
