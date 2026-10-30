# 로컬 설치 순서 (회사 PC · 개인 PC 공통)

## 0. 준비
- 텔레그램 BotFather 토큰 (이미 발급)
- 옵시디언 vault 안에 `Webinars` 폴더 경로 확인 (예: `C:\Users\me\Obsidian\LifeOS\Webinars`, 회사 PC 는 프로젝트 안 `Webinar_Vault\AI_Webinar\Webinars` — 없으면 첫 전달 때 자동 생성)
- 폴더를 둘 위치: 동기화 폴더(OneDrive/Drive) **밖**에 두기 — 영상이 쌓이는 `jobs/` 가 동기화되면 안 됨

## 1. 설치 (PowerShell, 5~10분)
```powershell
cd <이 폴더>
Set-ExecutionPolicy -Scope CurrentUser RemoteSigned   # 최초 1회
.\setup.ps1
```
- ffmpeg · deno · yt-dlp · Python 설치, venv 생성, faster-whisper 설치, whisper 모델 다운로드
- 로그온 시 `run.py` 자동 실행되도록 작업 스케줄러 "WebinarSystem" 등록

## 2. 설정
`config.env` 열어서:
```
MACHINE_NAME=company-pc        # 개인 PC 는 home-pc
TELEGRAM_BOT_TOKEN=<토큰>
VAULT_DIR=C:/Users/me/Obsidian/LifeOS/Webinars
WHISPER_MODEL=small            # 회사 PC(메모리 여유 2GB) / 개인 PC 는 medium
```
재시작: `Stop-ScheduledTask WebinarSystem; Start-ScheduledTask WebinarSystem`

폰에서 봇에 아무 메시지 → 봇이 `TELEGRAM_CHAT_ID=...` 알려줌 → config.env 입력 → 재시작
→ "🟢 웨비나 시스템 시작됨" 알림 오면 완료

## 3. 수집 단독 검증 (최우선)
```powershell
.\venv\Scripts\python collect.py .\jobs\test "https://youtube.com/live/XXXX"
Get-Content .\jobs\test\collect.log -Wait
```
종료된 라이브 URL 로 해도 됨 (다시보기 경로 검증). 봇 차단 메시지가 뜨면 SETUP 5번.

## 4. 전 구간 테스트
폰 → 봇: `/add 11-02 14:00 테스트 https://youtube.com/live/XXXX` → 완료 알림 → vault 폴더 확인
→ 노트가 정상이면 `/delete <id>` 로 원본 삭제 (보관하려면 `/keep <id>`)
→ Claude Code 에서 그 폴더 열고 `PROMPT_summary.md` 내용 붙여넣기

## 5. (봇 차단 시) 쿠키
Chrome 확장 "Get cookies.txt LOCALLY" → youtube.com 쿠키 내보내기 → `data\cookies.txt` 저장
→ config.env `COOKIES_FILE=C:/.../data/cookies.txt`. 해결 보장 아님, 주기적 만료.

## 6. 두 번째 PC
같은 폴더를 복사(또는 git clone)하고 1~2 반복. `config.env` 만 PC 별로 다르게.
- 일정 DB 는 PC 마다 따로 → **등록한 PC 에서 실행**됨. 방송 시간에 켜져 있을 PC 의 봇에 등록
- 봇 토큰이 하나면 **두 PC 가 동시에 run.py 를 돌릴 때 메시지를 서로 뺏어감** → PC 마다 BotFather 로 봇을 하나씩 만들어 토큰을 다르게 (권장) 또는 한 번에 한 PC 만 실행

## 운영 명령
```powershell
Get-ScheduledTask WebinarSystem | Select State
Get-Content .\logs\run.log -Tail 20 -Wait
.\venv\Scripts\python pipeline.py <id>     # 실패 단계부터 재실행
Remove-Item .\jobs\<id>\state\scenes.done  # 특정 단계만 다시
```

## 전원 설정
녹화 중엔 스크립트가 절전을 막지만, **덮개 닫힘·수동 종료**는 못 막음.
설정 → 시스템 → 전원: "덮개를 닫을 때 → 아무 작업 안 함" (노트북), 근무 종료 시 종료 대신 잠금.
