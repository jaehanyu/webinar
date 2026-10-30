"""텔레그램 봇 — 일정 관리 모듈의 입력 창구 (long polling, 외부 패키지 없음). run.py 가 스레드로 실행.

명령:
  /add 11-02 14:00 제목 [링크]      일정 등록 (링크 없으면 '링크 대기')
  /link 3 https://youtube.com/...   링크 입력 → '예약됨'
  /list                             진행 중인 일정
  /status 3                         작업 단계·최근 로그
  /cancel 3                         취소
  /help
"""
import os
import re
import sys
import time
import json
import urllib.request

import common as C

URL_RE = re.compile(r"https?://\S+")
OFFSET_FILE = os.path.join(C.DATA_DIR, "tg_offset")

HELP = (
    "웨비나 일정 관리 봇\n"
    "/add 11-02 14:00 제목 [링크]\n"
    "/link <번호> <링크>\n"
    "/list  — 진행 중 일정\n"
    "/status <번호>\n"
    "/cancel <번호>\n"
    "/delete <번호> — 전달 완료된 원본 영상 삭제\n"
    "/keep <번호> — 원본 영상 보관\n"
    "링크 없이 등록하면 입력할 때까지 리마인드합니다 (D-3, D-1, 3h, 1h, 이후 15분 간격)."
)


def reply(chat_id, text):
    C.tg_api("sendMessage", chat_id=chat_id, text=text, disable_web_page_preview="true")


def row_line(r):
    if r["status"] == "awaiting_cleanup":
        tail = f"원본 {C.raw_media_gb(r['job_dir']):.1f}GB → /delete {r['id']} 또는 /keep {r['id']}"
    else:
        tail = "링크 있음" if r["url"] else "링크 없음"
    return f"#{r['id']} {C.fmt_dt(r['start_at'])} {r['title']} — {C.STATUS_KO.get(r['status'], r['status'])} ({tail})"


def cmd_add(chat_id, arg):
    # 형식: [YYYY-]MM-DD HH:MM 제목... [URL]
    m = re.match(r"\s*((?:\d{4}-)?\d{1,2}-\d{1,2})\s+(\d{1,2}:?\d{2})\s+(.+)$", arg or "")
    if not m:
        return reply(chat_id, "형식: /add 11-02 14:00 제목 [링크]")
    when = C.parse_when(f"{m.group(1)} {m.group(2)}")
    rest = m.group(3).strip()
    url = None
    u = URL_RE.search(rest)
    if u:
        url = u.group(0)
        rest = URL_RE.sub("", rest).strip()
    if not rest:
        return reply(chat_id, "제목이 비었습니다.")
    wid = C.add_webinar(rest, when, url)
    msg = f"등록 #{wid} {when.strftime('%m/%d(%a) %H:%M')} {rest}\n"
    msg += "상태: 예약됨 — 시작 전 자동 수집" if url else "상태: 링크 대기 — /link 로 입력해 주세요. 리마인드 드릴게요."
    reply(chat_id, msg)
    C.log("bot", f"add #{wid} {rest} {when} url={url}")


def cmd_link(chat_id, arg):
    m = re.match(r"\s*(\d+)\s+(https?://\S+)", arg or "")
    if not m:
        return reply(chat_id, "형식: /link <번호> <링크>")
    wid, url = int(m.group(1)), m.group(2)
    r = C.get(wid)
    if not r:
        return reply(chat_id, f"#{wid} 없음")
    if r["status"] not in ("awaiting_link", "scheduled"):
        return reply(chat_id, f"#{wid} 상태가 {C.STATUS_KO[r['status']]} 라 링크 변경 불가")
    C.update(wid, url=url, status="scheduled", last_slot=None)
    reply(chat_id, f"#{wid} 링크 등록 → 예약됨. {C.fmt_dt(r['start_at'])} {int(C.env('PRE_START_MIN','10'))}분 전에 수집 시작")
    C.log("bot", f"link #{wid} {url}")


def cmd_list(chat_id, _):
    rows = C.list_active()
    reply(chat_id, "\n".join(row_line(r) for r in rows) if rows else "진행 중인 일정 없음")


def cmd_status(chat_id, arg):
    try:
        wid = int((arg or "").strip())
    except ValueError:
        return reply(chat_id, "형식: /status <번호>")
    r = C.get(wid)
    if not r:
        return reply(chat_id, f"#{wid} 없음")
    lines = [row_line(r)]
    if r["status"] in ("collecting", "processing"):
        lines.append("프로세스: " + ("실행 중" if C.pid_alive(r["pid"]) else "없음"))
    if r["job_dir"] and os.path.isdir(r["job_dir"]):
        st = os.path.join(r["job_dir"], "state")
        done = sorted(f.replace(".done", "") for f in os.listdir(st)) if os.path.isdir(st) else []
        lines.append("완료 단계: " + (", ".join(done) if done else "없음"))
        logf = os.path.join(r["job_dir"], "pipeline.log")
        if os.path.exists(logf):
            with open(logf, encoding="utf-8", errors="ignore") as f:
                tail = f.readlines()[-6:]
            lines.append("최근 로그:\n" + "".join(tail).strip())
    if r["note"]:
        lines.append(f"메모: {r['note']}")
    reply(chat_id, "\n".join(lines))


def cmd_cancel(chat_id, arg):
    try:
        wid = int((arg or "").strip())
    except ValueError:
        return reply(chat_id, "형식: /cancel <번호>")
    r = C.get(wid)
    if not r:
        return reply(chat_id, f"#{wid} 없음")
    if r["status"] in ("collecting", "processing"):
        C.kill_pid(r["pid"])
    C.update(wid, status="cancelled", pid=None)
    reply(chat_id, f"#{wid} 취소됨")


def _cleanup_target(chat_id, arg, cmd):
    try:
        wid = int((arg or "").strip())
    except ValueError:
        reply(chat_id, f"형식: {cmd} <번호>")
        return None
    r = C.get(wid)
    if not r:
        reply(chat_id, f"#{wid} 없음")
        return None
    if r["status"] != "awaiting_cleanup":
        reply(chat_id, f"#{wid} 는 삭제 확인 대기 상태가 아닙니다 ({C.STATUS_KO.get(r['status'], r['status'])})")
        return None
    return r


def cmd_delete(chat_id, arg):
    r = _cleanup_target(chat_id, arg, "/delete")
    if not r:
        return
    gb = C.raw_media_gb(r["job_dir"])
    n = C.delete_raw_media(r["job_dir"])
    C.update(r["id"], status="done", note="원본 삭제 (사용자 확인)")
    reply(chat_id, f"🗑 #{r['id']} 원본 {n}개 파일 {gb:.1f}GB 삭제 완료 → 완료")
    C.log("bot", f"delete raw #{r['id']} {n} files")


def cmd_keep(chat_id, arg):
    r = _cleanup_target(chat_id, arg, "/keep")
    if not r:
        return
    C.update(r["id"], status="done", note="원본 보관 (사용자 선택)")
    reply(chat_id, f"📦 #{r['id']} 원본 보관 → 완료. 위치: {r['job_dir']}\\raw")
    C.log("bot", f"keep raw #{r['id']}")


COMMANDS = {
    "/add": cmd_add,
    "/link": cmd_link,
    "/list": cmd_list,
    "/status": cmd_status,
    "/cancel": cmd_cancel,
    "/delete": cmd_delete,
    "/keep": cmd_keep,
}


def handle(msg):
    chat_id = str(msg["chat"]["id"])
    text = (msg.get("text") or "").strip()
    allowed = C.env("TELEGRAM_CHAT_ID")
    if not allowed:
        C.log("bot", f"TELEGRAM_CHAT_ID 미설정. 이 chat_id 를 config.env 에 넣으세요: {chat_id}")
        return reply(chat_id, f"설정 필요: config.env 의 TELEGRAM_CHAT_ID={chat_id}")
    if chat_id != allowed:
        C.log("bot", f"허용되지 않은 chat_id {chat_id} 무시")
        return
    if not text.startswith("/"):
        # 명령 없이 링크만 보낸 경우: 링크 대기 중 일정이 1개면 자동 연결
        u = URL_RE.search(text)
        waiting = [r for r in C.list_active() if r["status"] == "awaiting_link"]
        if u and len(waiting) == 1:
            return cmd_link(chat_id, f"{waiting[0]['id']} {u.group(0)}")
        return reply(chat_id, HELP)
    parts = text.split(None, 1)
    cmd = parts[0].split("@")[0].lower()
    arg = parts[1] if len(parts) > 1 else ""
    fn = COMMANDS.get(cmd)
    if not fn:
        return reply(chat_id, HELP)
    try:
        fn(chat_id, arg)
    except Exception as e:
        C.log("bot", f"오류 {cmd}: {e}")
        reply(chat_id, f"오류: {e}")


def main():
    token = C.env("TELEGRAM_BOT_TOKEN")
    if not token:
        sys.exit("TELEGRAM_BOT_TOKEN 이 config.env 에 없습니다")
    offset = 0
    if os.path.exists(OFFSET_FILE):
        offset = int(open(OFFSET_FILE, encoding="utf-8").read().strip() or 0)
    C.log("bot", "시작")
    while True:
        try:
            url = f"https://api.telegram.org/bot{token}/getUpdates?timeout=50&offset={offset}"
            with urllib.request.urlopen(url, timeout=60) as r:
                data = json.loads(r.read().decode())
            for upd in data.get("result", []):
                offset = upd["update_id"] + 1
                with open(OFFSET_FILE, "w", encoding="utf-8") as f:
                    f.write(str(offset))
                msg = upd.get("message") or upd.get("edited_message")
                if msg:
                    handle(msg)
        except KeyboardInterrupt:
            break
        except Exception as e:
            C.log("bot", f"polling 오류: {e}")
            time.sleep(10)


if __name__ == "__main__":
    main()
