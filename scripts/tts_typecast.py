"""Typecast로 대본 전체를 하나의 음성 파일로 생성 (단어 타임스탬프 포함).

사용: python scripts/tts_typecast.py 001-apollo13
필요: .env 의 TYPECAST_API_KEY (선택: TYPECAST_VOICE_ID)
결과: episodes/<ep>/audio/narration.wav, timestamps.json
"""
import base64
import json
import os
import sys
import urllib.error
import urllib.request

from common import ROOT, episode_dir, load_config, load_env, load_episode, narration_text, write_json, read_json

API = "https://api.typecast.ai"


def http(method, path, body=None, timeout=300):
    req = urllib.request.Request(
        API + path,
        method=method,
        data=json.dumps(body).encode("utf-8") if body is not None else None,
        headers={"X-API-KEY": os.environ["TYPECAST_API_KEY"], "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def find_voice(names):
    names = [names] if isinstance(names, str) else list(names)
    name = names[0]
    cache = ROOT / ".voice_cache.json"
    if cache.exists():
        c = read_json(cache)
        if c.get("name") == name:
            return c["voice_id"], c.get("models")
    for path in ("/v2/voices", "/v1/voices", "/v3/voices"):
        try:
            data = http("GET", path, timeout=60)
        except urllib.error.HTTPError:
            continue
        items = data if isinstance(data, list) else (data.get("voices") or data.get("items") or data.get("data") or [])
        for v in items:
            vname = str(v.get("voice_name") or v.get("name") or "")
            if any(n.lower() == vname.strip().lower() for n in names) or any(n in vname for n in names):
                vid = v.get("voice_id") or v.get("id")
                models = v.get("models")
                write_json(cache, {"name": name, "voice_id": vid, "models": models})
                print(f"[음성] '{vname}' → {vid}")
                return vid, models
    sys.exit(f"[오류] {names} 캐릭터를 목록에서 못 찾음. .env에 TYPECAST_VOICE_ID를 직접 넣어 주세요.")


def model_names(models):
    out = []
    for m in models or []:
        out.append(m.get("version") or m.get("model") or m.get("name") if isinstance(m, dict) else m)
    return [x for x in out if x]


def main():
    if len(sys.argv) < 2:
        sys.exit("사용: python scripts/tts_typecast.py <episode>")
    load_env()
    if not os.environ.get("TYPECAST_API_KEY"):
        sys.exit("[오류] .env에 TYPECAST_API_KEY가 없습니다.")
    cfg = load_config()["tts"]
    ep = episode_dir(sys.argv[1])
    episode = load_episode(ep)
    text = narration_text(episode)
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

    last_err = None
    for model in order:
        body = {"voice_id": vid, "text": text, "model": model, "language": cfg.get("language", "kor"), "output": output}
        preset = cfg.get("emotion_preset", "normal")
        if preset and preset != "normal":
            if model == "ssfm-v21":
                body["prompt"] = {"emotion_preset": preset, "emotion_intensity": 1}
            else:
                body["prompt"] = {"emotion_type": "preset", "emotion_preset": preset, "emotion_intensity": 1}
        try:
            print(f"[생성] model={model} ...")
            data = http("POST", "/v1/text-to-speech/with-timestamps", body)
        except urllib.error.HTTPError as e:
            last_err = f"{e.code} {e.read().decode('utf-8', 'replace')[:500]}"
            print(f"  실패: {last_err}")
            if e.code in (400, 404, 422):
                continue
            sys.exit(1)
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
    sys.exit(f"[오류] 모든 모델 실패: {last_err}")


if __name__ == "__main__":
    main()
