"""스케줄러 tick (run.py 가 60초마다 호출, 단독 실행도 가능):
 1) 링크 대기: 리마인드 (D-3, D-1, 3h, 1h, 이후 15분 간격), 시작+30분 지나면 '놓침'
 2) 예약됨: 시작 PRE_START_MIN 분 전에 pipeline.py 를 분리 프로세스로 실행
 3) 수집/처리 중: 프로세스가 죽었으면 '실패'
 4) 삭제 확인 대기: RAW_REMIND_DAYS 마다 /delete·/keep 다시 묻기 (자동 삭제 없음)
 5) 실패·놓침·취소 작업 원본만 보관기간 경과 시 자동 삭제
"""
import os
import shutil
import datetime as dt

import common as C

PRE_START = int(C.env("PRE_START_MIN", "10"))
MISSED_GRACE_MIN = 30
SLOTS = [("D-3", 3 * 86400), ("D-1", 86400), ("3h", 3 * 3600), ("1h", 3600)]


def reminder_slot(seconds_left):
    if seconds_left <= 3600:
        return f"q{int(seconds_left // 900)}"
    slot = None
    for name, sec in SLOTS:
        if seconds_left <= sec:
            slot = name
    return slot


def remind_awaiting(r, now):
    start = dt.datetime.fromisoformat(r["start_at"])
    left = (start - now).total_seconds()
    if left < -MISSED_GRACE_MIN * 60:
        C.update(r["id"], status="missed", note="링크 미입력")
        C.notify(f"❌ #{r['id']} {r['title']} — 링크가 없어 수집하지 못했습니다 (놓침)")
        return
    slot = reminder_slot(left)
    if slot and slot != r["last_slot"]:
        if left < 0:
            when = "이미 시작됨 — 지금 링크를 보내면 현재 시점부터 녹화"
        elif left <= 3600:
            when = f"{int(left // 60)}분 후 시작"
        else:
            when = f"{C.fmt_dt(r['start_at'])} 시작"
        C.notify(f"🔔 #{r['id']} {r['title']} — {when}\n링크가 아직 없습니다:\n/link {r['id']} <URL>")
        C.update(r["id"], last_slot=slot)


def launch(r):
    job_dir = os.path.join(C.JOBS_DIR, str(r["id"]))
    os.makedirs(job_dir, exist_ok=True)
    pid = C.spawn_detached([C.python_exe(), os.path.join(C.HERE, "pipeline.py"), str(r["id"])],
                           os.path.join(job_dir, "pipeline.log"))
    C.update(r["id"], status="collecting", job_dir=job_dir, pid=pid)
    C.notify(f"▶️ #{r['id']} {r['title']} — 수집 시작 ({C.fmt_dt(r['start_at'])} 방송, 시작까지 대기)")
    C.log("scheduler", f"launch #{r['id']} pid={pid}")


def check_running(r):
    if C.pid_alive(r["pid"]):
        return
    if (C.now() - dt.datetime.fromisoformat(r["updated_at"])).total_seconds() < 300:
        return  # 방금 바뀐 상태는 유예
    C.update(r["id"], status="failed", note="작업 프로세스 종료됨 (pipeline.log 확인)", pid=None)
    C.notify(f"⚠️ #{r['id']} {r['title']} — 작업이 중단됐습니다. /status {r['id']} 확인")


def remind_cleanup(r, now):
    """삭제 확인 대기: RAW_REMIND_DAYS 마다 다시 묻기 (last_slot 에 마지막 알림 시각 저장)."""
    days = int(C.env("RAW_REMIND_DAYS", "7"))
    last = dt.datetime.fromisoformat(r["last_slot"]) if r["last_slot"] else dt.datetime.fromisoformat(r["updated_at"])
    if (now - last).days >= days:
        gb = C.raw_media_gb(r["job_dir"])
        if gb <= 0:  # 파일이 이미 없으면 그냥 완료 처리
            C.update(r["id"], status="done", note="원본 없음")
            return
        C.notify(f"🗑 #{r['id']} {r['title']} — 원본 영상 {gb:.1f}GB 가 아직 보관 중입니다\n/delete {r['id']}  삭제\n/keep {r['id']}  보관")
        C.update(r["id"], last_slot=now.isoformat())


def cleanup_failed_raw():
    cutoff = C.now() - dt.timedelta(days=int(C.env("FAILED_RAW_KEEP_DAYS", "7")))
    for r in C.list_recent(100):
        if r["status"] in ("failed", "missed", "cancelled") and r["job_dir"]:
            raw = os.path.join(r["job_dir"], "raw")
            if os.path.isdir(raw) and dt.datetime.fromisoformat(r["updated_at"]) < cutoff:
                shutil.rmtree(raw, ignore_errors=True)
                C.log("scheduler", f"#{r['id']} 실패 원본 삭제")


def tick():
    now = C.now()
    for r in C.list_active():
        start = dt.datetime.fromisoformat(r["start_at"])
        if r["status"] == "awaiting_link":
            remind_awaiting(r, now)
        elif r["status"] == "scheduled":
            if now >= start - dt.timedelta(minutes=PRE_START):
                launch(r)
        elif r["status"] in ("collecting", "processing"):
            check_running(r)
        elif r["status"] == "awaiting_cleanup":
            remind_cleanup(r, now)
    cleanup_failed_raw()


if __name__ == "__main__":
    tick()
