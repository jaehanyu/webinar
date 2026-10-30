"""전달·정리 모듈: 노트(md) 생성 → vault 폴더로 복사 → 검증 → 원본 삭제.
사용: python deliver.py <job_dir> <webinar_id>
산출물 (vault/Webinars/YYYY-MM-DD_제목/):
  <제목>.md        요약 자리(비어 있음) + 장면별 전사 발췌 + 메타
  transcript.md    전체 전사
  transcript.json  재요약용 원본 데이터
  img/             장면 이미지
요약은 변동비 없이 Claude 구독(Claude Code/앱)에서 PROMPT_summary.md 로 생성한다.
"""
import os
import re
import sys
import json
import shutil
import subprocess
import datetime as dt

import common as C

JOB, WID = sys.argv[1], int(sys.argv[2])
row = C.get(WID)
VAULT = C.VAULT_DIR
REMOTE = C.env("RCLONE_REMOTE", "")


hms = C.hms


def safe_name(s, n=60):
    s = re.sub(r"[\\/:*?\"<>|#\[\]]", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s[:n]


def load_json(name, default):
    p = os.path.join(JOB, name)
    if os.path.exists(p):
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    return default


def info_json():
    raw = os.path.join(JOB, "raw")
    src = open(os.path.join(JOB, "state", "source"), encoding="utf-8").read().strip()
    for cand in (f"{src}.info.json", "vod.info.json", "live.info.json"):
        p = os.path.join(raw, cand)
        if os.path.exists(p):
            with open(p, encoding="utf-8") as f:
                return json.load(f)
    return {}


def excerpt(segs, t0, t1, limit=400):
    text = " ".join(s["text"] for s in segs if t0 <= s["start"] < t1)
    return (text[:limit] + "…") if len(text) > limit else text


def build_note(title, info, tr, scenes, out_name):
    segs = tr.get("segments", [])
    dur = tr.get("duration", 0)
    date = dt.datetime.fromisoformat(row["start_at"]).strftime("%Y-%m-%d")
    lines = [
        "---",
        f"title: \"{title}\"",
        f"date: {date}",
        f"source: {row['url']}",
        f"channel: \"{info.get('channel') or info.get('uploader') or ''}\"",
        f"duration: {hms(dur)}",
        f"transcript_source: {tr.get('source', '')}",
        f"scenes: {len(scenes)}",
        "status: transcript_ready",
        "tags: [webinar]",
        "---",
        "",
        f"# {title}",
        "",
        f"> 출처: {row['url']} · {date} · {hms(dur)} · 전사: {tr.get('source', '')}",
        "",
        "## 요약",
        "",
        "_(아직 생성 전 — Claude Code 에서 `PROMPT_summary.md` 로 생성 후 이 섹션을 교체)_",
        "",
        "## 장면 노트",
        "",
    ]
    if not scenes:
        lines.append("_(장면 추출 없음)_\n")
    for i, s in enumerate(scenes):
        t0 = s["t"]
        t1 = scenes[i + 1]["t"] if i + 1 < len(scenes) else dur
        lines.append(f"### [{hms(t0)}]")
        lines.append(f"![[{out_name}/{s['file']}]]")
        if s.get("ocr"):
            lines.append(f"> 화면 텍스트: {s['ocr'][:300]}")
        ex = excerpt(segs, t0, t1)
        if ex:
            lines.append(ex)
        lines.append("")
    lines += ["## 전체 전사", "", f"[[{out_name}/transcript]]", ""]
    return "\n".join(lines)


SUMMARY_HEAD, SCENES_HEAD = "\n## 요약\n", "\n## 장면 노트\n"


def keep_summary(note_path, new_note):
    """재전달 시 이미 채운 요약을 지키기. 기존 노트가 summarized 면 그 요약 섹션을 새 노트에 옮겨 담는다.
    섹션 경계를 못 찾으면 기존 노트를 건드리지 않도록 None 반환."""
    if not os.path.exists(note_path):
        return new_note
    old = open(note_path, encoding="utf-8").read()
    if "status: summarized" not in old:
        return new_note
    try:
        s = old.index(SUMMARY_HEAD)
        old_sum = old[s:old.index(SCENES_HEAD, s)]
        n = new_note.index(SUMMARY_HEAD)
        new_end = new_note.index(SCENES_HEAD, n)
    except ValueError:
        C.log("deliver", f"#{WID} 요약된 노트의 섹션을 찾지 못해 노트는 그대로 둠: {note_path}")
        return None
    C.log("deliver", f"#{WID} 기존 요약 유지")
    return (new_note[:n] + old_sum + new_note[new_end:]).replace("status: transcript_ready", "status: summarized", 1)


def main():
    info = info_json()
    tr = load_json("transcript.json", {})
    scenes = load_json("scenes.json", [])
    if not tr.get("segments"):
        sys.exit("transcript.json 없음 — 전사 단계 미완료")

    title = safe_name(row["title"] or info.get("title") or f"webinar-{WID}")
    date = dt.datetime.fromisoformat(row["start_at"]).strftime("%Y-%m-%d")
    out_name = f"{date}_{title}"
    out_dir = os.path.join(VAULT, out_name)
    os.makedirs(out_dir, exist_ok=True)

    # 산출물 복사
    note_path = os.path.join(out_dir, f"{title}.md")
    note = keep_summary(note_path, build_note(title, info, tr, scenes, out_name))
    if note is not None:
        with open(note_path, "w", encoding="utf-8") as f:
            f.write(note)
    shutil.copy(os.path.join(JOB, "transcript.md"), os.path.join(out_dir, "transcript.md"))
    shutil.copy(os.path.join(JOB, "transcript.json"), os.path.join(out_dir, "transcript.json"))
    if os.path.exists(os.path.join(JOB, "scenes.json")):  # PROMPT_summary.md 가 읽는 파일
        shutil.copy(os.path.join(JOB, "scenes.json"), os.path.join(out_dir, "scenes.json"))
    if scenes:
        os.makedirs(os.path.join(out_dir, "img"), exist_ok=True)
        for s in scenes:
            shutil.copy(os.path.join(JOB, s["file"]), os.path.join(out_dir, s["file"]))

    # 검증: 노트가 참조하는 이미지가 전부 존재해야 삭제 단계로 진행
    missing = [s["file"] for s in scenes if not os.path.exists(os.path.join(out_dir, s["file"]))]
    if missing or not os.path.exists(os.path.join(out_dir, "transcript.md")):
        sys.exit(f"검증 실패 — 누락: {missing}")
    with open(os.path.join(JOB, "state", "out_dir"), "w", encoding="utf-8") as f:
        f.write(out_dir)
    C.log("deliver", f"#{WID} → {out_dir}")

    # 선택: rclone 업로드 (md+이미지만, 영상 아님)
    if REMOTE:
        p = subprocess.run(["rclone", "copy", out_dir, f"{REMOTE}/{out_name}", "--exclude", "*.mp4"],
                           capture_output=True, text=True, **C.NO_WINDOW)
        C.log("deliver", f"rclone rc={p.returncode} {p.stderr.strip()[:200]}")
        if p.returncode != 0:
            sys.exit("rclone 업로드 실패")

    # 원본 정리: auto 모드만 여기서 삭제. confirm 모드는 pipeline 이 텔레그램으로 확인 요청, keep 은 보관.
    # transcript/scenes/info.json 은 어느 모드든 재요약용으로 보존
    if C.env("RAW_DELETE_MODE", "confirm") == "auto":
        n = C.delete_raw_media(JOB)
        C.log("deliver", f"#{WID} 원본 영상·오디오 {n}개 삭제 (auto)")


if __name__ == "__main__":
    main()
