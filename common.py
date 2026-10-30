"""공통: 설정, SQLite, 텔레그램 알림, 시간·프로세스 유틸.  (Windows/Linux/mac 공통, 표준 라이브러리만)"""
import os
import sys
import json
import sqlite3
import subprocess
import datetime as dt
import urllib.request
import urllib.parse
# 한국은 서머타임이 없어 UTC+9 고정으로 충분. (ZoneInfo 는 Windows 에서 tzdata 패키지가 따로 필요해 쓰지 않음)
KST = dt.timezone(dt.timedelta(hours=9), "KST")
HERE = os.path.dirname(os.path.abspath(__file__))
IS_WIN = sys.platform.startswith("win")
# Windows: yt-dlp·ffmpeg 같은 콘솔 프로그램을 창 없이 실행. subprocess 호출에 **NO_WINDOW 로 붙인다.
NO_WINDOW = {"creationflags": subprocess.CREATE_NO_WINDOW} if IS_WIN else {}
# 스케줄러가 띄운 단계는 stdout 이 로그 파일 → 한국어 Windows 기본(cp949)이면 '—' 등에서 print 가 죽는다. UTF-8 고정
for _s in (sys.stdout, sys.stderr):
    if _s is not None and hasattr(_s, "reconfigure"):
        _s.reconfigure(encoding="utf-8", errors="replace")


# ---------- 설정 ----------
def load_config():
    path = os.path.join(HERE, "config.env")
    cfg = {}
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                cfg[k.strip()] = v.strip().strip('"')
    for k, v in cfg.items():
        os.environ.setdefault(k, v)
    return cfg


CFG = load_config()


def env(key, default=""):
    return os.environ.get(key, default) or default


DATA_DIR = os.path.join(HERE, "data")
JOBS_DIR = env("JOBS_DIR", os.path.join(HERE, "jobs"))
LOG_DIR = os.path.join(HERE, "logs")
VAULT_DIR = env("VAULT_DIR", os.path.join(HERE, "output"))
for d in (DATA_DIR, JOBS_DIR, LOG_DIR):
    os.makedirs(d, exist_ok=True)
DB_PATH = os.path.join(DATA_DIR, "webinars.db")
MACHINE = env("MACHINE_NAME", os.environ.get("COMPUTERNAME", "pc"))


def python_exe():
    """venv 의 python (현재 실행 중인 인터프리터)."""
    return sys.executable


def log(tag, msg):
    line = f"[{now().strftime('%Y-%m-%d %H:%M:%S')}] [{tag}] {msg}"
    try:
        print(line, flush=True)
    except Exception:
        pass
    with open(os.path.join(LOG_DIR, f"{tag}.log"), "a", encoding="utf-8") as f:
        f.write(line + "\n")


# ---------- 시간 ----------
def now():
    return dt.datetime.now(KST)


def parse_when(text):
    """'11-02 14:00' 또는 '2026-11-02 14:00' → aware datetime(KST). 연도 생략 시 다음 도래일."""
    text = text.strip()
    for fmt in ("%Y-%m-%d %H:%M", "%m-%d %H:%M", "%Y-%m-%d %H%M", "%m-%d %H%M"):
        try:
            d = dt.datetime.strptime(text, fmt)
            if "%Y" not in fmt:
                d = d.replace(year=now().year)
                if d.replace(tzinfo=KST) < now() - dt.timedelta(hours=1):
                    d = d.replace(year=now().year + 1)
            return d.replace(tzinfo=KST)
        except ValueError:
            continue
    raise ValueError("일시 형식: 11-02 14:00 또는 2026-11-02 14:00")


def fmt_dt(iso):
    return dt.datetime.fromisoformat(iso).strftime("%m/%d(%a) %H:%M")


def hms(sec):
    sec = int(sec or 0)
    return f"{sec // 3600:02d}:{sec % 3600 // 60:02d}:{sec % 60:02d}"


# ---------- DB ----------
SCHEMA = """
CREATE TABLE IF NOT EXISTS webinars (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  title       TEXT NOT NULL,
  start_at    TEXT NOT NULL,
  url         TEXT,
  status      TEXT NOT NULL DEFAULT 'awaiting_link',
  -- awaiting_link → scheduled → collecting → processing → done | missed | failed | cancelled
  last_slot   TEXT,
  job_dir     TEXT,
  pid         INTEGER,
  note        TEXT,
  created_at  TEXT NOT NULL,
  updated_at  TEXT NOT NULL
);
"""
STATUS_KO = {
    "awaiting_link": "링크 대기", "scheduled": "예약됨", "collecting": "수집 중",
    "processing": "처리 중", "awaiting_cleanup": "삭제 확인 대기", "done": "완료",
    "missed": "놓침", "failed": "실패", "cancelled": "취소",
}
RAW_MEDIA_EXT = (".mp4", ".mkv", ".webm", ".wav", ".m4a", ".part")


def raw_media_files(job_dir):
    raw = os.path.join(job_dir or "", "raw")
    if not os.path.isdir(raw):
        return []
    return [os.path.join(raw, f) for f in os.listdir(raw) if f.lower().endswith(RAW_MEDIA_EXT)]


def raw_media_gb(job_dir):
    return sum(os.path.getsize(f) for f in raw_media_files(job_dir)) / 1e9


def delete_raw_media(job_dir):
    n = 0
    for f in raw_media_files(job_dir):
        try:
            os.remove(f)
            n += 1
        except OSError as e:
            log("cleanup", f"삭제 실패 {f}: {e}")
    return n


def db():
    c = sqlite3.connect(DB_PATH, timeout=30)
    c.row_factory = sqlite3.Row
    c.executescript(SCHEMA)
    return c


def add_webinar(title, start_at, url=None):
    t = now().isoformat()
    with db() as c:
        cur = c.execute(
            "INSERT INTO webinars(title,start_at,url,status,created_at,updated_at) VALUES(?,?,?,?,?,?)",
            (title, start_at.isoformat(), url, "scheduled" if url else "awaiting_link", t, t))
        return cur.lastrowid


def get(wid):
    with db() as c:
        return c.execute("SELECT * FROM webinars WHERE id=?", (wid,)).fetchone()


def update(wid, **fields):
    fields["updated_at"] = now().isoformat()
    sets = ", ".join(f"{k}=?" for k in fields)
    with db() as c:
        c.execute(f"UPDATE webinars SET {sets} WHERE id=?", (*fields.values(), wid))


def list_active():
    with db() as c:
        return c.execute("SELECT * FROM webinars WHERE status NOT IN ('done','missed','failed','cancelled') "
                         "ORDER BY start_at").fetchall()


def list_recent(n=10):
    with db() as c:
        return c.execute("SELECT * FROM webinars ORDER BY id DESC LIMIT ?", (n,)).fetchall()


# ---------- 프로세스 ----------
def pid_alive(pid):
    if not pid:
        return False
    if IS_WIN:
        out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True,
                             **NO_WINDOW).stdout
        return str(pid) in out
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def kill_pid(pid):
    if not pid:
        return
    if IS_WIN:
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, **NO_WINDOW)
    else:
        try:
            os.kill(pid, 15)
        except OSError:
            pass


def spawn_detached(args, log_path, cwd=HERE):
    """터미널·부모와 분리된 자식 프로세스 실행. 반환: pid"""
    lf = open(log_path, "a", encoding="utf-8")
    kw = dict(stdout=lf, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, cwd=cwd)
    if IS_WIN:
        kw["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP | 0x00000008  # DETACHED_PROCESS
    else:
        kw["start_new_session"] = True
    return subprocess.Popen(args, **kw).pid


def keep_awake(on=True):
    """Windows: 절전 방지 (호출한 프로세스가 끝나면 자동 해제). 다른 OS 는 무시."""
    if not IS_WIN:
        return
    import ctypes
    ES_CONTINUOUS, ES_SYSTEM_REQUIRED = 0x80000000, 0x00000001
    ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS | (ES_SYSTEM_REQUIRED if on else 0))


def free_gb(path):
    import shutil
    return shutil.disk_usage(path).free / 1e9


# ---------- 텔레그램 ----------
def tg_api(method, **params):
    token = env("TELEGRAM_BOT_TOKEN")
    if not token:
        log("notify", f"(토큰 없음) {method} {params}")
        return None
    url = f"https://api.telegram.org/bot{token}/{method}"
    data = urllib.parse.urlencode(params).encode()
    try:
        with urllib.request.urlopen(url, data=data, timeout=30) as r:
            return json.loads(r.read().decode())
    except Exception as e:
        log("notify", f"telegram {method} 실패: {e}")
        return None


def notify(text):
    chat_id = env("TELEGRAM_CHAT_ID")
    text = f"[{MACHINE}] {text}"
    if not chat_id:
        log("notify", f"(chat_id 없음) {text}")
        return
    tg_api("sendMessage", chat_id=chat_id, text=text, disable_web_page_preview="true")
