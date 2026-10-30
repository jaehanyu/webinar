# CLAUDE.md — 웨비나 자동 수집·학습 시스템

Claude Code 가 이 프로젝트를 이어받을 때 먼저 읽는 파일. 설계 배경은 `README.md`, 설치 순서는 `SETUP.md`, 단계별 작업 계획·진행 체크는 `docs/PLAN.md`.

## 한 줄 정의
방송 시간에 켜져 있는 로컬 PC(회사/개인)가 유튜브 라이브 웨비나를 녹화 → 전사 → 장면 추출 → 옵시디언 노트로 만들고, 요약은 Claude 구독으로 수행한다. 비용 0원.

## 절대 규칙
1. **변동비 API 금지** — 서버·코드·환경변수에 Claude/OpenAI/Groq 등 API 키를 두지 않는다. 요약은 Claude Code(구독)로만. PC 에 `ANTHROPIC_API_KEY` 가 설정돼 있으면 안 된다.
2. **yt-dlp 옵션은 공식 README 로 확인된 것만** 사용. `--retry-streams` 같은 비공식 옵션 금지.
3. **영상은 임시 보관 → 사용자 확인 후 삭제** — 전달 후 텔레그램으로 `/delete`·`/keep` 를 묻고, 답 없이는 자동 삭제하지 않는다(`RAW_DELETE_MODE=confirm`). `transcript.json`·`info.json`·자막은 항상 보존.
4. **외부 패키지 최소** — 표준 라이브러리 + `faster-whisper`, `pillow` 만. 새 의존성은 이유를 적고 추가.
5. **요약·분석에서 전사에 없는 수치를 만들지 않는다.** STT 오인식 의심 숫자는 `(확인 필요)`.
6. `config.env` 는 PC 별 파일 — git·동기화 제외. `jobs/` 도 동기화 폴더 밖.

## 폴더 구조
```
Webinar/              (코드는 평평한 구조 유지 — 모듈끼리 파일명으로 서로 실행하므로 하위 폴더로 옮기지 않는다)
├ run.py              상주 프로세스: bot 스레드 + scheduler 60초 tick  (작업 스케줄러가 로그온 시 실행)
├ bot.py              텔레그램 명령 처리
├ scheduler.py        리마인드 · 수집 시작 · 죽은 작업 감지 · 실패 원본 정리
├ pipeline.py         단계 오케스트레이션 (state/*.done 플래그)
├ collect.py          [모듈 1] 수집
├ transcribe.py       [모듈 2] 텍스트 추출
├ scenes.py           [모듈 3] 장면 추출
├ deliver.py          [모듈 4] 전달·정리
├ common.py           설정 로드 · SQLite · 텔레그램 · 프로세스/절전 유틸
├ config.env.example  → config.env (PC 별)
├ PROMPT_summary.md   [모듈 5] 요약 프롬프트 (Claude Code 에서 수동 실행)
├ setup.ps1 / setup.sh
├ requirements.txt    외부 패키지 목록 (faster-whisper, pillow)
├ .gitignore
├ docs/               PLAN.md (작업 계획) · note.md
│ ─ ─ ─ 아래는 실행 중 생성, git 제외 ─ ─ ─
├ config.env          PC 별 설정
├ venv/
├ data/webinars.db    일정 DB (+ tg_offset, cookies.txt)
├ jobs/<id>/          raw/ state/ img/ transcript.* scenes.json *.log
├ logs/               run · bot · scheduler · notify · transcribe · scenes · deliver
└ Webinar_Vault/AI_Webinar/   옵시디언 vault (이 PC). VAULT_DIR = 그 안의 Webinars/
```

## 모듈 요약
| # | 모듈 | 파일 | 입력 → 출력 | 핵심 로직 | 상태 |
|---|---|---|---|---|---|
| 0 | 일정 관리 | bot.py, scheduler.py | 텔레그램 `/add 11-02 14:00 제목 [URL]` → DB 행 | 링크 없으면 D-3/D-1/3h/1h/15분 간격 리마인드, 시작+30분 미입력 시 `missed`. 링크 있으면 시작 `PRE_START_MIN` 분 전 pipeline 실행 | 모의 검증 완료 |
| 1 | 수집 | collect.py | URL → `raw/live.mp4` / `raw/vod.mp4`, info.json, vtt, `state/source` | `--print live_status` 먼저 확인 → 이미 끝난 방송이면 라이브 녹화 건너뜀 → 아니면 `--wait-for-video 60-300 --live-from-start`(실험) 녹화 → 다시보기 폴링(30분×`VOD_WAIT_HOURS`×2) → 완전본(vod) 우선. 디스크 `MIN_FREE_GB` 미만 즉시 중단 | 다시보기 경로 실측 통과, **라이브 녹화 미검증** |
| 2 | 텍스트 추출 | transcribe.py | 영상+자막 → `transcript.json/md` | vtt 파싱(롤링 중복 제거) → 분당 글자수 `SUB_MIN_CHARS_PER_MIN` 미만이면 faster-whisper(CPU int8, `WHISPER_MODEL`) | 자막·whisper 실측 통과 (small 1시간≈14분) |
| 3 | 장면 추출 | scenes.py | 영상 → `img/HH-MM-SS.jpg`, `scenes.json` | ffmpeg `fps=1/5` 샘플 → dHash 해밍거리 > `SCENE_HASH_THRESHOLD` 시 전환, 전환 직후 안정 프레임 채택. 다음 샘플도 같은 화면일 때만 채택. OCR 선택 | 임계값 4 로 튜닝(80분 1건: 슬라이드 60/60, 카메라 10장). 실패해도 파이프라인 계속 |
| 4 | 전달·정리 | deliver.py, pipeline.py, bot.py | 위 산출물 → `VAULT_DIR/YYYY-MM-DD_제목/` | 노트(frontmatter + 빈 요약 + 장면별 전사 발췌) 생성 → 복사 → 이미지 참조 검증 → 완료 알림 + **원본 용량 표시·삭제 확인 요청** → `/delete` 시 삭제, `/keep` 시 보관. 무응답 시 `RAW_REMIND_DAYS` 마다 재요청 | 모의 검증 완료 |
| 5 | 요약 | PROMPT_summary.md | 노트 폴더 → `## 요약` 섹션 채움 | Claude Code 에서 수동. 주제 단위, 타임스탬프·장면 링크, 수치 금지 규칙 | 수동 |

## 상태 머신
- 일정: `awaiting_link → scheduled → collecting → processing → awaiting_cleanup → done | missed | failed | cancelled`
- 단계 플래그: `jobs/<id>/state/{collect, notified_collect, transcribe, scenes, deliver}.done`
- `python pipeline.py <id>` 재실행 시 `.done` 있는 단계는 건너뜀. 특정 단계만 다시 → 해당 `.done` 삭제 후 재실행
- scheduler 는 `pid` 로 생존 확인, 5분 유예 후 죽어 있으면 `failed`
- pipeline 프로세스가 살아 있는 동안 절전 방지 (수집·전사·장면·전달 전체)
- Windows 에서 외부 프로그램 실행은 반드시 `**C.NO_WINDOW` 를 붙인다 (pythonw 아래 콘솔 창 팝업 방지)

## 텔레그램 명령
`/add <날짜 시각> <제목> [URL]` · `/link <id> <URL>` · `/list` · `/status <id>` · `/cancel <id>` · `/delete <id>` · `/keep <id>` · 명령 없이 URL 만 보내면 링크 대기 중 일정이 1개일 때 자동 연결

## 설정 키 (config.env)
`MACHINE_NAME` `TELEGRAM_BOT_TOKEN` `TELEGRAM_CHAT_ID` `VAULT_DIR` `JOBS_DIR` `COOKIES_FILE` `MAX_HEIGHT` `PRE_START_MIN` `VOD_WAIT_HOURS` `MIN_FREE_GB` `WHISPER_MODEL` `WHISPER_LANG` `SUB_MIN_CHARS_PER_MIN` `SCENE_ENABLED` `SCENE_SAMPLE_SEC` `SCENE_HASH_THRESHOLD` `OCR_ENABLED` `RAW_DELETE_MODE` `RAW_REMIND_DAYS` `FAILED_RAW_KEEP_DAYS`

## 검증 명령
```powershell
.\venv\Scripts\python -m py_compile common.py bot.py scheduler.py pipeline.py collect.py transcribe.py scenes.py deliver.py run.py
.\venv\Scripts\python collect.py .\jobs\test "<URL>"        # 수집 단독
.\venv\Scripts\python scheduler.py                            # tick 1회
.\venv\Scripts\python pipeline.py <id>                        # 단계 재실행
Get-Content .\logs\run.log -Tail 20 -Wait
```

## 현재 상태 (2026-10-29)
- 코드 전체 작성 완료, 리눅스 모의 환경(가짜 yt-dlp/ffprobe)에서 등록→수집→전사(자막)→전달→삭제→알림 및 부분 재시도 통과
- **실제 PC 미검증**: 라이브 수집, whisper 품질·속도, 장면 임계값, 작업 스케줄러 자동 시작, 절전 방지
- 가상 서버는 보류 — 같은 코드를 리눅스에 올리면 되도록 `setup.sh` 유지

## 다음 작업 (순서대로 — 세부·완료 기준·진행 체크는 `docs/PLAN.md`)
1. ~~`setup.ps1` 실행 → config.env 입력 → 봇 chat_id 연결~~ (2026-10-29 완료, 회사 PC)
2. ~~수집 전 코드 보완: 종료된 라이브 이중 다운로드, Windows 콘솔 창, 전사 중 절전~~ (2026-10-29 완료, 모의 확인)
3. 수집 단독 검증 — 다시보기 경로 통과(2026-10-30), 진행 중 라이브 경로는 미검증
4. 실제 웨비나 1건 전 구간 — 자동 실행 통과, `WHISPER_MODEL=small` 확정(2026-10-30). 옵시디언 표시·`/delete`·요약은 사용자 확인 대기
5. ~~장면 임계값 튜닝~~ (2026-10-30, 임계값 12→4 + 안정 화면만 채택. 다른 웨비나로 재확인 권장)
6. 상시 운영 검증 (재부팅 자동 시작, 리마인드) → 개인 PC 설치 (봇 토큰 별도 발급)

## 범위 밖 (요청 전엔 건드리지 않음)
Zoom 대응 · 웨비나 탐색 봇 · 가상 서버 배포 · 완전 자동 요약(로컬 LLM) · 두 PC 공용 DB

## 알려진 함정
- `--live-from-start` 는 experimental — 전체 확보 보장 없음, 다시보기 폴백이 보험
- 자막 언어를 늘리면 429(요청 과다)로 막히고, 자막 실패가 영상 다운로드까지 멈춘다 → 자막은 `ko.*` 만, `--ignore-errors`, 성공 판정은 `vod.mp4` 존재로 (2026-10-30 실측)
- 데이터센터 IP 에서 유튜브 봇 차단 — 로컬 PC 는 해당 없음, 서버 이관 시 재검토
- 회사 PC 메모리 여유 ~2GB → `WHISPER_MODEL=small`, medium 은 개인 PC 에서
- 같은 봇 토큰으로 두 PC 가 동시 polling 하면 메시지 유실
- `zoneinfo` 쓰지 말 것 — Windows 에선 `tzdata` 없이 실패. 시간대는 `common.KST`(UTC+9 고정)
- 검증은 시스템 Python 이 아니라 반드시 `.\venv\Scripts\python` 으로 (시스템 쪽에만 깔린 패키지가 문제를 가림)
- `.ps1` 은 **UTF-8(BOM)** 으로 저장해야 Windows PowerShell 5.1 에서 한글이 안 깨짐. `requirements.txt` 주석은 영문만 (pip 가 cp949 로 읽음)
- 파일은 항상 `encoding="utf-8"` 로 열 것 — Windows 기본은 cp949. 작업 창에서 단독 실행하면 `PYTHONIOENCODING` 때문에 문제가 가려지고, 스케줄러 경유에서만 터진다 (2026-10-30)
- faster-whisper 에 파일 경로를 넘기지 말 것 — PyAV 19 와 맞지 않아 실패. `transcribe.load_wav()` 로 배열을 넘긴다
- `deliver.py` 재실행은 노트를 새로 쓴다. `status: summarized` 인 노트는 `keep_summary()` 가 `## 요약`~`## 장면 노트` 사이를 옮겨 담아 보존 — 노트 머리글 이름을 바꾸면 이 보존이 깨지니 함께 고칠 것
- 유튜브 자동자막 한국어 품질 편차 큼 → 분당 글자수 검사가 1차 필터일 뿐, 실제 품질은 샘플 확인
