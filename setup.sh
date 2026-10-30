#!/usr/bin/env bash
# Linux/mac 1회 세팅 (개인 PC 가 리눅스/맥이거나, 나중에 서버로 올릴 때)
# 사용: bash setup.sh
set -e
cd "$(dirname "$0")"

if command -v apt-get >/dev/null; then
  sudo apt-get update -y && sudo apt-get install -y ffmpeg python3 python3-venv curl unzip
elif command -v brew >/dev/null; then
  brew install ffmpeg python deno yt-dlp
fi
if ! command -v deno >/dev/null; then
  curl -fsSL https://deno.land/install.sh | DENO_INSTALL=/usr/local sudo -E sh -s -- -y
fi
if ! command -v yt-dlp >/dev/null; then
  sudo curl -L https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp -o /usr/local/bin/yt-dlp
  sudo chmod a+rx /usr/local/bin/yt-dlp
fi

python3 -m venv venv
./venv/bin/pip install -U pip
./venv/bin/pip install -r requirements.txt
[ -f config.env ] || cp config.env.example config.env
mkdir -p data jobs logs

# 자동 시작: 서버라면 systemd 유저 유닛, 데스크톱이면 로그인 시 실행
if command -v systemctl >/dev/null; then
  mkdir -p ~/.config/systemd/user
  cat > ~/.config/systemd/user/webinar-system.service <<EOF
[Unit]
Description=Webinar system (bot + scheduler)
After=network-online.target
[Service]
WorkingDirectory=$PWD
ExecStart=$PWD/venv/bin/python $PWD/run.py
Restart=always
RestartSec=10
[Install]
WantedBy=default.target
EOF
  systemctl --user daemon-reload
  sudo loginctl enable-linger "$USER" 2>/dev/null || true
  echo "config.env 입력 후:  systemctl --user enable --now webinar-system.service"
fi
echo "설치 완료."
