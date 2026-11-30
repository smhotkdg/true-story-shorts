"""장면 합성 + 자막 + 나레이션 → 최종 쇼츠 mp4.

사용: python scripts/render.py 001-apollo13
입력: episode.json, audio/narration.wav, audio/timestamps.json, assets/sNN.(mp4|jpg|png)
출력: output/<ep>.mp4, build/subs.ass, build/timeline.json
"""
import shutil
import sys

from PIL import Image

from common import (ROOT, VIDEO_EXT, duration, episode_dir, even, find_asset_file, ink_bbox_x, load_config,
                    load_episode, read_json, run, scene_shots, shot_key, tokenize, video_dims, write_json)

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


def _ulen(units):
    toks = [t for u in units for t in u]
    return sum(len(display(t[0])) for t in toks) + max(0, len(toks) - 1)


def _units(seg, max_chars):
    """의미 단위 묶기: 강조 구절(*...*)은 한 덩어리, 한 글자 낱말(두·세·그·쾅 등)은 뒤 낱말과 한 덩어리."""
    units = []
    for tk in seg:
        if units and tk[1] and units[-1][-1][1] and _ulen([units[-1] + [tk]]) <= max_chars:
            units[-1].append(tk)
        else:
            units.append([tk])
    merged, i = [], 0
    while i < len(units):
        u = units[i]
        if i + 1 < len(units) and len(display(u[-1][0])) == 1 and _ulen([u + units[i + 1]]) <= max_chars:
            u = u + units[i + 1]
            i += 1
        merged.append(u)
        i += 1
    return merged


BOUND = ("만에", "만", "수", "것", "것이", "것을", "때", "때문에", "데", "적", "줄", "뿐", "듯", "채", "중", "동안")
DETERMINER = ("무슨", "어느", "어떤", "이런", "그런", "저런", "모든", "어디", "아무", "몇", "그", "이", "저", "한", "두", "세", "네")
WEAK_END = ("던", "는", "은", "의", "한", "운", "될", "할", "인")


def break_penalty(a, b):
    """a 낱말 뒤에서 줄을 바꿀 때의 어색함 점수 (클수록 피함)."""
    a, b = display(a[0]).strip('"'), display(b[0]).strip('"')
    if not a or not b:
        return 0
    if b in BOUND or b.rstrip("!?") in BOUND:
        return 10                      # 36초 / 만에, 할 / 수
    if a in DETERMINER:
        return 10                      # 무슨 / 말인지, 어디 / 있는지
    if b[0].isdigit() and not a[-1].isdigit():
        return 10                      # 아폴로 / 12호가
    if b in ("할", "될", "갈", "볼", "올", "줄", "수", "적", "것", "뿐", "듯"):
        return 10                      # 포기해야 / 할 상황
    if a.endswith(WEAK_END):
        return 2                       # 향하던 / 아폴로, 우주선의 / 산소와
    return 0


def _line_cost(ln):
    return 4 if ln <= 2 else (1 if ln == 3 else 0)   # 한두 글자만 남는 줄 피하기


def _balanced(units, max_chars):
    """units를 여러 줄로 나눔. 점수 = 어색한 끊김 + 짧은 줄 + 줄 수 증가, 같으면 가장 긴 줄·길이 고르기."""
    n = len(units)
    INF = (10 ** 9, 10 ** 9, 10 ** 9)

    def pen(i):  # units[i] 앞에서 끊을 때
        return break_penalty(units[i - 1][-1], units[i][0]) if i > 0 else 0

    results = []
    kmin = None
    for k in range(1, n + 1):
        dp = [[INF] * (k + 1) for _ in range(n + 1)]
        cut = [[0] * (k + 1) for _ in range(n + 1)]
        dp[0][0] = (0, 0, 0)
        for j in range(1, n + 1):
            for m in range(1, min(k, j) + 1):
                for i in range(m - 1, j):
                    if dp[i][m - 1] == INF:
                        continue
                    ln = _ulen(units[i:j])
                    if ln > max_chars and j - i > 1:
                        continue
                    p0, mx, sq = dp[i][m - 1]
                    cand = (p0 + pen(i) + _line_cost(ln), max(mx, ln), sq + ln * ln)
                    if cand < dp[j][m]:
                        dp[j][m], cut[j][m] = cand, i
        if dp[n][k] == INF:
            continue
        kmin = kmin or k
        lines, j = [], n
        for m in range(k, 0, -1):
            i = cut[j][m]
            lines.append([t for u in units[i:j] for t in u])
            j = i
        p0, mx, sq = dp[n][k]
        results.append(((p0 + 4 * (k - kmin), mx, sq), lines[::-1]))
        if k >= kmin + 2:
            break
    return min(results, key=lambda r: r[0])[1]


def build_lines(toks, max_chars):
    """문장부호·장면 경계로 구간을 나누고, 구간이 길면 의미 단위를 지키며 고르게 나눔."""
    segs, cur = [], []
    for tk in toks:
        if cur and cur[-1][4] != tk[4]:
            segs.append(cur)
            cur = []
        cur.append(tk)
        if tk[0].endswith(PUNCT_END):
            segs.append(cur)
            cur = []
    if cur:
        segs.append(cur)
    lines = []
    for seg in segs:
        units = _units(seg, max_chars)
        if _ulen(units) <= max_chars:
            lines.append([t for u in units for t in u])
        else:
            lines.extend(_balanced(units, max_chars))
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


MOTIONS = ["zoom_in", "pan_right", "zoom_out", "pan_left"]


def image_motion(kind, frames, fw, fh):
    """사진에 움직임 부여 (줌인·줌아웃·좌우 패닝). 컷마다 번갈아 사용."""
    z = 1.14
    p = f"(on/{max(1, frames - 1)})"
    if kind == "zoom_in":
        return f"z='1+{z - 1}*{p}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
    if kind == "zoom_out":
        return f"z='{z}-{z - 1}*{p}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
    if kind == "pan_right":
        return f"z='{z}':x='(iw-iw/zoom)*{p}':y='ih/2-(ih/zoom/2)'"
    return f"z='{z}':x='(iw-iw/zoom)*(1-{p})':y='ih/2-(ih/zoom/2)'"


def render_shot(cfg, src, is_video, start, dur, out, motion="zoom_in", manual_crop=None):
    W, H, fps = cfg["video"]["width"], cfg["video"]["height"], cfg["video"]["fps"]
    L = cfg["layout"]
    iw, ih = video_dims(src)
    crop = ""
    if is_video and manual_crop:
        # 컷의 "crop": "w:h:x:y" (원본 픽셀) — 화면 속 화면·자막이 박힌 편집본에서 원본 화면만 잘라 쓸 때
        c = [int(v) for v in str(manual_crop).split(":")]
        c[0], c[1] = c[0] - c[0] % 2, c[1] - c[1] % 2
        iw, ih = c[0], c[1]
        crop = f"crop={c[0]}:{c[1]}:{c[2]}:{c[3]},"
    elif is_video:
        c = detect_crop(src, start, dur)
        if c and (c[0] < iw - 4 or c[1] < ih - 4):
            iw, ih = c[0], c[1]
            crop = f"crop={c[0]}:{c[1]}:{c[2]}:{c[3]},"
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
        inp = ["-loop", "1", "-framerate", str(fps), "-i", src]
        fg = (f"[0:v]scale={fw * 3}:{fh * 3}:flags=lanczos,setsar=1,"
              f"zoompan={image_motion(motion, frames, fw, fh)}:d=1:s={fw}x{fh}:fps={fps},"
              f"split=2[f][b];[b]{bg}[bg];[bg][f]overlay={x}:{y},format=yuv420p[v]")
    run(["ffmpeg", "-y", *inp, "-filter_complex", fg, "-map", "[v]", "-frames:v", frames, "-r", fps,
         "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p", out])
    return {"fg": [x, y, fw, fh], "crop": crop.rstrip(",") or None}


def allocate(shots, srcs, frames, fps, max_img):
    """장면 길이(frames)를 컷에 나눔: dur 지정 컷은 고정, 사진은 max_img초 이하, 남는 시간은 영상 컷이 가져감."""
    is_vid = [s.suffix.lower() in VIDEO_EXT for s in srcs]
    fixed = [int(round(sh["dur"] * fps)) if sh.get("dur") else None for sh in shots]
    free = frames - sum(f for f in fixed if f)
    flex = [i for i, f in enumerate(fixed) if f is None]
    out = list(fixed)
    if flex:
        cap = int(round(max_img * fps))
        imgs = [i for i in flex if not is_vid[i]]
        vids = [i for i in flex if is_vid[i]]
        if vids:
            per = free / len(flex)
            img_each = min(cap, int(per)) if imgs else 0
            for i in imgs:
                out[i] = img_each
            rest = free - img_each * len(imgs)
            for k, i in enumerate(vids):
                out[i] = rest // len(vids) + (1 if k < rest % len(vids) else 0)
        else:
            for k, i in enumerate(imgs):
                out[i] = free // len(imgs) + (1 if k < free % len(imgs) else 0)
    diff = frames - sum(out)
    out[-1] += diff
    return [max(1, f) for f in out], is_vid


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
    # 프레임 단위로 맞춰 누적 오차 방지
    fstarts = [int(round(s * fps)) for s in starts] + [int(round(total * fps))]

    build = ep / "build"
    seg_dir = build / "segments"
    if seg_dir.exists():
        shutil.rmtree(seg_dir)
    seg_dir.mkdir(parents=True, exist_ok=True)
    max_img = cfg["video"].get("max_image_seconds", 2.2)
    timeline = []
    concat = []
    motion_i = 0
    for i, s in enumerate(episode["scenes"], 1):
        shots = scene_shots(s)
        srcs = []
        for k, sh in enumerate(shots, 1):
            src = find_asset_file(ep, shot_key(i, k, sh))
            if not src:
                sys.exit(f"[오류] 장면 {i} 컷 {k} 소재 없음: assets/{shot_key(i, k, sh)}.* (fetch_nasa.py 먼저)")
            srcs.append(src)
        scene_frames = fstarts[i] - fstarts[i - 1]
        alloc, is_vid = allocate(shots, srcs, scene_frames, fps, max_img)
        print(f"[장면 {i}/{n}] {scene_frames / fps:.2f}s, 컷 {len(shots)}개")
        t0 = fstarts[i - 1]
        for k, (sh, src, fr, vid) in enumerate(zip(shots, srcs, alloc, is_vid), 1):
            out = seg_dir / f"seg{i:02d}_{k:02d}.mp4"
            motion = MOTIONS[motion_i % len(MOTIONS)]
            if not vid:
                motion_i += 1
            info = render_shot(cfg, src, vid, float(sh.get("start", 0)), fr / fps, out, motion, sh.get("crop"))
            print(f"   컷 {k}: {'영상' if vid else '사진'} {src.name[:50]} {fr / fps:.2f}s"
                  + (f" (start {sh.get('start', 0)}s)" if vid else f" ({motion})"))
            timeline.append({"scene": i, "shot": k, "type": "video" if vid else "image",
                             "start": t0 / fps, "end": (t0 + fr) / fps, "src": src.name,
                             "src_start": sh.get("start", 0) if vid else None, **info})
            t0 += fr
            concat.append(f"file 'segments/{out.name}'")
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
