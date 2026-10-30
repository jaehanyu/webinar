# 웨비나 자동 수집·학습 시스템 — 작업 노트 v4 (2026-10-29)

## 1. 목적
참석하기 어려운 유튜브 라이브 웨비나를 **방송 시간에 켜져 있는 PC**가 대신 수집해 학습 자료(전문 텍스트·핵심 장면·요약 노트)로 바꾼다. 영상은 처리용 임시 원본, 보관하지 않음.

## 2. 확정 사항
| 항목 | 내용 |
|---|---|
| 실행 환경 | **로컬 PC** (회사 PC / 개인 PC, 같은 코드 + PC 별 config.env). 가상 서버는 나중에 같은 코드를 리눅스에 올리는 "원격 모듈"로 추가 검토 |
| 비용 원칙 | 변동비 API 사용 금지, API 키 보관 안 함. 현재 구성 비용 0원 |
| 요약 | Claude 구독(Claude Code/앱)에서 `PROMPT_summary.md` 로 수행. PC 에 `ANTHROPIC_API_KEY` 환경변수 없어야 함 |
| 수집 | 실시간 녹화 + 종료 후 다시보기 보완(완전본 우선) |
| 전사 | 유튜브 자막(품질 검사) → 부실하면 로컬 faster-whisper. 회사 PC small, 개인 PC medium |
| 장면 | 프레임 샘플링 + dHash — 실험, 2차 튜닝 |
| 일정 관리 | 텔레그램 봇: 등록·링크 입력·리마인드·상태. 리마인드는 PC 켜진 동안만 옴 |
| 산출물 | md 노트 + transcript + img/ → 옵시디언 vault 폴더 직접 저장 |
| 원본 영상 | 전달 후 임시 보관, 텔레그램 `/delete`·`/keep` 로 사용자가 결정. 자동 삭제 없음 (실패·놓침 작업만 7일 후 자동) |
| 범위 제외 | Zoom, 탐색 봇, 가상 서버(보류) |

**로컬 전환으로 바뀐 전제**: "PC 없어도 녹화"는 포기. 대신 서버 가입·리전·유휴회수·봇 차단 문제와 비용이 사라짐. 못 켜는 날은 놓침.

## 3. 모듈과 파일
```
run.py  ── 상주 프로세스 (로그온 시 작업 스케줄러가 실행)
 ├ bot.py        텔레그램 /add /link /list /status /cancel /delete /keep
 └ scheduler.py  60초 tick: 리마인드 · 시작 10분 전 pipeline 실행 · 죽은 작업 감지 · 실패 원본 정리
pipeline.py ── 단계 플래그(state/*.done)로 부분 재시도
 ├ collect.py    yt-dlp live(--live-from-start) → 다시보기 → state/source · 절전 방지
 ├ transcribe.py 자막 파싱·품질검사 → faster-whisper → transcript.md/json
 ├ scenes.py     fps=1/5 → dHash → img/ + scenes.json (+OCR 선택)
 └ deliver.py    노트 생성 → vault 복사 → 검증 → 완료 알림 + 원본 삭제 확인 요청 (/delete, /keep)
common.py  설정·DB·알림·프로세스 유틸   config.env  PC 별 설정   PROMPT_summary.md  요약 프롬프트
setup.ps1 (Windows) / setup.sh (Linux·mac·서버)
```

## 4. 상태·복구
- 일정: `awaiting_link → scheduled → collecting → processing → awaiting_cleanup → done | missed | failed | cancelled`
- 단계: `jobs/<id>/state/{collect,transcribe,scenes,deliver}.done` — `pipeline.py <id>` 재실행 시 완료 단계 건너뜀
- 오류 정책: 네트워크 유한 재시도(20/50회 지수 대기), 디스크 부족 즉시 중단, 봇 차단 로그 명시
- 삭제 조건: 노트 참조 이미지·전사 존재 확인 → 사용자 `/delete` 확인 후에만 영상 삭제 (`RAW_DELETE_MODE` 로 auto/keep 전환 가능). transcript.json·info.json 보존
- 실패 원본: 7일 후 자동 삭제

## 5. 검증 상태
- 로컬 모의 데이터로 확인: 일정 등록·리마인드 슬롯·VTT 파싱·노트 생성·파이프라인 플래그 흐름
- yt-dlp 옵션은 공식 README 로 확인 (`--retry-streams` 는 존재하지 않아 제외)
- **미검증 (실제 PC 에서)**: 라이브 수집, whisper small 의 한국어 품질·속도, 720p 가독성, 장면 임계값, 작업 스케줄러 자동 시작, 절전 방지

## 6. 다음 액션
1. 회사 PC: `SETUP.md` 1~2 (설치·토큰·chat_id)
2. **수집 단독 검증** (SETUP 3) ← 최우선
3. 샘플 1건 전 구간 → 전사 품질·시간 측정 → WHISPER_MODEL 확정
4. 개인 PC 에 동일 설치 (봇 토큰 별도)
5. 2차: 장면 튜닝·OCR, 원격 서버 모듈, 탐색·Zoom 재검토

## 7. 미결
개인 PC 사양 / 두 PC 동시 운용 방식(토큰 분리 vs 공용 DB) / 장면 임계값 / 요약 깊이
