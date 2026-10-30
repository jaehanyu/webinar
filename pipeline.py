"""파이프라인: 수집 → 전사 → 장면 → 전달·정리.  각 단계는 state/<단계>.done 플래그, 재실행 시 완료 단계 건너뜀.
사용: python pipeline.py <webinar_id>
"""
import os
import sys
import subprocess
import traceback
import datetime as dt

import common as C

WID = int(sys.argv[1])
row = C.get(WID)
if not row:
    sys.exit(f"#{WID} 없음")
JOB = row["job_dir"] or os.path.join(C.JOBS_DIR, str(WID))
STATE = os.path.join(JOB, "state")
os.makedirs(STATE, exist_ok=True)
LOG = os.path.join(JOB, "pipeline.log")
PY = C.python_exe()


def log(msg):
    line = f"[{C.now().strftime('%Y-%m-%d %H:%M:%S')}] {msg}"
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def done(stage):
    return os.path.exists(os.path.join(STATE, f"{stage}.done"))


def mark(stage):
    with open(os.path.join(STATE, f"{stage}.done"), "w", encoding="utf-8") as f:
        f.write(C.now().isoformat())


def run(stage, args, required=True):
    if done(stage):
        log(f"[skip] {stage}")
        return True
    log(f"[run] {stage}")
    with open(LOG, "a", encoding="utf-8") as lf:
        rc = subprocess.run([PY, *args], stdout=lf, stderr=subprocess.STDOUT, cwd=C.HERE, **C.NO_WINDOW).returncode
    if rc == 0:
        mark(stage)
        return True
    log(f"[fail] {stage} rc={rc}")
    if required:
        fail(f"{stage} 실패 (pipeline.log 확인)")
    return False


def fail(msg):
    C.update(WID, status="failed", note=msg, pid=None)
    C.notify(f"❌ #{WID} {row['title']} — {msg}")
    sys.exit(1)


def main():
    # 수집뿐 아니라 전사·장면 추출(수십 분~수 시간) 동안에도 절전 방지. 이 프로세스가 끝나면 자동 해제
    C.keep_awake(True)
    C.update(WID, job_dir=JOB, pid=os.getpid())
    log(f"===== #{WID} {row['title']} =====")
    if not row["url"]:
        fail("URL 없음")

    if not done("collect"):
        C.update(WID, status="collecting")
    run("collect", ["collect.py", JOB, row["url"]])
    if not done("notified_collect"):
        C.notify(f"📥 #{WID} {row['title']} — 수집 완료, 전사 시작 (PC 를 끄지 마세요)")
        mark("notified_collect")

    C.update(WID, status="processing")
    run("transcribe", ["transcribe.py", JOB])
    if C.env("SCENE_ENABLED", "1") == "1":
        run("scenes", ["scenes.py", JOB], required=False)
    run("deliver", ["deliver.py", JOB, str(WID)])

    out = open(os.path.join(STATE, "out_dir"), encoding="utf-8").read().strip() if os.path.exists(os.path.join(STATE, "out_dir")) else "?"
    msg = f"✅ #{WID} {row['title']} — 전사·장면 준비 완료\n폴더: {out}\n다음: Claude Code 에서 PROMPT_summary.md 로 요약"

    mode = C.env("RAW_DELETE_MODE", "confirm")
    gb = C.raw_media_gb(JOB)
    if mode == "confirm" and gb > 0:
        C.update(WID, status="awaiting_cleanup", pid=None, last_slot=C.now().isoformat())
        msg += (f"\n\n🗑 원본 영상 {gb:.1f}GB 임시 보관 중 — 노트 확인 후 답해주세요:\n"
                f"/delete {WID}  삭제\n/keep {WID}  보관")
    else:
        C.update(WID, status="done", pid=None)
        if mode == "keep" and gb > 0:
            msg += f"\n원본 영상 {gb:.1f}GB 보관됨 (RAW_DELETE_MODE=keep)"
    C.notify(msg)
    log("===== done =====")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        # 분리 실행이라 traceback 이 어디에도 안 남을 수 있음 → 로그에 남기고 실패 알림
        log(traceback.format_exc())
        fail(f"내부 오류: {e.__class__.__name__} (pipeline.log 확인)")
