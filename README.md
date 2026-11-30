# true-story-shorts

해외의 **저작권 걱정 없는 영상**에 한국어 나레이션을 입혀 만드는 실화 스토리 쇼츠 (채널: 실화필름).

- 소재는 주제에 맞게 세 가지 중에서 고른다 (한 편 안에서 섞어도 됨)
  1. **우주 실화** — NASA 영상·사진 (`source: nasa`, 미국 정부 저작물)
  2. **옛날 기록 영상** — Internet Archive의 Prelinger 등 1930~60년대 퍼블릭 도메인 필름 (`source: archive`)
  3. **감동·반전 실화 + 분위기 컷** — Wikimedia Commons(`source: commons`, 키 불필요, PD·CC0·CC BY만) 또는 Pexels(API 키 있을 때 `source: pexels`, 없으면 웹에서 받아 `add_local.py`로 등록)
- 나레이션: Typecast **모건** 캐릭터, 대본 전체를 한 번에 생성 (단어 타임스탬프로 자막 싱크)
- 포맷: 9:16, 45~60초, "역대급 순간 + 반전 나레이션" 스토리

## 폴더 구조

```
config.json                 화면 레이아웃·폰트·TTS 설정 (전 에피소드 공통)
fonts/                      Pretendard (OFL-1.1)
scripts/
  tts_typecast.py           episode.json 대본 → audio/narration.wav + timestamps.json
  fetch.py                  NASA·Internet Archive·Commons·Pexels 소재 검색(--search --source)·후보(--candidates)·다운로드 + sources.json
  add_local.py              직접 받은 파일을 소재로 등록 (복사 + 출처·라이선스 기록)
  fetch_nasa.py             (fetch.py가 쓰는 NASA 모듈, 단독 실행도 가능)
  scan_video.py             긴 기록 필름을 타임스탬프 프레임 시트로 훑어보기 → 컷 start 고르기
  frames.py                 영상 길이·해상도 확인, 특정 시각 프레임 추출
  clean.py                  임시 파일 정리 (셸 rm 대신)
  render.py                 장면 합성 → 자막(ASS) → 최종 mp4
  verify.py                 해상도·길이·자막 가로 중앙 정렬 검증 + 콘택트 시트
  make_dummy.py             (테스트용) 가짜 소재·음성으로 파이프라인 점검
episodes/<번호-주제>/
  episode.json              장면별 나레이션 + 컷 목록(shots: type, nasa_id, start, note)
  README.md                 대본·콘티·추천 제목·설명 문구
  sources.json              실제 사용한 소재의 출처·라이선스 기록 (커밋 대상)
  assets/ audio/ build/ output/   (생성물, git 제외)
```

## 실행 순서

```bash
# 0) 준비: Python 3.10+, ffmpeg(PATH), .env에 TYPECAST_API_KEY
python scripts/tts_typecast.py 001-apollo13      # 나레이션 생성
python scripts/fetch.py 001-apollo13 --candidates        # id 빈 컷의 후보 썸네일 (컷의 source 기준)
python scripts/fetch.py --search "Apollo 13 mission control" --source nasa --type video
python scripts/fetch.py --search "1950s family kitchen" --source archive --type video
python scripts/fetch.py --search "emu running" --source commons --type video     # 키 불필요
python scripts/fetch.py --search "old man smiling" --source pexels --type video   # .env에 PEXELS_API_KEY
python scripts/fetch.py 001-apollo13             # 소재 다운로드 + sources.json
python scripts/scan_video.py 001-apollo13 <nasa_id> --every 4   # 긴 필름 훑어보고 컷 start 고르기
python scripts/render.py 001-apollo13            # 렌더
python scripts/verify.py 001-apollo13            # 검증
```

더미 테스트: `python scripts/make_dummy.py 001-apollo13 && python scripts/render.py 001-apollo13 --allow-dummy && python scripts/verify.py 001-apollo13` (끝나면 실제 음성·소재로 다시 생성)

## 소재 원칙 (꼭 지키기)

1. **퍼블릭 도메인 또는 상업적 이용 가능한 라이선스만** 사용. 스포츠 중계·방송·영화 화면은 쓰지 않는다.
   - NASA: 일반적으로 퍼블릭 도메인 / Internet Archive·Commons: 퍼블릭 도메인·CC0는 그대로, CC BY는 설명란에 출처 표기 필수, BY-SA·NC·ND·GFDL·라이선스 없음은 사용 금지 / Pexels: Pexels License (출처 표기 불필요, 표기 권장)
   - 스톡 영상은 "그 사건의 실제 장면"처럼 보이게 쓰지 않는다 (분위기·재연 느낌의 컷으로만). 실제 사건 장면이 필요하면 기록 영상을 쓴다.
2. NASA 소재라도 설명에 `©`, `copyright`, 외부 기관 크레딧이 있으면 제외 (`fetch.py`가 자동 경고).
3. NASA 로고·휘장을 화면의 주인공처럼 쓰지 않는다 (로고는 퍼블릭 도메인이 아님). NASA가 홍보·보증한 것처럼 보이게 하지 않는다.
4. 원본 영상의 소리는 쓰지 않는다 (음악이 섞여 있을 수 있음). 나레이션만 사용.
5. 대본은 직접 쓴 해설이 중심 — 다른 영상·기사 문장을 번역해 읽지 않는다 (유튜브 재사용·양산형 콘텐츠 정책).
6. 업로드 설명란에 출처 표기: `sources.json`의 source별 목록 (NASA·Internet Archive·Pexels).
