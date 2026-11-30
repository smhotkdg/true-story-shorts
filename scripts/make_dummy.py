"""(테스트 전용) 가짜 소재·가짜 나레이션으로 파이프라인을 점검.

사용: python scripts/make_dummy.py 001-apollo13
주의: assets/ 와 audio/ 를 덮어씀. 실제 작업 전에는 fetch_nasa.py / tts_typecast.py로 다시 생성할 것.
"""
import sys

from PIL import Image, ImageDraw

from common import episode_dir, load_episode, narration_text, run, scene_shots, shot_key, tokenize, write_json

SEC_PER_CHAR = 0.15


def main():
    ep = episode_dir(sys.argv[1])
    episode = load_episode(ep)
    adir, audio = ep / "assets", ep / "audio"
    adir.mkdir(exist_ok=True)
    audio.mkdir(exist_ok=True)
    for f in adir.glob("*"):
        f.unlink()
    made = {}
    for i, s in enumerate(episode["scenes"], 1):
        for k, sh in enumerate(scene_shots(s), 1):
            key = shot_key(i, k, sh)
            need = float(sh.get("start", 0) or 0) + 20
            if key in made and made[key] >= need:
                continue
            made[key] = need
            if sh["type"] == "video":
                run(["ffmpeg", "-y", "-f", "lavfi", "-i", f"testsrc2=s=640x360:r=30:d={need:.0f}", "-pix_fmt", "yuv420p",
                     "-preset", "ultrafast", adir / f"{key}.mp4"])
            else:
                img = Image.new("RGB", (1200, 900), (30 + i * 20, 60, 120))
                d = ImageDraw.Draw(img)
                for x in range(0, 1200, 100):
                    d.line([(x, 0), (x, 900)], fill=(200, 200, 200), width=2)
                d.rectangle([4, 4, 1195, 895], outline=(255, 80, 80), width=8)
                img.save(adir / f"{key}.jpg", quality=90)

    words, t = [], 0.3
    for s in episode["scenes"]:
        for tok, _ in tokenize(s["text"]):
            d = len(tok) * SEC_PER_CHAR
            words.append({"text": tok, "start": round(t, 3), "end": round(t + d, 3)})
            t += d + (0.35 if tok.endswith((".", "?", "!")) else 0.08)
    total = round(t + 0.2, 3)
    run(["ffmpeg", "-y", "-f", "lavfi", "-i", f"sine=frequency=220:duration={total}", "-af", "volume=0.05",
         "-ar", "44100", audio / "narration.wav"])
    write_json(audio / "timestamps.json", {"voice_id": "DUMMY", "model": "DUMMY", "text": narration_text(episode),
                                           "audio_duration": total, "words": words, "characters": None})
    print(f"[더미] 소재 {len(made)}개, 나레이션 {total}s 생성")


if __name__ == "__main__":
    main()
