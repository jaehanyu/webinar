# Windows 1회 세팅 (회사 PC / 개인 PC 공통)
# 사용: PowerShell 에서  cd 이 폴더  →  .\setup.ps1
#   (실행 정책 오류 시: Set-ExecutionPolicy -Scope CurrentUser RemoteSigned)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

Write-Host "== 1. 도구 설치 (winget)"
$pkgs = @(
  @{id="Gyan.FFmpeg";     cmd="ffmpeg"},
  @{id="DenoLand.Deno";   cmd="deno"},    # yt-dlp 유튜브 JS 챌린지용
  @{id="yt-dlp.yt-dlp";   cmd="yt-dlp"},
  @{id="Python.Python.3.12"; cmd="python"}
)
foreach ($p in $pkgs) {
  if (Get-Command $p.cmd -ErrorAction SilentlyContinue) { Write-Host "   $($p.cmd) 있음" }
  else { winget install -e --id $p.id --accept-source-agreements --accept-package-agreements }
}
# 새로 설치된 도구가 PATH 에 반영되도록
$env:Path = [Environment]::GetEnvironmentVariable("Path","Machine") + ";" + [Environment]::GetEnvironmentVariable("Path","User")
yt-dlp -U | Out-Null

Write-Host "== 2. Python venv"
if (-not (Test-Path venv)) { python -m venv venv }
.\venv\Scripts\python -m pip install -U pip
.\venv\Scripts\pip install -r requirements.txt
# OCR 쓰려면: winget install UB-Mannheim.TesseractOCR ; .\venv\Scripts\pip install pytesseract ; config.env OCR_ENABLED=1

Write-Host "== 3. 설정 파일"
if (-not (Test-Path config.env)) { Copy-Item config.env.example config.env; Write-Host "   config.env 생성됨 — 토큰·VAULT_DIR 입력 필요" }
New-Item -ItemType Directory -Force data, jobs, logs | Out-Null

Write-Host "== 4. whisper 모델 미리 다운로드"
$model = (Select-String -Path config.env -Pattern '^WHISPER_MODEL=(.+)$').Matches[0].Groups[1].Value
# 다운로드 진행바·경고가 stderr 로 나와도 중단되지 않게 하고, 실패 여부는 종료 코드로만 판단
$env:HF_HUB_DISABLE_SYMLINKS_WARNING = "1"
$ErrorActionPreference = "Continue"
.\venv\Scripts\python -c "from faster_whisper import WhisperModel; WhisperModel('$model', device='cpu', compute_type='int8'); print('model ready: $model')"
if ($LASTEXITCODE -ne 0) { throw "whisper 모델 다운로드 실패 ($model)" }
$ErrorActionPreference = "Stop"

Write-Host "== 5. 로그온 시 자동 시작 등록 (작업 스케줄러)"
$py = Join-Path $PSScriptRoot "venv\Scripts\pythonw.exe"
$action = New-ScheduledTaskAction -Execute $py -Argument "run.py" -WorkingDirectory $PSScriptRoot
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) -DontStopIfGoingOnBatteries -AllowStartIfOnBatteries
Register-ScheduledTask -TaskName "WebinarSystem" -Action $action -Trigger $trigger -Settings $settings -Force | Out-Null
Start-ScheduledTask -TaskName "WebinarSystem"

Write-Host ""
Write-Host "설치 완료. 다음: config.env 에 TELEGRAM_BOT_TOKEN 입력 → 작업 재시작:"
Write-Host "  Stop-ScheduledTask WebinarSystem; Start-ScheduledTask WebinarSystem"
Write-Host "그 다음 폰에서 봇에 메시지 보내면 chat_id 를 알려줌 → config.env 에 입력 → 재시작"
