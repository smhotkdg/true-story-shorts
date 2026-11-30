"""렌더 결과 검증: 해상도·길이·오디오, 제목/자막 가로 중앙 정렬, 영상 소재 중앙 배치, 콘택트 시트.

사용: python scripts/verify.py 001-apollo13
실패 항목이 있으면 종료 코드 1.
"""
import sys

from PIL import Image

from common import episode_dir, ink_bbox_x, load_config, probe, read_json, run

TOL = 2          # 좌우 여백 허용 오차(px)
MIN_MARGIN = 30  # 텍스트가 화면 밖으로 넘치지 않는지


def main():
    if len(sys.argv) < 2:
        sys.exit("사용: python scripts/verify.py <episode>")
    cfg = load_config()
    W, H, fps = cfg["video"]["width"], cfg["video"]["height"], cfg["video"]["fps"]
    L = cfg["layout"]
    ep = episode_dir(sys.argv[1])
    build = ep / "build"
    tl = read_json(build / "timeline.json")
    final = ep / "output" / f"{ep.name}.mp4"
    fails = []

    # 1) 기본 스펙
    info = probe(final)
    v = next(s for s in info["streams"] if s["codec_type"] == "video")
    has_audio = any(s["codec_type"] == "audio" for s in info["streams"])
    dur = float(info["format"]["duration"])
    print(f"[스펙] {v['width']}x{v['height']}, {dur:.2f}s, 오디오 {'있음' if has_audio else '없음'}")
    if (int(v["width"]), int(v["height"])) != (W, H):
        fails.append("해상도 불일치")
    if not has_audio:
        fails.append("오디오 없음")
    if abs(dur - tl["total"]) > 0.15:
        fails.append(f"길이 불일치 {dur:.2f} vs {tl['total']:.2f}")
    if not 30 <= dur <= 60:
        print(f"  ! 길이 {dur:.1f}s — 쇼츠 권장 45~60초 범위 확인")

    # 2) 텍스트 중앙 정렬: 최종 자막 파일을 검은 배경에 렌더해 잉크 기준으로 측정
    chk = build / "check"
    chk.mkdir(exist_ok=True)
    for f in chk.glob("*.png"):
        f.unlink()
    subs = [s for s in tl["subs"] if s["kind"] == "sub"]
    titles = [s for s in tl["subs"] if s["kind"].startswith("title")]
    frames = sorted({int((s["start"] + s["end"]) / 2 * fps) for s in subs})
    sel = "+".join(f"eq(n\\,{n})" for n in frames)
    run(["ffmpeg", "-y", "-f", "lavfi", "-i", f"color=black:s={W}x{H}:r={fps}:d={tl['total']}",
         "-vf", f"subtitles=subs.ass:fontsdir=fonts,select='{sel}'", "-fps_mode", "passthrough",
         "check/t_%03d.png"], cwd=build)
    shots = sorted(chk.glob("t_*.png"))
    half_s = int(L["sub_size"] * 0.6)
    half_t = int(L["title_size"] * 0.45)
    worst = 0
    checks = []
    if shots:
        for t in titles:
            checks.append(("제목", t["plain"], shots[0], t["y"] - half_t, t["y"] + half_t))
    for s, shot in zip(subs, shots):
        checks.append(("자막", s["plain"], shot, s["y"] - half_s, s["y"] + half_s))
    for name, text, shot, y0, y1 in checks:
        bb = ink_bbox_x(Image.open(shot), y0, y1)
        if not bb:
            fails.append(f"{name} 안 보임: {text}")
            continue
        left, right = bb[0], W - 1 - bb[1]
        worst = max(worst, abs(left - right))
        if abs(left - right) > TOL:
            fails.append(f"{name} 중앙 어긋남 좌{left}/우{right}px: {text}")
        if min(left, right) < MIN_MARGIN:
            fails.append(f"{name} 화면 넘침(여백 {min(left, right)}px): {text}")
    print(f"[중앙 정렬] 텍스트 {len(checks)}개 검사, 좌우 여백 최대 차이 {worst}px (허용 {TOL}px)")

    # 3) 영상 소재 가로 중앙 + 사진 시간·영상 비율
    max_img = cfg["video"].get("max_image_seconds", 2.2)
    min_ratio = cfg["video"].get("min_video_ratio", 0.5)
    vid_t = 0.0
    for sc in tl["scenes"]:
        x, y, fw, fh = sc["fg"]
        d = sc["end"] - sc["start"]
        if abs(x - (W - x - fw)) > 1:
            fails.append(f"장면 {sc['scene']} 컷 {sc.get('shot', 1)} 영상 중앙 어긋남 x={x}, w={fw}")
        if sc.get("type") == "image" and d > max_img + 0.1:
            fails.append(f"장면 {sc['scene']} 컷 {sc.get('shot', 1)} 사진이 {d:.1f}초 (한도 {max_img}초) — 영상 컷 추가 필요")
        if sc.get("type") == "video":
            vid_t += d
    ratio = vid_t / tl["total"]
    print(f"[영상 배치] 컷 {len(tl['scenes'])}개 좌우 대칭 확인, 영상 컷 비율 {ratio:.0%} (최소 {min_ratio:.0%})")
    if ratio < min_ratio:
        fails.append(f"영상 컷 비율 {ratio:.0%} < {min_ratio:.0%} — 사진을 영상 컷으로 교체 필요")

    # 4) 콘택트 시트 (장면 중간 프레임)
    for f in chk.glob("scene_*.jpg"):
        f.unlink()
    for n_, sc in enumerate(tl["scenes"], 1):
        t = (sc["start"] + sc["end"]) / 2
        run(["ffmpeg", "-y", "-ss", f"{t:.2f}", "-i", final, "-frames:v", "1", "-q:v", "3",
             chk / f"scene_{n_:03d}.jpg"])
    thumbs = [Image.open(p).resize((270, 480)) for p in sorted(chk.glob("scene_*.jpg"))]
    cols = 7
    rows = (len(thumbs) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * 270, rows * 480), "white")
    for i, t in enumerate(thumbs):
        sheet.paste(t, ((i % cols) * 270, (i // cols) * 480))
    sheet_path = ep / "output" / "contact_sheet.jpg"
    sheet.save(sheet_path, quality=88)
    print(f"[콘택트 시트] {sheet_path}")

    if fails:
        print("\n[실패]")
        for f in fails:
            print(" -", f)
        sys.exit(1)
    print("\n[통과] 모든 검사 통과")


if __name__ == "__main__":
    main()
