"""수집 모듈: 라이브 녹화 → 다시보기 보완.  (yt-dlp 공식 README 확인 옵션만 사용)
사용: python collect.py <job_dir> <url>
결과: raw/live.mp4 와/또는 raw/vod.mp4, raw/*.info.json, raw/*.vtt, state/source (live|vod)
"""
import os
import re
import sys
import time
import subprocess

import common as C

JOB, URL = sys.argv[1], sys.argv[2]
RAW = os.path.join(JOB, "raw")
STATE = os.path.join(JOB, "state")
os.makedirs(RAW, exist_ok=True)
os.makedirs(STATE, exist_ok=True)
LOG = os.path.join(JOB, "collect.log")


def log(msg):
    line = f"[{C.now().strftime('%H:%M:%S')}] {msg}"
    print(line, flush=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def ytdlp(args):
    """yt-dlp 실행, 출력은 collect.log 에 그대로 기록. 반환 (rc, 전체 출력)."""
    cmd = ["yt-dlp", *args]
    log("$ " + " ".join(cmd))
    out = []
    with subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                          encoding="utf-8", errors="replace", **C.NO_WINDOW) as p:
        for line in p.stdout:
            out.append(line)
            with open(LOG, "a", encoding="utf-8") as f:
                f.write(line)
        rc = p.wait()
    return rc, "".join(out)


def duration(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
                       capture_output=True, text=True, **C.NO_WINDOW)
    try:
        return int(float(r.stdout.strip()))
    except ValueError:
        return 0


def live_status():
    """is_upcoming / is_live / post_live(다시보기 처리중) / was_live / not_live. 시작 전 방송은 오류로 빈 값일 수 있음."""
    ck = ["--cookies", C.env("COOKIES_FILE")] if C.env("COOKIES_FILE") else []
    r = subprocess.run(["yt-dlp", *ck, "--print", "live_status", "--no-warnings", URL],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", **C.NO_WINDOW)
    return (r.stdout.strip().splitlines() or [""])[-1]


def common_opts():
    o = []
    ck = C.env("COOKIES_FILE")
    if ck and os.path.exists(ck):
        o += ["--cookies", ck]
    h = C.env("MAX_HEIGHT", "720")
    o += ["--retries", "20", "--fragment-retries", "50", "--extractor-retries", "10",
          "--retry-sleep", "fragment:exp=1:60",
          "--write-info-json", "--write-subs", "--write-auto-subs",
          # 자막은 한국어만. 언어를 늘리면 요청이 늘어 429(요청 과다)로 막히기 쉬움
          "--sub-langs", "ko.*,-live_chat", "--sub-format", "vtt",
          # 자막 하나가 실패해도 영상은 계속 받음 (없으면 transcribe 가 whisper 로 넘어감)
          "--ignore-errors",
          "-f", f"bestvideo[height<={h}]+bestaudio/best[height<={h}]/best",
          "--merge-output-format", "mp4", "--no-overwrites", "--continue"]
    return o


def main():
    log("===== collect start =====")
    free = C.free_gb(RAW)
    if free < float(C.env("MIN_FREE_GB", "10")):
        log(f"[ABORT] 디스크 여유 {free:.1f}GB 부족")
        sys.exit(2)

    C.keep_awake(True)
    try:
        # 1) 라이브 녹화 — --live-from-start 는 실험 기능, 전체 확보 보장 없음 → 2) 로 보완
        live = os.path.join(RAW, "live.mp4")
        first = live_status()
        log(f"[check] live_status={first or '(확인 불가 — 시작 전 방송일 수 있음)'}")
        if first in ("post_live", "was_live", "not_live"):
            # 이미 끝난 방송: 라이브 녹화는 의미 없고 다시보기와 같은 영상을 두 번 받게 됨 → 바로 2) 로
            log("[live] 이미 종료된 방송 — 라이브 녹화 건너뜀")
        elif not os.path.exists(live):
            rc, out = ytdlp([*common_opts(), "--wait-for-video", "60-300", "--live-from-start",
                             "-o", os.path.join(RAW, "live.%(ext)s"), URL])
            log(f"[live] rc={rc}")
            if re.search(r"sign in to confirm|not a bot", out, re.I):
                log("[live] 봇 차단/인증 요구 — COOKIES_FILE 검토 필요 (해결 보장 아님)")
        live_ok = os.path.exists(live) and duration(live) > 60
        if os.path.exists(live):
            log(f"[live] 길이 {C.hms(duration(live))}")

        # 2) 다시보기 보완 — live_status: is_live / post_live(처리중) / was_live(가능)
        vod = os.path.join(RAW, "vod.mp4")
        if not os.path.exists(vod):
            tries = int(float(C.env("VOD_WAIT_HOURS", "6")) * 2)
            for i in range(1, tries + 1):
                status = live_status()
                log(f"[vod] {i}/{tries} live_status={status}")
                if status in ("was_live", "not_live"):
                    rc, _ = ytdlp([*common_opts(), "-o", os.path.join(RAW, "vod.%(ext)s"), URL])
                    log(f"[vod] rc={rc}")
                    # --ignore-errors 라 자막 실패만 있어도 rc≠0 → 성공 여부는 병합된 mp4 존재로 판단
                    if os.path.exists(vod):
                        break
                if i < tries:
                    time.sleep(1800)
        vod_ok = os.path.exists(vod) and duration(vod) > 60
        if os.path.exists(vod):
            log(f"[vod] 길이 {C.hms(duration(vod))}")
    finally:
        C.keep_awake(False)

    # 3) 판정: 다시보기(완전본) 우선
    if vod_ok:
        src = "vod"
    elif live_ok:
        src = "live"
        log("[WARN] 다시보기 없음 — 라이브 녹화본 사용 (중간 누락 가능)")
    else:
        log("[FAIL] 사용 가능한 영상 없음")
        sys.exit(1)
    with open(os.path.join(STATE, "source"), "w", encoding="utf-8") as f:
        f.write(src)
    log(f"source={src}  ===== collect done =====")


if __name__ == "__main__":
    main()
