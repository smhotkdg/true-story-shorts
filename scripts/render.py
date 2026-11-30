"""장면 합성 + 자막 + 나레이션 → 최종 쇼츠 mp4.

사용: python scripts/render.py 001-apollo13
입력: episode.json, audio/narration.wav, audio/timestamps.json, assets/sNN.(mp4|jpg|png)
출력: output/<ep>.mp4, build/subs.ass, build/timeline.json
"""
import shutil
import sys

from PIL import Image

from common import (ROOT, duration, episode_dir, even, ink_bbox_x, load_config, load_episode, read_json, run,
                    tokenize, video_dims, write_json)

PUNCT_END = (".", ",", "?", "!", "…", "”", '"')


def ass_time(t):
    t = max(0.0, t)
    h = int(t // 3600)
    m = int(t % 3600 // 60)
    s = t % 60
    return f"{h}:{m:02d}:{s:05.2f}"


def ass_color(hex_rgb):
    h = hex_rgb.lstrip("#")
    return f"&H00{h[4:6]}{h[2:4]}{h[0:2]}&".upper()


def align_tokens(episode, ts):
    """각 토큰(공백 단위)에 시작/끝 시간 부여. 반환: [(text, emph, start, end, scene_idx)]"""
    toks = []
    for si, s in enumerate(episode["scenes"]):
        for t, e in tokenize(s["text"]):
            toks.append([t, e, None, None, si])
    total = float(ts["audio_duration"])
    words = ts.get("words") or []
    if len(words) == len(toks):
        for tk, w in zip(toks, words):
            tk[2], tk[3] = float(w["start"]), float(w["end"])
        mode = "words"
    else:
        chars = [c for c in (ts.get("characters") or []) if not c["text"].isspace()]
        n_chars = sum(len(t[0]) for t in toks)
        if chars and abs(len(chars) - n_chars) <= max(2, n_chars * 0.03):
            idx = 0
            for tk in toks:
                a = chars[min(idx, len(chars) - 1)]
                b = chars[min(idx + len(tk[0]) - 1, len(chars) - 1)]
                tk[2], tk[3] = float(a["start"]), float(b["end"])
                idx += len(tk[0])
            mode = "characters"
        else:
            acc = 0
            for tk in toks:
                tk[2] = total * acc / n_chars
                acc += len(tk[0])
                tk[3] = total * acc / n_chars
            mode = "proportional"
    print(f"[싱크] 타임스탬프 정렬 방식: {mode} (토큰 {len(toks)}, words {len(words)})")
    return toks, mode


def build_lines(toks, max_chars):
    lines, cur = [], []

    def flush():
        if cur:
            lines.append(list(cur))
            cur.clear()

    for i, tk in enumerate(toks):
        if cur and cur[-1][4] != tk[4]:
            flush()
        length = sum(len(t[0]) for t in cur) + len(cur)
        if cur and length + len(tk[0]) > max_chars:
            flush()
        cur.append(tk)
        if tk[0].endswith(PUNCT_END):
            flush()
    flush()
    return lines


def display(tok):
    t = tok.replace('"', "").replace("“", "").replace("”", "")
    while t and t[-1] in ".,":
        t = t[:-1]
    return t


def make_events(cfg, episode, lines, total):
    """제목·자막 이벤트 목록 생성 (위치는 화면 정중앙 x, 이후 calibrate_centering으로 잉크 기준 보정)."""
    W, H = cfg["video"]["width"], cfg["video"]["height"]
    L = cfg["layout"]
    hi = ass_color(L["highlight_color"])
    cx = W / 2
    evs = []
    t1, t2 = (episode.get("title_lines", []) + ["", ""])[:2]
    if t1:
        evs.append({"kind": "title1", "layer": 1, "style": "Title", "start": 0.0, "end": total,
                    "x": cx, "y": int(H * L["title_line1_y"]), "text": t1, "plain": t1})
    if t2:
        evs.append({"kind": "title2", "layer": 1, "style": "Title", "start": 0.0, "end": total,
                    "x": cx, "y": int(H * L["title_line2_y"]), "text": f"{{\\c{hi}}}{t2}", "plain": t2})
    sy = int(H * L["sub_y"])
    for i, ln in enumerate(lines):
        start = ln[0][2]
        nxt = lines[i + 1][0][2] if i + 1 < len(lines) else None
        end_word = ln[-1][3]
        end = nxt if (nxt is not None and nxt - end_word < 0.6) else end_word + 0.3
        if nxt is not None:
            end = min(end, nxt)
        else:
            end = min(total, end_word + 0.5)
        parts, plain_parts = [], []
        for t in ln:
            d = display(t[0])
            if not d:
                continue
            plain_parts.append(d)
            parts.append(f"{{\\c{hi}}}{d}{{\\c&H00FFFFFF&}}" if t[1] else d)
        if not parts:
            continue
        evs.append({"kind": "sub", "layer": 0, "style": "Sub", "start": start, "end": end,
                    "x": cx, "y": sy, "text": " ".join(parts), "plain": " ".join(plain_parts)})
    return evs


def write_ass(cfg, evs, path):
    W, H = cfg["video"]["width"], cfg["video"]["height"]
    L = cfg["layout"]
    head = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Sub,{L['sub_font']},{L['sub_size']},&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,{L['outline']},0,5,0,0,0,1
Style: Title,{L['title_font']},{L['title_size']},&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,{L['outline'] + 1},0,5,0,0,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    rows = [f"Dialogue: {e['layer']},{ass_time(e['start'])},{ass_time(e['end'])},{e['style']},,0,0,0,,"
            f"{{\\an5\\pos({e['x']:.1f},{e['y']})}}{e['text']}" for e in evs]
    path.write_text(head + "\n".join(rows) + "\n", encoding="utf-8")


def calibrate_centering(cfg, evs, build, rounds=2):
    """각 텍스트를 검은 화면에 단독 렌더해 잉크 bbox를 재고, 좌우 여백이 같아지도록 x를 보정."""
    W, H, fps = cfg["video"]["width"], cfg["video"]["height"], cfg["video"]["fps"]
    cal = build / "calib"
    cal.mkdir(exist_ok=True)
    for r in range(rounds):
        # 이벤트마다 0.2초씩 단독 노출되는 보정용 자막 생성
        tmp = []
        for k, e in enumerate(evs):
            tmp.append({**e, "layer": 0, "start": k * 0.2, "end": k * 0.2 + 0.2})
        write_ass(cfg, tmp, build / "calib.ass")
        for f in cal.glob("*.png"):
            f.unlink()
        dur = len(evs) * 0.2 + 0.2
        sel = "+".join(f"eq(n\\,{int(round((k * 0.2 + 0.1) * fps))})" for k in range(len(evs)))
        run(["ffmpeg", "-y", "-f", "lavfi", "-i", f"color=black:s={W}x{H}:r={fps}:d={dur:.2f}",
             "-vf", f"subtitles=calib.ass:fontsdir=fonts,select='{sel}'", "-fps_mode", "passthrough",
             "calib/c_%03d.png"], cwd=build)
        shots = sorted(cal.glob("c_*.png"))
        worst = 0
        for e, shot in zip(evs, shots):
            bb = ink_bbox_x(Image.open(shot), 0, H)
            if not bb:
                continue
            left, right = bb[0], W - 1 - bb[1]
            off = (right - left) / 2.0
            worst = max(worst, abs(right - left))
            e["x"] = round(e["x"] + off, 1)
        print(f"[중앙 보정] {r + 1}회차: 보정 전 좌우 여백 최대 차이 {worst}px")
        if worst <= 1:
            break
    return evs


def find_asset(ep, i):
    for ext in (".mp4", ".mov", ".webm", ".jpg", ".jpeg", ".png", ".tif"):
        p = ep / "assets" / f"s{i:02d}{ext}"
        if p.exists():
            return p
    sys.exit(f"[오류] 장면 {i} 소재 없음: assets/s{i:02d}.* (fetch_nasa.py 또는 make_dummy.py 먼저)")


def detect_crop(src, start, dur):
    """영상 구간의 검은 테두리(레터/필러박스)를 찾아 (w, h, x, y) 반환. 없으면 None.
    테두리가 좌우 비대칭이면 콘텐츠가 가로 중앙에서 벗어나므로 잘라낸 뒤 배치한다."""
    import re
    import subprocess
    r = subprocess.run(["ffmpeg", "-hide_banner", "-ss", f"{start:.3f}", "-i", str(src), "-t", f"{min(dur, 8):.3f}",
                        "-vf", "cropdetect=24:2:0", "-f", "null", "-"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    found = re.findall(r"crop=(\d+):(\d+):(\d+):(\d+)", r.stderr)
    if not found:
        return None
    # 가장 큰 콘텐츠 영역(모든 프레임을 포함)을 사용해 화면 일부가 잘려 나가지 않게
    w = max(int(c[0]) for c in found)
    h = max(int(c[1]) for c in found)
    x = min(int(c[2]) for c in found)
    y = min(int(c[3]) for c in found)
    return (w - w % 2, h - h % 2, x, y)


def render_scene(cfg, src, is_video, start, dur, out):
    W, H, fps = cfg["video"]["width"], cfg["video"]["height"], cfg["video"]["fps"]
    L = cfg["layout"]
    iw, ih = video_dims(src)
    crop = ""
    if is_video:
        c = detect_crop(src, start, dur)
        if c and (c[0] < iw - 4 or c[1] < ih - 4):
            iw, ih = c[0], c[1]
            crop = f"crop={c[0]}:{c[1]}:{c[2]}:{c[3]},"
            print(f"  검은 테두리 제거: crop={c[0]}:{c[1]}:{c[2]}:{c[3]}")
    fw, fh = W, even(W * ih / iw)
    max_h = even(H * L["fg_max_h"])
    if fh > max_h:
        fh = max_h
        fw = even(fh * iw / ih)
    x = (W - fw) // 2
    y = int(round(H * L["fg_center_y"] - fh / 2))
    frames = max(1, int(round(dur * fps)))
    bg = (f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},"
          f"gblur=sigma=40,eq=brightness=-0.22:saturation=0.75")
    if is_video:
        inp = ["-ss", f"{start:.3f}", "-stream_loop", "-1", "-i", src]
        fg = (f"[0:v]fps={fps},{crop}scale={fw}:{fh}:flags=lanczos,setsar=1,split=2[f][b];"
              f"[b]{bg}[bg];[bg][f]overlay={x}:{y},format=yuv420p[v]")
    else:
        zmax = 1.08
        rate = (zmax - 1) / frames
        inp = ["-loop", "1", "-framerate", str(fps), "-i", src]
        fg = (f"[0:v]scale={fw * 3}:{fh * 3}:flags=lanczos,setsar=1,"
              f"zoompan=z='min(1+{rate:.6f}*on,{zmax})':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d=1:s={fw}x{fh}:fps={fps},"
              f"split=2[f][b];[b]{bg}[bg];[bg][f]overlay={x}:{y},format=yuv420p[v]")
    run(["ffmpeg", "-y", *inp, "-filter_complex", fg, "-map", "[v]", "-frames:v", frames, "-r", fps,
         "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p", out])
    return {"fg": [x, y, fw, fh], "crop": crop.rstrip(",") or None}


def main():
    if len(sys.argv) < 2:
        sys.exit("사용: python scripts/render.py <episode>")
    cfg = load_config()
    ep = episode_dir(sys.argv[1])
    episode = load_episode(ep)
    ts = read_json(ep / "audio" / "timestamps.json")
    if ts.get("model") == "DUMMY" and "--allow-dummy" not in sys.argv:
        sys.exit("[오류] audio/ 가 make_dummy.py로 만든 가짜 음성입니다. tts_typecast.py로 실제 나레이션을 먼저 생성하세요 "
                 "(테스트 목적이면 --allow-dummy).")
    wav = ep / "audio" / "narration.wav"
    audio_len = duration(wav)
    total = round(audio_len + cfg["video"]["tail_seconds"], 3)
    fps = cfg["video"]["fps"]

    toks, mode = align_tokens(episode, ts)
    n = len(episode["scenes"])
    starts = [0.0] + [next(t[2] for t in toks if t[4] == si) for si in range(1, n)]
    ends = starts[1:] + [total]
    # 프레임 단위로 맞춰 누적 오차 방지
    fstarts = [int(round(s * fps)) for s in starts] + [int(round(total * fps))]

    build = ep / "build"
    seg_dir = build / "segments"
    seg_dir.mkdir(parents=True, exist_ok=True)
    timeline = []
    concat = []
    for i, s in enumerate(episode["scenes"], 1):
        src = find_asset(ep, i)
        is_video = src.suffix.lower() in (".mp4", ".mov", ".webm")
        dur = (fstarts[i] - fstarts[i - 1]) / fps
        out = seg_dir / f"seg{i:02d}.mp4"
        print(f"[장면 {i}/{n}] {src.name} {dur:.2f}s")
        info = render_scene(cfg, src, is_video, float(s["visual"].get("start", 0)), dur, out)
        timeline.append({"scene": i, "start": fstarts[i - 1] / fps, "end": fstarts[i] / fps, "src": src.name, **info})
        concat.append(f"file 'segments/seg{i:02d}.mp4'")
    (build / "concat.txt").write_text("\n".join(concat) + "\n", encoding="utf-8")
    run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", "concat.txt", "-c", "copy", "video.mp4"], cwd=build)

    fdir = build / "fonts"
    fdir.mkdir(exist_ok=True)
    for f in (ROOT / "fonts").glob("*.otf"):
        shutil.copy2(f, fdir / f.name)
    lines = build_lines(toks, cfg["layout"]["sub_max_chars"])
    evs = calibrate_centering(cfg, make_events(cfg, episode, lines, total), build)
    write_ass(cfg, evs, build / "subs.ass")
    events = [{k: e[k] for k in ("kind", "start", "end", "x", "y", "plain")} for e in evs]
    write_json(build / "timeline.json", {"total": total, "sync_mode": mode, "scenes": timeline, "subs": events})

    out_dir = ep / "output"
    out_dir.mkdir(exist_ok=True)
    final = out_dir / f"{ep.name}.mp4"
    fade_st = max(0, total - 0.5)
    run(["ffmpeg", "-y", "-i", "video.mp4", "-i", wav,
         "-filter_complex",
         f"[0:v]subtitles=subs.ass:fontsdir=fonts,fade=t=out:st={fade_st:.2f}:d=0.5[v];"
         f"[1:a]apad,afade=t=out:st={fade_st:.2f}:d=0.5[a]",
         "-map", "[v]", "-map", "[a]", "-t", f"{total:.3f}",
         "-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-pix_fmt", "yuv420p",
         "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", final], cwd=build)
    print(f"[완료] {final} ({total:.1f}s, 자막 {sum(e['kind'] == 'sub' for e in events)}줄)")


if __name__ == "__main__":
    main()
